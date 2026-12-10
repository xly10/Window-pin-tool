# -*- coding: utf-8 -*-
"""界面接线核对：快捷键行有没有真的挂上、弹窗能不能开/关、改完是否落盘

注意：用临时配置文件，绝不碰真实的 config.json。
"""
import json
import os
import queue
import sys
import tkinter as tk

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

import topmost as T

fails = []


def check(name, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name,
                           ("  — " + detail) if detail else ""))
    if not ok:
        fails.append(name)


tmp_cfg = os.path.join(BASE, "测试", "_tmp_ui_config.json")
with open(tmp_cfg, "w", encoding="utf-8") as f:
    json.dump({"hotkey": "Alt+T", "panel_geometry": ""}, f, ensure_ascii=False)


class FakePump:
    def __init__(self):
        self.hwnd = 0
        self.change_requests = []
        self.retry_count = 0
        self.paused_calls = []

    def request_retry(self):
        self.retry_count += 1

    def request_hotkey_change(self, text):
        self.change_requests.append(text)

    def set_hotkey_paused(self, paused):
        self.paused_calls.append(bool(paused))

    def stop(self):
        pass


T.enable_dpi_awareness()
app = T.TopmostTool.__new__(T.TopmostTool)
app.base_dir = BASE
app.cfg_path = tmp_cfg
app.cfg = T.Config(tmp_cfg)
app.events = queue.Queue()
app.own_hwnds = set()
app.last_external_fg = 0
app.hotkey_ok = True
app.hotkey_text = "Alt+T"
app.hotkey_error = ""
app._hotkey_state_seen = True
app.toast = None
app.panel_visible = False
app._refresh_job = None
app._fg_poll_job = None
app.rows = {}
app.empty_label = None
app.pump = FakePump()
app.tray = None
app._build_ui()
app.show_panel()
app.root.update()
app.root.update_idletasks()

print("=== 1. 面板上的快捷键行 ===")
check("有 hotkey_label", hasattr(app, "hotkey_label"))
check("有「更改」按钮", hasattr(app, "hotkey_btn"))
check("标签文本 = 当前热键", app.hotkey_label.cget("text") == "Alt+T",
      app.hotkey_label.cget("text"))
check("按钮文本 = 更改", app.hotkey_btn.cget("text") == "更改",
      app.hotkey_btn.cget("text"))

# 几何：这一行必须在面板内，且不被裁掉
bx, by = app.hotkey_box.winfo_x(), app.hotkey_box.winfo_y()
bw, bh = app.hotkey_box.winfo_width(), app.hotkey_box.winfo_height()
bar_w = app.hotkey_box.master.winfo_width()
check("快捷键行有实际尺寸", bw > 60 and bh > 14, "%dx%d" % (bw, bh))
check("快捷键行没有被右边界裁掉", bx + bw <= bar_w, "行右沿=%d 容器宽=%d" % (bx + bw, bar_w))
check("标签在按钮左边",
      app.hotkey_label.winfo_x() < app.hotkey_btn.winfo_x())
check("整行在面板可见区域内",
      by + bh <= app.root.winfo_height(), "行底=%d 面板高=%d" % (by + bh, app.root.winfo_height()))

print("=== 2. 点「更改」弹出窗口 ===")
app.hotkey_btn.invoke()   # 走真实按钮回调，而不是直接调方法
for _ in range(10):
    app.root.update()
    app.root.update_idletasks()
tops = [w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel)]
check("弹出了 Toplevel", len(tops) == 1, "数量=%d" % len(tops))
if tops:
    dlg = tops[0]
    check("标题 = 更改快捷键", dlg.title() == "更改快捷键", dlg.title())
    w, h = dlg.winfo_width(), dlg.winfo_height()
    check("弹窗尺寸合理", w >= 240 and h >= 150, "%dx%d" % (w, h))
    check("弹窗绑定了按键事件", bool(dlg.bind("<KeyPress>")))
    check("弹窗打开时暂停了热键（否则按键会被系统吞掉）",
          app.pump.paused_calls == [True], str(app.pump.paused_calls))
    # Esc 应能关掉
    dlg.focus_force()
    app.root.update()
    dlg.event_generate("<Escape>")
    for _ in range(10):
        app.root.update()
    alive = [w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel)]
    check("按 Esc 能关闭弹窗", len(alive) == 0, "剩余=%d" % len(alive))
    check("关闭后恢复了热键", app.pump.paused_calls == [True, False],
          str(app.pump.paused_calls))

print("=== 2b. 点右上角 × 也必须恢复热键 ===")
app.hotkey_btn.invoke()
for _ in range(10):
    app.root.update()
    app.root.update_idletasks()
