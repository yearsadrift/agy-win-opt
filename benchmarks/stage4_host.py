"""只读快照和一次性 CLI 用户目录。只给新进程构造启动块。"""

import _winapi as win
import ctypes
import hashlib
import json
import msvcrt
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
import stat
import subprocess as sp
import sys
import time
import winreg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from agywin.common import LOCAL, checked  # noqa: E402
from agywin.doctor import CLI, MACHINE  # noqa: E402
from agywin.native import Job, assign, CREATE_SUSPENDED  # noqa: E402
from agywin.targets import fingerprint, inventory  # noqa: E402

BASE = ROOT / ".sandbox"
CONFIG = Path.home() / ".gemini/config"
SETTINGS = CONFIG.parent / "antigravity-cli/settings.json"
INSTALLED = CLI
PINNED = {}


@contextmanager
def pinned(source):
    """不从安装路径启动。私有副本在批次前后检查摘要，退出时即清理。"""
    global CLI
    if source != INSTALLED:
        checked(source, BASE)
    with tempfile.TemporaryDirectory(prefix="pin-", dir=BASE) as tmp:
        path = Path(tmp) / "agy.exe"
        shutil.copyfile(source, path)
        with path.open("rb") as f:
            checksum = hashlib.file_digest(f, "sha256").hexdigest()
        CLI = path
        try:
            with tempfile.TemporaryDirectory(prefix="s4-ver-", dir=BASE) as d:
                project = Path(d) / "project"
                home = Path(d) / "user"
                project.mkdir()
                home.mkdir()
                job = Job()
                try:
                    record, streams = launch(
                        project, home, ["--version"], 12, job, "version"
                    )
                finally:
                    close_job(job)
            if record["exit"] or not streams[0]:
                raise RuntimeError("无法确认 CLI 版本")
            record.update(stdout=streams[0].decode(), stderr=streams[1].decode())
            PINNED.update(
                sha256=checksum,
                version=record["stdout"].strip(),
                versionProbe=record,
                size=path.stat().st_size,
                mtime=path.stat().st_mtime_ns,
            )
            yield
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != checksum:
                    raise RuntimeError("临时 CLI 漂移")
        finally:
            CLI = INSTALLED
            PINNED.clear()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def summary(obj):
    return sha(json.dumps(obj, sort_keys=True, default=str).encode())


def snapshot():
    items = {}

    def visit(path, key):
        try:
            s = path.lstat()
        except FileNotFoundError:
            items[key] = None
            return
        row = [s.st_ino, s.st_file_attributes, s.st_size, s.st_mtime_ns]
        items[key] = row
        if s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("宿主检查不跟随重解析点")
        if stat.S_ISDIR(s.st_mode):
            for child in path.iterdir():
                visit(child, f"{key}/{child.name}")
        else:
            row.append(sha(path.read_bytes()))

    visit(CONFIG, "config")
    visit(LOCAL / "AgyWin", "managed")
    visit(SETTINGS, "cli")
    for i, directory in enumerate(
        (
            Path.home() / "Documents/PowerShell",
            Path(os.environ["ProgramFiles"]) / "PowerShell/7",
            Path.home() / "Documents/WindowsPowerShell",
            Path(os.environ["WINDIR"]) / "System32/WindowsPowerShell/v1.0",
        )
    ):
        for filename in ("profile.ps1", "Microsoft.PowerShell_profile.ps1"):
            visit(directory / filename, f"profile/{i}/{filename}")
    for name, hive, key in (
        ("user", winreg.HKEY_CURRENT_USER, "Environment"),
        ("machine", winreg.HKEY_LOCAL_MACHINE, MACHINE),
    ):
        with winreg.OpenKey(hive, key) as reg:
            info = winreg.QueryInfoKey(reg)
            items[name] = [
                info[2],
                summary(sorted(winreg.EnumValue(reg, i) for i in range(info[1]))),
            ]
    return items


def describe(items):
    return dict(
        digest=summary(items),
        entries=len(items),
        configEntries=sum(k.startswith("config") for k in items),
        managed=items["managed"] is not None,
        sourceSha256=fingerprint(inventory()),
    )


