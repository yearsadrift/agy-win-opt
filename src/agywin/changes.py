"""文本改动的离线只读核验。基线仅保存契约与摘要，不保存正文。"""

from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import re
import warnings

from .common import project_id, project_target, sha
from .encoding import ENCODINGS, inspect_handle, signature
from .paths import project_file

LIMIT = 16 << 20
HASH = re.compile("[a-f0-9]{64}")


def bounded(f):
    raw = f.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("单文件超过 16 MiB")
    return raw


def relative(work, path):
    if not path or not isinstance(path, str):
        raise ValueError("无效文件名")
    return project_target(path, work).relative_to(work).as_posix()


def decode(raw, encoding):
    mark, declared, _ = signature(raw, encoding)
    if not declared and encoding == "auto":
        auto = inspect_handle(BytesIO(raw))
        if auto["kind"] == "ambiguous":
            raise ValueError("编码不明确，请指定 --encoding")
        if not auto["encoding"]:
            raise ValueError("二进制或编码损坏")
        encoding = auto["encoding"]
    codec = declared or encoding
    text = raw[len(mark):].decode(codec, "strict")
    if "\0" in text or text.startswith("\ufeff") or text.encode(codec) != raw[len(mark):]:
        raise ValueError("含 NUL、重复 BOM 或编码无法往返")
    info = inspect_handle(BytesIO(raw), codec)
    nl = info["newlines"]
    kinds = [kind for kind in ("lf", "crlf", "cr") if nl[kind]]
    return text, dict(bytes=len(raw), sha256=info["sha256"], encoding=codec,
                      bom=mark.hex(), newlines=nl, newline="mixed" if len(kinds) > 1
                      else kinds[0] if kinds else "none", terminal=nl["terminal"])


def newline_changed(before, after):
    # 单行原文没有可沿用的行分隔符。首次分行允许一种风格，末尾换行另行检查。
    return before != after and not (before == "none" and after in ("lf", "crlf"))


def invalid_number(value):
    raise ValueError("JSON 非有限数")


def syntax(path, text, raw):
    ext = Path(path).suffix.lower()
    if ext in (".py", ".pyi", ".pyw"):
        from tokenize import detect_encoding
        actual, _ = detect_encoding(BytesIO(raw).readline)
        if raw.decode(actual) != text:
            raise ValueError("Python 源文件编码声明冲突")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(text, "<verify-change>", "exec", dont_inherit=True)
        return "python"
    if ext == ".json":
        json.loads(text, parse_constant=invalid_number)
        return "json"
    if ext == ".toml":
        import tomllib
        tomllib.loads(text)
        return "toml"
    return None


def baseline(args, project):
    with project_file(args.work, args.baseline) as f:
        doc = json.loads(bounded(f).decode("utf-8"))
    if (not isinstance(doc, dict) or doc.get("project") != project or doc.get("ok") is not True
            or not isinstance(doc.get("files"), list) or not doc["files"]):
        raise ValueError("基线不是本项目成功的 verify-change 报告")
    rows: dict[str, dict] = {}
    for row in doc["files"]:
        if not isinstance(row, dict):
            raise ValueError("基线项无效")
        key = relative(args.work, row.get("path"))
        if (key != row["path"] or key.lower() in rows or row.get("encoding") not in ENCODINGS
                or not isinstance(row.get("sha256"), str) or not HASH.fullmatch(row["sha256"])
                or type(row.get("terminal")) is not bool or row.get("newline") not in ("lf", "crlf", "cr", "none")
                or row.get("bom") not in ("", "efbbbf", "fffe", "feff", "fffe0000", "0000feff")):
            raise ValueError("基线项无效或重复")
        rows[key.lower()] = row
    return rows


