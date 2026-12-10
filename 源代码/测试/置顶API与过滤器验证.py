# -*- coding: utf-8 -*-
"""置顶 API 与枚举过滤器验证

在真实窗口上验证 SetWindowPos / WS_EX_TOPMOST 往返，
并核对"系统其他置顶窗口"的过滤规则是否误伤。
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

import tkinter as tk

import topmost as T

fails = []


def check(name, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  — " + detail) if detail else ""))
    if not ok:
        fails.append(name)


print("=== 1. 真实窗口上的置顶往返 ===")
root = tk.Tk()
root.title("置顶测试窗口")
root.geometry("360x120+260+180")
root.update()
hwnd = T.root_hwnd(root)
check("初始未置顶", not T.is_topmost(hwnd), "hwnd=%s class=%s" % (hwnd, T.get_class(hwnd)))
ok1 = T.set_topmost(hwnd, True)
root.update()
check("设置置顶生效", ok1 and T.is_topmost(hwnd))

print("=== 2. 枚举逻辑能发现它 ===")
cfg = T.Config(os.path.join(BASE, "config.json"))
tool = T.TopmostTool.__new__(T.TopmostTool)
tool.cfg = cfg
tool.own_hwnds = set()
tool.pump = None
tool.toast = None
tool.root = None
tool._self_hwnds = lambda: set()
found = tool.enumerate_topmost()
check("枚举结果包含测试窗口", hwnd in found, "共 %d 个置顶窗口" % len(found))
for h in found:
    print("         - %-36r [%s]" % (T.get_title(h)[:36], T.get_process_name(h) or "-"))

print("=== 3. 过滤器原始统计（含被过滤原因） ===")
from ctypes import wintypes

raw = []
excluded = {c.lower() for c in (cfg["excluded_classes"] or [])}


def cb(h, _l):
    h = int(h)
    ex = T.user32.GetWindowLongW(h, T.GWL_EXSTYLE)
    if ex & T.WS_EX_TOPMOST:
        rect = T.get_rect(h)
        reasons = []
        if not T.user32.IsWindowVisible(h):
            reasons.append("不可见")
        if T.get_class(h).lower() in excluded:
            reasons.append("类名黑名单")
        if rect and (rect[2] - rect[0] <= 1 or rect[3] - rect[1] <= 1):
            reasons.append("零尺寸")
        if not T.get_title(h):
            reasons.append("无标题")
        raw.append((h, T.get_class(h), T.get_title(h)[:30], reasons))
    return True


T.user32.EnumWindows(T.WNDENUMPROC(cb), 0)
kept = [r for r in raw if not r[3]]
filtered = [r for r in raw if r[3]]
check("置顶窗口总数合理", len(raw) >= 1, "共 %d 个（保留 %d，过滤 %d）"
      % (len(raw), len(kept), len(filtered)))
check("测试窗口未被过滤", hwnd in [r[0] for r in kept])
for h, cls, title, reasons in filtered[:8]:
    print("         过滤: %-30s %-26r %s" % (cls, title, "/".join(reasons)))
if len(filtered) > 8:
    print("         ...另有 %d 个被过滤" % (len(filtered) - 8))

print("=== 4. 取消置顶往返 ===")
ok2 = T.set_topmost(hwnd, False)
check("取消置顶生效", ok2 and not T.is_topmost(hwnd))
root.destroy()

print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)