# -*- coding: utf-8 -*-
"""验证卸载路径（不写注册表：删文件 + 删快捷方式）

三部分：
  1. 快捷方式路径计算是否正确（桌面可能被 OneDrive 重定向）
  2. 后台清理脚本内容是否正确、能否用 GBK 写盘（cmd 解析中文路径的要求）
  3. `--uninstall` 的入口是否真的接上了 —— 源码运行时必须安全地拒绝执行
"""
import os
import subprocess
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


print("=== 1. 快捷方式路径 ===")
paths = T.shortcut_paths()
check("返回两个位置", len(paths) == 2, str(len(paths)))
for p in paths:
    check("以 .lnk 结尾: %s" % os.path.basename(p), p.lower().endswith(".lnk"))
check("文件名是「窗口置顶工具.lnk」",
      all(os.path.basename(p) == T.APP_NAME + ".lnk" for p in paths), str(paths))
desk = T.shell_folder(T.CSIDL_DESKTOPDIRECTORY)
check("能取到桌面目录（含 OneDrive 重定向）", bool(desk) and os.path.isdir(desk), desk)
menu = T.shell_folder(T.CSIDL_PROGRAMS)
check("能取到开始菜单目录", bool(menu) and os.path.isdir(menu), menu)
check("桌面路径与系统一致", os.path.normcase(paths[0]) ==
      os.path.normcase(os.path.join(desk, T.APP_NAME + ".lnk")), paths[0])

print("=== 2. 后台清理脚本 ===")
BAT_DIR = r"D:\工具 测试\窗口置顶工具"          # 故意带空格和中文
bat = T.build_cleanup_bat(BAT_DIR, False, "窗口置顶工具.exe")
print("     内容:")
for line in bat.splitlines():
    print("       " + line)
check("等待进程退出再删", "ping -n 4" in bat)
check("先结束进程", 'taskkill /f /im "窗口置顶工具.exe"' in bat)
check("删除安装目录", 'rd /s /q "%s"' % BAT_DIR in bat)
check("最后删除自身", 'del "%~f0"' in bat)
check("不保留配置时不还原 config.json", "config.json" not in bat)
check("用 CRLF 换行", bat.count("\r\n") >= 5)
try:
    encoded = bat.encode("gbk")
    check("能用 GBK 编码（cmd 才不会解析错中文路径）", len(encoded) > 0,
          "%d 字节" % len(encoded))
except UnicodeEncodeError as exc:
    check("能用 GBK 编码", False, str(exc))

bat_keep = T.build_cleanup_bat(BAT_DIR, True, "窗口置顶工具.exe")
check("保留配置时重建目录", 'mkdir "%s"' % BAT_DIR in bat_keep)
check("保留配置时还原 config.json", "config.json" in bat_keep)
check("保留配置时用备份文件", "_topmost_cfg.json" in bat_keep)

print("=== 3. --uninstall 入口接线 ===")
r = subprocess.run([sys.executable, "topmost.py", "--uninstall"],
                   capture_output=True, timeout=60)
out = (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")
check("源码运行时不删任何东西（返回码 2）", r.returncode == 2,
      "返回码=%d" % r.returncode)
check("给出明确提示", "只对打包后的 exe 有效" in out, out.strip()[:120])

print("=== 4. 确认没有写注册表的代码 ===")
src = open(os.path.join(BASE, "topmost.py"), "r", encoding="utf-8").read()
check("主程序不引用 winreg", "winreg" not in src)
check("主程序不引用 winreg（大写）", "WinReg" not in src)
inst = open(os.path.join(BASE, "打包", "安装器.py"), "r", encoding="utf-8").read()
check("安装器不引用 winreg", "winreg" not in inst)

print()
print("=== 结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
sys.exit(0 if not fails else 1)