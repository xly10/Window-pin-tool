# -*- coding: utf-8 -*-
"""任务栏图标验证：确认窗口的 ICON_BIG / ICON_SMALL 都换成了自定义图标

任务栏按钮取 ICON_BIG，标题栏取 ICON_SMALL。
只靠 Tk 的 iconphoto 会让 ICON_BIG 为空 → 回落到 python.exe 的默认图标。
"""
import ctypes
import os
import queue
import sys
from ctypes import wintypes

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

import topmost as T

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
DI_NORMAL = 0x0003
GCLP_HICON = -14
GCLP_HICONSM = -34

T.user32.GetClassLongPtrW.restype = ctypes.c_ssize_t
T.user32.GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
T.user32.DrawIconEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HICON,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT,
                                wintypes.HBRUSH, wintypes.UINT]


class BIH(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BI(ctypes.Structure):
    _fields_ = [("bmiHeader", BIH), ("bmiColors", wintypes.DWORD * 3)]


gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BI), wintypes.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE,
                                   wintypes.DWORD]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [wintypes.HDC]

fails = []


def check(name, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  — " + detail) if detail else ""))
    if not ok:
        fails.append(name)


def icon_pixels(hicon, size):
    bmi = BI()
    bmi.bmiHeader.biSize = ctypes.sizeof(BIH)
    bmi.bmiHeader.biWidth = size
    bmi.bmiHeader.biHeight = -size
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bits = ctypes.c_void_p()
    hdc = gdi32.CreateCompatibleDC(None)
    hbmp = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    old = gdi32.SelectObject(hdc, hbmp)
    ctypes.memmove(bits.value, bytes([255, 255, 255, 255]) * (size * size), size * size * 4)
    T.user32.DrawIconEx(hdc, 0, 0, hicon, size, size, 0, None, DI_NORMAL)
    gdi32.SelectObject(hdc, old)
    buf = ctypes.string_at(bits.value, size * size * 4)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc)
    return buf


def mean_rgb(buf, size):
    n = size * size
    s = [0, 0, 0]
    for i in range(n):
        s[0] += buf[i * 4 + 2]
        s[1] += buf[i * 4 + 1]
        s[2] += buf[i * 4]
    return tuple(v / n for v in s)


cfg = T.Config(os.path.join(BASE, "config.json"))
print("=== 1. 构建面板并显示 ===")
T.enable_dpi_awareness()
app = T.TopmostTool.__new__(T.TopmostTool)
app.base_dir = BASE
app.cfg_path = os.path.join(BASE, "config.json")
app.cfg = cfg
app.events = queue.Queue()
app.own_hwnds = set()
app.last_external_fg = 0
app.hotkey_ok = True
app.hotkey_text = cfg["hotkey"]
app.hotkey_error = ""
app._hotkey_state_seen = True
app.toast = None
app.panel_visible = False
app._refresh_job = None
app._fg_poll_job = None
app.rows = {}
app.empty_label = None
app.pump = type("P", (), {"hwnd": 0, "request_retry": lambda s: None,
                          "stop": lambda s: None})()
app.tray = None
app._build_ui()
app.show_panel()
app.root.update()
hwnd = T.root_hwnd(app.root)
print("   面板 hwnd=%s title=%r" % (hwnd, T.get_title(hwnd)))

print("=== 2. 读取窗口的大/小图标 ===")
for name, which in (("ICON_BIG(任务栏)", T.ICON_BIG), ("ICON_SMALL(标题栏)", T.ICON_SMALL)):
    h = T.user32.SendMessageW(wintypes.HWND(hwnd), 0x007F,  # WM_GETICON
                              wintypes.WPARAM(which), wintypes.LPARAM(0))
    src = "GetIcon"
    if not h:
        h = T.user32.GetClassLongPtrW(wintypes.HWND(hwnd),
                                      GCLP_HICON if which == T.ICON_BIG else GCLP_HICONSM)
        src = "GetClassLongPtr"
    check("%s 已设置" % name, bool(h), "HICON=%s（来源 %s）" % (h, src))
    if h:
        size = 32 if which == T.ICON_BIG else 16
        buf = icon_pixels(h, size)
        m = mean_rgb(buf, size)
        print("        渲染 %dpx 平均色 R=%.0f G=%.0f B=%.0f" % (size, m[0], m[1], m[2]))
        # 我们的图偏紫：蓝通道显著高于绿通道，且整体偏亮
        is_ours = (m[2] - m[1]) > 15 and m[0] > 90
        check("%s 内容是我们的图标（偏紫）" % name, is_ours,
              "B-G=%.0f" % (m[2] - m[1]))

print("=== 3. 对照：系统默认图标 ===")
sys_icon = T.user32.LoadIconW(None, ctypes.c_void_p(T.IDI_APPLICATION))
sys_mean = mean_rgb(icon_pixels(sys_icon, 32), 32)
print("   系统应用图标平均色 R=%.0f G=%.0f B=%.0f" % sys_mean)
big = T.user32.SendMessageW(wintypes.HWND(hwnd), 0x007F,
                            wintypes.WPARAM(T.ICON_BIG), wintypes.LPARAM(0))
if big:
    ours = mean_rgb(icon_pixels(big, 32), 32)
    gap = max(abs(a - b) for a, b in zip(ours, sys_mean))
    check("大图标明显不同于系统默认图标", gap >= 8, "最大通道差 %.0f" % gap)
else:
    check("大图标明显不同于系统默认图标", False, "ICON_BIG 为空")

print("=== 4. AppUserModelID（决定任务栏是否把本程序当成独立应用）===")
T.set_app_user_model_id(T.APP_ID)
_get = ctypes.windll.shell32.GetCurrentProcessExplicitAppUserModelID
_get.argtypes = [ctypes.POINTER(ctypes.c_wchar_p)]
_get.restype = ctypes.c_long
_holder = ctypes.c_wchar_p()
_rc = _get(ctypes.byref(_holder))
_current = _holder.value if _rc == 0 else None
check("已设置独立 AppUserModelID", _current == T.APP_ID,
      "当前=%r 期望=%r" % (_current, T.APP_ID))

app.root.destroy()
print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)