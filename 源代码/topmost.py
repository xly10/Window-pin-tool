# -*- coding: utf-8 -*-
"""
窗口置顶小工具 (Topmost Little Tool)
====================================

用途：按 Alt+T 把当前点中的窗口置顶 / 取消置顶；托盘图标唤出管理面板，
      面板里可以查看、筛选、并逐个取消置顶。

设计要点（对应《需求与决策.md》终稿）：
  * 切换逻辑基于「查询窗口真实 WS_EX_TOPMOST 状态」，不依赖内部记忆
  * 热键注册失败 → 弹窗告知 + 面板状态条 + 手动「重试注册」，不做后台自动接管
  * 筛选 = 两个独立勾选框（本工具 / 系统其他），可同时勾选，各自带实时计数
  * 退出时只取消「自己钉过的」窗口（方案 A），不动别处设置的置顶
  * 纯标准库：ctypes + tkinter，不需要 pip install

用法：
    pythonw.exe topmost.py          正常启动（无控制台）
    python.exe  topmost.py          带控制台启动，便于看日志
    python.exe  topmost.py --selftest   冒烟自检后退出（不常驻、不注册托盘）
"""

from __future__ import annotations

import ctypes
import json
import os
import queue
import sys
import threading
import time
from ctypes import wintypes

# --- wintypes 兼容层：不同 Python 版本导出的类型名不完全一致 ---
for _name, _fallback in (
    ("LRESULT", ctypes.c_ssize_t),
    ("HICON", wintypes.HANDLE),
    ("HBRUSH", wintypes.HANDLE),
    ("HMENU", wintypes.HANDLE),
    ("HMODULE", wintypes.HANDLE),
    ("HINSTANCE", wintypes.HANDLE),
    ("ATOM", wintypes.WORD),
):
    if not hasattr(wintypes, _name):
        setattr(wintypes, _name, _fallback)

APP_NAME = "窗口置顶工具"
APP_ID = "TopmostLittleTool"
FONT = "Microsoft YaHei UI"

# --- 界面尺寸：要调大/调小只改这里（2026-12 整体上调过一版）---
FS_BODY = 11          # 正文（原 9）
FS_SMALL = 10         # 次要说明（原 9）
FS_TITLE = 13         # 区域标题（原 10）
FS_BIG = 22           # 改快捷键弹窗里的按键预览（原 17）
FS_TOAST = 12         # 右上角提示气泡（原 10）
PANEL_DEFAULT_W = 1240  # 首次打开的面板尺寸（原 760x560）
PANEL_DEFAULT_H = 880
PANEL_MIN_W = 960       # 能缩到的最小尺寸（原 640x320）
PANEL_MIN_H = 640
TOAST_WRAP = 620        # 气泡内文字换行宽度（原 520）
TOAST_MIN_W = 320       # 气泡最小宽度（原 240）

# --- 打包（PyInstaller）适配 ---
IS_FROZEN = bool(getattr(sys, "frozen", False))

class _NullStream:
    """--windowed 打包后 sys.stdout/stderr 是 None，print() 会抛 AttributeError"""

    def write(self, *args):
        return 0

    def flush(self):
        pass

    def isatty(self):
        return False


if sys.stdout is None:
    sys.stdout = _NullStream()
if sys.stderr is None:
    sys.stderr = _NullStream()


def app_dir() -> str:
    """程序所在目录（可写：放 config.json）

    打包后是 exe 旁边；源码运行时是 topmost.py 旁边。
    注意不能用 __file__：onefile 打包后它指向临时解包目录，程序一退就没了。
    """
    if IS_FROZEN:
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def resource_dir() -> str:
    """只读资源目录（打包后随 exe 一起释放的 图标.ico 等）"""
    if IS_FROZEN:
        return getattr(sys, "_MEIPASS", app_dir())
    return os.path.dirname(os.path.abspath(__file__))

# --------------------------------------------------------------------------
# Win32 常量
# --------------------------------------------------------------------------
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_NOOWNERZORDER = 0x0200
SWP_SHOWWINDOW = 0x0040

GWL_EXSTYLE = -20
GWLP_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_APPWINDOW = 0x00040000

GA_ROOT = 2
GW_OWNER = 4
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT_MSG = 0x0012
WM_APP = 0x8000
WM_TRAY = WM_APP + 1
WM_RETRY_HOTKEY = WM_APP + 2
WM_PAUSE_HOTKEY = WM_APP + 3
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_LBUTTONDBLCLK = 0x0203

NIM_ADD = 0x0
NIM_MODIFY = 0x1
NIM_DELETE = 0x2
NIF_MESSAGE = 0x01
NIF_ICON = 0x02
NIF_TIP = 0x04

IDI_APPLICATION = 32512
ERROR_ALREADY_EXISTS = 183
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

# 图标加载
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
SM_CXSMICON = 49
SM_CYSMICON = 50
SM_CXICON = 11
SM_CYICON = 12
WM_SETICON = 0x0080
ICON_SMALL = 0
ICON_BIG = 1
INTERP_HIGH_QUALITY_BICUBIC = 7
PIXEL_OFFSET_HIGH_QUALITY = 2
SMOOTHING_ANTIALIAS = 4
PIXEL_FORMAT_32BPP_ARGB = 0x0026200A   # scan0=NULL 时必须显式指定，否则 InvalidParameter

# --------------------------------------------------------------------------
# DLL 与函数原型
# --------------------------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


WNDPROC = ctypes.WINFUNCTYPE(
    wintypes.LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetForegroundWindow.argtypes = []

user32.SetWindowPos.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]

user32.GetWindowLongW.restype = wintypes.LONG
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]

user32.SetWindowLongW.restype = wintypes.LONG
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]

user32.IsWindow.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]

user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]

user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]

user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

user32.GetClassNameW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]

user32.GetWindowRect.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]

user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetWindow.restype = wintypes.HWND

user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
user32.GetAncestor.restype = wintypes.HWND

user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL

user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]

user32.RegisterHotKey.restype = wintypes.BOOL
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]

user32.UnregisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]

user32.RegisterClassW.restype = wintypes.ATOM
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]

user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]

user32.DefWindowProcW.restype = wintypes.LRESULT
user32.DefWindowProcW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
]

user32.GetMessageW.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]

user32.PeekMessageW.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [
    ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT
]

user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = wintypes.LRESULT

user32.PostThreadMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

user32.RegisterWindowMessageW.restype = wintypes.UINT
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]

user32.LoadIconW.restype = wintypes.HICON
# 第二参数是 MAKEINTRESOURCE(id)：实为 ULONG_PTR 强转的指针，故用 LPVOID 而非 LPCWSTR
user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPVOID]

user32.DestroyWindow.restype = wintypes.BOOL
user32.DestroyWindow.argtypes = [wintypes.HWND]

user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadImageW.argtypes = [
    wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]

user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]

user32.SendMessageW.restype = wintypes.LRESULT
user32.SendMessageW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
]

user32.GetDpiForSystem.restype = wintypes.UINT
user32.GetDpiForSystem.argtypes = []

kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.GetCurrentThreadId.argtypes = []

kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]

kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]

kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
]

shell32.Shell_NotifyIconW.restype = wintypes.BOOL
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]


# --------------------------------------------------------------------------
# Win32 辅助函数
# --------------------------------------------------------------------------
def is_window(hwnd) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def is_topmost(hwnd) -> bool:
    if not is_window(hwnd):
        return False
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    return bool(ex & WS_EX_TOPMOST)


def set_topmost(hwnd, on: bool) -> bool:
    """设置置顶状态。返回操作后是否达到期望状态（用真实状态校验）。"""
    if not is_window(hwnd):
        return False
    flag = HWND_TOPMOST if on else HWND_NOTOPMOST
    user32.SetWindowPos(
        wintypes.HWND(hwnd), wintypes.HWND(flag),
        0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER,
    )
    time.sleep(0.01)
    return is_topmost(hwnd) == bool(on)


def get_title(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 2)
    user32.GetWindowTextW(hwnd, buf, n + 2)
    return buf.value


def get_class(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


PANEL_TITLE = "已置顶窗口"


def find_own_panel_hwnd() -> int:
    """找本工具自己的面板窗口（用来判断热键是否被"自己"占着）"""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _lparam):
        if get_title(hwnd) == PANEL_TITLE and get_class(hwnd).startswith("Tk"):
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(_cb, 0)
    return found[0] if found else 0


def get_process_name(hwnd) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        kernel32.CloseHandle(h)


def get_rect(hwnd):
    r = RECT()
    if user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return (r.left, r.top, r.right, r.bottom)
    return None


def root_hwnd(widget) -> int:
    """取 tkinter 控件的真实顶层 HWND"""
    try:
        h = widget.winfo_id()
    except Exception:
        return 0
    anc = user32.GetAncestor(wintypes.HWND(h), GA_ROOT)
    return int(anc or h)


def apply_no_activate(widget) -> None:
    """给提示窗加上 WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW，防止抢焦点"""
    hwnd = root_hwnd(widget)
    if not hwnd:
        return
    ex = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
    ex |= WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, ex)


def enable_dpi_awareness() -> None:
    for call in (
        lambda: ctypes.windll.shcore.SetProcessDpiAwareness(1),
        lambda: user32.SetProcessDPIAware(),
    ):
        try:
            call()
            return
        except Exception:
            continue


