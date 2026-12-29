"""检查和转换严格分离。即使是自动探测也禁止替换坏字节。"""

import codecs
import hashlib
import re
from pathlib import Path

from .common import ROOT, DEFAULTS, checked, digest, atomic, sha, open_file, contents

BOMS = [
    (getattr(codecs, "BOM_" + name.replace("-", "", 1).replace("-", "_").upper()), name)
    for name in ("utf-32-le", "utf-32-be", "utf-16-le", "utf-16-be")
]
BOMS.append((codecs.BOM_UTF8, "utf-8"))
ENCODINGS = tuple(n for _, n in BOMS) + ("gbk", "gb18030")
CHUNK = DEFAULTS["chunkBytes"]


def bom(prefix):
    return next(((mark, name) for mark, name in BOMS if prefix.startswith(mark)), (b"", None))


def signature(prefix, encoding):
    mark, name = bom(prefix)
    overlap = prefix.startswith(codecs.BOM_UTF32_LE)
    if overlap and encoding == "utf-16-le":
        mark, name = codecs.BOM_UTF16_LE, encoding
    if encoding != "auto" and name and name != encoding:
        raise ValueError("BOM 与指定编码冲突")
    return mark, name, overlap


def inspect(path, encoding="auto", *, base=ROOT):
    with open_file(path, base=base) as f:
        return inspect_handle(f, encoding)


def inspect_handle(f, encoding="auto"):
    f.seek(0)
    h = hashlib.sha256()
    sample = f.read(CHUNK)
    mark, declared, overlap = signature(sample, encoding)
    names = (
        [encoding]
        if encoding != "auto"
        else ([declared] if declared else ["utf-8", "gbk", "gb18030"])
    )
    if not declared and encoding == "auto" and b"\0" in sample:
        names = []
    decoders = {n: codecs.getincrementaldecoder(n)("strict") for n in names}
    ascii_only = True
    size = 0
    cr = lf = pairs = 0
    last = ""
    chunk = sample
    while True:
        h.update(chunk)
        ascii_only &= chunk.isascii()
        buf = chunk if size else chunk[len(mark) :]
        size += len(chunk)
        first = None
        for name, dec in list(decoders.items()):
            try:
                text = dec.decode(buf, final=not chunk)
            except UnicodeDecodeError:
                if declared or encoding != "auto":
                    raise
                del decoders[name]
                continue
            if first is None:
                first = text
        if first:
            pairs += first.count("\r\n") + int(last == "\r" and first[0] == "\n")
            cr += first.count("\r")
            lf += first.count("\n")
            last = first[-1]
            if not declared and encoding == "auto" and "\0" in first:
                decoders.clear()
        if not chunk:
            break
        chunk = f.read(CHUNK)
    candidates = list(decoders)
    kind = (
        "explicit"
        if encoding != "auto"
        else "bom"
        if declared
        else "binary_or_invalid"
        if not candidates
        else "ascii"
        if ascii_only
        else "ambiguous"
        if len(candidates) > 1
        else "candidate"
    )
    hints = []
    if not candidates and b"\0" in sample and len(sample) >= 4:
        for n in ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            try:
                value = codecs.getincrementaldecoder(n)("strict").decode(
                    sample, final=size == len(sample)
                )
                if value and all(ch.isprintable() or ch in "\r\n\t" for ch in value):
                    hints.append(n)
            except UnicodeError:
                continue
    return dict(
        bytes=size,
        sha256=h.hexdigest(),
        bom=mark.hex(),
        bomAmbiguous=overlap,
        detection="explicit" if encoding != "auto" else
            "longest_bom" if overlap else "bom" if declared else "strict_decode",
        kind=kind,
        unicodeHints=hints,
        encoding=candidates[0] if candidates else None,
        candidates=candidates,
        newlines=dict(crlf=pairs, lf=lf - pairs, cr=cr - pairs, terminal=last in ("\r", "\n"))
        if candidates
        else None,
    )


def line_range(spec):
    if not spec:
        return 1, None
    left, sep, right = spec.partition(":")
    start, end = int(left or 1), (int(right) if right else None) if sep else int(left)
    if start < 1 or (end is not None and end < start):
        raise ValueError("行号从 1 开始，范围为 M:N（两端包含）")
    return start, end


def read(path, out, encoding="auto", raw=False, lines=None, *, base=ROOT):
    with open_file(path, base=base) as src:
        read_handle(src, out, encoding, raw, lines)


def read_handle(src, out, encoding="auto", raw=False, lines=None, *, info=None):
    if raw:
        if lines or encoding != "auto":
            raise ValueError("raw 不接受行号或转码")
        src.seek(0)
        while chunk := src.read(CHUNK):
            out.write(chunk)
        return
    if info is None:
        info = inspect_handle(src, encoding)
    if not info["encoding"] or info["kind"] == "ambiguous":
        raise ValueError("编码不明确，请先 inspect，再指定 --encoding 或 --raw")
    start, end = line_range(lines)
    src.seek(len(bytes.fromhex(info["bom"])))
    dec = codecs.getincrementaldecoder(info["encoding"])("strict")
    if not lines:
        while block := src.read(CHUNK):
            out.write(dec.decode(block).encode("utf-8"))
        out.write(dec.decode(b"", final=True).encode("utf-8"))
        return
    index, pending = 1, ""
    while True:
        block = src.read(CHUNK)
        chunk = dec.decode(block, final=not block)
        fragment = pending + chunk
        pending = ""
        if block and fragment.endswith("\r"):
            pending, fragment = "\r", fragment[:-1]
        offset = 0
        for match in re.finditer(r"\r\n?|\n", fragment):
            if index >= start:
                out.write(fragment[offset : match.end()].encode("utf-8"))
            index += 1
            if end is not None and index > end:
                return
            offset = match.end()
        if offset < len(fragment) and index >= start:
            out.write(fragment[offset:].encode("utf-8"))
        if not block:
            break



def splice(path: Path, before: str, start: int, end: int, replacement: str, encoding: str):
    """仅供沙箱测试的精确字节补丁。拒绝切开字符、BOM 和 CRLF。"""
    path = checked(path, ROOT / ".sandbox")
    if encoding not in ENCODINGS:
        raise ValueError("编码无效或目标漂移")
    old = contents(path)
    mark, declared, _ = signature(old, encoding)
    if declared and declared != encoding:
        raise ValueError("编码与 BOM 不符")
    if sha(old) != before or not len(mark) <= start <= end <= len(old):
        raise ValueError("范围无效或目标漂移")
    parts = [old[len(mark) : start], old[start:end], old[end:]]
    a, b, c = (part.decode(encoding, "strict") for part in parts)
    if (a.endswith("\r") and (b or c).startswith("\n")) or (
        (b or a).endswith("\r") and c.startswith("\n")
    ):
        raise ValueError("不能切开 CRLF")
    new = old[:start] + replacement.encode(encoding, "strict") + old[end:]
    if bom(new) != bom(old) or (not mark and (a + replacement + c).startswith("\ufeff")):
        raise ValueError("补丁导致 BOM 漂移")
    if new[len(mark) :].decode(encoding) != a + replacement + c:
        raise ValueError("编码无法往返")
    atomic(path, new, before)
    return digest(path)
