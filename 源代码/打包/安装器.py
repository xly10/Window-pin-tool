# -*- coding: utf-8 -*-
"""窗口置顶工具 安装程序

做三件事：
  1. 把程序文件复制到用户选定的目录（默认 %LOCALAPPDATA%\\Programs\\窗口置顶工具）
  2. 在桌面 / 开始菜单创建快捷方式
  3. 记录安装位置，再次运行时能识别「已安装」并提供卸载

设计上把「安装/卸载」写成纯函数，不依赖 GUI，这样能在沙箱里被测试直接调用验证。
"""
import base64
import json
import os
import shutil
import subprocess
import sys

APP_TITLE = "窗口置顶工具"
APP_ID = "TopmostLittleTool"
EXE_NAME = "窗口置顶工具.exe"
ICON_NAME = "图标.ico"
README_NAME = "使用说明.txt"
UNINSTALL_NAME = "卸载窗口置顶工具"
FONT = "Microsoft YaHei UI"

CREATE_NO_WINDOW = 0x08000000
CSIDL_DESKTOPDIRECTORY = 0x00010
CSIDL_PROGRAMS = 0x00002


# ---------------------------------------------------------------- 路径工具
def payload_dir() -> str:
    """安装包内文件所在目录

    打包后是解包目录（_MEIPASS）；直接跑脚本时优先找同级的 发布\\ 目录。
    """
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (os.path.join(os.path.dirname(here), "发布"), here):
        if os.path.isfile(os.path.join(cand, EXE_NAME)):
            return cand
    return here


def _work_tmp() -> str:
    """找一个真的能建子目录的临时位置

    注意：这里刻意不用 tempfile.mkdtemp()——它建出的目录在某些受限环境下
    后续无法写入，而 os.makedirs 建的目录没问题。
    """
    import tempfile
    import uuid
    cands = [os.environ.get("TOPMOST_TEST_TMP"), tempfile.gettempdir(), os.getcwd()]
    last = None
    for cand in cands:
        if not cand or not os.path.isdir(cand):
            continue
        d = os.path.join(cand, "instchk_" + uuid.uuid4().hex[:8])
        try:
            os.makedirs(d, exist_ok=True)
            os.makedirs(os.path.join(d, "probe"), exist_ok=True)
            os.rmdir(os.path.join(d, "probe"))
            return d
        except Exception as exc:
            last = exc
            continue
    raise RuntimeError("找不到可写的临时目录：%s" % last)


def default_target() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Programs", APP_TITLE)


def appdata_state_dir() -> str:
    # 环境变量可覆盖，仅用于自动化测试（真实使用不设它）
    override = os.environ.get("TOPMOST_STATE_DIR")
    if override:
        return override
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_ID)


def state_file() -> str:
    return os.path.join(appdata_state_dir(), "install.json")


