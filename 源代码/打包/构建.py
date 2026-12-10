# -*- coding: utf-8 -*-
"""把 topmost.py 打包成可分发的单文件 exe

前置：安装 PyInstaller（只需一次）
    python -m pip install pyinstaller

用法：
    python 打包\构建.py

产物：
    小工具\\发布\\窗口置顶工具.exe     单文件，双击即用，目标机不需要 Python
    小工具\\发布\\图标.ico             放在 exe 旁边可替换（找不到就用内置的）
    小工具\\发布\\使用说明.txt         给使用者看的说明
    小工具\\打包\\窗口置顶工具_免安装版_win64.zip
"""
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(BASE, "打包")
RELEASE = os.path.join(BASE, "发布")
SRC = os.path.join(BASE, "topmost.py")
ICON = os.path.join(BASE, "图标.ico")
EXE_NAME = "窗口置顶工具"
INST_NAME = "窗口置顶工具_安装程序"
ZIP_NAME = "窗口置顶工具_免安装版_win64.zip"


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def step(msg):
    print()
    print("=" * 60)
    print(msg)
    print("=" * 60)


def main() -> int:
    # ---------- 0. 环境检查 ----------
    step("0. 检查 PyInstaller")
    rc = subprocess.run([sys.executable, "-c",
                         "import PyInstaller;print('PyInstaller', PyInstaller.__version__)"])
    if rc.returncode != 0:
        print("\nPyInstaller 不可用。请先执行：")
        print("    %s -m pip install pyinstaller" % sys.executable)
        print("或直接双击本目录下的 安装打包工具.bat")
        return 2
    for need in (SRC, ICON):
        if not os.path.isfile(need):
            print("缺少文件：%s" % need)
            return 2

    # ---------- 1. 打包前先过自检 ----------
    step("1. 打包前自检（避免把坏版本装进 exe）")
    rc = subprocess.run([sys.executable, SRC, "--selftest"])
    if rc.returncode != 0:
        print("\n[中止] 自检未通过，先修好再打包。")
        return 3
    print("[OK] 自检通过")

    # ---------- 2. PyInstaller ----------
    step("2. 打包（单文件 + 无控制台窗口）")
    dist_dir = os.path.join(BUILD, "dist")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--onefile",              # 单文件
        "--windowed",             # 不带黑框控制台
        "--name", EXE_NAME,
        "--icon", ICON,
        # 图标内置一份，用户把 exe 单独拷走时也能显示自定义图标
        "--add-data", "%s%s." % (ICON, os.pathsep),
        "--distpath", dist_dir,
        "--workpath", os.path.join(BUILD, "build"),
        "--specpath", BUILD,
        SRC,
    ]
    print(" ".join(cmd))
    rc = subprocess.run(cmd)
    if rc.returncode != 0:
        print("\n[中止] PyInstaller 失败，返回码 %d" % rc.returncode)
        return 4
    exe_src = os.path.join(dist_dir, EXE_NAME + ".exe")
    if not os.path.isfile(exe_src):
        print("\n[中止] 没找到 %s" % exe_src)
        return 5

    # ---------- 3. 组装发布目录 ----------
    step("3. 组装发布目录")
    exe_dst = os.path.join(RELEASE, EXE_NAME + ".exe")
    # 先确认目标没被占用：程序正在运行时 exe 是锁住的，
    # 若此时先 rmtree 再 copy 会留下一个残缺的发布目录
    if os.path.exists(exe_dst):
        try:
            with open(exe_dst, "ab"):
                pass
        except OSError:
            print("\n[中止] 发布目录里的 exe 正被占用，无法覆盖：")
            print("       %s" % exe_dst)
            print("       请先退出正在运行的程序（托盘右键 → 退出），再重新打包。")
            print("       （发布目录未做任何改动，仍是上一次的完整版本）")
            return 6
    if os.path.isdir(RELEASE):
        shutil.rmtree(RELEASE)
    os.makedirs(RELEASE, exist_ok=True)
    shutil.copy2(exe_src, exe_dst)
    shutil.copy2(ICON, os.path.join(RELEASE, "图标.ico"))
    readme = os.path.join(BUILD, "使用说明.txt")
    if os.path.isfile(readme):
        shutil.copy2(readme, os.path.join(RELEASE, "使用说明.txt"))
    else:
        print("[提醒] 没找到 使用说明.txt，跳过")
    for name in sorted(os.listdir(RELEASE)):
        p = os.path.join(RELEASE, name)
        print("  %-28s %8.1f KB" % (name, os.path.getsize(p) / 1024.0))

    # ---------- 4. 打 zip ----------
    step("4. 打便携版 zip（只含三个文件，仍是绿色版）")
    zip_path = os.path.join(BUILD, ZIP_NAME)
    if os.path.exists(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in sorted(os.listdir(RELEASE)):
            zf.write(os.path.join(RELEASE, name), name)
    print("  %s  %.1f MB" % (zip_path, os.path.getsize(zip_path) / 1048576.0))

    # ---------- 5. 打安装程序 ----------
    step("5. 打安装程序（把上面三个文件一起塞进去，用户只需一份）")
    inst_src = os.path.join(BUILD, "安装器.py")
    if not os.path.isfile(inst_src):
        print("[提醒] 没找到 安装器.py，跳过安装程序")
        installer_exe = ""
    else:
        # 打包前先在源码上跑一次逻辑自检
        rc = subprocess.run([sys.executable, inst_src, "--selftest"])
        if rc.returncode != 0:
            print("\n[中止] 安装器自检未通过")
            return 7
        print("[OK] 安装器逻辑自检通过")

        inst_dist = os.path.join(BUILD, "dist_inst")
        cmd = [
            sys.executable, "-m", "PyInstaller",
            "--noconfirm", "--clean",
            "--onefile", "--windowed",
            "--name", INST_NAME,
            "--icon", ICON,
            "--add-data", "%s%s." % (exe_dst, os.pathsep),
            "--add-data", "%s%s." % (ICON, os.pathsep),
        ]
        readme_abs = os.path.join(RELEASE, "使用说明.txt")
        if os.path.isfile(readme_abs):
            cmd += ["--add-data", "%s%s." % (readme_abs, os.pathsep)]
        cmd += [
            "--distpath", inst_dist,
            "--workpath", os.path.join(BUILD, "build_inst"),
            "--specpath", BUILD,
            inst_src,
        ]
        print(" ".join(cmd))
        rc = subprocess.run(cmd)
        if rc.returncode != 0:
            print("\n[中止] 安装程序打包失败，返回码 %d" % rc.returncode)
            return 8
        installer_exe = os.path.join(inst_dist, INST_NAME + ".exe")
        if not os.path.isfile(installer_exe):
            print("\n[中止] 没找到 %s" % installer_exe)
            return 9
        dst_inst = os.path.join(RELEASE, INST_NAME + ".exe")
        try:
            shutil.copy2(installer_exe, dst_inst)
        except PermissionError:
            dst_inst = os.path.join(BUILD, INST_NAME + ".exe")
            shutil.copy2(installer_exe, dst_inst)
            print("[提醒] 发布目录里的安装程序被占用，改放到 打包\\ 下")
        print("  %-28s %8.1f KB" % (os.path.basename(dst_inst),
                                    os.path.getsize(dst_inst) / 1024.0))

    # ---------- 6. 汇报 ----------
    step("6. 结果")
    print("exe   : %s" % exe_dst)
    print("        %.1f MB  sha256=%s" % (os.path.getsize(exe_dst) / 1048576.0,
                                        sha256_of(exe_dst)[:32]))
    print("zip   : %s" % zip_path)
    print("        %.1f MB  sha256=%s" % (os.path.getsize(zip_path) / 1048576.0,
                                        sha256_of(zip_path)[:32]))
    if installer_exe:
        p = os.path.join(RELEASE, INST_NAME + ".exe")
        if not os.path.isfile(p):
            p = installer_exe
        print("安装器: %s" % p)
        print("        %.1f MB  sha256=%s" % (os.path.getsize(p) / 1048576.0,
                                            sha256_of(p)[:32]))
    print()
    print("分发给别人：发「%s.exe」一个文件即可（运行后选目录、自动建桌面快捷方式）" % INST_NAME)
    print("想绿色使用：发 zip，解压到任意目录直接双击")
    return 0


if __name__ == "__main__":
    sys.exit(main())