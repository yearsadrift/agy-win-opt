"""Windows 专用。挂起创建，先分配到独立作业，再启动。"""

import _winapi as win
import ctypes as ct
from ctypes import wintypes as wt
import msvcrt
from pathlib import Path
import re
import subprocess
import time
import threading
from typing import Any

from . import bindings
from .common import INSTALL_ROOT, INSTALLED, WORK_ROOT, checked, config, lexical, local, open_file, project_path

kernel = ct.WinDLL("kernel32", use_last_error=True)
KILL_ON_CLOSE = 0x2000
CREATE_SUSPENDED = 4
EXTENDED_LIMITS = 9


class Accounting(ct.Structure):
    # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION
    _fields_ = [("times", ct.c_int64 * 4), ("pageFaults", wt.DWORD),
                ("total", wt.DWORD), ("active", wt.DWORD), ("terminated", wt.DWORD)]


class Limits(ct.Structure):
    _fields_ = [
        ("perProcess", ct.c_int64),
        ("perJob", ct.c_int64),
        ("flags", wt.DWORD),
        ("minWorking", ct.c_size_t),
        ("maxWorking", ct.c_size_t),
        ("active", wt.DWORD),
        ("affinity", ct.c_size_t),
        ("priority", wt.DWORD),
        ("scheduling", wt.DWORD),
        ("io", ct.c_uint64 * 6),
        ("processMemory", ct.c_size_t),
        ("jobMemory", ct.c_size_t),
        ("peakProcess", ct.c_size_t),
        ("peakJob", ct.c_size_t),
    ]


def api(name, result, *args):
    fn = getattr(kernel, name)
    fn.restype, fn.argtypes = result, args
    return fn


create_job = api("CreateJobObjectW", wt.HANDLE, wt.LPVOID, wt.LPCWSTR)
set_info = api("SetInformationJobObject", wt.BOOL, wt.HANDLE, ct.c_int, wt.LPVOID, wt.DWORD)
query_info = api("QueryInformationJobObject", wt.BOOL, wt.HANDLE, ct.c_int,
                 wt.LPVOID, wt.DWORD, wt.LPVOID)
assign = api("AssignProcessToJobObject", wt.BOOL, wt.HANDLE, wt.HANDLE)
resume = api("ResumeThread", wt.DWORD, wt.HANDLE)
terminate = api("TerminateJobObject", wt.BOOL, wt.HANDLE, wt.UINT)
EXIT_CODES = config("exit-codes")


def resolve(name, work=WORK_ROOT):
    """项目脚本使用显式路径。只给固定工具保留系统硬链接和 WinGet 链接例外。"""
    p = lexical(name)
    if not p.anchor and len(p.parts) == 1 and not name.startswith(("./", ".\\")):
        if p.suffix.lower() not in ("", ".exe"):
            raise ValueError("未固定的工具")
        return bindings.resolve_tool(p.stem.lower())
    if not p.is_absolute() and p.suffix.lower() == ".exe":
        p = project_path(p, work)
    if p.is_absolute() and p.suffix.lower() == ".exe":
        if INSTALLED:
            tools = bindings.runtime_tools()
            for name, row in tools.items():
                if p in (Path(row["path"]), Path(row["resolvedPath"])):
                    return bindings.resolve_tool(name, tools)
        elif p.stem.lower() in bindings.TOOLS:
            row = next(bindings.candidates(p.stem.lower(), {}), None)
            if row and p in (Path(row["path"]), Path(row["resolvedPath"])):
                return Path(row["resolvedPath"])
    if p.is_absolute() and p.suffix.lower() == ".exe" and not p.is_relative_to(work):
        local(p)
        checked(p, Path(p.anchor))
        target = p.resolve(strict=True)
        local(target)
        if target.suffix.lower() != ".exe" or not target.is_file():
            raise ValueError("需要本地普通 exe")
        base = Path(target.anchor)
    else:
        target = project_path(p, work)
        base = work
    with open_file(target, base=base):
        return target


