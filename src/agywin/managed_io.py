"""受管目标的 Windows 文件身份、元数据门禁和同目录发布。"""

import _winapi as win
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import msvcrt
import os
import stat

from .common import ROOT, _info, checked, final_path, open_file, sha, stat_or_none


class Conflict(ValueError):
    state = "CONFLICT"


class Corrupt(ValueError):
    state = "CORRUPT"


@contextmanager
def serialized(root):
    # 内核互斥量不在磁盘创建锁文件，持有者崩溃后由下一进程检查 pending。
    name = "Global\\agywin-" + sha(os.path.normcase(str(root)).encode())
    handle = win.CreateMutexW(0, False, name)
    try:
        if win.WaitForSingleObject(handle, 60000) not in (0, 0x80):
            raise TimeoutError("等待受管事务锁超时")
        try:
            yield
        finally:
            win.ReleaseMutex(handle)
    finally:
        win.CloseHandle(handle)


def lease_name(root):
    return "Global\\agywin-lease-" + sha(os.path.normcase(str(root)).encode())


@contextmanager
def lease(root, *, writing=False):
    """先声明自己再检查对方。读者共享事件，最后一个句柄随进程退出自动释放。"""
    prefix = lease_name(root)
    own, other = ("-write", "-read") if writing else ("-read", "-write")
    handle = win.CreateEventW(0, True, False, prefix + own)
    try:
        conflict = win.OpenEventW(0x100000, False, prefix + other)
        if conflict:
            win.CloseHandle(conflict)
            raise ValueError("ACTIVE_LEASE" if writing else "TRANSACTION_PENDING")
        yield
    finally:
        win.CloseHandle(handle)


class FileIdInfo(ct.Structure):
    _fields_ = [("volume", ct.c_uint64), ("identifier", ct.c_ubyte * 16)]


def identity(handle):
    value = FileIdInfo()
    if not _info(handle, 18, ct.byref(value), ct.sizeof(value)):
        raise ct.WinError(ct.get_last_error())
    return dict(
        volumeSerial=f"{value.volume:016x}", fileId=bytes(value.identifier).hex()
    )


_set_info = ct.WinDLL("kernel32", use_last_error=True).SetFileInformationByHandle
_set_info.argtypes = [wt.HANDLE, ct.c_int, wt.LPVOID, wt.DWORD]
_set_info.restype = wt.BOOL


def delete_on_close(f):
    """FileDispositionInfo 绑定已验证的句柄，避免关闭后按路径重开删除。"""
    dispose_handle(msvcrt.get_osfhandle(f.fileno()))


def dispose_handle(handle):
    flag = wt.BOOL(True)
    if not _set_info(handle, 4, ct.byref(flag), ct.sizeof(flag)):
        raise ct.WinError(ct.get_last_error())


_security = ct.WinDLL("advapi32", use_last_error=True).GetFileSecurityW
_security.argtypes = [wt.LPCWSTR, wt.DWORD, wt.LPVOID, wt.DWORD, ct.POINTER(wt.DWORD)]
_security.restype = wt.BOOL


def security(path):
    # 自相对安全描述符，覆盖所有者、主组及 DACL。权限变化也属于漂移。
    size = wt.DWORD()
    _security(str(path), 7, None, 0, ct.byref(size))
    if not size.value:
        raise ct.WinError(ct.get_last_error())
    buf = ct.create_string_buffer(size.value)
    if not _security(str(path), 7, buf, len(buf), ct.byref(size)):
        raise ct.WinError(ct.get_last_error())
    return sha(buf.raw[: size.value])


def attributes(s, directory):
    allowed = stat.FILE_ATTRIBUTE_ARCHIVE | stat.FILE_ATTRIBUTE_NORMAL
    if directory:
        allowed |= stat.FILE_ATTRIBUTE_DIRECTORY
    if s.st_file_attributes & ~allowed or stat.S_ISDIR(s.st_mode) != directory:
        raise Conflict(f"不支持的文件属性 {s.st_file_attributes:#x}")


def streams(handle, directory=False):
    # FileStreamInfo。仅接受默认的无名数据流。缓冲区不足也拒绝。
    buf = ct.create_string_buffer(4096)
    if not _info(handle, 7, buf, len(buf)):
        if directory and ct.get_last_error() == 38:  # ERROR_HANDLE_EOF
            return
        raise ct.WinError(ct.get_last_error())
    size = wt.DWORD.from_buffer(buf, 4).value
    if wt.DWORD.from_buffer(buf).value or buf.raw[24 : 24 + size] != "::$DATA".encode(
        "utf-16le"
    ):
        raise Conflict("拒绝附加数据流 ADS")


def directory_id(path, base=ROOT):
    path = checked(path, base)
    s = stat_or_none(path)
    if s is None:
        return None
    attributes(s, True)
    h = win.CreateFile(str(path), 0x80, 7, 0, 3, 0x02200000, 0)
    try:
        if final_path(h) != path:
            raise Conflict("目录路径漂移")
        streams(h, True)
        return dict(security=security(path), **identity(h))
    finally:
        win.CloseHandle(h)


def read_file(path, base=ROOT):
    path = checked(path, base)
    s = stat_or_none(path)
    if s is None:
        return None, None
    attributes(s, False)
    with open_file(path, base=base) as f:
        h = msvcrt.get_osfhandle(f.fileno())
        attributes(os.fstat(f.fileno()), False)
        streams(h)
        body = f.read()
        return dict(sha256=sha(body), security=security(path), **identity(h)), body


def require(path, expected, base=ROOT):
    actual, body = read_file(path, base)
    if actual != expected:
        raise Conflict("内容或卷/FileId 归属冲突 " + str(path))
    return body


def atomic(path, blob, before, stage, record, *, base=ROOT):
    """独占暂存，先落盘记录同卷 FileId，再以拒绝覆盖的 rename 或 replace 发布。"""
    path = checked(path, base)
    require(path, before, base)
    if blob is None:
        path.unlink()
        return
    if stage.parent != path.parent:
        raise ValueError("必须同目录暂存")
    with open_file(stage, "xb", base) as f:
        if f.write(blob) != len(blob):
            raise OSError("暂存短写")
        f.flush()
        os.fsync(f.fileno())
        created = identity(msvcrt.get_osfhandle(f.fileno()))
    staged = dict(sha256=sha(blob), security=security(stage), **created)
    require(stage, staged, base)
    record(staged)
    if before and before["security"] != staged["security"]:
        raise Conflict("替换将改变文件所有者、主组或 DACL")
    require(path, before, base)
    require(stage, staged, base)
    if before is None:
        os.rename(stage, path)
    else:
        os.replace(stage, path)
    require(path, staged, base)
