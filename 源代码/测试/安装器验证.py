# -*- coding: utf-8 -*-
"""验证安装器逻辑：复制文件 / 建快捷方式 / 记录安装位置 / 卸载

完全不碰真实桌面和开始菜单——目标是临时目录，"桌面""开始菜单"也用临时目录模拟。
"""
import importlib.util
import json
import os
import shutil
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(os.path.dirname(BASE), ".pytmp", "inst_test")
if os.path.isdir(WORK):
    shutil.rmtree(WORK, ignore_errors=True)
os.makedirs(WORK, exist_ok=True)

# 状态目录也用临时的，绝不写用户的 %LOCALAPPDATA%
os.environ["TOPMOST_STATE_DIR"] = os.path.join(WORK, "state")

spec = importlib.util.spec_from_file_location("installer", os.path.join(BASE, "打包", "安装器.py"))
INS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(INS)

SRC = os.path.join(BASE, "发布")
TARGET = os.path.join(WORK, "Programs", "窗口置顶工具")
DESK = os.path.join(WORK, "桌面")
MENU = os.path.join(WORK, "开始菜单")
for d in (DESK, MENU):
    os.makedirs(d, exist_ok=True)

fails = []


def check(name, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, ("  — " + detail) if detail else ""))
    if not ok:
        fails.append(name)


print("=== 0. 前置：安装包里该有什么 ===")
files = INS.payload_files(SRC)
names = [n for _p, n in files]
check("安装包内含 exe+图标+说明", names == ["窗口置顶工具.exe", "图标.ico", "使用说明.txt"], str(names))
for name in names:
    p = os.path.join(SRC, name)
    if os.path.isfile(p):
        check("%s 存在且非空" % name, os.path.getsize(p) > 1000,
              "%.1f KB" % (os.path.getsize(p) / 1024))
    else:
        check("%s 存在" % name, False, "缺文件")

print("=== 1. 安装到选定目录 ===")
ok, msg = INS.install(TARGET, True, True, src_dir=SRC, desk_dir=DESK, menu_dir=MENU)
print("     " + msg)
check("安装返回成功", ok, msg)
for name in names:
    dst = os.path.join(TARGET, name)
    check("已复制 %s" % name, os.path.isfile(dst))
    if os.path.isfile(dst):
        check("  %s 大小与源一致" % name,
              os.path.getsize(dst) == os.path.getsize(os.path.join(SRC, name)),
              "%d vs %d" % (os.path.getsize(dst), os.path.getsize(os.path.join(SRC, name))))

print("=== 2. 快捷方式 ===")
desk_lnk = os.path.join(DESK, INS.APP_TITLE + ".lnk")
menu_lnk = os.path.join(MENU, INS.APP_TITLE + ".lnk")
check("桌面快捷方式已创建", os.path.isfile(desk_lnk),
      "%.1f KB" % (os.path.getsize(desk_lnk) / 1024) if os.path.isfile(desk_lnk) else "不存在")
check("开始菜单快捷方式已创建", os.path.isfile(menu_lnk))
want = os.path.join(TARGET, INS.EXE_NAME)
got = INS.read_shortcut_target(desk_lnk) if os.path.isfile(desk_lnk) else ""
check("快捷方式指向安装目录里的 exe", os.path.normcase(got) == os.path.normcase(want),
      "指向=%s" % got)
check("桌面目录里只有快捷方式（没有程序文件）",
      [f for f in os.listdir(DESK)] == [INS.APP_TITLE + ".lnk"],
      str(os.listdir(DESK)))

print("=== 2b. 安装目录里的卸载入口 ===")
vbs = os.path.join(TARGET, INS.UNINSTALL_NAME + ".vbs")
check("存在「卸载窗口置顶工具.vbs」", os.path.isfile(vbs))
if os.path.isfile(vbs):
    with open(vbs, "rb") as f:
        raw = f.read()
    check("编码为 UTF-16 LE + BOM（WSH 才不会把中文当 ANSI）",
          raw[:2] == b"\xff\xfe")
    text = raw[2:].decode("utf-16-le", "replace")
    check("调用了 --uninstall", "--uninstall" in text)
    check("用脚本自身位置定位 exe（不依赖当前目录）",
          "ScriptFullName" in text and INS.EXE_NAME in text)
    print("     内容：")
    for line in text.splitlines():
        print("       " + line)