def command(argv, work=WORK_ROOT):
    if (
        not isinstance(argv, list)
        or not argv
        or not all(isinstance(x, str) and "\0" not in x for x in argv)
    ):
        raise ValueError("需要非空字符串 argv 数组")
    exe = resolve(argv[0], work)
    suffix, args = exe.suffix.lower(), argv[1:]
    if suffix == ".exe":
        line = subprocess.list2cmdline([str(exe), *args])
    elif suffix == ".ps1":
        bridge = checked(INSTALL_ROOT / "src/agywin/script.ps1")
        args = ["-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(bridge), str(exe), *args]
        exe = resolve("pwsh")
        line = subprocess.list2cmdline([str(exe), *args])
    elif suffix in (".cmd", ".bat"):
        # 只处理简单批处理参数，动态值走 stdin 或改用直接 exe。
        if any(re.search(r'[%!"&|^<>\x00-\x1f]', x) for x in [str(exe), *args]):
            raise ValueError("批处理二次解析风险，改用 exe 或 stdin")
        inner = " ".join('"' + x + '"' for x in [str(exe), *args])
        exe = resolve("cmd")
        line = f'"{exe}" /d /v:off /s /c "{inner}"'
        if len(line.encode("utf-16-le")) // 2 > 8190:
            raise ValueError("批处理命令行过长")
    else:
        raise ValueError("只允许 exe、ps1、cmd、bat")
    if len(line.encode("utf-16-le")) // 2 >= 32767:
        raise ValueError("命令行过长，改用 stdin 或工具支持的响应文件")
    return str(exe), line


GIT_VALUES = {"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--config-env",
              "--super-prefix", "--exec-path", "--attr-source", "--shallow-file"}


def identity(exe):
    path = Path(exe)
    if path.suffix.lower() not in ("", ".exe"):
        return ""
    stem = path.stem.lower()
    if not path.anchor and len(path.parts) == 1:
        return stem
    if INSTALLED:
        for name, row in bindings.runtime_tools().items():
            if path == Path(row["resolvedPath"]):
                return name
    elif stem in bindings.TOOLS:
        row = next(bindings.candidates(stem, {}), None)
        if row and path == Path(row["resolvedPath"]):
            return stem
    if stem == "pytest" and path == bindings.resolve_tool("python").parent / "Scripts/pytest.exe":
        return stem
    return ""


def pytest_module(args):
    opts = iter(args)
    for x in opts:
        if x in ("-X", "-W", "--check-hash-based-pycs"):
            next(opts, None)
        elif x == "-m":
            return next(opts, None) == "pytest"
        elif x == "-mpytest":
            return True
        elif x in ("-", "--") or not x.startswith("-") or x.startswith(("-c", "-m")):
            break
    return False


def semantic(args, rc, exe=None):
    tool = identity(exe or args[0])
    if tool in ("python", "python3") and pytest_module(args[1:]):
        tool = "pytest"
    if tool == "git":
        opts = iter(args[1:])
        for x in opts:
            if x == "--":
                break
            if x in GIT_VALUES:
                next(opts, None)
            elif not x.startswith("-"):
                flags = set()
                for flag in opts:
                    if flag == "--":
                        break
                    flags.add(flag)
                if ((x != "merge-base" or "--is-ancestor" in flags) and
                        (x != "diff" or flags & {"--exit-code", "--quiet", "--no-index"})):
                    tool += ":" + x
                break
    return EXIT_CODES.get(tool, {}).get(str(rc), "success" if rc == 0 else "error")


class Startup(ct.Structure):
    _fields_ = [
        ("cb", wt.DWORD), ("reserved", wt.LPWSTR), ("desktop", wt.LPWSTR),
        ("title", wt.LPWSTR), ("geometry", wt.DWORD * 7), ("flags", wt.DWORD),
        ("show", wt.WORD), ("count", wt.WORD), ("reserved2", wt.LPVOID),
        ("stdin", wt.HANDLE), ("stdout", wt.HANDLE), ("stderr", wt.HANDLE),
        ("attrs", wt.LPVOID),
    ]


class ProcessInfo(ct.Structure):
    _fields_ = [("process", wt.HANDLE), ("thread", wt.HANDLE),
                ("pid", wt.DWORD), ("tid", wt.DWORD)]


init_attrs = api("InitializeProcThreadAttributeList", wt.BOOL, wt.LPVOID, wt.DWORD,
                 wt.DWORD, ct.POINTER(ct.c_size_t))
update_attr = api("UpdateProcThreadAttribute", wt.BOOL, wt.LPVOID, wt.DWORD, ct.c_size_t,
                  wt.LPVOID, ct.c_size_t, wt.LPVOID, wt.LPVOID)
delete_attrs = api("DeleteProcThreadAttributeList", None, wt.LPVOID)
create = api("CreateProcessW", wt.BOOL, wt.LPCWSTR, wt.LPWSTR, wt.LPVOID, wt.LPVOID,
             wt.BOOL, wt.DWORD, wt.LPVOID, wt.LPCWSTR, ct.POINTER(Startup), ct.POINTER(ProcessInfo))


def create_in_job(spec, handles, cwd, job):
    size = ct.c_size_t()
    init_attrs(None, 2, 0, ct.byref(size))
    storage = ct.create_string_buffer(size.value)
    if not init_attrs(storage, 2, 0, ct.byref(size)):
        raise ct.WinError(ct.get_last_error())
    try:
        # HANDLE_LIST 和 JOB_LIST 必须在 CreateProcessW 完成前保持存活。
        inherited = (wt.HANDLE * 3)(*handles)
        jobs = (wt.HANDLE * 1)(job)
        for attr, value in ((0x20002, inherited), (0x2000D, jobs)):
            if not update_attr(storage, 0, attr, value, ct.sizeof(value), None, None):
                if attr == 0x2000D and ct.get_last_error() in (50, 87):
                    return None
                raise ct.WinError(ct.get_last_error())
        si = Startup(cb=ct.sizeof(Startup), flags=subprocess.STARTF_USESTDHANDLES,
                     attrs=ct.addressof(storage))
        si.stdin, si.stdout, si.stderr = handles
        info = ProcessInfo()
        flags = CREATE_SUSPENDED | win.CREATE_NO_WINDOW | 0x80000  # EXTENDED_STARTUPINFO_PRESENT
        exe, line = spec
        if not create(exe, ct.create_unicode_buffer(line), None, None, True, flags, None,
                      str(cwd), ct.byref(si), ct.byref(info)):
            raise ct.WinError(ct.get_last_error())
        return info.process, info.thread, info.pid
    finally:
        delete_attrs(storage)


open_thread = api("OpenThread", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
cancel_io = api("CancelSynchronousIo", wt.BOOL, wt.HANDLE)


def cancel_thread_io(thread: threading.Thread):
    if thread.is_alive() and thread.native_id is not None:
        handle = open_thread(1, False, thread.native_id)  # THREAD_TERMINATE
        if handle:
            try:
                cancel_io(handle)
            finally:
                win.CloseHandle(handle)


class Job:
    def __init__(self):
        self.handles = []
        self.threads = []
        self.pids = []
        self.unconfirmed = []
        self.errors = []
        self.assignment = "creation"
        self.assignments = []
        self.job = create_job(None, None)
        if not self.job:
            raise ct.WinError(ct.get_last_error())
        limits = Limits(flags=KILL_ON_CLOSE)
        if not set_info(self.job, EXTENDED_LIMITS, ct.byref(limits), ct.sizeof(limits)):
            error = ct.WinError(ct.get_last_error())
            self.close()
            raise error

    def release(self, h):
        if h:
            try:
                win.CloseHandle(h)
            except Exception as exc:
                self.errors.append("close:" + type(exc).__name__)

    def spawn(self, spec, fds, cwd):
        # 只复制本阶段的三个句柄，父句柄继承属性始终不变。
        current = win.GetCurrentProcess()
        copies = []
        proc = thread = None
        try:
            for fd in fds:
                copies.append(win.DuplicateHandle(current, msvcrt.get_osfhandle(fd),
                              current, 0, True, win.DUPLICATE_SAME_ACCESS))
            created = create_in_job(spec, copies, cwd, self.job)
            if created:
                assignment = "creation"
                proc, thread, pid = created
            else:
                assignment = self.assignment = "suspended_fallback"
                si = subprocess.STARTUPINFO()
                si.dwFlags = subprocess.STARTF_USESTDHANDLES
                si.hStdInput, si.hStdOutput, si.hStdError = copies
                si.lpAttributeList = {"handle_list": copies}
                inherit_env: Any = None  # CPython 接受 NULL，继承原进程环境。
                proc, thread, pid, _ = win.CreateProcess(
                    spec[0], spec[1], None, None, True, CREATE_SUSPENDED | win.CREATE_NO_WINDOW,
                    inherit_env, str(cwd), si)
                if not assign(self.job, proc):
                    raise ct.WinError(ct.get_last_error())
            self.pids.append(pid)
            self.assignments.append(assignment)
            self.handles.append(proc)
            self.threads.append(thread)
            return pid
        except BaseException:
            if proc:
                try:
                    win.TerminateProcess(proc, 125)
                    if win.WaitForSingleObject(proc, 1000) != 0:
                        self.unconfirmed.append(pid)
                except Exception:
                    self.unconfirmed.append(pid)
                finally:
                    self.release(thread)
                    self.release(proc)
            raise
        finally:
            for h in copies:
                self.release(h)

    def start(self, index):
        thread = self.threads[index]
        if resume(thread) == 0xFFFFFFFF:
            raise ct.WinError(ct.get_last_error())
        self.threads[index] = None
        self.release(thread)

    def statuses(self):
        return [win.GetExitCodeProcess(h) if win.WaitForSingleObject(h, 0) == 0 else None
                for h in self.handles]

    def active(self):
        info = Accounting()
        if not query_info(self.job, 1, ct.byref(info), ct.sizeof(info), None):
            raise ct.WinError(ct.get_last_error())
        return info.active

    def wait_empty(self, deadline):
        while (count := self.active()) and (left := deadline - time.monotonic()) > 0:
            time.sleep(min(left, 0.01))
        return count

    def stop(self, deadline=None):
        if deadline is None:
            deadline = time.monotonic() + 5
        try:
            if not terminate(self.job, 124):
                raise ct.WinError(ct.get_last_error())
        except Exception as exc:
            self.errors.append("terminate:" + type(exc).__name__)
            for h in self.handles:
                try:
                    win.TerminateProcess(h, 124)
                except OSError:
                    self.errors.append("terminate_process")
        for h, pid in zip(self.handles, self.pids):
            try:
                if win.WaitForSingleObject(h, max(0, int((deadline-time.monotonic()) * 1000))) == 0:
                    continue
            except Exception:
                self.errors.append("wait")
            if pid not in self.unconfirmed:
                self.unconfirmed.append(pid)

    def close(self):
        self.release(self.job)
        self.job = None
        for group in (self.threads, self.handles):
            for h in group:
                self.release(h)
            group.clear()