def read_state() -> dict:
    try:
        with open(state_file(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_state(data: dict) -> None:
    try:
        os.makedirs(appdata_state_dir(), exist_ok=True)
        with open(state_file(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        print("[state] 写入失败: %s" % exc)


def clear_state() -> None:
    try:
        if os.path.isfile(state_file()):
            os.remove(state_file())
    except Exception:
        pass


def known_folder(csidl: int) -> str:
    """用 SHGetFolderPathW 取系统文件夹——这样桌面被 OneDrive 重定向也能找对"""
    import ctypes
    from ctypes import wintypes
    buf = ctypes.create_unicode_buffer(260)
    try:
        ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf)
        return buf.value
    except Exception:
        return ""


def desktop_dir() -> str:
    return known_folder(CSIDL_DESKTOPDIRECTORY) or os.path.join(os.path.expanduser("~"), "Desktop")


def startmenu_dir() -> str:
    base = known_folder(CSIDL_PROGRAMS)
    if not base:
        base = os.path.join(
            os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"
        )
    return base


# ---------------------------------------------------------------- 快捷方式
def _ps_quote(text: str) -> str:
    """PowerShell 单引号字符串转义：' 要写成 ''"""
    return "'" + str(text).replace("'", "''") + "'"


def create_shortcut(lnk_path: str, target: str, workdir: str, icon: str, desc: str = "") -> bool:
    """用 WScript.Shell 的 CreateShortcut 建 .lnk

    用 -EncodedCommand 传脚本：编码为 UTF-16LE + base64，
    这样中文路径不会因为控制台代码页而乱码，也不需要落临时文件。
    """
    script = (
        "$ws = New-Object -ComObject WScript.Shell\r\n"
        "$s = $ws.CreateShortcut(%s)\r\n"
        "$s.TargetPath = %s\r\n"
        "$s.WorkingDirectory = %s\r\n"
        "$s.IconLocation = %s\r\n"
        "$s.Description = %s\r\n"
        "$s.Save()\r\n"
    ) % (
        _ps_quote(lnk_path), _ps_quote(target), _ps_quote(workdir),
        _ps_quote(icon or target), _ps_quote(desc or APP_TITLE),
    )
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
            creationflags=CREATE_NO_WINDOW, capture_output=True, timeout=60,
        )
    except Exception as exc:
        print("[shortcut] 调用 powershell 失败: %s" % exc)
        return False
    if proc.returncode != 0:
        print("[shortcut] 失败: %s" % (proc.stderr or b"").decode("utf-8", "replace")[:300])
        return False
    return os.path.isfile(lnk_path)


def read_shortcut_target(lnk_path: str) -> str:
    """读回快捷方式指向的目标（测试与自检用）"""
    script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\r\n"
        "$ws = New-Object -ComObject WScript.Shell\r\n"
        "$s = $ws.CreateShortcut(%s)\r\n"
        "Write-Output $s.TargetPath\r\n"
    ) % _ps_quote(lnk_path)
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
            creationflags=CREATE_NO_WINDOW, capture_output=True, timeout=60,
        )
        return proc.stdout.decode("utf-8", "replace").strip()
    except Exception:
        return ""


# ---------------------------------------------------------------- 安装/卸载
def payload_files(src_dir=None):
    src = src_dir or payload_dir()
    out = []
    for name in (EXE_NAME, ICON_NAME, README_NAME):
        p = os.path.join(src, name)
        if os.path.isfile(p):
            out.append((p, name))
    return out


def is_installed_at(target_dir: str) -> bool:
    return os.path.isfile(os.path.join(target_dir, EXE_NAME))


def write_uninstall_launcher(target_dir: str) -> str:
    """在安装目录里放一个「卸载窗口置顶工具.vbs」

    双击它就调用 窗口置顶工具.exe --uninstall。用 VBS 是为了不额外占体积
    （真正的卸载逻辑在 exe 里，只有一份）。
    注意：必须 UTF-16 LE + BOM，否则 WSH 会把中文当 ANSI 解析而报错。
    """
    # VBS 里用脚本自身所在目录定位 exe，不依赖"当前工作目录"
    content = (
        "' 卸载 %s\r\n"
        "' 双击本文件即可卸载；它会调用程序自带的卸载功能。\r\n"
        "' 本工具不写注册表，卸载就是删掉这些文件，不留痕迹。\r\n"
        "Option Explicit\r\n"
        "Dim sh, fso, base\r\n"
        "Set sh  = CreateObject(\"WScript.Shell\")\r\n"
        "Set fso = CreateObject(\"Scripting.FileSystemObject\")\r\n"
        "base = fso.GetParentFolderName(WScript.ScriptFullName)\r\n"
        "sh.CurrentDirectory = base\r\n"
        "sh.Run \"\"\"\" & base & \"\\%s\" & \"\"\"\" & \" --uninstall\", 1, False\r\n"
        "Set fso = Nothing\r\n"
        "Set sh  = Nothing\r\n"
    ) % (APP_TITLE, EXE_NAME)
    path = os.path.join(target_dir, UNINSTALL_NAME + ".vbs")
    with open(path, "wb") as f:
        f.write(b"\xff\xfe" + content.encode("utf-16-le"))
    return path


