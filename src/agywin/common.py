"""安装、项目、运行状态和集成各自授权，禁止从项目查找策略。"""

import _winapi as win
from collections.abc import Mapping
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import json
import msvcrt
import ntpath
import os
import re
import stat
import sys
import time
from functools import cache
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from pathlib import Path

INSTALL_ROOT = Path(__file__).resolve().parents[2]
ROOT = INSTALL_ROOT  # 旧管理入口的源码根
# 发行布局由入口自身确定。工作目录和项目配置都不能重定向状态区。
INSTALLED = (INSTALL_ROOT.parent.name.lower() == "releases"
             and re.fullmatch("[0-9a-f]{64}", INSTALL_ROOT.name) is not None)
WORK_ROOT = Path.cwd() if INSTALLED else INSTALL_ROOT
STATE_ROOT = INSTALL_ROOT.parents[1] if INSTALLED else INSTALL_ROOT / ".work"
AREA_ROOT = (STATE_ROOT if INSTALLED else INSTALL_ROOT) / ".sandbox"


@cache
def known_folder(identifier: str) -> Path:
    """通过 Known Folder 定位当前用户目录。DONT_VERIFY 不创建缺失目录。"""
    import uuid
    folder = uuid.UUID(identifier)
    guid = (ct.c_ubyte * 16).from_buffer_copy(folder.bytes_le)
    value = wt.LPWSTR()
    get_path = ct.WinDLL("shell32").SHGetKnownFolderPath
    get_path.argtypes = [wt.LPVOID, wt.DWORD, wt.HANDLE, ct.POINTER(wt.LPWSTR)]
    get_path.restype = ct.c_long
    free = ct.WinDLL("ole32").CoTaskMemFree
    free.argtypes = [wt.LPVOID]
    free.restype = None
    try:
        result = get_path(ct.byref(guid), 0x4000, None, ct.byref(value))
        if result < 0 or not value.value:
            raise OSError(f"Known Folder 查询失败 {identifier} HRESULT {result:#x}")
        return Path(value.value)
    finally:
        free(value)


def local_app_data() -> Path:
    return known_folder("F1B32785-6FBA-4FCF-9D55-7B8E7F157091")


def profile_dir() -> Path:
    return known_folder("5E6C858F-0E22-4760-9AFE-EA3317B67173")


def __getattr__(name):
    if name == "LOCAL":
        return local_app_data()
    if name == "DEFAULTS":
        return defaults()
    raise AttributeError(name)


def stat_or_none(path):
    try:
        return path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return None

_kernel = ct.WinDLL("kernel32", use_last_error=True)
_drive_type = _kernel.GetDriveTypeW
_drive_type.argtypes = [wt.LPCWSTR]
_final = _kernel.GetFinalPathNameByHandleW
_final.argtypes = [wt.HANDLE, wt.LPWSTR, wt.DWORD, wt.DWORD]
_info = _kernel.GetFileInformationByHandleEx
_info.argtypes = [wt.HANDLE, ct.c_int, wt.LPVOID, wt.DWORD]