print("=== 3. 安装记录 ===")
state = INS.read_state()
check("状态文件已写入", os.path.isfile(INS.state_file()), INS.state_file())
check("记录了安装目录", os.path.normcase(state.get("target", "")) == os.path.normcase(TARGET),
      str(state.get("target")))
check("记录了快捷方式清单", len(state.get("shortcuts") or []) == 2,
      str(state.get("shortcuts")))
check("能识别已安装", INS.is_installed_at(TARGET))

print("=== 4. 重复安装（覆盖升级）不应出错 ===")
ok2, msg2 = INS.install(TARGET, True, True, src_dir=SRC, desk_dir=DESK, menu_dir=MENU)
check("覆盖安装成功", ok2, msg2)
check("覆盖后文件仍在", os.path.isfile(os.path.join(TARGET, INS.EXE_NAME)))

print("=== 4b. 可选：在安装目录里留一份安装程序 ===")
ok_keep, msg_keep = INS.install(
    TARGET, True, True, src_dir=SRC, desk_dir=DESK, menu_dir=MENU,
    keep_installer=True, self_exe=os.path.join(BASE, "打包", "安装器.py"),
)
check("带保留副本的安装成功", ok_keep, msg_keep)
check("安装程序副本已放进安装目录",
      os.path.isfile(os.path.join(TARGET, "安装器.py")),
      str(sorted(os.listdir(TARGET))))

print("=== 5. 卸载（保留配置）===")
cfg_path = os.path.join(TARGET, "config.json")
with open(cfg_path, "w", encoding="utf-8") as f:
    json.dump({"hotkey": "Ctrl+Alt+K"}, f, ensure_ascii=False)
ok3, msg3 = INS.uninstall(TARGET, desk_dir=DESK, menu_dir=MENU, keep_config=True)
print("     " + msg3)
check("卸载返回成功", ok3, msg3)
check("exe 已删除", not os.path.isfile(os.path.join(TARGET, INS.EXE_NAME)))
check("桌面快捷方式已删除", not os.path.isfile(desk_lnk))
check("开始菜单快捷方式已删除", not os.path.isfile(menu_lnk))
check("配置文件按选择保留", os.path.isfile(cfg_path))
if os.path.isfile(cfg_path):
    with open(cfg_path, "r", encoding="utf-8") as f:
        check("保留的配置内容正确", json.load(f).get("hotkey") == "Ctrl+Alt+K")

print("=== 6. 再装一次，然后彻底卸载（连配置一起删）===")
ok4, msg4 = INS.install(TARGET, True, True, src_dir=SRC, desk_dir=DESK, menu_dir=MENU)
check("二次安装成功", ok4, msg4)
ok5, msg5 = INS.uninstall(TARGET, desk_dir=DESK, menu_dir=MENU, keep_config=False)
print("     " + msg5)
check("彻底卸载成功", ok5, msg5)
check("安装目录已移除", not os.path.isdir(TARGET))
check("桌面目录已清空",
      [f for f in os.listdir(DESK) if f.endswith(".lnk")] == [], str(os.listdir(DESK)))
check("安装记录已清除", not os.path.isfile(INS.state_file()))

print("=== 7. 安装程序窗口尺寸（2026-12 上调后不该再偏小）===")
import subprocess as _sp
_r = _sp.run([sys.executable, os.path.join(BASE, "打包", "安装器.py"), "--uicheck"],
             capture_output=True, timeout=90)
_out = (_r.stdout or b"").decode("utf-8", "replace")
print("     " + _out.strip())
import re as _re
_m = _re.search(r"安装程序窗口: (\d+)x(\d+)", _out)
check("能测到窗口尺寸", bool(_m), _out.strip()[:120])
if _m:
    _w, _h = int(_m.group(1)), int(_m.group(2))
    check("安装程序窗口宽度 >= 800（原来约 470）", _w >= 800, str(_w))
    check("安装程序窗口高度 >= 420（原来约 300）", _h >= 420, str(_h))

print("=== 8. 卸载一个没装过的位置 ===")
ok6, msg6 = INS.uninstall(os.path.join(WORK, "不存在的目录"), desk_dir=DESK, menu_dir=MENU)
check("不报错", ok6, msg6)

shutil.rmtree(WORK, ignore_errors=True)
print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)