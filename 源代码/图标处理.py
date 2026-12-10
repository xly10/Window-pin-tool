# -*- coding: utf-8 -*-
"""图标处理：白底转透明 / 自动裁边 / 生成多尺寸 .ico

纯标准库 + 系统自带 GDI+，不需要 Pillow。

用法：
    python.exe 图标处理.py [源文件]

默认处理同目录下的 图标.png，输出（均不修改源文件）：
    图标_透明.png       白底去掉（原构图）
    图标_紧凑.png       裁掉四周留白（保留原白底）
    图标_透明紧凑.png   两件都做 —— 推荐用这个当图标
    图标.ico            多尺寸 16/24/32/48/256，源自透明紧凑版

透明度算法：从图片四条边向内做泛洪填充，只把「与边缘连通的近白」判为背景，
            因此图形内部的浅色/白色高光不会被穿透成洞。
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
from ctypes import wintypes

BASE = os.path.dirname(os.path.abspath(__file__))

gdiplus = ctypes.WinDLL("gdiplus")

PIXEL_FORMAT_32BPP_ARGB = 0x0026200A
IMG_LOCK_READ = 1
INTERP_HIGH_QUALITY_BICUBIC = 7
PIXEL_OFFSET_HIGH_QUALITY = 2
SMOOTHING_ANTIALIAS = 4

# PNG 编码器 CLSID {557CF406-1A04-11D3-9A73-0000F81EF32E}
PNG_CLSID = (0x557CF406, 0x1A04, 0x11D3,
             (0x9A, 0x73, 0x00, 0x00, 0xF8, 0x1E, 0xF3, 0x2E))


class GdiplusStartupInput(ctypes.Structure):
    _fields_ = [
        ("GdiplusVersion", ctypes.c_uint32),
        ("DebugEventCallback", ctypes.c_void_p),
        ("SuppressBackgroundThread", ctypes.c_bool),
        ("SuppressExternalCodecs", ctypes.c_bool),
    ]


class BitmapData(ctypes.Structure):
    _fields_ = [
        ("Width", ctypes.c_uint), ("Height", ctypes.c_uint),
        ("Stride", ctypes.c_int), ("PixelFormat", ctypes.c_int),
        ("Scan0", ctypes.c_void_p), ("Reserved", ctypes.c_void_p),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8),
    ]


def _proto():
    g = gdiplus
    g.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_ulonglong),
                                 ctypes.POINTER(GdiplusStartupInput), ctypes.c_void_p]
    g.GdiplusStartup.restype = ctypes.c_int
    g.GdipCreateBitmapFromFile.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
    g.GdipCreateBitmapFromScan0.argtypes = [
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    g.GdipBitmapLockBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint,
                                     ctypes.c_int, ctypes.POINTER(BitmapData)]
    g.GdipBitmapUnlockBits.argtypes = [ctypes.c_void_p, ctypes.POINTER(BitmapData)]
    g.GdipGetImageWidth.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
    g.GdipGetImageHeight.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
    g.GdipCreateFromHDC.argtypes = [wintypes.HDC, ctypes.POINTER(ctypes.c_void_p)]
    g.GdipGetImageGraphicsContext.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    g.GdipSetInterpolationMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    g.GdipSetPixelOffsetMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    g.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
    g.GdipDrawImageRectI.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    g.GdipDeleteGraphics.argtypes = [ctypes.c_void_p]
    g.GdipSaveImageToFile.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR,
                                      ctypes.POINTER(GUID), ctypes.c_void_p]
    g.GdipDisposeImage.argtypes = [ctypes.c_void_p]
    for fn in ("GdipCreateBitmapFromFile", "GdipCreateBitmapFromScan0",
               "GdipBitmapLockBits", "GdipBitmapUnlockBits",
               "GdipGetImageGraphicsContext", "GdipSetInterpolationMode",
               "GdipSetPixelOffsetMode", "GdipSetSmoothingMode",
               "GdipDrawImageRectI", "GdipDeleteGraphics", "GdipSaveImageToFile",
               "GdipDisposeImage"):
        getattr(g, fn).restype = ctypes.c_int


_token = ctypes.c_ulonglong(0)


def startup():
    _proto()
    si = GdiplusStartupInput(1, None, False, False)
    st = gdiplus.GdiplusStartup(ctypes.byref(_token), ctypes.byref(si), None)
    if st != 0:
        raise OSError("GdiplusStartup 失败 %d" % st)


# ---------------------------------------------------------------- 位图读写
def load_bgra(path):
    """读取图片 → (宽, 高, 自顶向下 BGRA bytearray)"""
    bmp = ctypes.c_void_p()
    if gdiplus.GdipCreateBitmapFromFile(path, ctypes.byref(bmp)) != 0 or not bmp:
        raise OSError("无法读取图片：%s" % path)
    try:
        bd = BitmapData()
        rect = (ctypes.c_int * 4)(0, 0, 0, 0)
        w = ctypes.c_uint(); h = ctypes.c_uint()
        gdiplus.GdipGetImageWidth(bmp, ctypes.byref(w))
        gdiplus.GdipGetImageHeight(bmp, ctypes.byref(h))
        rect[2], rect[3] = w.value, h.value
        if gdiplus.GdipBitmapLockBits(bmp, rect, IMG_LOCK_READ,
                                      PIXEL_FORMAT_32BPP_ARGB, ctypes.byref(bd)) != 0:
            raise OSError("LockBits 失败")
        try:
            stride = bd.Stride
            raw = ctypes.string_at(bd.Scan0, stride * h.value)
        finally:
            gdiplus.GdipBitmapUnlockBits(bmp, ctypes.byref(bd))
        # 去掉行尾 padding
        if stride == w.value * 4:
            data = bytearray(raw)
        else:
            data = bytearray()
            for y in range(h.value):
                data += raw[y * stride: y * stride + w.value * 4]
        return w.value, h.value, data
    finally:
        gdiplus.GdipDisposeImage(bmp)


def _bitmap_from_buffer(buf, w, h):
    """用外部像素缓冲建 GDI+ 位图（调用方必须保证 buf 存活）"""
    ptr = ctypes.c_void_p(ctypes.addressof(ctypes.c_char.from_buffer(buf)))
    bmp = ctypes.c_void_p()
    st = gdiplus.GdipCreateBitmapFromScan0(w, h, w * 4,
                                           PIXEL_FORMAT_32BPP_ARGB, ptr,
                                           ctypes.byref(bmp))
    if st != 0 or not bmp:
        raise OSError("CreateBitmapFromScan0 失败 %d" % st)
    return bmp


def resize_bgra(src, sw, sh, dw, dh):
    """高质量双三次缩放"""
    sbmp = _bitmap_from_buffer(src, sw, sh)
    try:
        dst = bytearray(dw * dh * 4)
        dbmp = ctypes.c_void_p()
        st = gdiplus.GdipCreateBitmapFromScan0(dw, dh, dw * 4, PIXEL_FORMAT_32BPP_ARGB,
                                               None, ctypes.byref(dbmp))
        if st != 0 or not dbmp:
            raise OSError("创建目标位图失败 %d" % st)
        try:
            gc = ctypes.c_void_p()
            gdiplus.GdipGetImageGraphicsContext(dbmp, ctypes.byref(gc))
            try:
                gdiplus.GdipSetInterpolationMode(gc, INTERP_HIGH_QUALITY_BICUBIC)
                gdiplus.GdipSetPixelOffsetMode(gc, PIXEL_OFFSET_HIGH_QUALITY)
                gdiplus.GdipSetSmoothingMode(gc, SMOOTHING_ANTIALIAS)
                gdiplus.GdipDrawImageRectI(gc, sbmp, 0, 0, dw, dh)
            finally:
                gdiplus.GdipDeleteGraphics(gc)
            bd = BitmapData()
            rect = (ctypes.c_int * 4)(0, 0, dw, dh)
            if gdiplus.GdipBitmapLockBits(dbmp, rect, IMG_LOCK_READ,
                                          PIXEL_FORMAT_32BPP_ARGB, ctypes.byref(bd)) == 0:
                try:
                    raw = ctypes.string_at(bd.Scan0, bd.Stride * dh)
                finally:
                    gdiplus.GdipBitmapUnlockBits(dbmp, ctypes.byref(bd))
                dst[:] = raw if bd.Stride == dw * 4 else b"".join(
                    raw[y * bd.Stride: y * bd.Stride + dw * 4] for y in range(dh))
            return dst
        finally:
            gdiplus.GdipDisposeImage(dbmp)
    finally:
        gdiplus.GdipDisposeImage(sbmp)


def save_png(bgra, w, h, path):
    bmp = _bitmap_from_buffer(bgra, w, h)
    try:
        clsid = GUID(*PNG_CLSID)
        st = gdiplus.GdipSaveImageToFile(bmp, path, ctypes.byref(clsid), None)
        if st != 0:
            raise OSError("保存 PNG 失败 %d" % st)
    finally:
        gdiplus.GdipDisposeImage(bmp)


def png_bytes(bgra, w, h):
    tmp = os.path.join(BASE, "_tmp_encode.png")
    try:
        save_png(bgra, w, h, tmp)
        with open(tmp, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ---------------------------------------------------------------- 处理算法
def background_mask(data, w, h, white_threshold=236):
    """从四条边泛洪填充近白像素 → 返回背景 mask(bytearray, 1=背景)"""
    n = w * h
    is_white = bytearray(n)
    for i in range(n):
        p = i * 4
        b, g, r = data[p], data[p + 1], data[p + 2]
        if (r + g + b) / 3 >= white_threshold:
            is_white[i] = 1

    bg = bytearray(n)
    stack = []
    for x in range(w):
        for y in (0, h - 1):
            i = y * w + x
            if is_white[i] and not bg[i]:
                bg[i] = 1
                stack.append(i)
    for y in range(h):
        for x in (0, w - 1):
            i = y * w + x
            if is_white[i] and not bg[i]:
                bg[i] = 1
                stack.append(i)
    while stack:
        i = stack.pop()
        x = i % w
        for j in (i - w if i >= w else -1,
                  i + w if i < n - w else -1,
                  i - 1 if x > 0 else -1,
                  i + 1 if x < w - 1 else -1):
            if j >= 0 and is_white[j] and not bg[j]:
                bg[j] = 1
                stack.append(j)
    return bg, is_white


def apply_alpha(data, w, h, bg, soft=60):
    """背景置全透明；贴着背景的边缘像素按"离白多远"给半透明，实现羽化"""
    n = w * h
    alpha = bytearray(n)
    for i in range(n):
        if bg[i]:
            alpha[i] = 0
            continue
        x = i % w
        y = i // w
        edge = False
        if x > 0 and bg[i - 1]: edge = True
        elif x < w - 1 and bg[i + 1]: edge = True
        elif y > 0 and bg[i - w]: edge = True
        elif y < h - 1 and bg[i + w]: edge = True
        if not edge:
            alpha[i] = 255
            continue
        p = i * 4
        avg = (data[p] + data[p + 1] + data[p + 2]) / 3.0
        a = int(max(0.0, min(1.0, (255.0 - avg) / soft)) * 255)
        alpha[i] = a
    out = bytearray(data)
    for i in range(n):
        out[i * 4 + 3] = alpha[i]
    return out, alpha


def bleed_color(data, w, h, alpha):
    """颜色外溢：把完全透明像素的 RGB 填成不透明区域的平均色。

    透明像素原本 RGB=0（黑），缩放时双三次插值会把黑混进边缘产生暗边；
    填成主体平均色即可消除，视觉上无副作用。
    """
    n = w * h
    rs = gs = bs = cnt = 0
    for i in range(n):
        if alpha[i] > 200:
            p = i * 4
            bs += data[p]; gs += data[p + 1]; rs += data[p + 2]
            cnt += 1
    if not cnt:
        return data, (255, 255, 255)
    mean = (rs // cnt, gs // cnt, bs // cnt)
    out = bytearray(data)
    for i in range(n):
        if alpha[i] < 8:
            p = i * 4
            out[p] = mean[2]; out[p + 1] = mean[1]; out[p + 2] = mean[0]
    return out, mean


def content_bbox(alpha, w, h):
    minx, miny, maxx, maxy = w, h, -1, -1
    for y in range(h):
        row = y * w
        for x in range(w):
            if alpha[row + x] > 8:
                if x < minx: minx = x
                if x > maxx: maxx = x
                if y < miny: miny = y
                if y > maxy: maxy = y
    if maxx < 0:
        return (0, 0, w, h)
    return (minx, miny, maxx + 1, maxy + 1)


def crop_square(data, w, h, box, pad_ratio, bg_rgba=None):
    """按 box 裁剪，补成正方形

    bg_rgba 为 None 时整块透明；给出 BGRA 则用该颜色填充（补白底时用）。
    """
    x0, y0, x1, y1 = box
    cw, ch = x1 - x0, y1 - y0
    side = int(max(cw, ch) * (1 + 2 * pad_ratio))
    side = max(side, cw, ch)
    out = bytearray(side * side * 4)
    if bg_rgba is not None:
        for i in range(side * side):
            out[i * 4: i * 4 + 4] = bg_rgba
    ox = (side - cw) // 2
    oy = (side - ch) // 2
    for y in range(ch):
        src = ((y0 + y) * w + x0) * 4
        dst = ((oy + y) * side + ox) * 4
        out[dst: dst + cw * 4] = data[src: src + cw * 4]
    return out, side, side


# ---------------------------------------------------------------- ICO 输出
def _bmp_entry(bgra, size):
    mask_stride = ((size + 31) // 32) * 4
    hdr = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0,
                      size * size * 4 + mask_stride * size, 0, 0, 0, 0)
    rows = []
    for y in range(size - 1, -1, -1):
        rows.append(bytes(bgra[y * size * 4:(y + 1) * size * 4]))
    return hdr + b"".join(rows) + b"\x00" * (mask_stride * size)


def write_ico(path, master, mw, mh, sizes):
    images = []
    for s in sizes:
        sub = resize_bgra(master, mw, mh, s, s) if (mw, mh) != (s, s) else master
        images.append(png_bytes(sub, s, s) if s >= 256 else _bmp_entry(sub, s))
    count = len(images)
    offset = 6 + 16 * count
    header = struct.pack("<HHH", 0, 1, count)
    dirs = b""
    for s, blob in zip(sizes, images):
        d = 0 if s >= 256 else s
        dirs += struct.pack("<BBBBHHII", d, d, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    with open(path, "wb") as f:
        f.write(header + dirs + b"".join(images))


# ---------------------------------------------------------------- 主流程
def main():
    src = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "图标.png")
    if not os.path.isfile(src):
        print("找不到源文件：%s" % src)
        return 1
    startup()

    print("=== 读取 ===")
    w, h, data = load_bgra(src)
    print("   源图 %dx%d" % (w, h))

    # 统一到 1024 工作尺寸（足够 256 的 ico，且泛洪填充不会太慢）
    work = 1024
    if max(w, h) > work:
        data = resize_bgra(data, w, h, work, int(round(h * work / w)))
        h, w = int(round(h * work / w)) if w >= h else h, work
        if w != work or h != work:
            w, h = work, int(round(h * work / w))
            data = resize_bgra(data, work, h, work, h)
        print("   工作尺寸 %dx%d" % (w, h))

    print("=== 1. 白底转透明 ===")
    bg, is_white = background_mask(data, w, h)
    n = w * h
    bg_count = sum(bg)
    # 内部近白（与边缘不连通）——这些必须保留，不能被穿透
    inner_white = sum(1 for i in range(n) if is_white[i] and not bg[i])
    print("   背景（与边缘连通的近白）: %d px 占 %.1f%%" % (bg_count, bg_count / n * 100))
    print("   内部近白（应保留）: %d px" % inner_white)
    transparent, alpha = apply_alpha(data, w, h, bg)
    transparent, mean_rgb = bleed_color(transparent, w, h, alpha)
    print("   颜色外溢填充色: RGB%s（消除缩放暗边）" % (mean_rgb,))
    a0 = sum(1 for i in range(n) if alpha[i] == 0)
    pierced = sum(1 for i in range(n) if is_white[i] and not bg[i] and alpha[i] == 0)
    print("   完全透明像素: %.1f%%" % (a0 / n * 100))
    print("   内部近白被误删: %d px %s" % (pierced, "（应为 0）" if pierced == 0 else "⚠"))
    save_png(transparent, w, h, os.path.join(BASE, "图标_透明.png"))
    print("   → 图标_透明.png")

    print("=== 2. 自动裁边 ===")
    box = content_bbox(alpha, w, h)
    print("   主体边界框: x %d~%d, y %d~%d （占 %.0f%% x %.0f%%）"
          % (box[0], box[2], box[1], box[3],
             (box[2] - box[0]) / w * 100, (box[3] - box[1]) / h * 100))
    content_area = sum(1 for i in range(n) if alpha[i] > 8)
    before_ratio = content_area / n
    cropped_opaque, cw, ch = crop_square(data, w, h, box, 0.02, bg_rgba=b"\xff\xff\xff\xff")
    save_png(cropped_opaque, cw, ch, os.path.join(BASE, "图标_紧凑.png"))
    after_ratio = content_area / (cw * ch)
    print("   主体占比: %.1f%% → %.1f%%（提升 %.1f 倍）"
          % (before_ratio * 100, after_ratio * 100, after_ratio / max(before_ratio, 1e-6)))
    print("   → 图标_紧凑.png (%dx%d)" % (cw, ch))

    print("=== 3. 透明 + 紧凑（推荐成品）===")
    best, bw, bh = crop_square(transparent, w, h, box, 0.02,
                               bg_rgba=bytes([mean_rgb[2], mean_rgb[1], mean_rgb[0], 0]))
    save_png(best, bw, bh, os.path.join(BASE, "图标_透明紧凑.png"))
    print("   → 图标_透明紧凑.png (%dx%d)" % (bw, bh))

    print("=== 4. 多尺寸 .ico ===")
    sizes = [16, 24, 32, 48, 256]
    # ico 的各个尺寸都从较小的母版缩放，避免过度降采样失真
    master = resize_bgra(best, bw, bh, 256, 256)
    write_ico(os.path.join(BASE, "图标.ico"), master, 256, 256, sizes)
    ico_path = os.path.join(BASE, "图标.ico")
    print("   → 图标.ico  %d 个尺寸 %s，%d 字节"
          % (len(sizes), sizes, os.path.getsize(ico_path)))

    print()
    print("=== 完成 ===")
    print("推荐把 config.json 的 tray_icon 改成 \"图标.ico\" 或 \"图标_透明紧凑.png\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())