def set_app_user_model_id(app_id: str) -> None:
    """给进程一个独立的 AppUserModelID

    不设置的话，任务栏会把本程序当成 "pythonw.exe" 这个应用，
    按钮图标取自 exe 自身（那个 python 文档图标），窗口的 ICON_BIG 会被忽略。
    必须在创建任何窗口之前调用。
    """
    try:
        fn = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [ctypes.c_wchar_p]
        fn.restype = ctypes.c_long
        fn(app_id)
    except Exception as exc:
        print("[aumid] 设置失败: %s" % exc)


# --------------------------------------------------------------------------
# 自定义图标：PNG/JPG/BMP/GIF → HICON（走系统自带的 GDI+，不引入第三方库）
# --------------------------------------------------------------------------
class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [
        ("GdiplusVersion", ctypes.c_uint32),
        ("DebugEventCallback", ctypes.c_void_p),
        ("SuppressBackgroundThread", ctypes.c_bool),
        ("SuppressExternalCodecs", ctypes.c_bool),
    ]


_gdiplus_lib = None
_gdiplus_token = ctypes.c_ulonglong(0)


def _gdiplus():
    """惰性初始化 GDI+（进程内只需一次）"""
    global _gdiplus_lib
    if _gdiplus_lib is not None:
        return _gdiplus_lib
    lib = ctypes.WinDLL("gdiplus")
    lib.GdiplusStartup.argtypes = [
        ctypes.POINTER(ctypes.c_ulonglong),
        ctypes.POINTER(GdiplusStartupInput),
        ctypes.c_void_p,
    ]
    lib.GdiplusStartup.restype = ctypes.c_int
    lib.GdipCreateBitmapFromFile.argtypes = [
        wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)
    ]
    lib.GdipCreateBitmapFromFile.restype = ctypes.c_int
    lib.GdipGetImageWidth.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
    lib.GdipGetImageHeight.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
    lib.GdipCreateBitmapFromScan0.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    ]
    lib.GdipGetImageGraphicsContext.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    ]
    lib.GdipSetInterpolationMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.GdipSetPixelOffsetMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.GdipDrawImageRectI.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int,
    ]
    lib.GdipDeleteGraphics.argtypes = [ctypes.c_void_p]
    lib.GdipCreateHICONFromBitmap.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(wintypes.HICON)
    ]
    lib.GdipDisposeImage.argtypes = [ctypes.c_void_p]
    for fn in ("GdipGetImageWidth", "GdipGetImageHeight", "GdipCreateBitmapFromScan0",
               "GdipGetImageGraphicsContext", "GdipSetInterpolationMode",
               "GdipSetPixelOffsetMode", "GdipSetSmoothingMode",
               "GdipDrawImageRectI", "GdipDeleteGraphics",
               "GdipCreateHICONFromBitmap", "GdipDisposeImage"):
        getattr(lib, fn).restype = ctypes.c_int

    startup = GdiplusStartupInput(1, None, False, False)
    status = lib.GdiplusStartup(
        ctypes.byref(_gdiplus_token), ctypes.byref(startup), None
    )
    if status != 0:
        raise OSError("GdiplusStartup 失败，状态码 %d" % status)
    _gdiplus_lib = lib
    return lib


def icon_size() -> int:
    """托盘图标的目标像素（跟随系统小图标尺寸，至少 32 便于高 DPI）"""
    try:
        small = user32.GetSystemMetrics(SM_CXSMICON) or 16
    except Exception:
        small = 16
    return max(32, min(64, small))


def resolve_icon_path(value, base_dir):
    """把配置里的图标路径解析成绝对路径

    相对路径先按工具目录找（用户放在 exe 旁边、可自行替换），
    找不到再退回打包内置的那份（只读资源目录）。
    """
    if not value:
        return ""
    value = value.strip().strip('"')
    if os.path.isabs(value):
        return value if os.path.isfile(value) else ""
    for root in (base_dir, resource_dir()):
        path = os.path.join(root, value)
        if os.path.isfile(path):
            return path
    return ""


def load_hicon_from_image(path, size=None):
    """加载自定义图标，返回 (HICON, 错误说明)。失败时 HICON 为 None。"""
    if not path or not os.path.isfile(path):
        return None, "文件不存在：%s" % path
    size = size or icon_size()
    ext = os.path.splitext(path)[1].lower()

    if ext == ".ico":
        # .ico 内可能有多尺寸，交给系统挑最合适的
        h = user32.LoadImageW(None, path, IMAGE_ICON, size, size, LR_LOADFROMFILE)
        if not h:
            h = user32.LoadImageW(None, path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE)
        return (h, "") if h else (None, ".ico 文件无法加载")

    try:
        gp = _gdiplus()
    except Exception as exc:
        return None, "GDI+ 初始化失败：%s" % exc

    src = ctypes.c_void_p()
    if gp.GdipCreateBitmapFromFile(path, ctypes.byref(src)) != 0 or not src:
        return None, "图片格式无法解码（支持 png/jpg/bmp/gif）"
    try:
        dst = ctypes.c_void_p()
        st = gp.GdipCreateBitmapFromScan0(
            size, size, 0, PIXEL_FORMAT_32BPP_ARGB, None, ctypes.byref(dst)
        )
        if st != 0 or not dst:
            return None, "创建目标位图失败（状态码 %d）" % st
        try:
            gc = ctypes.c_void_p()
            if gp.GdipGetImageGraphicsContext(dst, ctypes.byref(gc)) != 0:
                return None, "获取绘图上下文失败"
            try:
                gp.GdipSetInterpolationMode(gc, INTERP_HIGH_QUALITY_BICUBIC)
                gp.GdipSetPixelOffsetMode(gc, PIXEL_OFFSET_HIGH_QUALITY)
                gp.GdipSetSmoothingMode(gc, SMOOTHING_ANTIALIAS)
                gp.GdipDrawImageRectI(gc, src, 0, 0, size, size)
            finally:
                gp.GdipDeleteGraphics(gc)
            hicon = wintypes.HICON()
            if gp.GdipCreateHICONFromBitmap(dst, ctypes.byref(hicon)) != 0 or not hicon:
                return None, "转换为系统图标失败"
            return hicon, ""
        finally:
            gp.GdipDisposeImage(dst)
    finally:
        gp.GdipDisposeImage(src)


# --------------------------------------------------------------------------
# 配置
# --------------------------------------------------------------------------
DEFAULTS = {
    "hotkey": "Alt+T",
    "hotkey_candidates": ["Alt+T", "Ctrl+Alt+T"],
    "hotkey_auto_fallback": False,
    "toast_ms": 2000,
    "toast_ms_error": 3000,
    "toast_ms_hotkey_fail": 5000,
    "panel_geometry": "",
    "panel_topmost": True,
    "refresh_ms": 1500,
    "tray_icon": "图标.ico",       # 留空 = 用系统默认图标；找不到文件则回退到内置的那份
    "filter_show_own": True,
    "filter_show_other": False,
    "filter_expanded": True,
    "autostart": False,
    "excluded_classes": [
        "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow", "Windows.UI.Core.CoreWindow",
        "ApplicationFrameWindow", "TopmostToolHiddenWnd", "TopmostToolToast",
        "TaskListThumbnailWnd", "ForegroundStaging", "MultitaskingViewFrame",
    ],
}


class Config:
    def __init__(self, path):
        self.path = path
        self.data = dict(DEFAULTS)
        self.extras = {}          # 保留用户自己加的键（如 _comment），保存时原样写回
        self._dirty = set()       # 本进程真正改过的键；保存时只有它们能覆盖磁盘上的值
        self.load()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for k, v in loaded.items():
                    if k in DEFAULTS:
                        if v is not None:
                            self.data[k] = v
                    else:
                        self.extras[k] = v
        except FileNotFoundError:
            self.save()
        except Exception as exc:
            print("[config] 读取失败，使用默认值: %s" % exc)

    def save(self):
        try:
            # 先读盘：用户可能在工具运行期间手工编辑过配置。
            # 只有本进程真正改过的键（_dirty）才覆盖磁盘值，其余一律以磁盘为准，
            # 这样"运行中改配置"不会被退出时的保存吞掉。
            on_disk, extras = {}, {}
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    for k, v in loaded.items():
                        if k in DEFAULTS:
                            on_disk[k] = v
                        else:
                            extras[k] = v
            except Exception:
                pass
            payload = dict(extras or self.extras)
            payload.update(self.data)
            payload.update(on_disk)
            for k in self._dirty:
                if k in self.data:
                    payload[k] = self.data[k]
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
            self._dirty.clear()
        except Exception as exc:
            print("[config] 保存失败: %s" % exc)

    def __getitem__(self, key):
        return self.data.get(key, DEFAULTS.get(key))

    def __setitem__(self, key, value):
        self.data[key] = value
        self._dirty.add(key)


VK_MAP = {chr(c): c for c in range(ord("A"), ord("Z") + 1)}
VK_MAP.update({str(d): ord(str(d)) for d in range(10)})
VK_MAP.update({"F%d" % i: 0x6F + i for i in range(1, 13)})


