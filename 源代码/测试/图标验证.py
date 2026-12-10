# -*- coding: utf-8 -*-
"""图标验证：证明「你那张图」真的进了图标，而不是静默回退成系统默认图标

做法：把 HICON 用 DrawIconEx 画到一个 32x32 的 DIB 上，读回像素算平均色，
      再与原始图片（Tk 读取、降采样后）的平均色比对。
      ——若回退成了系统默认图标，颜色会明显对不上。
"""
import ctypes
import os
import sys

from ctypes import wintypes

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

import tkinter as tk

import topmost as T

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

DI_NORMAL = 0x0003
BI_RGB = 0
DIB_RGB_COLORS = 0


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
T.user32.DrawIconEx.argtypes = [
    wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HICON,
    ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.HBRUSH, wintypes.UINT,
]
T.user32.DrawIconEx.restype = wintypes.BOOL

fails = []


def check(name, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  — " + detail) if detail else ""))
    if not ok:
        fails.append(name)


def hicon_pixels(hicon, size=32):
    """把图标画到 DIB 上，读回 BGRA 像素（top-down）"""
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = size
    bmi.bmiHeader.biHeight = -size          # 负数 = 从上到下
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB
    bits = ctypes.c_void_p()
    hdc = gdi32.CreateCompatibleDC(None)
    hbmp = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), DIB_RGB_COLORS,
                                  ctypes.byref(bits), None, 0)
    old = gdi32.SelectObject(hdc, hbmp)
    ok = T.user32.DrawIconEx(hdc, 0, 0, hicon, size, size, 0, None, DI_NORMAL)
    gdi32.SelectObject(hdc, old)
    quad = 0
    if ok and bits.value:
        buf = ctypes.string_at(bits.value, size * size * 4)
        quad = len(buf)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc)
    if not quad:
        return None
    return buf


def mean_rgb_from_pixels(buf, size=32):
    n = size * size
    rs = gs = bs = 0
    for i in range(n):
        b, g, r = buf[i * 4], buf[i * 4 + 1], buf[i * 4 + 2]
        rs += r; gs += g; bs += b
    return (rs / n, gs / n, bs / n)


cfg = T.Config(os.path.join(BASE, "config.json"))
icon_rel = cfg["tray_icon"]
print("=== 1. 配置与文件 ===")
check("config 里配置了图标", bool(icon_rel), icon_rel)
ipath = T.resolve_icon_path(icon_rel, BASE)
check("图标文件存在", os.path.isfile(ipath), ipath)
check("扩展名受支持", os.path.splitext(ipath)[1].lower() in
      (".ico", ".png", ".jpg", ".jpeg", ".bmp", ".gif"),
      os.path.splitext(ipath)[1])

print("=== 2. 转换成系统图标 ===")
hicon, err = T.load_hicon_from_image(ipath)
check("PNG 转 HICON 成功", bool(hicon), err or ("HICON=%s 目标尺寸=%dpx"
                                               % (hicon, T.icon_size())))
sys_icon = T.TrayIcon(0)._system_icon()
check("与系统默认图标不是同一个", hicon and hicon != sys_icon,
      "自定义=%s 系统=%s" % (hicon, sys_icon))

print("=== 3. 像素比对（关键：证明图真的进去了）===")
buf = hicon_pixels(hicon) if hicon else None
check("能把图标画回位图", buf is not None, "字节数=%s" % (len(buf) if buf else 0))

root = tk.Tk()
root.withdraw()
img = tk.PhotoImage(file=ipath)
factor = max(1, img.width() // 32)
small = img.subsample(factor, factor) if factor > 1 else img
# 原图均值：按比例抽样（不逐个读 2048x2048）
sums = [0, 0, 0]
count = 0
step = max(1, small.width() // 32)
for y in range(0, small.height(), step):
    for x in range(0, small.width(), step):
        try:
            val = small.get(x, y)
            parts = val.split() if isinstance(val, str) else list(val)
            sums[0] += int(parts[0]); sums[1] += int(parts[1]); sums[2] += int(parts[2])
            count += 1
        except Exception:
            pass
src_mean = tuple(s / max(1, count) for s in sums)
print("     原图采样点数: %d（%dx%d 降采样后）" % (count, small.width(), small.height()))
root.destroy()

if buf:
    icon_mean = mean_rgb_from_pixels(buf)
    diff = max(abs(a - b) for a, b in zip(src_mean, icon_mean))
    print("     原图平均色 : R=%.1f G=%.1f B=%.1f" % src_mean)
    print("     图标平均色 : R=%.1f G=%.1f B=%.1f" % icon_mean)
    print("     最大通道差 : %.1f" % diff)
    check("图标颜色与原图一致", diff <= 20, "容差 20")

    # 再确认它不是系统默认图标（默认图标是偏灰的窗形）
    sys_buf = hicon_pixels(sys_icon) if sys_icon else None
    if sys_buf:
        sys_mean = mean_rgb_from_pixels(sys_buf)
        gap = max(abs(a - b) for a, b in zip(icon_mean, sys_mean))
        print("     系统图标平均色: R=%.1f G=%.1f B=%.1f" % sys_mean)
        check("图标明显不同于系统默认图标", gap >= 10, "最大通道差 %.1f" % gap)
else:
    check("图标颜色与原图一致", False, "没有像素数据")
    check("图标明显不同于系统默认图标", False, "没有像素数据")

print("=== 4. 面板窗口图标 ===")
import queue


class _P:
    hwnd = 0
    request_retry = staticmethod(lambda: None)
    stop = staticmethod(lambda: None)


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
app.pump = _P()
app.tray = None
try:
    app._build_ui()
    photo = getattr(app, "_win_icon", None)
    check("面板图标已应用", photo is not None,
          "PhotoImage %dx%d" % (photo.width(), photo.height()) if photo else "未设置")
    app.root.destroy()
except Exception as exc:
    check("面板图标已应用", False, repr(exc))

print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)