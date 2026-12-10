# -*- coding: utf-8 -*-
"""文档一致性验证

两份面向用户的文档必须说法一致，否则会出现"README 说 A、随包说明说 B"的尴尬：
  README.md          —— GitHub 仓库首页
  打包/使用说明.txt   —— 随安装包发到用户安装目录里的纯文本说明

这里不做"读起来好不好"的主观判断，只锁硬事实：热键、系统要求、卸载方式、
不写注册表、以及文件体积数字与真实产物是否对得上。
"""
from __future__ import annotations

import io
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
README = os.path.join(BASE, "README.md")
USAGE = os.path.join(BASE, "打包", "使用说明.txt")
RELEASE_DIR = os.path.join(BASE, "发布")
ZIP_PATH = os.path.join(BASE, "打包", "窗口置顶工具_免安装版_win64.zip")

passed = []
failed = []


def check(name, cond, detail=""):
    if cond:
        passed.append(name)
        print("  [PASS] %s%s" % (name, ("  — " + str(detail)) if detail else ""))
    else:
        failed.append(name)
        print("  [FAIL] %s%s" % (name, ("  — " + str(detail)) if detail else ""))


def read(path):
    with io.open(path, "r", encoding="utf-8") as f:
        return f.read()


print("=== 0. 文件是否都在 ===")
check("README.md 存在", os.path.exists(README), README)
check("打包/使用说明.txt 存在", os.path.exists(USAGE), USAGE)
if not (os.path.exists(README) and os.path.exists(USAGE)):
    print("\n=== 结果：失败（文件缺失）===")
    sys.exit(1)

rd = read(README)
us = read(USAGE)

print("\n=== 1. 硬事实：两份文档口径一致 ===")
FACTS = [
    ("默认热键 Alt+T", "Alt+T"),
    ("Windows 10 / 11", "Windows 10 / 11"),
    ("64 位", "64 位"),
    ("不写注册表", "不写注册表"),
    ("config.json", "config.json"),
    ("卸载入口名", "卸载窗口置顶工具"),
    ("托盘右键退出", "退出"),
]
for label, needle in FACTS:
    ok = (needle in rd) and (needle in us)
    check("两边都提到「%s」" % label, ok,
          "README=%s / 说明=%s" % (needle in rd, needle in us))

print("\n=== 2. README 不该出现的东西 ===")
check("没有残留旧版本号 v1.0.0", "1.0.0" not in rd,
      "发现 1.0.0" if "1.0.0" in rd else "")
_pydir = os.path.dirname(sys.executable) or ""
check("没有泄漏本机 Python 安装路径",
      (not _pydir) or (_pydir.lower() not in rd.lower()),
      _pydir or "取不到，跳过")


def _desktop_leaf():
    """本机真实桌面目录名，用来检查 README 没有泄漏个人路径（不写死用户名）"""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)
        return os.path.basename(buf.value.rstrip("\\"))
    except Exception:
        return ""


_leaf = _desktop_leaf()
check("没有泄漏本机桌面目录名",
      (not _leaf) or (_leaf.lower() not in rd.lower()),
      ("本机桌面目录名 = %s" % _leaf) if _leaf else "取不到桌面路径，跳过")
check("没有残留的旧面板尺寸 760x560", "760x560" not in rd)

print("\n=== 3. README 里的体积数字与真实产物对得上 ===")


def mb(path):
    return os.path.getsize(path) / 1048576.0


inst = os.path.join(RELEASE_DIR, "窗口置顶工具_安装程序.exe")
if os.path.exists(inst):
    real = "%.2f" % mb(inst)
    check("安装程序体积写在 README 里", real in rd,
          "真实 %.2f MB，README 中%s" % (mb(inst), "一致" if real in rd else "对不上"))
else:
    check("安装程序产物存在（否则无法核对体积）", False, inst)

if os.path.exists(ZIP_PATH):
    real = "%.2f" % mb(ZIP_PATH)
    check("绿色版 zip 体积写在 README 里", real in rd,
          "真实 %.2f MB，README 中%s" % (mb(ZIP_PATH), "一致" if real in rd else "对不上"))
else:
    check("绿色版 zip 存在", False, ZIP_PATH)

print("\n=== 4. README 必须能独立回答「我要不要下」的问题 ===")
for must in ("## 下载", "## 系统要求", "## 安装", "## 卸载", "## 已知限制",
             "## 常见问题", "## 隐私", "## 许可证"):
    check("有「%s」章节" % must.replace("#", "").strip(), must in rd)

print("\n=== 5. README 里写的验证脚本数量与测试目录实际数量一致 ===")
_test_dir = os.path.join(BASE, "测试")
_real_n = len([x for x in os.listdir(_test_dir) if x.endswith(".py")])
_m = re.search(r"(\d+)\s*个验证脚本", rd)
check("README 标了验证脚本数量", bool(_m), _m.group(0) if _m else "没找到")
if _m:
    check("数量与实际一致", int(_m.group(1)) == _real_n,
          "README 写 %s 个，实际 %d 个" % (_m.group(1), _real_n))

print("\n=== 6. 使用说明.txt 保持纯文本形态（不能混进 Markdown）===")
check("没有 Markdown 标题符号", not re.search(r"(?m)^#{1,6}\s", us))
check("没有 Markdown 表格", "|---" not in us)
check("用了【】分节（面向普通用户）", us.count("【") >= 5, "%d 个分节" % us.count("【"))
check("行宽不大爆炸（有的编辑器会不换行）",
      max(len(l) for l in us.splitlines()) <= 120,
      "最长 %d 字符" % max(len(l) for l in us.splitlines()))

print("\n=== 结果：%s ===" % ("全部通过" if not failed else "失败 %s" % failed))
print("  PASS=%d  FAIL=%d" % (len(passed), len(failed)))
sys.exit(0 if not failed else 1)