def parse_hotkey(text):
    """'Alt+T' -> (MOD_ALT, 0x54)。失败返回 None。"""
    if not text:
        return None
    mods = 0
    key = None
    for part in [p.strip() for p in text.split("+") if p.strip()]:
        low = part.lower()
        if low in ("alt",):
            mods |= MOD_ALT
        elif low in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif low in ("shift",):
            mods |= MOD_SHIFT
        elif low in ("win", "super", "meta"):
            mods |= MOD_WIN
        else:
            key = VK_MAP.get(part.upper())
    if key is None or mods == 0:
        return None
    return mods | MOD_NOREPEAT, key


MODIFIER_KEYSYMS = {
    "Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R",
    "Win_L", "Win_R", "Super_L", "Super_R", "Caps_Lock", "Num_Lock",
}


def hotkey_from_event(event):
    """把 tkinter 的按键事件翻译成 'Ctrl+Alt+T' 这样的字符串

    Tk 在 Windows 上 state 的位：0x1=Shift、0x4=Control、0x20000=Alt。
    返回 None 表示"还不足以构成一个热键"（例如只按了修饰键、或按了不支持的键）。
    """
    state = int(getattr(event, "state", 0) or 0)
    keysym = str(getattr(event, "keysym", "") or "")
    if keysym in MODIFIER_KEYSYMS:
        return None          # 只按了修饰键，继续等主键
    if state & 0x4:
        ctrl = True
    else:
        ctrl = False
    alt = bool(state & 0x20000) or bool(state & 0x8)
    shift = bool(state & 0x1)
    if not (ctrl or alt or shift):
        return None          # 单键会把整个键盘抢走，必须带修饰键

    if len(keysym) == 1 and keysym.isalpha():
        key = keysym.upper()
    elif len(keysym) == 1 and keysym.isdigit():
        key = keysym
    elif keysym.startswith("F") and keysym[1:].isdigit() and 1 <= int(keysym[1:]) <= 12:
        key = keysym.upper()
    else:
        return None          # 不在支持范围内（A-Z / 0-9 / F1-F12）
    if key not in VK_MAP:
        return None

    parts = []
    if ctrl:
        parts.append("Ctrl")
    if alt:
        parts.append("Alt")
    if shift:
        parts.append("Shift")
    parts.append(key)
    return "+".join(parts)


# --------------------------------------------------------------------------
# 消息泵线程（热键 + 托盘回调 + 隐藏窗口）
# --------------------------------------------------------------------------
class MessagePump(threading.Thread):
    def __init__(self, cfg, emit):
        super().__init__(daemon=True, name="TopmostPump")
        self.cfg = cfg
        self.emit = emit
        self.hwnd = None
        self.tid = 0
        self.ready = threading.Event()
        self.hotkey_ok = False
        self.hotkey_text = ""
        self.hotkey_error = ""
        self._wndproc = None
        self._class_name = "TopmostToolHiddenWnd"
        self._taskbar_created = 0
        self.pending_hotkey = None
        self.hotkey_paused = False

    # -- 供其它线程调用 --
    def request_retry(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_RETRY_HOTKEY, 0, 0)

    def request_hotkey_change(self, text):
        """请求换成另一个热键（真正的注册必须由泵线程做）"""
        self.pending_hotkey = text
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_RETRY_HOTKEY, 0, 0)

    def set_hotkey_paused(self, paused):
        """临时注销/恢复热键

        录制新热键时必须先注销：全局热键是系统级独占的，不注销的话
        用户按下的那个组合根本不会到达弹窗（而是直接触发一次置顶切换）。
        """
        self.hotkey_paused = bool(paused)
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_PAUSE_HOTKEY,
                                      1 if paused else 0, 0)

    def stop(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_QUIT_MSG, 0, 0)

    # -- 线程内部 --
    def _try_register(self, text):
        parsed = parse_hotkey(text)
        if not parsed:
            self.hotkey_error = "热键格式无法识别：%s" % text
            return False
        mods, vk = parsed
        # 先注销再注册，保证幂等：重试时若已持有也不会重复注册
        user32.UnregisterHotKey(None, 1)
        if user32.RegisterHotKey(None, 1, mods, vk):
            self.hotkey_ok = True
            self.hotkey_text = text
            self.hotkey_error = ""
            return True
        err = ctypes.get_last_error()
        if err == ERROR_HOTKEY_ALREADY_REGISTERED:
            self.hotkey_error = "%s 已被其他程序占用" % text
        else:
            self.hotkey_error = "注册 %s 失败（错误码 %d）" % (text, err)
        self.hotkey_ok = False
        return False

    def _register_with_fallback(self):
        primary = self.cfg["hotkey"]
        if self._try_register(primary):
            return
        if not self.cfg["hotkey_auto_fallback"]:
            return
        for cand in self.cfg["hotkey_candidates"] or []:
            if cand == primary:
                continue
            if self._try_register(cand):
                return

    def run(self):
        self.tid = kernel32.GetCurrentThreadId()
        self._wndproc = WNDPROC(self._handle_message)
        hinst = kernel32.GetModuleHandleW(None)

        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name
        user32.RegisterClassW(ctypes.byref(wc))   # 已注册时失败无妨

        self.hwnd = user32.CreateWindowExW(
            0, self._class_name, APP_NAME, 0,
            0, 0, 0, 0, None, None, hinst, None,
        )
        self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

        self._register_with_fallback()
        self.ready.set()
        self.emit({"type": "hotkey_state", "ok": self.hotkey_ok,
                   "text": self.hotkey_text, "error": self.hotkey_error})

        msg = MSG()
        while True:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            if msg.message == WM_HOTKEY and int(msg.wParam or 0) == 1:
                if not self.hotkey_paused:
                    self.emit({"type": "hotkey"})
            elif msg.message == WM_PAUSE_HOTKEY:
                if int(msg.wParam or 0):
                    # 录制新热键期间注销，让按键能正常落到前台弹窗上
                    user32.UnregisterHotKey(None, 1)
                    self.hotkey_paused = True
                else:
                    self.hotkey_paused = False
                    # 恢复：重新注册当前热键（期间若被别人抢走，会照实回报失败）
                    self._try_register(self.hotkey_text or self.cfg["hotkey"])
                    self.emit({"type": "hotkey_state", "ok": self.hotkey_ok,
                               "text": self.hotkey_text, "error": self.hotkey_error})
            elif msg.message == WM_RETRY_HOTKEY:
                pending = self.pending_hotkey
                self.pending_hotkey = None
                if pending:
                    wanted = pending
                    old = self.hotkey_text or self.cfg["hotkey"]
                    ok = self._try_register(wanted)
                    if ok:
                        self.hotkey_text = wanted
                        self.hotkey_error = ""
                    else:
                        # 新热键没注册上 —— 先回滚，绝不能让用户连原来的热键都没了
                        err = self.hotkey_error
                        self._try_register(old)
                        self.hotkey_error = err
                    self.emit({"type": "hotkey_state", "ok": self.hotkey_ok,
                               "text": self.hotkey_text, "error": self.hotkey_error,
                               "change_ok": bool(ok), "change_text": wanted})
                else:
                    self._register_with_fallback()
                    self.emit({"type": "hotkey_state", "ok": self.hotkey_ok,
                               "text": self.hotkey_text, "error": self.hotkey_error})
            else:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

        if self.hwnd:
            # 注销必须由注册热键的线程执行
            user32.UnregisterHotKey(None, 1)
            user32.DestroyWindow(wintypes.HWND(self.hwnd))
            self.hwnd = None

    def _handle_message(self, hwnd, message, wparam, lparam):
        if self._taskbar_created and message == self._taskbar_created:
            self.emit({"type": "taskbar_recreated"})
            return 0
        if message == WM_TRAY:
            self.emit({"type": "tray", "mouse": int(lparam) & 0xFFFF})
            return 0
        return user32.DefWindowProcW(hwnd, message, wparam, lparam)


# --------------------------------------------------------------------------
# 托盘图标
# --------------------------------------------------------------------------
class TrayIcon:
    def __init__(self, hwnd, icon_path=""):
        self.hwnd = hwnd
        self.icon_path = icon_path or ""
        self.icon = None
        self.added = False
        self.used_custom = False
        self.icon_error = ""
        self._cb_size = ctypes.sizeof(NOTIFYICONDATAW)

    def _system_icon(self):
        for value in (IDI_APPLICATION, 32513, 32514, 32516):
            try:
                h = user32.LoadIconW(None, ctypes.c_void_p(value))
                if h:
                    return h
            except Exception:
                continue
        return None

    def _load_icon(self):
        if self.icon_path:
            hicon, err = load_hicon_from_image(self.icon_path)
            if hicon:
                self.used_custom = True
                self.icon_error = ""
                return hicon
            self.icon_error = err
        return self._system_icon()

    def _build(self, tip):
        nid = NOTIFYICONDATAW()
        nid.cbSize = self._cb_size
        nid.hWnd = wintypes.HWND(self.hwnd)
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.icon or 0
        nid.szTip = (tip or "")[:127]
        return nid

    def add(self, tip):
        if not self.hwnd:
            return False
        self.icon = self._load_icon()
        # cbSize 若因结构体定义差异被拒，按候选值回退重试
        for size in (self._cb_size, 976, 952, 936, 504):
            nid = self._build(tip)
            nid.cbSize = size
            if shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
                self._cb_size = size
                self.added = True
                return True
        return False

    def update_tip(self, tip):
        if not self.added:
            return None
        nid = self._build(tip)
        nid.uFlags = NIF_TIP
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def remove(self):
        if not self.added:
            return
        nid = self._build("")
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        self.added = False