tops2 = [w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel)]
if tops2:
    dlg2 = tops2[0]
    handler = dlg2.protocol("WM_DELETE_WINDOW")
    check("弹窗注册了关窗处理函数", bool(handler), str(handler))
    if handler:
        app.root.call(handler)      # 等价于点右上角 ×
        for _ in range(10):
            app.root.update()
    left = [w for w in app.root.winfo_children() if isinstance(w, tk.Toplevel)]
    check("点 × 能关闭弹窗", len(left) == 0, "剩余=%d" % len(left))
    check("点 × 之后热键也恢复了",
          app.pump.paused_calls == [True, False, True, False],
          str(app.pump.paused_calls))
else:
    check("重新打开弹窗", False, "没打开")

print("=== 3. 应用新热键：请求发给泵线程，成功后落盘 ===")
app._apply_hotkey("Ctrl+Alt+Q")
check("已请求泵线程切换", app.pump.change_requests == ["Ctrl+Alt+Q"],
      str(app.pump.change_requests))
check("异步阶段配置还没改（等泵线程回报）", app.cfg["hotkey"] == "Alt+T",
      app.cfg["hotkey"])

# 模拟泵线程的成功回报
app._handle_event({"type": "hotkey_state", "ok": True, "text": "Ctrl+Alt+Q",
                   "error": "", "change_ok": True, "change_text": "Ctrl+Alt+Q"})
app.root.update()
check("成功后配置已更新", app.cfg["hotkey"] == "Ctrl+Alt+Q", app.cfg["hotkey"])
check("面板标签同步更新", app.hotkey_label.cget("text") == "Ctrl+Alt+Q",
      app.hotkey_label.cget("text"))
with open(tmp_cfg, "r", encoding="utf-8") as f:
    on_disk = json.load(f)
check("已写入 config.json", on_disk.get("hotkey") == "Ctrl+Alt+Q",
      str(on_disk.get("hotkey")))

print("=== 4. 失败回报：保持原热键，配置不被写坏 ===")
app._handle_event({"type": "hotkey_state", "ok": True, "text": "Ctrl+Alt+Q",
                   "error": "Ctrl+Alt+W 已被其他程序占用",
                   "change_ok": False, "change_text": "Ctrl+Alt+W"})
app.root.update()
check("失败后配置仍是上一个可用热键", app.cfg["hotkey"] == "Ctrl+Alt+Q",
      app.cfg["hotkey"])
check("失败后标签仍是可用热键",
      app.hotkey_label.cget("text") == "Ctrl+Alt+Q",
      app.hotkey_label.cget("text"))
with open(tmp_cfg, "r", encoding="utf-8") as f:
    on_disk2 = json.load(f)
check("失败没有污染 config.json", on_disk2.get("hotkey") == "Ctrl+Alt+Q",
      str(on_disk2.get("hotkey")))

print("=== 5. 非法/重复输入 ===")
app.pump.change_requests.clear()
app._apply_hotkey("这不是热键")
check("非法文本不会发给泵线程", app.pump.change_requests == [],
      str(app.pump.change_requests))
app._apply_hotkey("Ctrl+Alt+Q")
check("与当前相同时不重复切换", app.pump.change_requests == [],
      str(app.pump.change_requests))

print("=== 6. 尺寸与字号（2026-12 整体上调）===")
pw, ph = app.root.winfo_width(), app.root.winfo_height()
check("面板达到新的下限", pw >= T.PANEL_MIN_W and ph >= T.PANEL_MIN_H,
      "实际 %dx%d，下限 %dx%d" % (pw, ph, T.PANEL_MIN_W, T.PANEL_MIN_H))
check("面板默认尺寸比老版本大（原 760x560）",
      T.PANEL_DEFAULT_W >= 1000 and T.PANEL_DEFAULT_H >= 700,
      "%dx%d" % (T.PANEL_DEFAULT_W, T.PANEL_DEFAULT_H))
check("正文字号 >= 11（原 9）", T.FS_BODY >= 11, str(T.FS_BODY))
check("气泡字号 >= 12（原 10）", T.FS_TOAST >= 12, str(T.FS_TOAST))

toast = T.Toast(app.root)
toast.show("已置顶：一个比较长的窗口标题，用来验证换行与留白", 3000)
for _ in range(6):
    app.root.update_idletasks()
    app.root.update()
tw, th = toast.win.winfo_width(), toast.win.winfo_height()
check("气泡宽度不少于最小宽度", tw >= T.TOAST_MIN_W,
      "实际 %dx%d，最小宽 %d" % (tw, th, T.TOAST_MIN_W))
check("气泡高度足够（不是挤成一条）", th >= 44, str(th))
check("气泡用的是 FS_TOAST 字号", str(T.FS_TOAST) in str(toast.label.cget("font")),
      str(toast.label.cget("font")))
try:
    toast.win.destroy()
except Exception:
    pass

app.root.destroy()
os.remove(tmp_cfg)
print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)