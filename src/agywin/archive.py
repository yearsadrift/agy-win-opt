"""存证数据面。原始前缀与落盘流独立计量，索引永远指向原始前缀。"""

from contextlib import contextmanager
import hashlib
import msvcrt
import os

from .common import sha
from .encoding import ANCHOR, CHUNK, Decoder
from .managed_io import identity, streams


def require(condition):
    if not condition:
        raise ValueError("运行记录结构或清单无效")


def file_id(f):
    return identity(msvcrt.get_osfhandle(f.fileno()))


def verify_stream_id(f, entry):
    current = file_id(f)
    if "volumeSerial" in entry or "fileId" in entry:
        require(all(entry.get(k) == v for k, v in current.items()))
    streams(msvcrt.get_osfhandle(f.fileno()))
    require(os.fstat(f.fileno()).st_size == entry["storedBytes"])
    return current


def original_size(entry):
    return entry.get("originalBytes", entry["storedBytes"])


def encode(buf, method):
    # 每次独立提交一个完整 gzip 成员，达到容量上限时仍保留此前可读的前缀。
    if (method is None and len(buf) < 4096) or method == "none":
        return "none", buf
    import zlib
    packed = zlib.compress(buf, 1, wbits=31)
    if method is None and len(packed) >= len(buf):
        return "none", buf
    return "gzip", packed


def blocks(f, packed):
    if not packed:
        while chunk := f.read(CHUNK):
            yield chunk
        return
    import zlib
    dec = None
    try:
        while chunk := f.read(CHUNK):
            while chunk:
                if dec is None:
                    dec = zlib.decompressobj(31)
                raw = dec.decompress(chunk, CHUNK)
                if raw:
                    yield raw
                if dec.eof:
                    chunk = dec.unused_data
                    dec = None
                else:
                    chunk = dec.unconsumed_tail
        require(dec is None)
    except zlib.error as exc:
        raise ValueError("压缩流损坏") from exc


def index_rows(f, entry):
    info = entry["index"]
    verify_stream_id(f, info)
    blob = f.read(info["storedBytes"] + 1)
    require(len(blob) == info["storedBytes"] and sha(blob) == info["storedSha256"])
    rows = list(ANCHOR.iter_unpack(blob))
    previous = (0, 0, 0)
    for row in rows:
        pos, physical, logical = row
        require(previous[0] < pos <= original_size(entry) and previous[1] <= physical <= logical <= pos
                and previous[2] <= logical)
        previous = row
    return rows


def validate(f, entry, rows):
    """先核验存储层，再限量解压并复算每个锚点的字符边界和两种行号。"""
    verify_stream_id(f, entry)
    f.seek(0)
    packed = entry.get("compression") == "gzip"
    if packed or not rows:
        require(hashlib.file_digest(f, "sha256").hexdigest() == entry["storedSha256"])
        if not packed:
            return
        f.seek(0)
    checker = Decoder(entry["encoding"], index=True) if rows else None
    digest = hashlib.sha256()
    n = i = 0
    for buf in blocks(f, packed):
        require(n + len(buf) <= original_size(entry))
        digest.update(buf)
        if checker:
            start = 0
            while i < len(rows) and rows[i][0] <= n + len(buf):
                end = rows[i][0] - n
                checker.feed(buf[start:end])
                require(not checker.issue and not checker.last_cr and checker.decoder is not None
                        and not checker.decoder.getstate()[0]
                        and rows[i][1:] == (checker.newlines, checker.records))
                start = end
                i += 1
            if start < len(buf):
                checker.feed(buf[start:])
        n += len(buf)
    if checker:
        require(not checker.metadata()["issue"])
    require(n == original_size(entry) and i == len(rows)
            and digest.hexdigest() == entry.get("originalSha256", entry["storedSha256"]))


@contextmanager
def replay_source(f, entry, rows):
    # 未压缩且无索引时，由 replay 的唯一一次 inspect/哈希扫描完成校验。
    verify_stream_id(f, entry)
    packed = entry.get("compression") == "gzip"
    if packed or rows:
        validate(f, entry, rows)
        f.seek(0)
    if packed:
        import gzip
        with gzip.GzipFile(fileobj=f, mode="rb") as src:
            yield src
    else:
        yield f