def verify(args):
    project = project_id(args.work)
    issues: list[dict] = []
    files: list[dict] = []
    allowed = {}
    for name in args.paths:
        path = relative(args.work, name)
        if path.lower() in allowed:
            raise ValueError("重复文件")
        allowed[path.lower()] = path
    if args.sha256 is not None and (len(allowed) != 1 or not HASH.fullmatch(args.sha256)):
        raise ValueError("--sha256 需要单文件和 64 位小写十六进制")
    with ExitStack() as stack:
        previous = {}
        revision = None
        origins = {}
        renamed = set()
        reported = set()
        targets = dict(allowed)
        if args.head or args.baseline == "HEAD":
            from .git_status import head_entries, head_file, query, repository
            run = stack.enter_context(repository(args.work))
            state = query(run, args.work)
            revision = state["head"]
            if not revision:
                raise ValueError("仓库尚无 HEAD")
            for group in ("staged", "unstaged", "untracked", "conflicted"):
                for item in state[group]:
                    path = relative(args.work, item["path"])
                    key = path.lower()
                    reported.add(key)
                    if allowed and key not in allowed and key not in targets:
                        issues.append(dict(path=path, code="unexpected_file"))
                    targets[key] = path
                    if item.get("originalPath"):
                        origin = relative(args.work, item["originalPath"])
                        origins[key] = origin
                        if item["kind"] == "rename" and origin.lower() != key:
                            renamed.add(origin.lower())
                    if group == "conflicted":
                        issues.append(dict(path=item["path"], code="unresolved_conflict"))
            entries = head_entries(run, revision, (origins.get(k, p) for k, p in targets.items()))
        elif args.baseline is not None:
            previous = baseline(args, project)
            for key, old in previous.items():
                targets[key] = old["path"]
            if allowed.keys() - previous.keys():
                raise ValueError("指定文件不在基线中")
        elif not allowed:
            raise ValueError("需要文件、--baseline 或 --head")

        for key, path in targets.items():
            if key in renamed and key not in reported:
                continue
            old = previous.get(key)
            row = dict(path=path)
            files.append(row)

            def issue(code, **detail):
                issues.append(dict(path=path, code=code, **detail))

            if revision:
                try:
                    matches = entries.get(origins.get(key, path).lower(), [])
                    if len(matches) > 1:
                        issue("ambiguous_head_path")
                        continue
                    if matches:
                        source, spec = matches[0]
                        if source != path:
                            row["originalPath"] = source
                        _, old = decode(head_file(run, spec, LIMIT), args.encoding)
                except (ValueError, OSError):
                    issue("invalid_head_file")
                    continue
            try:
                with project_file(args.work, path) as f:
                    raw = bounded(f)
            except FileNotFoundError:
                issue("missing_file")
                continue
            except (OSError, ValueError) as exc:
                issue("unsafe_or_unreadable", reason=str(exc))
                continue
            mark = signature(raw, "auto")[0].hex()
            if old and old["bom"] != mark:
                issue("bom_changed", expected=old["bom"], actual=mark)
            try:
                codec = old["encoding"] if old and args.encoding == "auto" and old["bom"] == mark else args.encoding
                text, contract = decode(raw, codec)
            except ValueError as exc:
                row.update(bytes=len(raw), sha256=sha(raw), bom=mark)
                issue("invalid_encoding", offset=getattr(exc, "start", None), reason=str(exc))
            else:
                row.update(contract)
                if contract["newline"] == "mixed":
                    issue("mixed_newlines")
                if old:
                    if newline_changed(old["newline"], contract["newline"]):
                        issue("newline_changed", expected=old["newline"], actual=contract["newline"])
                    for field in ("encoding", "terminal"):
                        if old[field] != contract[field]:
                            issue(field + "_changed", expected=old[field], actual=contract[field])
                try:
                    row["syntax"] = syntax(path, text, raw)
                except (ValueError, LookupError, SyntaxError, RecursionError, OverflowError) as exc:
                    issue("syntax_error", line=getattr(exc, "lineno", None),
                          column=getattr(exc, "offset", getattr(exc, "colno", None)))
            if old:
                row.update(beforeSha256=old["sha256"], changed=old["sha256"] != row["sha256"])
                if previous and key not in allowed and row["changed"]:
                    issue("unexpected_file")
            if args.sha256 and key in allowed and row["sha256"] != args.sha256:
                issue("hash_mismatch", expected=args.sha256, actual=row["sha256"])
    return dict(ok=not issues, project=project, head=revision, files=files, issues=issues)
