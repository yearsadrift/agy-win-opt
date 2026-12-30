import argparse
import json
import math
import sys

def open_file(*args, **kwargs):
    from .common import open_file as op
    return op(*args, **kwargs)


def inspect_handle(*args, **kwargs):
    from .encoding import inspect_handle as inspect
    return inspect(*args, **kwargs)


def number(value):
    n = float(value)
    if n < 0 or not math.isfinite(n):
        raise argparse.ArgumentTypeError("请输入非负有限值")
    return n


def parser(argv):
    it = iter(argv)
    for cmd in it:
        if cmd in ("--workspace", "--area"):
            next(it, None)
        elif not cmd.startswith(("--area=", "--workspace=")):
            break
    else:
        cmd = ""

    p = argparse.ArgumentParser(prog="agywin", allow_abbrev=False)
    p.add_argument("--area", help="工作区内独立测试沙箱名称")
    p.add_argument("--workspace", help="显式授权的本地项目目录")
    subs = p.add_subparsers(dest="command", required=True)
    names = ("inspect", "read", "run", "show", "runs", "doctor")
    for name in (cmd,) if cmd in names else names:
        q = subs.add_parser(name, allow_abbrev=False)
        if name != cmd:
            continue
        if name == "runs":
            q.add_argument("action", choices=["list"])
            q.add_argument("--limit", type=int, default=10)
        elif name != "doctor":
            from .encoding import ENCODINGS
            q.add_argument("--encoding", choices=("auto", *ENCODINGS), default="auto")
        if name in ("inspect", "read"):
            q.add_argument("path")
        if name in ("read", "show"):
            g = q.add_mutually_exclusive_group()
            (q if name == "show" else g).add_argument("--raw", action="store_true")
            g.add_argument("--lines")
        if name == "doctor":
            q.add_argument("--quick", action="store_true")
        if name == "show":
            q.add_argument("id")
            q.add_argument("--safe", action="store_true")
            stream = q.add_mutually_exclusive_group()
            stream.add_argument("--stream")
            stream.add_argument("--stderr", action="store_true")
            g.add_argument("--diagnostics", action="store_true")
            g.add_argument("--around-error", type=int)
            q.add_argument("--context", type=int)
            g.add_argument("--bytes")
            g.add_argument("--meta", action="store_true")
            g.add_argument("--errors", action="store_true")
            g.add_argument("--tail", type=int)
        if name == "run":
            from .common import DEFAULTS
            q.add_argument("--stream-encoding", action="append", default=[])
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
            q.add_argument("--pipeline", help="多段 argv 的 JSON 文件，最大 256 KiB")
            q.add_argument("--pipeline-json", help="内联 JSON argv 数组，最大 16 KiB")
            q.add_argument("argv", nargs=argparse.REMAINDER)
    return p


def show(args):
    from .common import area, send
    from .store import reading
    from .replay import replay

    if args.raw and (args.safe or args.lines is not None or args.tail is not None or args.errors
                     or args.meta or args.diagnostics or args.around_error is not None or args.encoding != "auto"):
        raise ValueError("--raw 仅可组合 --bytes，拒绝 --safe 或转码")
    if args.context is not None and (args.around_error is None or args.context < 0):
        raise ValueError("--context 需要 --around-error，且不得为负")
    base = area(args.area)
    with reading(base, args.id, args.project, meta_only=args.meta) as (folder, meta):
        if meta["status"] == "running" or meta.get("capture") == "uncommitted":
            send(meta)
            return 0
        replay(args, folder, meta, open_file, inspect_handle)
    return 0 if args.meta or meta["capture"] == "complete" else 125


def pipeline(args):
    from .common import project_path

    if args.pipeline is None and args.pipeline_json is None:
        if args.argv[:1] == ["--"]:
            return [args.argv[1:]]
        raise ValueError("命令前需要 --")
    if args.argv or (args.pipeline is not None and args.pipeline_json is not None):
        raise ValueError("管道清单、内联管道与命令行互斥")
    if args.pipeline is not None:
        with open_file(project_path(args.pipeline, args.work), base=args.work) as f:
            blob = f.read(256 * 1024 + 1)
        if len(blob) > 256 * 1024:
            raise ValueError("管道清单超过 256 KiB")
    else:
        blob = args.pipeline_json.encode()
        if len(blob) > 16 * 1024:
            raise ValueError("内联管道超过 16 KiB")
    stages = json.loads(blob)
    if (not isinstance(stages, list) or not 1 <= len(stages) <= 16
            or any(not isinstance(row, list) or not row or not row[0] or
                   not all(isinstance(x, str) and "\0" not in x for x in row) for row in stages)):
        raise ValueError("需要 1 至 16 段非空字符串 argv 数组，禁止 NUL")
    return stages


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    args = parser(argv).parse_args(argv)
    from .common import INSTALLED, send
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
    from .common import area, project_id, project_path, send, workspace
    if args.command == "doctor":
        from .doctor import doctor

        report = doctor(args.quick, args.area)
        send(report)
        return 1 if report["status"] in ("FAIL", "UNKNOWN") else 0
    args.work = workspace(args.workspace)
    args.project = project_id(args.work)
    if args.command in ("inspect", "read"):
        from .encoding import inspect, read
        args.path = project_path(args.path, args.work)
    if args.command == "inspect":
        send(inspect(args.path, args.encoding, base=args.work))
    elif args.command == "read":
        read(args.path, sys.stdout.buffer, args.encoding, args.raw, args.lines, base=args.work)
    elif args.command == "run":
        from .runner import execute

        return execute(args, pipeline(args))
    elif args.command == "runs":
        from .store import list_runs
        send(dict(runs=list_runs(area(args.area), args.project, args.limit)))
    elif args.command == "show":
        return show(args)
    return 0