# --------------------------------------------------------------------------
# 主程序
# --------------------------------------------------------------------------
class TopmostTool:
    def __init__(self, base_dir):
        self.base_dir = base_dir
        # 必须在建窗口之前：给进程独立身份，否则任务栏按钮会显示 pythonw.exe 的图标
        set_app_user_model_id(APP_ID)
        self.cfg_path = os.path.join(base_dir, "config.json")
        self.cfg = Config(self.cfg_path)
        self.events = queue.Queue()

        self.own_hwnds = set()          # 本工具置顶过的窗口
        self.last_external_fg = 0       # 最近一个不属于本工具的前台窗口
        self.hotkey_ok = False
        self.hotkey_text = self.cfg["hotkey"]
        self.hotkey_error = ""
        self._hotkey_state_seen = False

        self.toast = None
        self.panel_visible = False
        self._refresh_job = None
        self._fg_poll_job = None
        self.rows = {}                  # hwnd -> row widgets
        self.empty_label = None

        enable_dpi_awareness()
        self._build_ui()
        self._start_pump()
        self._install_tray()

        self.root.after(120, self._drain_events)
        self.root.protocol("WM_DELETE_WINDOW", self.hide_panel)
        if self.cfg["filter_expanded"]:
            self._toggle_filter_frame(show=True, silent=True)
        else:
            self._toggle_filter_frame(show=False, silent=True)

    # ---------------- UI ----------------
    def _build_ui(self):
        import tkinter as tk
        from tkinter import ttk

        self.root = tk.Tk()
        self.root.title(PANEL_TITLE)
        self.root.minsize(PANEL_MIN_W, PANEL_MIN_H)
        saved_geom = self.cfg["panel_geometry"]
        if saved_geom:
            # 早期版本存下来的尺寸偏小：比新下限还小就丢弃，按新的默认尺寸开窗
            try:
                _size = saved_geom.split("+")[0].split("x")
                if int(_size[0]) < PANEL_MIN_W or int(_size[1]) < PANEL_MIN_H:
                    saved_geom = ""
            except Exception:
                pass
        if saved_geom:
            try:
                self.root.geometry(saved_geom)
            except Exception:
                saved_geom = ""
        self._autosize_needed = not bool(saved_geom)
        if self.cfg["panel_topmost"]:
            self.root.attributes("-topmost", True)

        try:
            dpi = user32.GetDpiForSystem() or 96
            self.root.tk.call("tk", "scaling", dpi / 72.0)
        except Exception:
            pass

        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except Exception:
            pass
        style.configure("TButton", font=(FONT, FS_BODY))
        style.configure("TCheckbutton", font=(FONT, FS_BODY))

        # 状态条（仅热键异常时显示）
        self.status_frame = tk.Frame(self.root, bg="#fdecea")
        self.status_label = tk.Label(
            self.status_frame, bg="#fdecea", fg="#a12622",
            font=(FONT, FS_BODY), anchor="w",
        )
        self.status_label.pack(side="left", padx=(10, 6), pady=6)
        self.retry_btn = ttk.Button(
            self.status_frame, text="重试注册", width=10, command=self.retry_hotkey
        )
        self.retry_btn.pack(side="right", padx=8, pady=4)

        # 筛选行
        filter_bar = tk.Frame(self.root)
        filter_bar.pack(fill="x", padx=10, pady=(8, 2))
        self.filter_btn = ttk.Button(
            filter_bar, text="筛选 ▾", width=8, command=self._on_filter_button
        )
        self.filter_btn.pack(side="left")

        # 快捷键行（右侧）：显示当前热键 + 「更改」
        self.hotkey_box = tk.Frame(filter_bar)
        self.hotkey_box.pack(side="right")
        tk.Label(
            self.hotkey_box, text="快捷键", font=(FONT, FS_BODY), fg="#666"
        ).pack(side="left")
        self.hotkey_label = tk.Label(
            self.hotkey_box,
            text=self.hotkey_text or self.cfg["hotkey"] or "未设置",
            font=(FONT, FS_BODY, "bold"), fg="#1a5fb4",
        )
        self.hotkey_label.pack(side="left", padx=(4, 6))
        self.hotkey_btn = ttk.Button(
            self.hotkey_box, text="更改", width=6, command=self.change_hotkey
        )
        self.hotkey_btn.pack(side="left")

        self.filter_frame = tk.Frame(filter_bar)
        self.var_own = tk.BooleanVar(value=bool(self.cfg["filter_show_own"]))
        self.var_other = tk.BooleanVar(value=bool(self.cfg["filter_show_other"]))
        self.cb_own = ttk.Checkbutton(
            self.filter_frame, text="本工具 (0)", variable=self.var_own,
            command=self._on_filter_change,
        )
        self.cb_own.pack(side="left", padx=(10, 12))
        self.cb_other = ttk.Checkbutton(
            self.filter_frame, text="系统其他 (0)", variable=self.var_other,
            command=self._on_filter_change,
        )
        self.cb_other.pack(side="left")

        # 表头
        header = tk.Frame(self.root, bg="#eef1f5")
        header.pack(fill="x", padx=10, pady=(6, 0))
        self._header_cells(header)

        # 列表（Canvas + 内嵌 Frame，支持滚动）
        body = tk.Frame(self.root)
        body.pack(fill="both", expand=True, padx=10, pady=(2, 6))
        self.canvas = tk.Canvas(body, highlightthickness=0, bg="#ffffff")
        self.vbar = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vbar.pack(side="right", fill="y")

        self.inner = tk.Frame(self.canvas, bg="#ffffff")
        self.inner_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_wheel, add="+")

        # 底部按钮
        bottom = tk.Frame(self.root)
        bottom.pack(fill="x", padx=10, pady=(0, 10))
        ttk.Button(bottom, text="置顶当前窗口", command=self.pin_current).pack(side="left")
        ttk.Button(
            bottom, text="全部取消(本工具)", command=self.unpin_all_own
        ).pack(side="left", padx=(8, 0))
        self.var_autostart = tk.BooleanVar(value=bool(self.cfg["autostart"]))
        self.cb_autostart = ttk.Checkbutton(
            bottom, text="开机自启", variable=self.var_autostart,
            command=self._on_autostart_change,
        )
        self.cb_autostart.pack(side="left", padx=(16, 0))
        ttk.Button(bottom, text="刷新", width=6, command=self.refresh).pack(side="right")
        ttk.Button(bottom, text="退出", width=6, command=self.quit).pack(
            side="right", padx=(0, 8)
        )
        self.bottom_bar = bottom
        self._apply_window_icon()

        # 首次打开按内容自适应尺寸（高 DPI 下字体放大，固定尺寸会把底部按钮裁掉）
        if self._autosize_needed:
            self.root.update_idletasks()
            w = max(PANEL_DEFAULT_W, self.root.winfo_reqwidth() + 24)
            h = max(PANEL_DEFAULT_H, self.root.winfo_reqheight() + 16)
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            w = min(w, max(PANEL_MIN_W, sw - 80))
            h = min(h, max(PANEL_MIN_H, sh - 120))
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 3)
            self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))

    def _apply_window_icon(self, reassert=False):
        """把图标设成窗口的「大图标 + 小图标」

        关键：Tk 的 iconphoto / iconbitmap 只影响类图标与标题栏（ICON_SMALL），
        而任务栏按钮取的是 ICON_BIG —— 不显式设置就会回落到 python.exe 的默认图标
        （那个空白文档图标）。所以这里在 Tk 设置之后，再发 WM_SETICON 把两个都钉住。
        另外任务栏按钮是异步创建的，窗口映射后再补设一次（reassert）更稳。
        """
        path = resolve_icon_path(self.cfg["tray_icon"], self.base_dir)
        if not path:
            return
        ext = os.path.splitext(path)[1].lower()

        # 1) 先让 Tk 挂上（兜底，并影响之后新建的 Toplevel）
        if not reassert:
            try:
                if ext == ".ico":
                    self.root.iconbitmap(default=path)
                else:
                    import tkinter as tk
                    img = tk.PhotoImage(file=path)
                    factor = max(1, img.width() // 64)
                    if factor > 1:
                        img = img.subsample(factor, factor)
                    self.root.iconphoto(True, img)
                    self._win_icon = img      # 必须留引用，否则被回收后图标消失
            except Exception as exc:
                print("[icon] Tk 图标设置失败: %s" % exc)

        # 2) 再显式设置窗口大小图标（任务栏看大图标）
        hwnd = root_hwnd(self.root)
        if not hwnd:
            return
        targets = (
            (ICON_SMALL, max(16, user32.GetSystemMetrics(SM_CXSMICON) or 16)),
            (ICON_BIG, max(32, user32.GetSystemMetrics(SM_CXICON) or 32)),
        )
        applied = []
        for which, size in targets:
            if ext == ".ico":
                hicon = user32.LoadImageW(
                    None, path, IMAGE_ICON, size, size, LR_LOADFROMFILE
                )
            else:
                hicon, _err = load_hicon_from_image(path, size)
            if not hicon:
                continue
            user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON,
                                wintypes.WPARAM(which), wintypes.LPARAM(hicon))
            if which == ICON_BIG:
                self._taskbar_icon = hicon
            applied.append("%s=%dpx" % ("小图标" if which == ICON_SMALL else "大图标", size))
        if applied:
            if not reassert:
                print("[icon] 窗口图标已设置: %s" % ", ".join(applied))
        else:
            print("[icon] WM_SETICON 未成功，任务栏可能仍是 python 默认图标")

        # 任务栏按钮是异步创建的，窗口映射后再补设一次更稳（只补一次，避免循环）
        if not reassert:
            try:
                self.root.after(400, lambda: self._apply_window_icon(reassert=True))
                self.root.after(1200, lambda: self._apply_window_icon(reassert=True))
            except Exception:
                pass

    def _header_cells(self, parent):
        import tkinter as tk
        parent.columnconfigure(1, weight=1)
        spec = [(0, 4, "#", "w"), (1, 0, "窗口标题", "w"), (2, 18, "进程名", "w"),
                (3, 8, "来源", "w"), (4, 6, "操作", "center")]
        self._header_labels = []
        for col, width, text, anchor in spec:
            lbl = tk.Label(
                parent, text=text, bg="#eef1f5", fg="#5a6472",
                font=(FONT, FS_BODY, "bold"), anchor=anchor,
                width=(width or 0), padx=6, pady=4,
            )
            if col == 1:
                lbl.grid(row=0, column=col, sticky="ew")
            else:
                lbl.grid(row=0, column=col, sticky="w" if anchor == "w" else "ew")
            self._header_labels.append(lbl)

    def _on_inner_configure(self, _evt=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, evt):
        self.canvas.itemconfigure(self.inner_id, width=evt.width)

    def _on_wheel(self, evt):
        try:
            self.canvas.yview_scroll(int(-evt.delta / 120), "units")
        except Exception:
            pass

    # ---------------- 消息泵 / 托盘 ----------------
    def _start_pump(self):
        self.pump = MessagePump(self.cfg, self.events.put)
        self.pump.start()
        self.pump.ready.wait(timeout=3.0)

    def _install_tray(self):
        icon_path = resolve_icon_path(self.cfg["tray_icon"], self.base_dir)
        self.tray = TrayIcon(self.pump.hwnd, icon_path=icon_path)
        self.tray.add(self._tray_tip())
        self._update_tray_tip()
        if self.cfg["tray_icon"] and not self.tray.used_custom:
            reason = self.tray.icon_error or "图标文件不存在"
            self.root.after(400, lambda: self.show_toast(
                "自定义图标未生效，已回退系统默认图标：%s" % reason,
                self.cfg["toast_ms_error"], error=True,
            ))

    def _tray_tip(self):
        n = self._live_own_count()
        return "已置顶 %d 个窗口" % n if n else "无置顶窗口"

    def _update_tray_tip(self):
        try:
            if self.tray and self.tray.added:
                self.tray.update_tip(self._tray_tip())
        except Exception:
            pass

    def _reinstall_tray(self):
        try:
            self.tray.hwnd = self.pump.hwnd
            self.tray.added = False
            self.tray.add(self._tray_tip())
            self._update_tray_tip()
        except Exception:
            pass

    # ---------------- 事件循环 ----------------
    def _drain_events(self):
        try:
            while True:
                evt = self.events.get_nowait()
                self._handle_event(evt)
        except queue.Empty:
            pass
        self.root.after(120, self._drain_events)

    def _handle_event(self, evt):
        kind = evt.get("type")
        if kind == "hotkey":
            self.toggle_foreground()
        elif kind == "hotkey_state":
            was_ok = self.hotkey_ok
            first = not getattr(self, "_hotkey_state_seen", False)
            self._hotkey_state_seen = True
            self.hotkey_ok = bool(evt.get("ok"))
            self.hotkey_text = evt.get("text") or self.cfg["hotkey"]
            self.hotkey_error = evt.get("error") or ""
            change_ok = evt.get("change_ok")
            change_text = evt.get("change_text") or ""
            if change_ok is True and change_text:
                self.cfg["hotkey"] = change_text
                self.cfg.save()
            self._sync_status_bar()
            self._sync_hotkey_label()
            if change_ok is True and change_text:
                self.show_toast("快捷键已改为 %s" % change_text, self.cfg["toast_ms"])
            elif change_ok is False:
                self.show_toast(
                    "没能换成 %s（%s），仍使用 %s"
                    % (change_text, self.hotkey_error or "原因未知", self.hotkey_text),
                    self.cfg["toast_ms_error"], error=True,
                )
            elif not self.hotkey_ok:
                self.show_toast(
                    "%s 未注册：%s（可按面板「重试注册」）"
                    % (self.cfg["hotkey"], self.hotkey_error),
                    self.cfg["toast_ms_hotkey_fail"], error=True,
                )
            elif not was_ok and not first:
                # 手动「重试注册」成功的反馈（启动成功不弹提示，避免噪音）
                self.show_toast(
                    "已就绪：%s 注册成功" % self.hotkey_text, self.cfg["toast_ms"]
                )
        elif kind == "tray":
            mouse = evt.get("mouse")
            if mouse in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self.toggle_panel()
            elif mouse == WM_RBUTTONUP:
                self.show_tray_menu()
        elif kind == "taskbar_recreated":
            self._reinstall_tray()

    # ---------------- 状态条 ----------------
    def _sync_status_bar(self):
        if self.hotkey_ok:
            self.status_frame.pack_forget()
        else:
            self.status_label.config(
                text="⚠ %s 未注册：%s" % (self.cfg["hotkey"], self.hotkey_error or "未知原因")
            )
            self.status_frame.pack(fill="x", side="top", before=self.filter_frame.master)
            self.status_frame.lift()

    # ---------------- 筛选 ----------------
    def _on_filter_button(self):
        expanded = not self.cfg["filter_expanded"]
        self._toggle_filter_frame(show=expanded)

    def _toggle_filter_frame(self, show, silent=False):
        self.cfg["filter_expanded"] = bool(show)
        if show:
            self.filter_frame.pack(side="left", fill="x", expand=True)
            self.filter_btn.config(text="筛选 ▾")
        else:
            self.filter_frame.pack_forget()
            self.filter_btn.config(text="筛选 ▸")
        if not silent:
            self.cfg.save()
            self.refresh()

    def _on_filter_change(self):
        self.cfg["filter_show_own"] = bool(self.var_own.get())
        self.cfg["filter_show_other"] = bool(self.var_other.get())
        self.cfg.save()
        self.refresh()

    # ---------------- 面板显隐 ----------------
    def show_panel(self):
        self.panel_visible = True
        self.root.deiconify()
        self.root.lift()
        if self.cfg["panel_topmost"]:
            self.root.attributes("-topmost", True)
        # 窗口映射之后再钉一次图标，确保任务栏按钮用的是我们的图
        self.root.update_idletasks()
        self._apply_window_icon()
        self._remember_external_foreground()
        self.refresh()
        self._schedule_refresh()

    def hide_panel(self):
        self.panel_visible = False
        self.cfg["panel_geometry"] = self.root.geometry()
        self.cfg.save()
        self.root.withdraw()
        self._cancel_refresh()

    def toggle_panel(self):
        if self.panel_visible and self.root.state() == "normal":
            self.hide_panel()
        else:
            self.show_panel()

    def _schedule_refresh(self):
        self._cancel_refresh()
        if not self.panel_visible:
            return
        self._refresh_job = self.root.after(
            max(300, int(self.cfg["refresh_ms"])), self._tick_refresh
        )
        if self._fg_poll_job is None:
            self._fg_poll_job = self.root.after(250, self._poll_foreground)

    def _cancel_refresh(self):
        for attr in ("_refresh_job", "_fg_poll_job"):
            job = getattr(self, attr, None)
            if job:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
                setattr(self, attr, None)

    def _tick_refresh(self):
        if not self.panel_visible:
            return
        self.refresh()
        self._refresh_job = self.root.after(
            max(300, int(self.cfg["refresh_ms"])), self._tick_refresh
        )

    def _poll_foreground(self):
        """面板打开期间记录最近一个不属于本工具的前台窗口"""
        self._fg_poll_job = None
        if not self.panel_visible:
            return
        self._remember_external_foreground()
        self._fg_poll_job = self.root.after(250, self._poll_foreground)

    def _remember_external_foreground(self):
        hwnd = user32.GetForegroundWindow()
        if hwnd and is_window(hwnd) and not self._is_self_window(hwnd):
            self.last_external_fg = int(hwnd)

    # ---------------- 自身窗口判定 ----------------
    def _self_hwnds(self):
        s = set()
        if self.pump.hwnd:
            s.add(int(self.pump.hwnd))
        try:
            s.add(root_hwnd(self.root))
        except Exception:
            pass
        if self.toast and self.toast.win is not None:
            try:
                s.add(root_hwnd(self.toast.win))
            except Exception:
                pass
        return s

    def _is_self_window(self, hwnd) -> bool:
        return int(hwnd) in self._self_hwnds()

    # ---------------- 置顶核心 ----------------
    def _resolve_target(self, hwnd=None):
        target = hwnd or user32.GetForegroundWindow()
        if target and self._is_self_window(target):
            target = self.last_external_fg
        if target and is_window(target) and not self._is_self_window(target):
            return int(target)
        return 0

    def toggle_foreground(self):
        target = self._resolve_target()
        if not target:
            self.show_toast("没有找到可操作的窗口", self.cfg["toast_ms_error"], error=True)
            return
        self.toggle_window(target)

    def toggle_window(self, hwnd):
        hwnd = int(hwnd)
        title = get_title(hwnd) or "(无标题窗口)"
        want = not is_topmost(hwnd)
        ok = set_topmost(hwnd, want)
        if not ok:
            self.show_toast(
                "无法修改该窗口（可能以管理员权限运行）：%s" % title,
                self.cfg["toast_ms_error"], error=True,
            )
            return
        if want:
            self.own_hwnds.add(hwnd)
            self.show_toast("已置顶：%s" % title, self.cfg["toast_ms"])
        else:
            self.own_hwnds.discard(hwnd)
            self.show_toast("已取消置顶：%s" % title, self.cfg["toast_ms"])
        self._update_tray_tip()
        if self.panel_visible:
            self.refresh()

    def pin_current(self):
        target = self._resolve_target()
        if not target:
            self.show_toast("没有找到可操作的窗口", self.cfg["toast_ms_error"], error=True)
            return
        if is_topmost(target):
            self.show_toast("当前窗口已经是置顶状态", self.cfg["toast_ms"])
            return
        self.toggle_window(target)

    def unpin_all_own(self):
        done = 0
        for hwnd in list(self.own_hwnds):
            if is_window(hwnd) and is_topmost(hwnd):
                if set_topmost(hwnd, False):
                    done += 1
            self.own_hwnds.discard(hwnd)
        self._update_tray_tip()
        self.show_toast(
            "已取消 %d 个本工具置顶的窗口" % done if done else "本工具没有置顶的窗口",
            self.cfg["toast_ms"],
        )
        if self.panel_visible:
            self.refresh()

    # ---------------- 窗口枚举 ----------------
    def _live_own_count(self):
        n = 0
        for hwnd in list(self.own_hwnds):
            if is_window(hwnd) and is_topmost(hwnd):
                n += 1
            else:
                self.own_hwnds.discard(hwnd)
        return n

    def enumerate_topmost(self):
        excluded = {c.lower() for c in (self.cfg["excluded_classes"] or [])}
        self_hwnds = self._self_hwnds()
        found = []

        def _cb(hwnd, _lparam):
            try:
                h = int(hwnd)
                if h in self_hwnds:
                    return True
                if not user32.IsWindowVisible(hwnd):
                    return True
                ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if not (ex & WS_EX_TOPMOST):
                    return True
                cls = get_class(hwnd)
                if cls.lower() in excluded:
                    return True
                rect = get_rect(hwnd)
                if rect and (rect[2] - rect[0] <= 1 or rect[3] - rect[1] <= 1):
                    return True
                title = get_title(hwnd)
                if not title and (ex & WS_EX_TOOLWINDOW):
                    return True
                if not title:
                    return True
                found.append(h)
            except Exception:
                pass
            return True

        user32.EnumWindows(WNDENUMPROC(_cb), 0)
        return found

    def gather(self):
        own, other = [], []
        for hwnd in self.enumerate_topmost():
            is_own = hwnd in self.own_hwnds
            info = {
                "hwnd": hwnd,
                "title": get_title(hwnd) or "(无标题窗口)",
                "proc": get_process_name(hwnd) or "-",
                "own": is_own,
            }
            (own if is_own else other).append(info)
        own.sort(key=lambda d: d["title"].lower())
        other.sort(key=lambda d: d["title"].lower())
        return own, other

    # ---------------- 列表渲染（复用行控件，不重建） ----------------
    def refresh(self):
        own, other = self.gather()
        self.cb_own.config(text="本工具 (%d)" % len(own))
        self.cb_other.config(text="系统其他 (%d)" % len(other))

        show = []
        if self.var_own.get():
            show.extend([dict(d, source="本工具") for d in own])
        if self.var_other.get():
            show.extend([dict(d, source="其他") for d in other])

        self._render_rows(show)
        self._update_tray_tip()

    def _render_rows(self, items):
        import tkinter as tk

        wanted = {d["hwnd"] for d in items}
        # 移除不再需要的行
        for hwnd in [h for h in self.rows if h not in wanted]:
            row = self.rows.pop(hwnd)
            for w in row.values():
                try:
                    w.destroy()
                except Exception:
                    pass
        # 更新/新增
        for idx, d in enumerate(items, start=1):
            row = self.rows.get(d["hwnd"])
            if row is None:
                row = self._make_row()
                self.rows[d["hwnd"]] = row
            row["idx"].config(text=str(idx))
            row["title"].config(text=self._ellipsis(d["title"], 46))
            row["proc"].config(text=self._ellipsis(d["proc"], 16))
            is_own = d["source"] == "本工具"
            warn = "" if is_own else " ⚠"
            row["src"].config(text=d["source"] + warn, fg="#1a7f37" if is_own else "#b54708")
            row["btn"].config(command=lambda h=d["hwnd"]: self.toggle_window(h))
            row["btn"].config(text="取消" if is_own or is_topmost(d["hwnd"]) else "-")
            # 重新按顺序 pack
            row["frame"].pack_forget()
        for d in items:
            self.rows[d["hwnd"]]["frame"].pack(fill="x", pady=1)

        # 空状态提示
        if items:
            if self.empty_label is not None:
                self.empty_label.pack_forget()
        else:
            if self.empty_label is None:
                self.empty_label = tk.Label(
                    self.inner, text="当前没有符合条件的窗口",
                    bg="#ffffff", fg="#8a94a3", font=(FONT, FS_SMALL), pady=24,
                )
            self.empty_label.pack(fill="x")

    def _make_row(self):
        import tkinter as tk

        frame = tk.Frame(self.inner, bg="#ffffff")
        frame.columnconfigure(1, weight=1)
        idx = tk.Label(frame, width=4, anchor="w", bg="#ffffff", fg="#8a94a3", font=(FONT, FS_BODY))
        title = tk.Label(frame, anchor="w", bg="#ffffff", fg="#1b1f24", font=(FONT, FS_BODY))
        proc = tk.Label(frame, width=18, anchor="w", bg="#ffffff", fg="#5a6472", font=(FONT, FS_BODY))
        src = tk.Label(frame, width=8, anchor="w", bg="#ffffff", fg="#1a7f37", font=(FONT, FS_BODY))
        btn = tk.Button(
            frame, text="取消", width=6, font=(FONT, FS_BODY), relief="flat",
            bg="#f1f3f6", activebackground="#e3e7ed", cursor="hand2",
        )
        idx.grid(row=0, column=0, padx=(6, 0), pady=3)
        title.grid(row=0, column=1, sticky="ew", padx=6)
        proc.grid(row=0, column=2, sticky="w", padx=6)
        src.grid(row=0, column=3, sticky="w", padx=6)
        btn.grid(row=0, column=4, sticky="e", padx=(6, 8))
        return {"frame": frame, "idx": idx, "title": title, "proc": proc,
                "src": src, "btn": btn}

    @staticmethod
    def _ellipsis(text, limit):
        text = text or ""
        return text if len(text) <= limit else text[: limit - 1] + "…"

    # ---------------- 托盘菜单 ----------------
    def show_tray_menu(self):
        import tkinter as tk

        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(label="显示面板", command=self.show_panel)
        menu.add_command(label="全部取消置顶（本工具）", command=self.unpin_all_own)
        if not self.hotkey_ok:
            menu.add_command(
                label="重试注册 %s" % self.cfg["hotkey"], command=self.retry_hotkey
            )
        menu.add_separator()
        menu.add_command(label="退出", command=self.quit)
        try:
            pos = self.root.winfo_pointerxy()
            menu.tk_popup(pos[0], pos[1])
        except Exception:
            # 面板隐藏时个别环境下弹出菜单会失败，退化为直接显示面板
            self.show_panel()
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass

    # ---------------- 热键重试 ----------------
    def retry_hotkey(self):
        self.pump.request_retry()

    # ---------------- 更改快捷键 ----------------
    def _sync_hotkey_label(self):
        try:
            text = self.hotkey_text or self.cfg["hotkey"] or "未设置"
            self.hotkey_label.config(
                text=text, fg="#1a5fb4" if self.hotkey_ok else "#c0392b"
            )
        except Exception:
            pass

    def change_hotkey(self):
        """弹出"按一下新组合键"的窗口"""
        import tkinter as tk
        from tkinter import ttk

        dlg = tk.Toplevel(self.root)
        dlg.title("更改快捷键")
        dlg.transient(self.root)
        dlg.resizable(False, False)
        try:
            dlg.attributes("-topmost", True)
        except Exception:
            pass
        # 先把这个全局热键停掉：否则用户按下的组合会被系统直接吞掉
        # （弹窗里一直显示"等待按键…"，同时还误触发一次置顶切换）
        self.pump.set_hotkey_paused(True)

        body = tk.Frame(dlg, padx=34, pady=26)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="请直接按下新的组合键", font=(FONT, FS_TITLE, "bold")).pack()
        tk.Label(
            body,
            text="必须包含 Ctrl / Alt / Shift 中至少一个\n可用的主键：A-Z、0-9、F1-F12",
            font=(FONT, FS_BODY), fg="#666", justify="center",
        ).pack(pady=(8, 18))
        preview = tk.Label(
            body, text="等待按键…", font=(FONT, FS_BIG, "bold"), fg="#1a5fb4", width=16
        )
        preview.pack(pady=(0, 6))
        hint = tk.Label(body, text="按 Esc 取消", font=(FONT, FS_BODY), fg="#999")
        hint.pack(pady=(0, 16))

        def close():
            try:
                dlg.grab_release()
            except Exception:
                pass
            dlg.destroy()
            # 无论如何都要把热键恢复回去（点 ×、Esc、取消、应用 都走这里）
            self.pump.set_hotkey_paused(False)

        # 右上角 × 也要恢复热键，否则热键就永久失效了
        dlg.protocol("WM_DELETE_WINDOW", close)

        ttk.Button(body, text="取消", width=8, command=close).pack()

        def apply_and_close(text):
            close()
            self._apply_hotkey(text)

        def on_key(ev):
            if ev.keysym == "Escape":
                close()
                return
            text = hotkey_from_event(ev)
            if not text:
                if ev.keysym in MODIFIER_KEYSYMS:
                    preview.config(text="再加一个主键…", fg="#999")
                elif ev.keysym in ("Return", "KP_Enter", "Tab"):
                    preview.config(text="换个键试试", fg="#c0392b")
                else:
                    preview.config(text="不支持 %s" % ev.keysym, fg="#c0392b")
                return
            preview.config(text=text, fg="#1a5fb4")
            dlg.after(200, lambda: apply_and_close(text))

        dlg.bind("<KeyPress>", on_key)
        dlg.update_idletasks()
        try:
            x = self.root.winfo_rootx() + (self.root.winfo_width() - dlg.winfo_reqwidth()) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - dlg.winfo_reqheight()) // 3
            dlg.geometry("+%d+%d" % (max(0, x), max(0, y)))
        except Exception:
            pass
        try:
            dlg.grab_set()
        except Exception:
            pass
        dlg.focus_force()

    def _apply_hotkey(self, text):
        text = (text or "").strip()
        if not text:
            return
        if parse_hotkey(text) is None:
            self.show_toast("快捷键格式无法识别：%s" % text,
                            self.cfg["toast_ms_error"], error=True)
            return
        if text.lower() == (self.hotkey_text or "").lower():
            self.show_toast("快捷键已经是 %s" % text, self.cfg["toast_ms"])
            return
        self.show_toast("正在切换到 %s …" % text, 900)
        self.pump.request_hotkey_change(text)

    # ---------------- 广播提示气泡 ----------------
    def show_toast(self, text, ms, error=False):
        if self.toast is None:
            self.toast = Toast(self.root)
        self.toast.show(text, ms, error=error)

    # ---------------- 开机自启 ----------------
    def _startup_dir(self):
        base = os.environ.get("APPDATA", "")
        return os.path.join(
            base, "Microsoft", "Windows", "Start Menu", "Programs", "Startup"
        )

    def _startup_file(self):
        return os.path.join(self._startup_dir(), "%s.vbs" % APP_NAME)

    def _on_autostart_change(self):
        enable = bool(self.var_autostart.get())
        ok = self.set_autostart(enable)
        if ok:
            self.cfg["autostart"] = enable
            self.cfg.save()
            self.show_toast("已%s开机自启" % ("开启" if enable else "关闭"), self.cfg["toast_ms"])
        else:
            self.var_autostart.set(not enable)
            self.show_toast("设置开机自启失败", self.cfg["toast_ms_error"], error=True)

    def set_autostart(self, enable) -> bool:
        path = self._startup_file()
        try:
            if enable:
                os.makedirs(self._startup_dir(), exist_ok=True)
                if IS_FROZEN:
                    # 打包后直接指向 exe：不再需要 pythonw + 脚本
                    content = (
                        'Set sh = CreateObject("WScript.Shell")\r\n'
                        'sh.CurrentDirectory = "%s"\r\n'
                        'sh.Run """%s""", 0, False\r\n'
                        % (self.base_dir, os.path.abspath(sys.executable))
                    )
                else:
                    pyw = sys.executable if sys.executable.lower().endswith("pythonw.exe") \
                        else os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                    script = os.path.join(self.base_dir, "topmost.py")
                    content = (
                        'Set sh = CreateObject("WScript.Shell")\r\n'
                        'sh.CurrentDirectory = "%s"\r\n'
                        'sh.Run """%s"" ""%s""", 0, False\r\n' % (self.base_dir, pyw, script)
                    )
                # 必须写 UTF-16 LE + BOM：WSH 按 ANSI 解析 UTF-8 文件会把中文路径读成乱码，
                # 结果是开机时静默失败（什么都不会发生，也看不到报错）
                with open(path, "wb") as f:
                    f.write(b"\xff\xfe" + content.encode("utf-16-le"))
            else:
                if os.path.exists(path):
                    os.remove(path)
            return True
        except Exception as exc:
            print("[autostart] %s" % exc)
            return False

    def _sync_autostart_state(self):
        exists = os.path.exists(self._startup_file())
        self.var_autostart.set(exists)
        self.cfg["autostart"] = exists

    # ---------------- 退出 ----------------
    def quit(self):
        self.panel_visible = False
        self._cancel_refresh()
        # 方案 A：只取消自己钉过的
        for hwnd in list(self.own_hwnds):
            try:
                if is_window(hwnd) and is_topmost(hwnd):
                    set_topmost(hwnd, False)
            except Exception:
                pass
            self.own_hwnds.discard(hwnd)
        try:
            self.cfg["panel_geometry"] = self.root.geometry()
            self.cfg.save()
        except Exception:
            pass
        try:
            if self.tray:
                self.tray.remove()
        except Exception:
            pass
        try:
            self.pump.stop()
        except Exception:
            pass
        try:
            user32.UnregisterHotKey(None, 1)
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    # ---------------- 主循环 ----------------
    def run(self):
        self.show_panel()
        self._sync_autostart_state()
        self.root.mainloop()


