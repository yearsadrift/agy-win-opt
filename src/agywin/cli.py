import argparse
import json
import hashlib
import math
import sys

from .common import DEFAULTS, INSTALLED, area, contents, open_file, project_id, project_path, send, workspace
from .encoding import ENCODINGS, inspect, inspect_handle, read, read_handle


def number(value):
    n = float(value)
    if n < 0 or not math.isfinite(n):
        raise argparse.ArgumentTypeError("请输入非负有限值")
    return n


def parser():
    p = argparse.ArgumentParser(prog="agywin", allow_abbrev=False)
    p.add_argument("--area", help="工作区内独立测试沙箱名称")
    p.add_argument("--workspace", help="显式授权的本地项目目录")
    subs = p.add_subparsers(dest="command", required=True)
    for name in ("inspect", "read", "run", "show", "doctor"):
        q = subs.add_parser(name, allow_abbrev=False)
        if name != "doctor":
            q.add_argument("--encoding", choices=("auto", *ENCODINGS), default="auto")
        if name in ("inspect", "read"):
            q.add_argument("path")
        if name in ("read", "show"):
            g = q.add_mutually_exclusive_group()
            g.add_argument("--raw", action="store_true")
            g.add_argument("--lines")
        if name == "doctor":
            q.add_argument("--quick", action="store_true")
        if name == "show":
            q.add_argument("id")
            q.add_argument("--safe", action="store_true")
            q.add_argument("--stream", default="stdout")
            q.add_argument("--stderr", action="store_true")
            g.add_argument("--meta", action="store_true")
            g.add_argument("--errors", action="store_true")
            g.add_argument("--tail", type=int)
        if name == "run":
            q.add_argument("--mode", choices=("raw", "text", "diagnostic"), default="raw")
            q.add_argument("--data", choices=("json", "ndjson", "csv", "xml", "binary"))
            q.add_argument("--stderr-encoding", choices=ENCODINGS)
            for key in ("timeout", "idle"):
                q.add_argument("--" + key, type=number, default=DEFAULTS[key])
            q.add_argument("--hours", type=number)
            q.add_argument("--max-bytes", type=int)
            q.add_argument("--cwd", default=".")
            q.add_argument("--stdin")
            q.add_argument("--run-id")
            q.add_argument("--no-store", action="store_true")
            q.add_argument("--sensitive", action="store_true")
            q.add_argument("--redact-strict", action="store_true", help="禁存盘且不输出正文")
            q.add_argument("--pipeline", help="多段 argv 的 JSON 文件")
            q.add_argument("argv", nargs=argparse.REMAINDER)
    return p


def show(args):
    from .diagnostics import Preview, safe_read
    from .store import locate, reading, verify_stream_id

    if args.safe and args.raw:
        raise ValueError("--safe 与 --raw 互斥")
    base = area(args.area)
    if args.meta:
        send(locate(base, args.id, args.project)[1])
        return 0
    key = "stderr" if args.stderr else args.stream
    with reading(base, args.id, args.project) as (folder, meta):
        if key not in meta["streams"] or key + ".bin" not in meta["managedFiles"]:
            raise ValueError("没有该流的捕获")
        entry = meta["streams"][key]
        with open_file(key + ".bin", base=folder) as f:
            verify_stream_id(f, entry)
            info = None
            if args.errors or args.raw:
                h = hashlib.sha256()
                if args.errors:
                    view = Preview("diagnostic", args.encoding)
                while block := f.read(DEFAULTS["chunkBytes"]):
                    h.update(block)
                    if args.errors:
                        view.feed(block)
                size, digest = f.tell(), h.hexdigest()
            else:
                info = inspect_handle(f, args.encoding)
                size, digest = info["bytes"], info["sha256"]
            if size != entry["storedBytes"] or digest != entry["storedSha256"]:
                raise ValueError("捕获内容已漂移")
            if args.errors:
                send(dict(capture=meta["capture"], **view.result()))
            else:
                lines = args.lines
                if args.tail is not None:
                    if args.tail < 1:
                        raise ValueError("tail 须为正整数")
                    if info is None:
                        raise ValueError("tail 需要文本模式")
                    counts = info["newlines"]
                    if not counts:
                        raise ValueError("请指定有效编码")
                    total = sum(counts[k] for k in ("lf", "cr", "crlf")) + int(not counts["terminal"])
                    lines = str(max(1, total - args.tail + 1)) + ":"
                if args.safe:
                    safe_read(f, sys.stdout.buffer, info, lines)
                else:
                    read_handle(f, sys.stdout.buffer, args.encoding, args.raw, lines, info=info)
    return 0 if meta["capture"] == "complete" else 125


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if INSTALLED and args.command != "doctor":
            from .bindings import running

            with running():
                return dispatch(args)
        return dispatch(args)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        if sys.stderr:
            send(
                dict(
                    status="error",
                    error=type(exc).__name__,
                    message="敏感任务失败" if getattr(args, "sensitive", False) or getattr(args,"redact_strict",False) else str(exc)[:500],
                ),
                sys.stderr.buffer,
            )
        return 125


def dispatch(args):
    if args.command == "doctor":
        from .doctor import doctor

        report = doctor(args.quick, args.area)
        send(report)
        return 1 if report["status"] in ("FAIL", "UNKNOWN") else 0
    args.work = workspace(args.workspace)
    args.project = project_id(args.work)
    if args.command in ("inspect", "read"):
        args.path = project_path(args.path, args.work)
    if args.command == "inspect":
        send(inspect(args.path, args.encoding, base=args.work))
    elif args.command == "read":
        read(args.path, sys.stdout.buffer, args.encoding, args.raw, args.lines, base=args.work)
    elif args.command == "run":
        from .runner import execute

        from .store import limits

        limits(args.max_bytes, args.hours)
        if args.pipeline:
            if args.argv:
                raise ValueError("管道清单与命令行互斥")
            stages = json.loads(contents(project_path(args.pipeline, args.work), args.work))
        elif args.argv[:1] == ["--"]:
            stages = [args.argv[1:]]
        else:
            raise ValueError("命令前需要 --")
        return execute(args, stages)
    elif args.command == "show":
        return show(args)
    return 0
