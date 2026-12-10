# -*- coding: utf-8 -*-
"""配置回写测试：运行期间手工改的配置，不能被退出时的保存吞掉

场景：工具启动 → 用户手工编辑 config.json → 用户在面板上动了一下（触发保存）→ 退出
期望：手工改的内容保留，只有工具自己改的键被写入。
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.chdir(BASE)

import topmost as T

fails = []


def check(name, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  — " + detail) if detail else ""))
    if not ok:
        fails.append(name)


tmp = os.path.join(BASE, "测试", "_tmp_config.json")
if os.path.exists(tmp):
    os.remove(tmp)

print("=== 1. 初始配置 ===")
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"tray_icon": "A.png", "toast_ms": 1000, "_comment": "我的注释"}, f,
              ensure_ascii=False)
cfg = T.Config(tmp)
check("读取 tray_icon", cfg["tray_icon"] == "A.png", cfg["tray_icon"])
check("读取未知键(_comment)未丢失", cfg.extras.get("_comment") == "我的注释")

print("=== 2. 模拟运行期间用户手工改配置 ===")
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"tray_icon": "B.ico", "toast_ms": 1000, "_comment": "我的注释"}, f,
              ensure_ascii=False)

print("=== 3. 工具自己只改了一个键，然后保存 ===")
cfg["toast_ms"] = 2345
cfg.save()
with open(tmp, "r", encoding="utf-8") as f:
    after = json.load(f)
check("手工改的 tray_icon 被保留", after.get("tray_icon") == "B.ico", str(after.get("tray_icon")))
check("工具改的 toast_ms 已写入", after.get("toast_ms") == 2345, str(after.get("toast_ms")))
check("注释键仍在", after.get("_comment") == "我的注释")

print("=== 4. 工具改了同一个键时，以工具为准 ===")
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"tray_icon": "C.ico", "toast_ms": 1000}, f, ensure_ascii=False)
cfg2 = T.Config(tmp)
with open(tmp, "w", encoding="utf-8") as f:
    json.dump({"tray_icon": "D.ico", "toast_ms": 1000}, f, ensure_ascii=False)
cfg2["toast_ms"] = 4321
cfg2.save()
with open(tmp, "r", encoding="utf-8") as f:
    after2 = json.load(f)
check("未改的键以磁盘为准", after2.get("tray_icon") == "D.ico", str(after2.get("tray_icon")))
check("改过的键以内存为准", after2.get("toast_ms") == 4321, str(after2.get("toast_ms")))

os.remove(tmp)
print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)