class Toast:
    """右上角自动消失的提示气泡，绝不抢焦点"""

    def __init__(self, master):
        self.master = master
        self.win = None
        self.label = None
        self._job = None

    def _create(self):
        import tkinter as tk

        win = tk.Toplevel(self.master)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.97)
        except Exception:
            pass
        frame = tk.Frame(win, bg="#1f2430", bd=0)
        frame.pack(fill="both", expand=True)
        label = tk.Label(
            frame, bg="#1f2430", fg="#e8ecf3", font=(FONT, FS_TOAST),
            padx=26, pady=16, justify="left", wraplength=TOAST_WRAP,
        )
        label.pack()
        self.win = win
        self.label = label

    def show(self, text, ms, error=False):
        if self.win is None:
            self._create()
        bg = "#7a2418" if error else "#1f2430"
        self.label.configure(text=text, bg=bg)
        self.label.master.configure(bg=bg)
        self.win.update_idletasks()
        w = max(self.win.winfo_reqwidth(), TOAST_MIN_W)
        h = self.win.winfo_reqheight()
        sw = self.win.winfo_screenwidth()
        x = max(12, sw - w - 28)
        y = 72
        self.win.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.win.deiconify()
        apply_no_activate(self.win)
        self.win.lift()
        if self._job:
            try:
                self.master.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.master.after(int(ms), self.hide)

    def hide(self):
        self._job = None
        if self.win is not None:
            self.win.withdraw()