def install(target_dir, want_desktop=True, want_startmenu=True,
            src_dir=None, desk_dir=None, menu_dir=None, log=print,
            keep_installer=False, self_exe=None):
    """复制文件 + 建快捷方式，返回 (成功, 说明)"""
    try:
        target_dir = os.path.abspath(target_dir)
        files = payload_files(src_dir)
        if not any(n == EXE_NAME for _p, n in files):
            return False, "安装包里找不到 %s" % EXE_NAME
        os.makedirs(target_dir, exist_ok=True)

        # 1) 复制文件
        copied = []
        for src_path, name in files:
            dst = os.path.join(target_dir, name)
            if os.path.abspath(src_path) == os.path.abspath(dst):
                copied.append(name)
                continue
            shutil.copy2(src_path, dst)
            copied.append(name)
        log("已复制: %s" % "、".join(copied))

        exe_path = os.path.join(target_dir, EXE_NAME)
        icon_path = os.path.join(target_dir, ICON_NAME)
        icon = icon_path if os.path.isfile(icon_path) else exe_path

        # 2) 卸载入口：放在安装目录里，双击即可（不写注册表，所以靠这个文件）
        try:
            launcher = write_uninstall_launcher(target_dir)
            log("卸载入口: %s" % os.path.basename(launcher))
        except Exception as exc:
            log("卸载入口创建失败（不影响使用）：%s" % exc)

        # 2b) 可选：把安装程序本身也留一份，方便以后重装/卸载
        if keep_installer:
            me = self_exe or (sys.executable if getattr(sys, "frozen", False) else "")
            if me and os.path.isfile(me):
                try:
                    shutil.copy2(me, os.path.join(target_dir, os.path.basename(me)))
                    log("已保留安装程序副本: %s" % os.path.basename(me))
                except OSError as exc:
                    log("安装程序副本复制失败：%s" % exc)
            else:
                log("当前不是打包运行，跳过安装程序副本")

        # 3) 快捷方式
        made = []
        if want_desktop:
            d = desk_dir or desktop_dir()
            if os.path.isdir(d):
                lnk = os.path.join(d, APP_TITLE + ".lnk")
                if create_shortcut(lnk, exe_path, target_dir, icon):
                    made.append(lnk)
                else:
                    log("桌面快捷方式创建失败（文件已安装，可手动建）")
            else:
                log("没找到桌面目录：%s" % d)
        if want_startmenu:
            m = menu_dir or startmenu_dir()
            if m and os.path.isdir(m):
                lnk = os.path.join(m, APP_TITLE + ".lnk")
                if create_shortcut(lnk, exe_path, target_dir, icon):
                    made.append(lnk)
            else:
                log("没找到开始菜单目录：%s" % m)

        # 3) 记录安装信息
        state = read_state()
        state.update({
            "target": target_dir,
            "exe": exe_path,
            "shortcuts": made,
            "desktop": bool(want_desktop),
            "startmenu": bool(want_startmenu),
        })
        write_state(state)
        return True, "已安装到 %s（快捷方式 %d 个）" % (target_dir, len(made))
    except Exception as exc:
        return False, "安装失败：%s" % exc


