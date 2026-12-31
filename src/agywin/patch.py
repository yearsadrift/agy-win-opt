"""现有文件的 unified diff 预检。严格坐标，无模糊匹配，无写入入口。"""

import re
import sys

from .changes import bounded, decode, relative
from .common import sha
from .paths import project_file

HEADER = re.compile(r"@@ -([0-9]{1,9})(?:,([0-9]{1,9}))? \+([0-9]{1,9})(?:,([0-9]{1,9}))? @@(?: .*)?")
NO_EOL = r"\ No newline at end of file"


class Mismatch(ValueError):
    def __init__(self, code, **values):
        self.issue = dict(code=code, **values)
        super().__init__(code)


def parse(raw):
    if not raw.endswith(b"\n") or b"\0" in raw:
        raise Mismatch("invalid_patch")
    try:
        lines = raw.decode("utf-8").split("\n")[:-1]
    except UnicodeDecodeError as exc:
        raise Mismatch("invalid_patch_encoding", offset=exc.start) from None
    if len(lines) > 250000:
        raise Mismatch("too_many_lines")
    i = 0
    while i < len(lines):
        git = None
        if lines[i].startswith("diff --git "):
            git = lines[i][11:].removesuffix("\r")
            i += 1
            if i < len(lines) and re.fullmatch(
                    r"index [0-9a-f]+\.\.[0-9a-f]+(?: 100(?:644|755))?\r?", lines[i]):
                i += 1
        if i + 1 >= len(lines) or not lines[i].startswith("--- ") or not lines[i+1].startswith("+++ "):
            raise Mismatch("invalid_file_header", patchLine=i+1)
        old, new = (s[4:].removesuffix("\r").partition("\t")[0] for s in lines[i:i+2])
        if git is not None and git != old + " " + new:
            raise Mismatch("inconsistent_git_header", patchLine=i+1)
        if old.startswith("a/") and new.startswith("b/"):
            old, new = old[2:], new[2:]
        if not old or old != new or old.startswith(("/", "\\")) or ":" in old:
            raise Mismatch("unsupported_target", patchLine=i+1)
        i += 2
        hunks = []
        while i < len(lines) and lines[i].startswith("@@"):
            m = HEADER.fullmatch(lines[i].removesuffix("\r"))
            if not m:
                raise Mismatch("invalid_hunk_header", patchLine=i+1)
            x, a, y, b = (int(v) if v is not None else 1 for v in m.groups())
            start = i + 1
            i += 1
            left: list[tuple[int, str]] = []
            right: list[tuple[int, str]] = []
            change = False
            while len(left) < a or len(right) < b:
                if i >= len(lines) or not lines[i] or lines[i][0] not in " +-":
                    raise Mismatch("hunk_count", patchLine=i+1, hunkLine=start)
                sign, text = lines[i][0], lines[i][1:] + "\n"
                line = i + 1
                i += 1
                if i < len(lines) and lines[i].removesuffix("\r") == NO_EOL:
                    text = text.removesuffix("\n").removesuffix("\r")
                    i += 1
                if sign != "+":
                    left.append((line, text))
                if sign != "-":
                    right.append((line, text))
                change |= sign != " "
            if not change or len(left) != a or len(right) != b:
                raise Mismatch("hunk_count", patchLine=start)
            hunks.append((start, x - int(bool(a)), y - int(bool(b)), left, right))
        if not hunks:
            raise Mismatch("missing_hunk", patchLine=i+1)
        yield old, hunks