# --------------------------------------------------------------------------
# 自检（不常驻、不建托盘）
# --------------------------------------------------------------------------
def selftest(base_dir) -> int:
    print("=== 自检开始 ===", flush=True)
    fails = []

    def check(name, ok, detail=""):
        print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                               ("  — " + detail) if detail else ""), flush=True)
        if not ok:
            fails.append(name)

    # 1. 配置读写
    cfg = Config(os.path.join(base_dir, "config.json"))
    check("配置加载", isinstance(cfg.data, dict), "keys=%d" % len(cfg.data))

    # 2. 热键解析
    parsed = parse_hotkey(cfg["hotkey"])
    check("热键解析 %s" % cfg["hotkey"], parsed is not None,
          "mods=0x%X vk=0x%X" % parsed if parsed else "无法解析")

    # 3. 热键注册/注销
    if parsed:
        mods, vk = parsed
        ok = bool(user32.RegisterHotKey(None, 99, mods, vk))
        if ok:
            user32.UnregisterHotKey(None, 99)
            check("热键注册/注销", True)
        else:
            err = ctypes.get_last_error()
            if err == 1409 and find_own_panel_hwnd():
                # 1409 = 该热键已被注册。占着它的正是本工具自己的实例时，
                # 那是正常运行状态，不算失败（否则"程序开着"就没法跑自检了）
                print("  [SKIP] 热键注册/注销  — 已有本工具实例在运行并占用 %s"
                      % cfg["hotkey"])
            else:
                check("热键注册/注销", False,
                      "错误码 %d（可能已被别的程序占用）" % err)

    # 4. 前台窗口信息
    fg = user32.GetForegroundWindow()
    check("前台窗口读取", is_window(fg),
          "hwnd=%s title=%r class=%s proc=%s" % (
              fg, get_title(fg)[:28], get_class(fg),
              get_process_name(fg) or "-") if fg else "无")

    # 5. 枚举置顶窗口
    tool = TopmostTool.__new__(TopmostTool)   # 不初始化 UI
    tool.cfg = cfg
    tool.own_hwnds = set()
    tool.pump = None
    tool.toast = None
    tool.root = None
    tool._self_hwnds = lambda: set()
    hwnds = TopmostTool.enumerate_topmost(tool)
    check("枚举置顶窗口", isinstance(hwnds, list), "找到 %d 个" % len(hwnds))
    for h in hwnds[:5]:
        print("         - %r [%s]" % (get_title(h)[:40], get_process_name(h) or "-"),
              flush=True)

    # 6. 结构与常量自洽
    check("NOTIFYICONDATAW 大小", ctypes.sizeof(NOTIFYICONDATAW) >= 500,
          "cbSize=%d" % ctypes.sizeof(NOTIFYICONDATAW))

    # 6.5 自定义图标
    if cfg["tray_icon"]:
        ipath = resolve_icon_path(cfg["tray_icon"], base_dir)
        hicon, ierr = load_hicon_from_image(ipath) if ipath else (None, "文件不存在")
        check("自定义图标 %s" % cfg["tray_icon"], bool(hicon),
              ierr or ("HICON=%s 目标 %dpx" % (hicon, icon_size())))
    else:
        check("自定义图标", True, "未配置，使用系统默认图标")

    # 7. GUI 冒烟（1.2 秒后自动关闭）
    try:
        import tkinter as tk
        app = TopmostTool.__new__(TopmostTool)
        app.base_dir = base_dir
        app.cfg_path = os.path.join(base_dir, "config.json")
        app.cfg = cfg
        app.events = queue.Queue()
        app.own_hwnds = set()
        app.last_external_fg = 0
        app.hotkey_ok = True
        app.hotkey_text = cfg["hotkey"]
        app.hotkey_error = ""
        app.toast = None
        app.panel_visible = False
        app._refresh_job = None
        app._fg_poll_job = None
        app.rows = {}
        app.empty_label = None
        app.pump = type("P", (), {"hwnd": 0, "request_retry": lambda s: None,
                                  "stop": lambda s: None})()
        app.tray = None
        enable_dpi_awareness()
        app._build_ui()
        app._toggle_filter_frame(show=True, silent=True)
        app.show_panel()
        app.refresh()
        app.show_toast("自检提示气泡", 400)
        app.root.update()
        # 断言：底部按钮条必须完整落在窗口内（高 DPI 下最容易裁掉的地方）
        bb = app.bottom_bar
        visible = bb.winfo_y() + bb.winfo_height() <= app.root.winfo_height() + 1
        check("底部按钮条未被裁剪", visible,
              "窗口高=%s, 按钮条底边=%s" % (
                  app.root.winfo_height(), bb.winfo_y() + bb.winfo_height()))
        saved_geom = cfg.data.get("panel_geometry")
        app.root.after(1200, app.quit)      # 走完整退出路径（含方案A清理逻辑）
        app.root.mainloop()
        cfg.data["panel_geometry"] = saved_geom
        cfg.save()
        check("GUI 冒烟 + 完整退出路径", True)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        check("GUI 冒烟 + 完整退出路径", False, repr(exc))

    print("=== 自检结果：%s ===" % ("全部通过" if not fails else "失败项 %s" % fails),
          flush=True)
    return 0 if not fails else 1