def uninstall(target_dir=None, desk_dir=None, menu_dir=None, keep_config=False, log=print):
    """删除快捷方式与安装目录，返回 (成功, 说明)"""
    try:
        state = read_state()
        target_dir = os.path.abspath(target_dir or state.get("target") or default_target())

        removed = []
        # 快捷方式：既按记录删，也按标准位置探测一遍
        candidates = list(state.get("shortcuts") or [])
        d = desk_dir or desktop_dir()
        m = menu_dir or startmenu_dir()
        for base in (d, m):
            if base:
                candidates.append(os.path.join(base, APP_TITLE + ".lnk"))
        for lnk in set(candidates):
            if lnk and os.path.isfile(lnk):
                try:
                    os.remove(lnk)
                    removed.append(lnk)
                except Exception as exc:
                    log("删除快捷方式失败 %s: %s" % (lnk, exc))

        # 安装目录
        if os.path.isdir(target_dir):
            keep = os.path.join(target_dir, "config.json")
            keep_data = None
            if keep_config and os.path.isfile(keep):
                with open(keep, "rb") as f:
                    keep_data = f.read()
            shutil.rmtree(target_dir, ignore_errors=True)
            if keep_data is not None:
                os.makedirs(target_dir, exist_ok=True)
                with open(keep, "wb") as f:
                    f.write(keep_data)
                log("已删除程序文件，保留 config.json")

        if not keep_config:
            clear_state()
        return True, "已删除：%d 个快捷方式 + 程序目录 %s" % (len(removed), target_dir)
    except Exception as exc:
        return False, "卸载失败：%s" % exc