def simulate(raw, hunks, encoding):
    text, before = decode(raw, encoding)
    if before["newline"] in ("mixed", "cr"):
        raise Mismatch("unsupported_newline", actual=before["newline"])
    # 只把 LF 及 CRLF 视为行界，保留 Unicode 行分隔符和尾随空格。
    if text.count("\n") > 1000000:
        raise Mismatch("too_many_lines")
    lines = text.split("\n")
    source = [s + "\n" for s in lines[:-1]]
    if lines[-1]:
        source.append(lines[-1])
    length = 0
    result: list[str] = []
    mark = bytes.fromhex(before["bom"])
    for n, (start, x, y, left, right) in enumerate(hunks, 1):
        where = dict(hunk=n, patchLine=start, targetLine=x+1)
        if x < length or x + len(left) > len(source) or y != len(result) + x - length:
            raise Mismatch("hunk_range", **where)
        result.extend(source[length:x])
        # Git 的 UTF-8 上下文有时带文件 BOM。也接受只描述正文的补丁。
        explicit = x == 0 and mark and left and left[0][1].startswith("\ufeff")
        if explicit:
            if y or not right or not right[0][1].startswith("\ufeff"):
                raise Mismatch("bom_changed", **where)
            for group in (left, right):
                group[0] = (group[0][0], group[0][1][1:])
        for index, (pos, expected) in enumerate(left, x):
            actual = source[index]
            if expected != actual:
                code = "newline_mismatch" if expected.rstrip("\r\n") == actual.rstrip("\r\n") else "context_mismatch"
                raise Mismatch(code, hunk=n, patchLine=pos, targetLine=index+1,
                               expectedSha256=sha(expected.encode()), actualSha256=sha(actual.encode()))
        for index, (pos, content) in enumerate(right, y):
            if "\r" in content.removesuffix("\r\n"):
                raise Mismatch("invalid_cr", hunk=n, patchLine=pos, targetLine=index+1)
            if content.startswith("\ufeff") and not index:
                raise Mismatch("bom_changed", hunk=n, patchLine=pos, targetLine=1)
            try:
                content.encode(before["encoding"])
            except UnicodeEncodeError:
                raise Mismatch("unrepresentable", hunk=n, patchLine=pos, targetLine=index+1) from None
            result.append(content)
        length = x + len(left)
    result.extend(source[length:])
    if any(not s.endswith("\n") for s in result[:-1]):
        raise Mismatch("misplaced_no_newline")
    body = "".join(result)
    updated = mark + body.encode(before["encoding"])
    check_text, after = decode(updated, before["encoding"])
    if check_text != body or before["bom"] != after["bom"]:
        raise Mismatch("encoding_changed")
    if after["newline"] == "mixed" or (before["newline"] != "none" and
                                        after["newline"] not in ("none", before["newline"])):
        raise Mismatch("newline_changed", expected=before["newline"], actual=after["newline"])
    if before["terminal"] != after["terminal"] and text and body:
        raise Mismatch("terminal_changed")
    return dict(hunks=len(hunks), before=before, after=after)


def check(args):
    issues, files = [], []
    seen = set()
    try:
        if args.patch == "-":
            raw = bounded(sys.stdin.buffer)
        else:
            with project_file(args.work, args.patch) as f:
                raw = bounded(f)
        for name, hunks in parse(raw):
            try:
                path = relative(args.work, name)
                if path.lower() in seen:
                    raise Mismatch("duplicate_target")
                seen.add(path.lower())
                with project_file(args.work, path) as f:
                    files.append(dict(path=path, **simulate(bounded(f), hunks, args.encoding)))
            except Mismatch as exc:
                issues.append(dict(path=name, **exc.issue))
            except FileNotFoundError:
                issues.append(dict(path=name, code="missing_file"))
            except (UnicodeDecodeError, UnicodeEncodeError) as exc:
                issues.append(dict(path=name, code="invalid_encoding", offset=exc.start))
            except (ValueError, OSError) as exc:
                issues.append(dict(path=name, code="invalid_target", reason=str(exc)))
    except Mismatch as exc:
        issues.append(exc.issue)
    except (ValueError, OSError) as exc:
        issues.append(dict(code="invalid_input", reason=str(exc)))
    return dict(ok=not issues, applicable=not issues, files=files, issues=issues)