# --------------------------------------------------------------------------
# --------------------------------------------------------------------------
# 卸载：不写注册表，删文件 + 删快捷方式就干净了
# --------------------------------------------------------------------------
CSIDL_DESKTOPDIRECTORY = 0x00010
CSIDL_PROGRAMS = 0x00002
DETACHED_PROCESS = 0x00000008
CREATE_NO_WINDOW = 0x08000000


def shell_folder(csidl: int) -> str:
    """系统文件夹（桌面可能是 OneDrive 重定向的，不能硬拼路径）"""
    try:
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
        return buf.value
    except Exception:
        return ""


def shortcut_paths():
    """本工具可能在的两处快捷方式（与安装器创建的路径保持一致）"""
    out = []
    desktop = shell_folder(CSIDL_DESKTOPDIRECTORY) or os.path.join(
        os.path.expanduser("~"), "Desktop")
    menu = shell_folder(CSIDL_PROGRAMS) or os.path.join(
        os.environ.get("APPDATA", ""), "Microsoft", "Windows",
        "Start Menu", "Programs")
    for base in (desktop, menu):
        if base:
            out.append(os.path.join(base, APP_NAME + ".lnk"))
    return out


def build_cleanup_bat(install_dir: str, keep_config: bool, exe_name: str) -> str:
    """卸载清理脚本的内容

    自己删不掉自己（exe 正被占用），所以交给外部批处理：等进程退出再删目录。
    内容必须用 GBK + CRLF 写盘——用 UTF-8 的话 cmd 会解析错中文路径。
    """
    lines = [
        "@echo off",
        "ping -n 4 127.0.0.1 >nul",
        'taskkill /f /im "%s" >nul 2>&1' % exe_name,
        "ping -n 2 127.0.0.1 >nul",
        'rd /s /q "%s"' % install_dir,
    ]
    if keep_config:
        lines.append('mkdir "%s"' % install_dir)
        lines.append('copy /y "%%~dp0_topmost_cfg.json" "%s\\config.json" >nul'
                     % install_dir)
    lines.append('del "%~f0"')
    return "\r\n".join(lines) + "\r\n"