def data(obj):
    return (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode("utf-8")


def send(obj, stream=None):
    dest = stream or sys.stdout.buffer
    dest.write(data(obj))
    dest.flush()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def lexical(path):
    raw = os.fspath(path).replace("/", "\\")
    drive, rest = ntpath.splitdrive(raw)
    if drive:
        if not re.fullmatch("[a-zA-Z]:", drive) or not rest.startswith("\\"):
            raise ValueError("拒绝设备、网络或驱动器相对路径")
        rest = rest[1:]
    elif rest.startswith("\\"):
        raise ValueError("拒绝根相对路径")
    for piece in rest.split("\\"):
        if not piece or piece == ".":
            continue
        if (piece == ".." or ":" in piece or "\0" in piece or ntpath.splitdrive(piece)[0]
                or ntpath.isabs(piece) or ntpath.isreserved(piece)):
            raise ValueError("拒绝路径穿越、保留名或数据流")
    return Path(raw)


def local(path):
    if not path.is_absolute() or not re.fullmatch("[a-zA-Z]:", path.drive):
        raise ValueError("需要本地绝对路径")
    if _drive_type(path.anchor) not in (2, 3, 6):
        raise ValueError("拒绝网络卷或未知卷")


def final_path(handle):
    buf = ct.create_unicode_buffer(32768)
    n = _final(handle, buf, len(buf), 0)
    if not n or n >= len(buf):
        raise ct.WinError(ct.get_last_error())
    value = buf.value.removeprefix("\\\\?\\")
    p = lexical(value)
    local(p)
    return p


def check_directory(path):
    # OPEN_REPARSE_POINT | BACKUP_SEMANTICS，FileCaseSensitiveInfo 从 Win10 起可用。
    h = win.CreateFile(str(path), 0x80, 7, 0, 3, 0x02200000, 0)
    try:
        flags = wt.DWORD()
        if _info(h, 23, ct.byref(flags), ct.sizeof(flags)):
            if flags.value & 1:
                raise ValueError("不支持逐目录大小写敏感")
        elif ct.get_last_error() not in (1, 50, 87):
            raise ct.WinError(ct.get_last_error())
    finally:
        win.CloseHandle(h)


def ordinary(s, *, linked=False):
    if s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("拒绝重解析点")
    if not stat.S_ISREG(s.st_mode) or (not linked and s.st_nlink != 1):
        raise ValueError("只支持无硬链接的普通文件")


_pinned: ContextVar[Path | None] = ContextVar("root", default=None)


@contextmanager
def pinned(root):
    """只在一次受管 I/O 期间复用已核验目录。任一祖先不能固定则走逐层检查。"""
    with ExitStack() as stack:
        try:
            for folder in (*reversed(root.parents), root):
                handle = win.CreateFile(str(folder), 0x81, 3, 0, 3, 0x02200000, 0)
                stack.callback(win.CloseHandle, handle)
        except OSError:
            yield
            return
        checked(root, root)
        token = _pinned.set(root)
        try:
            yield
        finally:
            _pinned.reset(token)


def checked(path, base=INSTALL_ROOT, *, linked=False):
    """先完成全部词法判断。显式 base 由可信调用方授权，不能从文件内容推导。"""
    p, base = lexical(path), lexical(base)
    if not p.is_absolute():
        p = base / p
    if (not base.is_absolute() or not p.is_absolute() or not p.is_relative_to(base)
            or Path(ntpath.normpath(str(p))) != p or base / p.relative_to(base) != p):
        raise ValueError("路径超出允许根")
    local(p)
    prefix = _pinned.get()
    if prefix and p.is_relative_to(prefix):
        current = prefix
        components = p.parts[len(prefix.parts):]
    else:
        current = Path(p.anchor)
        components = ("", *p.parts[1:])
    for part in components:
        if part:
            current /= part
        try:
            s = current.lstat()
        except FileNotFoundError:
            break
        if s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("拒绝重解析点")
        if stat.S_ISDIR(s.st_mode):
            check_directory(current)
        else:
            ordinary(s, linked=linked)
    if p.resolve(strict=False) != p:
        raise ValueError("拒绝非规范路径")
    return p


def verify_file(f, path, previous=None, *, linked=False):
    actual = os.fstat(f.fileno())
    ordinary(actual, linked=linked)
    target = final_path(msvcrt.get_osfhandle(f.fileno()))
    named = path.lstat()
    ordinary(named, linked=linked)
    if (target != path or not os.path.samestat(actual, named)
            or (previous is not None and not os.path.samestat(previous, actual))):
        raise ValueError("打开后文件路径、卷或身份漂移")
    return f


def open_file(path, mode="rb", base=INSTALL_ROOT, *, linked=False):
    """只读句柄拒绝并发写入和删除。新文件只使用独占创建。"""
    path = checked(path, base, linked=linked)
    try:
        previous = path.lstat()
    except FileNotFoundError:
        previous = None
    if mode in ("rb", "delete"):
        access = 0x80000000 | (0x10000 if mode == "delete" else 0)
        h = win.CreateFile(str(path), access, 1, 0, 3, 0x00200000, 0)
        try:
            fd = msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY)
        except BaseException:
            win.CloseHandle(h)
            raise
        f = os.fdopen(fd, "rb")
    elif mode in ("xb", "a+b", "r+b"):
        f = path.open(mode, buffering=0)
    else:
        raise ValueError("不支持的文件打开模式")
    try:
        return verify_file(f, path, previous, linked=linked)
    except BaseException:
        f.close()
        raise


