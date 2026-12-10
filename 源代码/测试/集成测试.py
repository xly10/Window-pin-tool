# -*- coding: utf-8 -*-
"""集成测试：热键事件管线 → 置顶 → 列表渲染 → 方案A退出清理

安全性：测试期间把 GetForegroundWindow 打桩为返回测试窗口，
        因此绝不会误操作使用者真实的窗口。
"""
import os
import queue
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


cfg = T.Config(os.path.join(BASE, "config.json"))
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

target = tk.Toplevel(app.root)
target.title("集成测试目标窗口")
target.geometry("320x140+400+300")
app.root.update()
thwnd = T.root_hwnd(target)

real_gfw = T.user32.GetForegroundWindow
T.user32.GetForegroundWindow = lambda: thwnd
try:
    print("=== 1. 热键事件 → 置顶 ===")
    check("初始未置顶", not T.is_topmost(thwnd))
    app.events.put({"type": "hotkey"})
    app._drain_events()
    app.root.update()
    check("按一次热键后置顶", T.is_topmost(thwnd), "hwnd=%s" % thwnd)
    check("记入本工具置顶集合", thwnd in app.own_hwnds)

    print("=== 2. 列表与筛选 ===")
    app.panel_visible = True
    app.var_own.set(True)
    app.var_other.set(False)
    app.refresh()
    app.root.update()
    check("枚举结果包含测试窗口", thwnd in app.enumerate_topmost())
    check("列表行已生成", thwnd in app.rows, "共 %d 行" % len(app.rows))
    check("来源列显示本工具", app.rows[thwnd]["src"].cget("text").startswith("本工具"))
    own_cnt = app.cb_own.cget("text")
    check("本工具计数正确", "(1)" in own_cnt, own_cnt)

    print("=== 3. 再按一次热键 → 取消 ===")
    app.events.put({"type": "hotkey"})
    app._drain_events()
    app.root.update()
    check("再按一次取消置顶", not T.is_topmost(thwnd))
    check("已从置顶集合移除", thwnd not in app.own_hwnds)
    check("列表行已移除", thwnd not in app.rows, "剩余 %d 行" % len(app.rows))

    print("=== 4. 方案 A：退出时清理自己钉的窗口 ===")
    app.events.put({"type": "hotkey"})
    app._drain_events()
    app.root.update()
    check("重新置顶成功", T.is_topmost(thwnd))
    saved_geom = cfg.data.get("panel_geometry")
    app.quit()
    check("退出后该窗口不再置顶", not T.is_topmost(thwnd))
    cfg.data["panel_geometry"] = saved_geom
    cfg.save()
finally:
    T.user32.GetForegroundWindow = real_gfw

print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)