def run_uninstall() -> int:
    """--uninstall：确认 → 结束其他实例 → 删快捷方式 → 后台删目录"""
    if not IS_FROZEN:
        print("--uninstall 只对打包后的 exe 有效（源码运行时没有可删的安装）")
        return 2

    import shutil
    import subprocess

    install_dir = app_dir()
    exe = os.path.abspath(sys.executable)
    exe_name = os.path.basename(exe)

    MB_YESNO, MB_YESNOCANCEL = 0x00000004, 0x00000003
    MB_ICONQUESTION, MB_ICONWARNING = 0x00000020, 0x00000030
    IDYES, IDCANCEL = 6, 2

    r = user32.MessageBoxW(
        None,
        "确定卸载「%s」吗？\n\n程序目录：\n%s\n\n"
        "将删除程序文件，以及桌面/开始菜单里的快捷方式。\n"
        "（本工具不写注册表，删完就不留任何东西）" % (APP_NAME, install_dir),
        "卸载 %s" % APP_NAME, MB_YESNO | MB_ICONQUESTION,
    )
    if r != IDYES:
        return 0

    r2 = user32.MessageBoxW(
        None,
        "要保留配置文件 config.json 吗？\n\n"
        "是 = 保留（以后重装还是你熟悉的设置）\n"
        "否 = 一起删掉\n"
        "取消 = 什么都不做",
        "卸载 %s" % APP_NAME, MB_YESNOCANCEL | MB_ICONQUESTION,
    )
    if r2 == IDCANCEL:
        return 0
    keep = (r2 == IDYES)

    # 1) 结束其他正在运行的实例，否则 exe 被占用删不掉
    try:
        subprocess.run(
            ["taskkill", "/f", "/im", exe_name, "/fi", "PID ne %d" % os.getpid()],
            capture_output=True, timeout=20, creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        pass

    # 2) 删快捷方式
    gone = 0
    for p in shortcut_paths():
        try:
            if os.path.isfile(p):
                os.remove(p)
                gone += 1
        except OSError:
            pass

    # 3) 保留配置 → 先备份到临时目录
    tmpdir = os.environ.get("TEMP") or os.environ.get("TMP") or install_dir
    cfg = os.path.join(install_dir, "config.json")
    if keep and os.path.isfile(cfg):
        try:
            shutil.copy2(cfg, os.path.join(tmpdir, "_topmost_cfg.json"))
        except OSError:
            keep = False

    # 4) 生成清理脚本并脱离父进程启动
    bat = os.path.join(tmpdir, "_topmost_uninstall_%d.bat" % os.getpid())
    try:
        with open(bat, "w", encoding="gbk", newline="\r\n") as f:
            f.write(build_cleanup_bat(install_dir, keep, exe_name))
        subprocess.Popen(
            ["cmd.exe", "/c", bat], cwd=tmpdir, close_fds=True,
            creationflags=DETACHED_PROCESS | CREATE_NO_WINDOW,
        )
    except Exception as exc:
        user32.MessageBoxW(
            None,
            "自动清理启动失败：%s\n\n快捷方式已删除（%d 个），"
            "程序目录请手动删除：\n%s" % (exc, gone, install_dir),
            "卸载 %s" % APP_NAME, MB_ICONWARNING,
        )
        return 1
    return 0


def main() -> int:
    base_dir = app_dir()

    if "--selftest" in sys.argv:
        return selftest(base_dir)

    if "--uninstall" in sys.argv:
        return run_uninstall()

    # 单实例：避免两份程序互抢热键
    kernel32.CreateMutexW(None, False, "Local\\%s_Singleton" % APP_ID)
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return 0

    tool = TopmostTool(base_dir)
    if not tool.hotkey_ok:
        # 启动失败要通过面板状态条 + 气泡告知（气泡在 show_panel 之后才可用）
        pass
    try:
        tool.run()
    except KeyboardInterrupt:
        tool.quit()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception:
        # 打包后没有控制台，崩溃会静默消失；至少留个可见的报错，便于反馈
        import traceback
        detail = traceback.format_exc()
        try:
            print(detail)
        except Exception:
            pass
        if IS_FROZEN:
            try:
                user32.MessageBoxW(
                    None,
                    "程序启动失败：\n\n%s\n\n请把这段内容反馈给作者。" % detail[-1200:],
                    APP_NAME, 0x00000010,   # MB_ICONERROR
                )
            except Exception:
                pass
        raise