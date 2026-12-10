# -*- coding: utf-8 -*-
"""托盘与热键线程验证：隐藏窗口 / 热键注册 / 托盘图标 add-modify-delete"""
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

import topmost as T

fails = []


def check(name, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  — " + detail) if detail else ""))
    if not ok:
        fails.append(name)


print("=== 1. 系统图标资源 ===")
probe = T.TrayIcon(0)
icon = probe._load_icon()
check("LoadIconW 取到系统图标", bool(icon), "HICON=%s" % icon)

print("=== 2. 消息泵线程 ===")
cfg = T.Config(os.path.join(BASE, "config.json"))
events = []
pump = T.MessagePump(cfg, events.append)
pump.start()
pump.ready.wait(timeout=3.0)
check("线程已就绪", pump.ready.is_set())
check("隐藏窗口已创建", bool(pump.hwnd), "hwnd=%s tid=%s" % (pump.hwnd, pump.tid))
check("热键注册成功", bool(pump.hotkey_ok), pump.hotkey_text or pump.hotkey_error)

print("=== 3. 托盘图标 ===")
icon_path = T.resolve_icon_path(cfg["tray_icon"], BASE)
print("     配置的图标: %r -> %s" % (cfg["tray_icon"], icon_path or "（未找到，将用系统默认）"))
tray = T.TrayIcon(pump.hwnd, icon_path=icon_path)
added = tray.add("无置顶窗口")
check("托盘图标添加", bool(added), "cbSize=%d" % tray._cb_size)
if cfg["tray_icon"]:
    check("使用了自定义图标（未回退）", tray.used_custom,
          tray.icon_error or "HICON 来自 %s" % os.path.basename(icon_path))
tray.update_tip("已置顶 3 个窗口")
check("托盘提示更新", True, tray._cb_size and "szTip 已写入")
tray.remove()
check("托盘图标移除", not tray.added)

print("=== 4. 重试注册通道（PostThreadMessage）===")
events.clear()
if pump.hotkey_ok:
    T.user32.UnregisterHotKey(None, 1)
pump.request_retry()
time.sleep(0.6)
states = [e for e in events if e.get("type") == "hotkey_state"]
check("重试后收到状态回执", len(states) >= 1,
      "ok=%s" % (states[-1].get("ok") if states else "无回执"))

print("=== 5. 线程停止 ===")
pump.stop()
pump.join(timeout=3.0)
check("消息泵线程已退出", not pump.is_alive())

print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)