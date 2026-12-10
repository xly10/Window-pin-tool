# -*- coding: utf-8 -*-
"""运行状态探针：工具已在后台运行时，从外部检查它的状态

用法：
    python.exe 测试\运行状态探针.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

import ctypes
import json

import topmost as T

T.enable_dpi_awareness()   # 必须：否则 150% 缩放下坐标会被虚拟化

result = {}

# 1) 热键归属：报 1409 说明后台那只工具正持有 Alt+T
_u = ctypes.WinDLL("user32", use_last_error=True)
cfg = T.Config(os.path.join(BASE, "config.json"))
parsed = T.parse_hotkey(cfg["hotkey"])
if parsed:
    mods, vk = parsed
    free = bool(_u.RegisterHotKey(None, 77, mods, vk))
    err = ctypes.get_last_error()
    if free:
        _u.UnregisterHotKey(None, 77)
    result["hotkey"] = cfg["hotkey"]
    result["hotkey_free"] = free
    result["hotkey_err"] = err
    result["hotkey_owned_by_tool"] = (not free and err == 1409)

# 2) 管理面板窗口
panels = []


def cb(h, _l):
    h = int(h)
    if T.get_title(h) == "已置顶窗口":
        r = T.get_rect(h)
        panels.append({
            "hwnd": h,
            "width": (r[2] - r[0]) if r else 0,
            "height": (r[3] - r[1]) if r else 0,
            "pos": [r[0], r[1]] if r else None,
            "process": T.get_process_name(h),
            "topmost": T.is_topmost(h),
            "visible": bool(T.user32.IsWindowVisible(h)),
        })
    return True


T.user32.EnumWindows(T.WNDENUMPROC(cb), 0)
result["panels"] = panels

# 3) 当前系统置顶窗口
tool = T.TopmostTool.__new__(T.TopmostTool)
tool.cfg = cfg
tool.own_hwnds = set()
tool.pump = None
tool.toast = None
tool.root = None
tool._self_hwnds = lambda: set()
result["topmost_windows"] = [
    {"title": T.get_title(h)[:40], "process": T.get_process_name(h), "hwnd": h}
    for h in tool.enumerate_topmost()
]

print(json.dumps(result, ensure_ascii=False, indent=2))