# ---------------------------------------------------------------- GUI
def main() -> int:
    # DPI 感知必须在创建任何窗口之前声明，否则 150% 缩放下窗口会被系统整体拉伸、发虚
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("%s 安装程序" % APP_TITLE)
    root.resizable(False, False)
    # 让 Tk 按真实 DPI 渲染字体（否则点数字号会按 96 DPI 换算，显得偏小）
    try:
        import ctypes
        _dpi = ctypes.windll.user32.GetDpiForSystem() or 96
        root.tk.call("tk", "scaling", _dpi / 72.0)
    except Exception:
        pass

    style = ttk.Style(root)
    try:
        style.theme_use("vista")
    except Exception:
        pass
    style.configure("TButton", font=(FONT, 11))
    style.configure("TCheckbutton", font=(FONT, 11))

    pad = {"padx": 18, "pady": 6}
    tk.Label(root, text="安装 %s" % APP_TITLE, font=(FONT, 19, "bold")).pack(
        anchor="w", padx=22, pady=(20, 4))
    tk.Label(
        root,
        text="程序文件会复制到你指定的目录；桌面上只留一个快捷方式。",
        font=(FONT, 11), fg="#555",
    ).pack(anchor="w", padx=22, pady=(0, 16))

    row = tk.Frame(root)
    row.pack(fill="x", padx=22)
    tk.Label(row, text="安装到", font=(FONT, 11)).pack(side="left")
    var_dir = tk.StringVar(value=default_target())
    entry = ttk.Entry(row, textvariable=var_dir, width=50, font=(FONT, 11))
    entry.pack(side="left", padx=(8, 6))

    def browse():
        d = filedialog.askdirectory(title="选择安装目录", initialdir=os.path.dirname(var_dir.get()))
        if d:
            var_dir.set(os.path.join(d, APP_TITLE) if not d.rstrip("\\/").endswith(APP_TITLE) else d)

    ttk.Button(row, text="浏览…", width=8, command=browse).pack(side="left")

    var_desk = tk.BooleanVar(value=True)
    var_menu = tk.BooleanVar(value=True)
    var_run = tk.BooleanVar(value=True)
    var_keepinst = tk.BooleanVar(value=False)
    opts = tk.Frame(root)
    opts.pack(anchor="w", padx=22, pady=(14, 2))
    ttk.Checkbutton(opts, text="创建桌面快捷方式", variable=var_desk).pack(anchor="w")
    ttk.Checkbutton(opts, text="添加到开始菜单", variable=var_menu).pack(anchor="w")
    ttk.Checkbutton(opts, text="安装完成后立即启动", variable=var_run).pack(anchor="w")
    ttk.Checkbutton(
        opts, variable=var_keepinst,
        text="在安装目录里也放一份安装程序（方便以后重装/卸载，约 +21 MB）",
    ).pack(anchor="w")

    tk.Label(
        root,
        text="说明：本工具不写注册表。安装完成后，安装目录里会有一个"
             "「卸载窗口置顶工具」，双击它就能卸载。",
        font=(FONT, 11), fg="#666", wraplength=600, justify="left",
    ).pack(anchor="w", padx=22, pady=(10, 0))

    status = tk.Label(root, text="", font=(FONT, 11), fg="#1a5fb4",
                      wraplength=600, justify="left", anchor="w")
    status.pack(fill="x", padx=22, pady=(12, 6))

    btns = tk.Frame(root)
    btns.pack(fill="x", padx=22, pady=(8, 20))

    def log(msg):
        status.config(text=msg)
        root.update_idletasks()

    def do_install():
        target = var_dir.get().strip()
        if not target:
            messagebox.showwarning(APP_TITLE, "请先指定安装目录")
            return
        if is_installed_at(target) and not messagebox.askyesno(
                APP_TITLE, "该目录已经装过了，要覆盖安装吗？"):
            return
        close_app_at(target)
        ok, msg = install(target, bool(var_desk.get()), bool(var_menu.get()),
                          log=log, keep_installer=bool(var_keepinst.get()))
        if ok:
            log(msg)
            messagebox.showinfo(
                APP_TITLE,
                msg + "\n\n以后从桌面快捷方式启动即可。\n"
                      "要卸载：双击安装目录里的「卸载窗口置顶工具」，\n"
                      "或者再运行一次本安装程序点「卸载」。",
            )
            if var_run.get():
                try:
                    subprocess.Popen([os.path.join(target, EXE_NAME)],
                                     cwd=target, close_fds=True)
                except Exception as exc:
                    log("启动失败：%s" % exc)
            root.destroy()
        else:
            status.config(text=msg, fg="#c0392b")
            messagebox.showerror(APP_TITLE, msg)

    def do_uninstall():
        state = read_state()
        target = var_dir.get().strip() or state.get("target") or ""
        if not target:
            messagebox.showwarning(APP_TITLE, "没有找到已安装的位置")
            return
        if not messagebox.askyesno(APP_TITLE, "确定要卸载吗？\n将删除：\n  %s\n以及桌面/开始菜单快捷方式" % target):
            return
        keep = messagebox.askyesno(APP_TITLE, "要保留配置文件 config.json 吗？\n（保留的话下次安装还是你熟悉的设置）")
        close_app_at(target)
        ok, msg = uninstall(target, keep_config=keep, log=log)
        status.config(text=msg, fg="#1a5fb4" if ok else "#c0392b")
        messagebox.showinfo(APP_TITLE, msg) if ok else messagebox.showerror(APP_TITLE, msg)

    ttk.Button(btns, text="安装", width=12, command=do_install).pack(side="left")
    ttk.Button(btns, text="卸载", width=12, command=do_uninstall).pack(side="left", padx=(10, 0))
    ttk.Button(btns, text="关闭", width=12, command=root.destroy).pack(side="right")

    # 已安装则预填路径
    state = read_state()
    if state.get("target") and is_installed_at(state["target"]):
        var_dir.set(state["target"])
        status.config(text="检测到已安装：%s\n可以「卸载」，或直接「安装」覆盖升级。" % state["target"])

    root.update_idletasks()
    w, h = max(820, root.winfo_reqwidth()), max(460, root.winfo_reqheight())
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 3)))

    if "--uicheck" in sys.argv:      # 只量尺寸，供测试核对窗口不再偏小
        root.update_idletasks()
        print("安装程序窗口: %dx%d（屏幕 %dx%d）"
              % (root.winfo_width(), root.winfo_height(), sw, sh))
        root.destroy()
        return 0

    root.mainloop()
    return 0


