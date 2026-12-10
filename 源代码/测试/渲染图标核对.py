# -*- coding: utf-8 -*-
"""把 .ico 的各个尺寸按 Windows 实际绘制方式渲染成放大的 PNG，便于肉眼核对

输出：核对_16px.png / 核对_24px.png / 核对_32px.png …
      （每个像素放大 12 倍，最近邻放大不插值，方便看清真实像素）
"""
import ctypes
import os
import sys
from ctypes import wintypes

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

import topmost as T

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
DI_NORMAL = 0x0003
ZOOM = 12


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
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFO),
                                   wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                   wintypes.HANDLE, wintypes.DWORD]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
T.user32.DrawIconEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.HICON,
                               ctypes.c_int, ctypes.c_int, wintypes.UINT,
                               wintypes.HBRUSH, wintypes.UINT]


def render_hicon_to_bgra(hicon, size, backdrop=(255, 255, 255)):
    """把图标画到 DIB 上（背景先铺一层浅灰白，便于看清透明区）"""
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = size
    bmi.bmiHeader.biHeight = -size
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = 0
    bits = ctypes.c_void_p()
    hdc = gdi32.CreateCompatibleDC(None)
    hbmp = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    old = gdi32.SelectObject(hdc, hbmp)
    r, g, b = backdrop[2], backdrop[1], backdrop[0]
    fill = bytes([b, g, r, 255]) * (size * size)
    ctypes.memmove(bits.value, fill, len(fill))
    T.user32.DrawIconEx(hdc, 0, 0, hicon, size, size, 0, None, DI_NORMAL)
    gdi32.SelectObject(hdc, old)
    buf = ctypes.string_at(bits.value, size * size * 4)
    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc)
    return buf


def zoom_and_save(bgra, size, out_path, factor=ZOOM):
    """最近邻放大后存 PNG（用 GDI+ 编码）"""
    import struct as _s
    big = zoom_factor = factor
    nw = size * big
    out = bytearray(nw * nw * 4)
    for y in range(nw):
        sy = y // big
        for x in range(nw):
            sx = x // big
            si = (sy * size + sx) * 4
            di = (y * nw + x) * 4
            out[di:di + 4] = bgra[si:si + 4]
    _save_png(out, nw, nw, out_path)


# 复用 GDI+ 保存
_gi = os.path.join(BASE, "图标处理.py")


def _save_png(bgra, w, h, path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("iconproc", _gi)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.startup()
    mod.save_png(bgra, w, h, path)


def main():
    ico = os.path.join(BASE, "图标.ico")
    png = os.path.join(BASE, "图标_透明紧凑.png")
    if not os.path.isfile(ico):
        print("找不到 图标.ico")
        return 1

    print("=== 直接从 .ico 渲染（Windows 真实绘制路径）===")
    for size in (16, 24, 32, 48):
        h = T.user32.LoadImageW(None, ico, T.IMAGE_ICON, size, size, T.LR_LOADFROMFILE)
        if not h:
            print("   %dpx 加载失败" % size)
            continue
        buf = render_hicon_to_bgra(h, size)
        out = os.path.join(BASE, "核对_ico_%02dpx.png" % size)
        zoom_and_save(buf, size, out)
        print("   %dpx → %s（放大 %dx）" % (size, os.path.basename(out), ZOOM))

    # 深色底对照：深色任务栏下最容易暴露"白边残留 / 暗边"
    print("=== 深色底对照（验证透明是否真的透明）===")
    hd, errd = T.load_hicon_from_image(png, 32)
    if hd:
        buf = render_hicon_to_bgra(hd, 32, backdrop=(28, 28, 32))
        out = os.path.join(BASE, "核对_深色底_32px.png")
        zoom_and_save(buf, 32, out)
        print("   透明PNG → 深色底 32px → %s" % os.path.basename(out))
    else:
        print("   加载失败：%s" % errd)

    # 从 PNG 母版加载，走同一套逻辑，确认两条路一致
    print("=== 从 PNG 母版加载同一个尺寸做对照 ===")
    h2 = T.user32.LoadImageW(None, png, T.IMAGE_ICON, 32, 32, T.LR_LOADFROMFILE)
    if h2:
        buf = render_hicon_to_bgra(h2, 32)
        out = os.path.join(BASE, "核对_png_32px.png")
        zoom_and_save(buf, 32, out)
        print("   PNG→32px → %s" % os.path.basename(out))
    else:
        print("   PNG 直接作为图标加载失败（预期，PNG 需经 GDI+ 转换，此处仅对照）")
    return 0


if __name__ == "__main__":
    sys.exit(main())