def startup(home):
    checked(home, BASE)
    if not home.is_dir() or home == BASE:
        raise ValueError("须使用临时用户目录")
    block = {
        k: os.environ[k]
        for k in (
            "WINDIR",
            "SYSTEMROOT",
            "COMSPEC",
            "SYSTEMDRIVE",
            "PROCESSOR_ARCHITECTURE",
            "PROGRAMFILES",
            "PROGRAMFILES(X86)",
            "PROGRAMW6432",
            "NUMBER_OF_PROCESSORS",
            "OS",
            "PATHEXT",
            "USERNAME",
            "COMPUTERNAME",
            "USERDOMAIN",
        )
        if k in os.environ
    }
    block.update(
        {
            k: str(home)
            for k in (
                "HOME",
                "USERPROFILE",
                "LOCALAPPDATA",
                "APPDATA",
                "TEMP",
                "TMP",
                "XDG_CONFIG_HOME",
                "XDG_CACHE_HOME",
            )
        }
    )
    block.update(
        AGY_CLI_DISABLE_AUTO_UPDATE="1",
        HOMEDRIVE=home.drive,
        HOMEPATH=str(home)[2:],
        PATH=os.pathsep.join(
            map(
                str,
                [
                    Path(os.environ["WINDIR"]) / "System32",
                    Path(os.environ["WINDIR"]),
                    Path(os.environ["ProgramFiles"]) / "PowerShell/7",
                    Path(sys.executable).parent,
                    Path(os.environ["ProgramFiles"]) / "Git/cmd",
                    LOCAL / "Microsoft/WinGet/Links",
                    Path(os.environ["WINDIR"]) / "System32/WindowsPowerShell/v1.0",
                ],
            )
        ),
    )
    return block


def launch(project, home, args, timeout, job, prefix):
    """挂起加入专属 Job 后再执行。文件句柄分流，不依赖子孙进程关闭管道。"""
    checked(project, BASE)
    if PINNED and (
        CLI.stat().st_size != PINNED["size"]
        or CLI.stat().st_mtime_ns != PINNED["mtime"]
    ):
        raise RuntimeError("临时 CLI 漂移")
    block = startup(home)
    paths = [home.parent / f"{prefix}.{name}" for name in ("out", "err")]
    start = time.perf_counter()
    with (
        open(os.devnull, "rb") as src,
        paths[0].open("xb") as dst,
        paths[1].open("xb") as err,
    ):
        si = sp.STARTUPINFO()
        si.dwFlags = sp.STARTF_USESTDHANDLES
        handles = [msvcrt.get_osfhandle(f.fileno()) for f in (src, dst, err)]
        si.hStdInput, si.hStdOutput, si.hStdError = handles
        si.lpAttributeList = {"handle_list": handles}
        for h in handles:
            os.set_handle_inheritable(h, True)
        try:
            proc, thread, pid, _ = win.CreateProcess(
                str(CLI),
                sp.list2cmdline([str(CLI), *args]),
                None,
                None,
                True,
                CREATE_SUSPENDED | win.CREATE_NO_WINDOW,
                block,
                str(project),
                si,
            )
        finally:
            for h in handles:
                os.set_handle_inheritable(h, False)
        if not assign(job.job, proc):
            error = ctypes.WinError(ctypes.get_last_error())
            win.TerminateProcess(proc, 125)
            win.CloseHandle(thread)
            win.CloseHandle(proc)
            raise error
        job.handles.append(proc)
        job.threads.append(thread)
        job.pids.append(pid)
        job.start(len(job.handles) - 1)
        expired = win.WaitForSingleObject(proc, timeout * 1000) != 0
        if expired:
            job.stop()
        code = win.GetExitCodeProcess(proc)
        elapsed = time.perf_counter() - start
    return dict(argv=args, exit=code, timeout=expired, T_total=round(elapsed, 4)), [
        p.read_bytes() for p in paths
    ]


def close_job(job: Job):
    job.stop()
    job.close()
    if job.errors or job.unconfirmed:
        raise RuntimeError((job.errors, job.unconfirmed))
