"""在显式工作根执行固定 Git 只读命令。原始 stderr 与配置值不进入报告。"""

from contextlib import contextmanager, ExitStack
import os
import re
import stat
import subprocess as sp

from . import bindings
from .common import project_target
from .diagnostics import clean
from .paths import project_file, walk


def environment(exe):
    system = bindings.known_folder("1AC14E77-02E7-4E5D-B744-2EB1AE5198B7")
    return dict(SYSTEMROOT=str(system.parent), WINDIR=str(system.parent),
                PATH=os.pathsep.join((str(exe.parent), str(system))),
                GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="NUL", GIT_ATTR_NOSYSTEM="1",
                GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
                GIT_ALLOW_PROTOCOL="", GIT_LITERAL_PATHSPECS="1", LC_ALL="C")


def guard_tree(stack, work):
    """Git 会自行打开索引和对象。启动前检查目录项，重解析点只看属性。"""
    from .common import AREA_ROOT, STATE_ROOT
    pending = [work]
    while pending:
        folder = pending.pop()
        with os.scandir(folder) as items:
            for item in items:
                path = folder / item.name
                if path in (AREA_ROOT, STATE_ROOT):
                    continue
                flags = item.stat(follow_symlinks=False).st_file_attributes
                if flags & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError("Git 工作树或元数据含重解析点")
                if flags & stat.FILE_ATTRIBUTE_DIRECTORY:
                    _, directory = walk(stack, path, path)
                    if not directory:
                        raise ValueError("Git 目录漂移")
                    pending.append(path)


@contextmanager
def repository(work):
    with ExitStack() as stack:
        if bindings.INSTALLED:
            row = bindings.runtime_tools().get("git")
        else:
            row = next(bindings.candidates("git", {}), None)
        if not row:
            raise bindings.ToolError("MISSING_OPTIONAL", "git")
        exe = stack.enter_context(bindings.verified("git", row))
        if exe.is_relative_to(work) or row["source"] == "path_candidate":
            raise bindings.ToolError("TOOL_DRIFT", "git")
        git = project_target(".git", work)
        try:
            _, directory = walk(stack, git, work)
            if not directory:
                raise ValueError("拒绝外部 gitdir")
            config = stack.enter_context(project_file(work, git / "config"))
        except FileNotFoundError:
            raise ValueError("工作根不是独立 Git 仓库") from None
        guard_tree(stack, work)
        for name in ("commondir", "config.worktree", "objects/info/alternates",
                     "objects/info/http-alternates"):
            try:
                walk(stack, git / name, work)
            except FileNotFoundError:
                continue
            raise ValueError("不支持仓库重定向或外部对象库")
        env = environment(exe)
        flags = [exe, "--no-pager", "--no-optional-locks", "--no-replace-objects",
                 "-c", "core.quotepath=false", "-c", "core.fsmonitor=false",
                 "-c", "core.hooksPath=NUL", "-c", "core.untrackedCache=false",
                 "-c", "core.excludesFile=NUL", "-c", "core.attributesFile=NUL",
                 "-c", "maintenance.auto=false", "-c", "gc.auto=0",
                 "-c", "log.showSignature=false", "-c", "diff.external="]

        def run(*args, source=b"", probe=False):
            cwd = exe.parent if probe else work
            prefix = [] if probe else ["--git-dir=" + str(git), "--work-tree=" + str(work)]
            try:
                proc = sp.run([*flags, *prefix, *args], cwd=cwd, env=env, input=source,
                              stdout=sp.PIPE, stderr=sp.DEVNULL, timeout=30,
                              creationflags=sp.CREATE_NO_WINDOW)
            except sp.TimeoutExpired:
                raise ValueError("Git 只读查询超时") from None
            if proc.returncode:
                raise ValueError(f"Git 只读查询失败 ({proc.returncode})")
            return proc.stdout

        raw = config.read(2**20 + 1)
        if len(raw) > 2**20:
            raise ValueError("Git 配置过大")
        keys = run("config", "--file", "-", "--no-includes", "--name-only", "--list",
                   "-z", source=raw, probe=True)
        for key in keys.lower().split(b"\0"):
            if (key.startswith((b"include.", b"includeif.", b"filter."))
                    or key in (b"core.worktree", b"core.alternaterefscommand",
                               b"core.fsmonitor", b"extensions.worktreeconfig")):
                raise ValueError("拒绝可执行过滤器、外部配置或仓库重定向")
        yield run


