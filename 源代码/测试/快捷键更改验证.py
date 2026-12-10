# -*- coding: utf-8 -*-
"""验证「更改快捷键」的核心链路

只测真正会出事的部分，不测外观：
  1. 按键事件 → 热键字符串 的翻译（含"只按修饰键"、"没带修饰键"这些边界）
  2. 泵线程能从一个热键切到另一个，并回报结果
  3. 目标热键被别的程序占用时，必须回滚到原热键（不能让人连热键都没了）
"""
import ctypes
import json
import os
import queue
import sys
import time
from ctypes import wintypes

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


class Ev:
    def __init__(self, keysym, state=0):
        self.keysym = keysym
        self.state = state


print("=== 1. 按键事件翻译 ===")
cases = [
    (Ev("t", 0x20000), "Alt+T", "Alt+T"),
    (Ev("t", 0x20004), "Ctrl+Alt+T", "Ctrl+Alt+T"),
    (Ev("F9", 0x20004), "Ctrl+Alt+F9", "Ctrl+Alt+F9"),
    (Ev("5", 0x4), "Ctrl+5", "Ctrl+5"),
    (Ev("T", 0x5), "Ctrl+Shift+T", "Ctrl+Shift+T"),
    (Ev("Shift_L", 0x1), None, "只按修饰键应继续等待"),
    (Ev("t", 0), None, "没带修饰键应拒绝（否则会抢走整个键盘）"),
    (Ev("Escape", 0x4), None, "不支持的键"),
    (Ev("F13", 0x4), None, "F13 超出支持范围"),
    (Ev("space", 0x4), None, "空格不在支持范围"),
]
for ev, want, why in cases:
    got = T.hotkey_from_event(ev)
    check("%-22s -> %-12r" % ("%s(0x%X)" % (ev.keysym, ev.state), got),
          got == want, why)

print("=== 2. 泵线程换热键 ===")
tmp_cfg = os.path.join(BASE, "测试", "_tmp_hotkey_config.json")
with open(tmp_cfg, "w", encoding="utf-8") as f:
    json.dump({"hotkey": "Ctrl+Alt+F10", "hotkey_auto_fallback": False}, f,
              ensure_ascii=False)
cfg = T.Config(tmp_cfg)
events = queue.Queue()
pump = T.MessagePump(cfg, events.put)
pump.start()
pump.ready.wait(3)


def wait_state(want_change=None, timeout=3.0):
    """取下一个 hotkey_state 事件（want_change: None=初始, True/False=更改结果）"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            evt = events.get(timeout=0.2)
        except queue.Empty:
            continue
        if evt.get("type") != "hotkey_state":
            continue
        if want_change is None and "change_ok" in evt:
            continue
        if want_change is not None and evt.get("change_ok") != want_change:
            continue
        return evt
    return None


st = wait_state()
check("初始热键注册", bool(st and st.get("ok")),
      "text=%r error=%r" % (st.get("text"), st.get("error")) if st else "没收到事件")
check("初始热键文本", bool(st and st.get("text") == "Ctrl+Alt+F10"),
      repr(st.get("text")) if st else "")

# 换成另一个
pump.request_hotkey_change("Ctrl+Alt+F11")
st2 = wait_state(want_change=True)
check("切换到 Ctrl+Alt+F11 成功", bool(st2), "没收到成功事件" if not st2 else "")
check("泵记录的热键已更新", pump.hotkey_text == "Ctrl+Alt+F11", pump.hotkey_text)

# 证明 F11 真的被注册了：本线程再注册同一个应该拿到 1409
parsed = T.parse_hotkey("Ctrl+Alt+F11")
mods, vk = parsed
got = T.user32.RegisterHotKey(None, 77, mods, vk)
err = ctypes.get_last_error()
check("新热键确实生效（本线程抢注被拒 1409）",
      (not got) and err == 1409, "got=%s err=%s" % (got, err))
if got:
    T.user32.UnregisterHotKey(None, 77)

# 场景：目标热键被别的程序占着
parsed12 = T.parse_hotkey("Ctrl+Alt+F12")
m12, v12 = parsed12
mine = T.user32.RegisterHotKey(None, 78, m12, v12)
check("模拟「别的程序占用 Ctrl+Alt+F12」", bool(mine),
      "错误码 %d" % ctypes.get_last_error())
if mine:
    pump.request_hotkey_change("Ctrl+Alt+F12")
    st3 = wait_state(want_change=False)
    check("占用时切换被正确拒绝", bool(st3),
          "没收到失败事件" if not st3 else "error=%r" % (st3.get("error"),))
    check("失败后回滚到 Ctrl+Alt+F11", pump.hotkey_text == "Ctrl+Alt+F11",
          pump.hotkey_text)
    check("失败后热键仍然可用（没被注销掉）", pump.hotkey_ok is True,
          str(pump.hotkey_ok))
    # 原热键仍被持有：再抢注一次应该还是 1409
    again = T.user32.RegisterHotKey(None, 79, *T.parse_hotkey("Ctrl+Alt+F11"))
    check("回滚后 Ctrl+Alt+F11 确实还注册着",
          (not again) and ctypes.get_last_error() == 1409,
          "got=%s err=%d" % (again, ctypes.get_last_error()))
    if again:
        T.user32.UnregisterHotKey(None, 79)
    T.user32.UnregisterHotKey(None, 78)

print("=== 3. 录制期间暂停热键（否则按键会被系统吞掉）===")
pump.set_hotkey_paused(True)
time.sleep(0.5)
probe = T.user32.RegisterHotKey(None, 80, *T.parse_hotkey("Ctrl+Alt+F11"))
check("暂停后热键确实被释放（本线程能抢注成功）", bool(probe),
      "" if probe else ("抢注反而失败，错误码 %d" % ctypes.get_last_error()))
if probe:
    T.user32.UnregisterHotKey(None, 80)

pump.set_hotkey_paused(False)
st4 = wait_state()
check("恢复后重新注册成功", bool(st4 and st4.get("ok")),
      repr(st4.get("error")) if st4 else "没收到事件")
probe2 = T.user32.RegisterHotKey(None, 81, *T.parse_hotkey("Ctrl+Alt+F11"))
check("恢复后热键又被本工具持有（抢注被拒 1409）",
      (not probe2) and ctypes.get_last_error() == 1409,
      "got=%s err=%d" % (probe2, ctypes.get_last_error()))
if probe2:
    T.user32.UnregisterHotKey(None, 81)

pump.stop()
pump.join(timeout=2)
check("泵线程已退出", not pump.is_alive())
os.remove(tmp_cfg)

print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)