def close_app_at(target_dir):
    """安装/卸载前，先把目标目录里正在运行的实例请出去"""
    exe = os.path.join(target_dir, EXE_NAME)
    try:
        out = subprocess.run(
            ["taskkill", "/IM", EXE_NAME, "/F", "/FI", "STATUS eq RUNNING"],
            creationflags=CREATE_NO_WINDOW, capture_output=True, timeout=20,
        )
        _ = out
    except Exception:
        pass


def selfcheck() -> int:
    """打包自检：确认随包携带的 payload 能取到，并完成一次安装/卸载

    全部在临时目录里做，不碰真实桌面、开始菜单和用户配置。
    """
    import tempfile

    out = sys.stdout
    if out is None:                      # --windowed 打包后 stdout 是 None
        class _Sink:
            def write(self, *_a):
                pass

            def flush(self):
                pass
        out = _Sink()

    def say(msg):
        _ = out.write(msg + "\n")

    fails = []

    def ok(name, cond, detail=""):
        say("  [%s] %s%s" % ("PASS" if cond else "FAIL", name,
                             ("  — " + detail) if detail else ""))
        if not cond:
            fails.append(name)

    say("=== 安装器自检 ===")
    say("  payload 目录: %s" % payload_dir())
    files = payload_files()
    names = [n for _p, n in files]
    ok("随包携带 3 个文件", names == [EXE_NAME, ICON_NAME, README_NAME], str(names))
    for p, n in files:
        ok("%s 可读且非空" % n, os.path.getsize(p) > 1000,
           "%.1f KB" % (os.path.getsize(p) / 1024.0))

    tmp = _work_tmp()
    old_state = os.environ.get("TOPMOST_STATE_DIR")
    os.environ["TOPMOST_STATE_DIR"] = os.path.join(tmp, "state")
    try:
        target = os.path.join(tmp, "Programs", APP_TITLE)
        desk = os.path.join(tmp, "desk")
        menu = os.path.join(tmp, "menu")
        os.makedirs(desk, exist_ok=True)
        os.makedirs(menu, exist_ok=True)

        good, msg = install(target, True, True, desk_dir=desk, menu_dir=menu,
                            log=lambda m: None)
        ok("安装到临时目录", good, msg)
        ok("exe 已就位", os.path.isfile(os.path.join(target, EXE_NAME)))
        lnk = os.path.join(desk, APP_TITLE + ".lnk")
        ok("桌面快捷方式已创建", os.path.isfile(lnk))
        got = read_shortcut_target(lnk) if os.path.isfile(lnk) else ""
        ok("快捷方式指向安装目录里的 exe",
           os.path.normcase(got) == os.path.normcase(os.path.join(target, EXE_NAME)), got)

        vbs = os.path.join(target, UNINSTALL_NAME + ".vbs")
        ok("安装目录里有卸载入口", os.path.isfile(vbs))
        if os.path.isfile(vbs):
            with open(vbs, "rb") as f:
                raw = f.read()
            ok("卸载入口编码为 UTF-16 LE + BOM", raw[:2] == b"\xff\xfe")
            text = raw[2:].decode("utf-16-le", "replace")
            ok("卸载入口调用 --uninstall", "--uninstall" in text)
            ok("卸载入口用脚本自身目录定位 exe",
               "ScriptFullName" in text and EXE_NAME in text)

        good2, msg2 = uninstall(target, desk_dir=desk, menu_dir=menu, log=lambda m: None)
        ok("卸载", good2, msg2)
        ok("安装目录已删除", not os.path.isdir(target))
        ok("快捷方式已删除", not os.path.isfile(lnk))
        ok("卸载入口已随目录删除", not os.path.isfile(vbs))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if old_state is None:
            os.environ.pop("TOPMOST_STATE_DIR", None)
        else:
            os.environ["TOPMOST_STATE_DIR"] = old_state

    say("=== 自检结果：%s ===" % ("全部通过" if not fails else "失败 %s" % fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selfcheck())
    sys.exit(main())