def contents(path, base=INSTALL_ROOT):
    with open_file(path, base=base) as f:
        return f.read()


def digest(path, base=INSTALL_ROOT):
    with open_file(path, base=base) as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def config(name):
    return json.loads(contents(INSTALL_ROOT / "config" / (name + ".json")))


@cache
def defaults():
    return config("defaults")


class ToolPaths(Mapping[str, Path]):
    """旧接口仍提供可用路径，解析和校验延迟到访问时。"""

    def __getitem__(self, name):
        from .bindings import TOOLS, resolve_tool

        if name not in TOOLS:
            raise KeyError(name)
        return resolve_tool(name)

    def __iter__(self):
        from .bindings import TOOLS, candidates, runtime_tools

        if INSTALLED:
            yield from runtime_tools()
        else:
            for name in TOOLS:
                if next(candidates(name, {}), None):
                    yield name

    def __len__(self):
        return sum(1 for _ in self)


TOOLS = ToolPaths()


ID = re.compile("[0-9a-f]{32}")


def limits(cap, hours):
    if cap is not None and not 0 < cap <= defaults()["maxBytes"]:
        raise ValueError("--max-bytes 必须为正数且不超过区域容量上限")
    if hours is not None and not 0 <= hours <= defaults()["retentionHours"]:
        raise ValueError("--hours 超出区域留存上限")


def area(name):
    if not name:
        return checked(STATE_ROOT, STATE_ROOT)
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,48}", name):
        raise ValueError("沙箱仅接受单个小写标识符")
    return checked(AREA_ROOT / name, AREA_ROOT)


def integration_root(name):
    if name:
        return checked("host/gemini/config", area(name))
    root = profile_dir() / ".gemini/config" if INSTALLED else STATE_ROOT / "host/gemini/config"
    return checked(root, root)


def workspace(value=None):
    root = lexical(WORK_ROOT if value is None else value)
    if not root.is_absolute():
        root = Path.cwd() / root
    root = checked(root, root)
    if not root.is_dir():
        raise ValueError("无效项目根")
    return root


def project_id(root):
    info = root.stat()
    return sha(data([ntpath.normcase(str(root)), info.st_dev, info.st_ino]))


def project_target(path, work):
    """授权先于任何目录探测。只作词法检查，不授予文件打开权。"""
    p = lexical(path)
    if not p.is_absolute():
        p = work / p
    if not p.is_relative_to(work):
        raise ValueError("路径超出允许根")
    if p.is_relative_to(STATE_ROOT):
        raise ValueError("运行状态不属于项目输入")
    if p.is_relative_to(AREA_ROOT):
        parts = p.relative_to(AREA_ROOT).parts
        if len(parts) >= 2 and parts[1].lower() in ("runs", "control", "host", "binding-transactions"):
            raise ValueError("沙箱受管目录不属于项目输入")
    return p


def project_path(path, work):
    return checked(project_target(path, work), work)


def atomic(path, blob, before=None, *, base=INSTALL_ROOT):
    """目标不存在时禁止覆盖，已存在时必须给出原哈希。"""
    path = checked(path, base)
    path.parent.mkdir(parents=True, exist_ok=True)
    import uuid
    tmp = path.with_name(".tmp-" + uuid.uuid4().hex)
    created = False
    try:
        with open_file(tmp, "xb", base) as out:
            created = True
            if out.write(blob) != len(blob):
                raise OSError("暂存短写")
            out.flush()
            os.fsync(out.fileno())
        if digest(tmp, base) != sha(blob):
            raise OSError("暂存文件校验失败")
        checked(path, base)
        if before is None:
            os.rename(tmp, path)
        else:
            if not path.is_file() or digest(path, base) != before:
                raise ValueError("目标漂移")
            os.replace(tmp, path)
        created = False
    finally:
        if created:
            checked(tmp, base).unlink(missing_ok=True)


@contextmanager
def locked_file(f, deadline=None):
    f.seek(0)
    if deadline is None:
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
    else:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("等待运行区锁超时")
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except PermissionError:
                time.sleep(min(0.01, left))
    try:
        yield f
    finally:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


@contextmanager
def lock(path, *, base=INSTALL_ROOT, deadline=None):
    checked(path, base).parent.mkdir(parents=True, exist_ok=True)
    with open_file(path, "a+b", base) as f, locked_file(f, deadline):
        yield f
