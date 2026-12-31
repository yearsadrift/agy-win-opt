"""工作区只读探测。逐级固定父目录，遇到重解析点时只读标签。"""

import _winapi as win
from contextlib import contextmanager, ExitStack
import ctypes as ct
from ctypes import wintypes as wt
import msvcrt
import ntpath
from pathlib import Path
import re
import stat

from .common import (
    WORK_ROOT, _info, check_directory, final_path, lexical, local, open_file, project_target,
)
from .managed_io import Conflict, identity, streams


class AttributeTag(ct.Structure):
    _fields_ = [("attributes", wt.DWORD), ("tag", wt.DWORD)]


def attributes(handle):
    value = AttributeTag()
    if not _info(handle, 9, ct.byref(value), ct.sizeof(value)):
        raise ct.WinError(ct.get_last_error())
    return value


def walk(stack, path, root=None, report=None):
    """OPEN_REPARSE_POINT | BACKUP_SEMANTICS，不允许并发删除或写入。"""
    local(path)
    for part in (*reversed(path.parents), path):
        if root is not None and part != root and root.is_relative_to(part):
            continue
        try:
            handle = win.CreateFile(str(part), 0x81, 1, 0, 3, 0x02200000, 0)
        except FileNotFoundError:
            if report is None:
                raise
            report.update(exists=False)
            return
        stack.callback(win.CloseHandle, handle)
        value = attributes(handle)
        directory = bool(value.attributes & stat.FILE_ATTRIBUTE_DIRECTORY)
        if value.attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            if report is not None:
                report.update(reparsePoint=True, reparseTag=value.tag,
                              symlink=value.tag == stat.IO_REPARSE_TAG_SYMLINK,
                              junction=value.tag == stat.IO_REPARSE_TAG_MOUNT_POINT,
                              blockedAt=str(part), exists=True if path == part else None)
            raise ValueError("拒绝重解析点")
        if final_path(handle) != part:
            raise ValueError("路径身份漂移")
        if directory:
            check_directory(part)
        elif part != path:
            raise ValueError("父路径不是目录")
        if path == part:
            return handle, directory


@contextmanager
def project_root(value):
    root = lexical(WORK_ROOT if value is None else value)
    if not root.is_absolute():
        root = Path.cwd() / root
    project_target(root, root)
    with ExitStack() as stack:
        _, directory = walk(stack, root)
        if not directory:
            raise ValueError("无效项目根")
        yield root


@contextmanager
def project_file(work, path):
    target = project_target(path, work)
    with ExitStack() as stack:
        handle, directory = walk(stack, target, work)
        if directory:
            raise ValueError("需要普通文件")
        streams(handle)
        with open_file(target, base=work) as f:
            if identity(handle) != identity(msvcrt.get_osfhandle(f.fileno())):
                raise ValueError("文件身份漂移")
            yield f


def path_info(work, raw):
    _, tail = ntpath.splitdrive(raw.replace("/", "\\"))
    parts = [p for p in tail.split("\\") if p not in ("", ".", "..")]
    reserved = [p for p in parts if re.fullmatch(
        r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
        p.partition(".")[0].rstrip(" "), re.I)]
    invalid = sorted(set(re.findall(r'[<>:"|?*\x00-\x1f]', tail)))
    info = dict(input=raw, safe=False, absolutePath=None, relativePath=None, exists=None,
                length=None, maxPath=260, maxPathExceeded=None, attributes=None,
                volumeSerial=None, fileId=None, ads=":" in tail, reparsePoint=False,
                symlink=False, junction=False, reservedNames=reserved, invalidChars=invalid,
                trailingDotSpace=any(p.endswith((".", " ")) for p in parts),
                wildcards=sorted(set(raw) & set("[]*?")), nonAscii=not raw.isascii())
    try:
        if not raw or reserved or invalid or info["trailingDotSpace"]:
            raise ValueError("非法 Windows 路径组件")
        p = project_target(raw, work)
        length = len(str(p).encode("utf-16-le")) // 2
        info.update(absolutePath=str(p), relativePath=p.relative_to(work).as_posix(),
                    length=length, maxPathExceeded=length >= 260)
        if length >= 32767 or any(len(t.encode("utf-16-le")) > 510 for t in parts):
            raise ValueError("路径或组件过长")
        with ExitStack() as stack:
            found = walk(stack, p, work, info)
            if found:
                h, directory = found
                info.update(exists=True, directory=directory, attributes=attributes(h).attributes,
                            **identity(h))
                try:
                    streams(h, directory)
                except Conflict:
                    info["ads"] = True
                    raise
                if not directory:
                    s = p.lstat()
                    info.update(links=s.st_nlink, bytes=s.st_size)
                    if s.st_nlink != 1 or not stat.S_ISREG(s.st_mode):
                        raise ValueError("拒绝硬链接或非普通文件")
        info["safe"] = True
    except (ValueError, OSError) as exc:
        info["reason"] = str(exc)
    return info
