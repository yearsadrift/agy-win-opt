"""持有运行租约和同一只读句柄，完整校验后才允许定位或输出。"""

import hashlib
import re
import sys

from .common import send, sha
from .encoding import ANCHOR, CHUNK, ENCODINGS, line_range, read_handle
from .store import require, verify_stream_id


def read_index(folder, key, entry, op):
    index = entry.get("index")
    if not index:
        return []
    with op(key + ".idx", base=folder) as f:
        verify_stream_id(f, index)
        blob = f.read(index["storedBytes"] + 1)
        require(len(blob) == index["storedBytes"] and sha(blob) == index["storedSha256"])
    rows = list(ANCHOR.iter_unpack(blob))
    previous = (0, 0, 0)
    for row in rows:
        pos, physical, logical = row
        require(previous[0] < pos <= entry["storedBytes"] and previous[1] <= physical <= logical <= pos
                and previous[2] <= logical)
        previous = row
    return rows


def slice_bytes(spec, size):
    if not re.fullmatch(r"\d+:\d+", spec):
        raise ValueError("字节区间需要 start:end")
    start, end = map(int, spec.split(":"))
    if not start <= end <= size:
        raise ValueError("字节区间越界")
    return start, end


def output(f, args, info, rows, events):
    out = sys.stdout.buffer
    if args.raw:
        start, end = slice_bytes(args.bytes, f.tell()) if args.bytes is not None else (0, f.tell())
        f.seek(start)
        while start < end:
            block = f.read(min(end - start, CHUNK))
            if not block:
                raise ValueError("捕获短读")
            out.write(block)
            start += len(block)
        return
    if not info["encoding"] or info["kind"] == "ambiguous":
        raise ValueError("请指定有效编码")
    lines = args.lines
    physical = args.around_error is not None
    if physical:
        number = args.around_error
        if not 1 <= number <= len(events):
            raise ValueError("诊断编号超出已保留列表，请用 --diagnostics 查询")
        n = events[number - 1]["physicalLine"]
        context = 6 if args.context is None else args.context
        lines = f"{max(1, n-context)}:{n+context}"
    elif args.tail is not None:
        if args.tail < 1:
            raise ValueError("tail 须为正整数")
        counts = info["newlines"]
        total = sum(counts[k] for k in ("lf", "cr", "crlf")) + int(not counts["terminal"])
        lines = str(max(1, total - args.tail + 1)) + ":"
    if args.bytes is not None:
        bounds = slice_bytes(args.bytes, info["bytes"])
        if not args.safe:
            raise ValueError("--bytes 需指定 --raw 或 --safe")
    else:
        bounds = None
    if args.safe:
        from .diagnostics import safe_read
        safe_read(f, out, info, lines, bounds=bounds, physical=physical)
    else:
        start, _ = line_range(lines)
        index = 1 if physical else 2
        anchor = next(((row[0], row[index]+1) for row in reversed(rows) if row[index]+1 < start), None)
        read_handle(f, out, lines=lines, info=info, anchor=anchor, physical=physical)


def replay(args, folder, meta, op, inspect):
    key = "stderr" if args.stderr else args.stream
    keys = list(meta["streams"]) if args.meta or (args.diagnostics and key is None) else [key or "stdout"]
    report = {}
    if args.diagnostics:
        from .parsers import Budget
        budget = Budget()
    for key in keys:
        if key not in meta["streams"] or key + ".bin" not in meta["managedFiles"]:
            if args.meta:
                continue
            raise ValueError("没有该流的捕获")
        entry = meta["streams"][key]
        encoding = entry.get("encoding", "auto") if args.encoding == "auto" else args.encoding
        require(encoding in ("auto", *ENCODINGS))
        with op(key + ".bin", base=folder) as f:
            verify_stream_id(f, entry)
            rows = read_index(folder, key, entry, op)
            same = encoding == entry.get("encoding") and entry["captureStatus"] == "complete"
            view = None
            if args.errors or ((args.diagnostics or args.around_error is not None)
                               and not (same and entry.get("parserVersion"))):
                from .diagnostics import Preview
                stage = int(key[6:])-1 if key.startswith("stderr") and key[6:] else max(0, len(meta["stages"])-1)
                view = Preview("diagnostic", encoding, stream=key, stage=stage, budget=budget if args.diagnostics else None)
            info = None
            if not (args.meta or args.raw or args.errors or args.diagnostics):
                info = inspect(f, encoding)
                size, digest = info["bytes"], info["sha256"]
            else:
                h = hashlib.sha256()
                while block := f.read(CHUNK):
                    if view:
                        view.feed(block)
                    h.update(block)
                size, digest = f.tell(), h.hexdigest()
            if size != entry["storedBytes"] or digest != entry["storedSha256"]:
                raise ValueError("捕获内容已漂移")
            if args.meta:
                continue
            if view and info:
                f.seek(0)
                while block := f.read(CHUNK):
                    view.feed(block)
            summary = view.result() if view else entry
            if args.diagnostics:
                fields = ("requestedEncoding", "encoding", "bom", "bomAmbiguous", "issue", "issueOffset",
                          "terminalSequenceIncomplete", "parserVersion", "firstDiagnostic", "rootCause",
                          "diagnostics", "diagnosticsTruncated", "frames", "physicalLines")
                report[key] = {k: summary.get(k) for k in fields}
            elif args.errors:
                from .diagnostics import fit_result
                wrapper = {"views": {key: summary}, "capture": meta["capture"]}
                fit_result(wrapper)
                send(dict(capture=meta["capture"], **summary))
            else:
                output(f, args, info, rows if same else [], summary.get("diagnostics", []))
    if args.meta:
        send(meta)
    elif args.diagnostics:
        from .diagnostics import fit_result
        result = dict(id=meta["id"], capture=meta["capture"], streams=report)
        fit_result(result, "streams")
        send(result)