def parse(raw, work):
    if not raw.endswith(b"\0"):
        raise ValueError("Git 状态记录不完整")
    fields = iter(raw[:-1].decode("utf-8").split("\0"))
    headers = {}
    groups: dict[str, list] = {k: [] for k in ("staged", "unstaged", "untracked", "conflicted")}
    for record in fields:
        if record.startswith("# "):
            name, _, value = record[2:].partition(" ")
            headers[name] = value
            continue
        kind = record[:1]
        if kind == "?" and record.startswith("? "):
            path = record[2:]
            item = dict(path=path, xy="??", kind="untracked")
            groups["untracked"].append(item)
        elif kind in ("1", "2", "u"):
            count = {"1": 8, "2": 9, "u": 10}[kind]
            parts = record.split(" ", count)
            if len(parts) != count + 1 or len(parts[1]) != 2:
                raise ValueError("Git 路径记录不完整")
            xy, path = parts[1], parts[-1]
            item = dict(path=path, xy=xy, submodule=parts[2],
                        kind="conflict" if kind == "u" else "ordinary")
            if kind == "2":
                score, old = parts[-2], next(fields, None)
                if not old or not re.fullmatch("[RC][0-9]{1,3}", score):
                    raise ValueError("Git 更名/复制路径不完整")
                item.update(originalPath=old, kind="rename" if score[0] == "R" else "copy",
                            score=int(score[1:]))
            if kind == "u":
                groups["conflicted"].append(item)
            else:
                if xy[0] != ".":
                    groups["staged"].append(item)
                if xy[1] != ".":
                    groups["unstaged"].append(item)
        else:
            raise ValueError("无法识别 Git 状态记录")
        if not path:
            raise ValueError("Git 路径为空")
        item.update(nonAscii=not path.isascii(), wildcards=sorted(set(path) & set("[]*?")))
    branch = headers.get("branch.head")
    oid = headers.get("branch.oid", "")
    if not branch or not re.fullmatch(r"\(initial\)|[a-f0-9]{40}(?:[a-f0-9]{24})?", oid):
        raise ValueError("Git 分支状态不完整")
    detached = branch == "(detached)"
    ab = re.fullmatch(r"\+(\d+) -(\d+)", headers.get("branch.ab", ""))
    upstream = headers.get("branch.upstream")
    return dict(root=str(work), branch=None if detached else clean(branch), detached=detached,
                head=None if oid == "(initial)" else oid, upstream=clean(upstream) if upstream else None,
                ahead=int(ab[1]) if ab else None, behind=int(ab[2]) if ab else None, **groups)


def query(run, work):
    return parse(run("status", "--porcelain=v2", "-z", "--branch", "--ahead-behind",
                     "--untracked-files=all", "--ignore-submodules=all"), work)


def status(work):
    with repository(work) as run:
        report = query(run, work)
        for group in ("staged", "unstaged", "untracked", "conflicted"):
            for item in report[group]:
                for field in ("path", "originalPath"):
                    if field in item:
                        item[field] = clean(item[field])
        return report


def head_entries(run, revision, paths):
    """在固定提交中只保留待查路径。即使有精确命中，也不能忽略另一种大小写。"""
    wanted = {path.lower() for path in paths}
    entries: dict[str, list] = {}
    if not wanted:
        return entries
    raw = run("ls-tree", "-r", "-t", "-z", "--full-tree", revision)
    if raw and not raw.endswith(b"\0"):
        raise ValueError("HEAD 树记录不完整")
    for record in raw.split(b"\0"):
        if not record:
            continue
        spec, sep, name = record.partition(b"\t")
        if not sep or not name:
            raise ValueError("HEAD 树路径缺失")
        path = name.decode()
        key = path.lower()
        if key in wanted:
            entries.setdefault(key, []).append((path, spec))
    return entries


def head_file(run, spec, limit):
    """只取固定提交里的普通 blob，拒绝符号链接、目录及子模块。"""
    if not re.fullmatch(rb"100(?:644|755) blob [a-f0-9]{40}(?:[a-f0-9]{24})?", spec):
        raise ValueError("HEAD 路径并非唯一普通文件")
    oid = spec.split()[-1].decode("ascii")
    if int(run("cat-file", "-s", oid)) > limit:
        raise ValueError("HEAD 文件超过核验上限")
    return run("cat-file", "blob", oid)
