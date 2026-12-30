"""工具发现只读，PATH 只供审阅。绑定文件以规范 JSON 字节的 SHA-256 命名。"""

from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import re
import subprocess
import sys
import winreg

from .common import (
    INSTALLED, local_app_data, ROOT, STATE_ROOT, config, contents, data, known_folder,
    checked, lexical, local, open_file, sha, stat_or_none,
)
from .managed_io import identity, lease, read_file, streams

LOCAL: Path | None = None
POLICY = config("tool-policy")
if POLICY["schema"] != 3:
    raise ValueError("需要工具策略 schema 3")
TOOLS = POLICY["tools"]
CORE = {k for k, spec in TOOLS.items() if spec["required"]}
HEX = re.compile("[a-f0-9]{64}")


class ToolError(ValueError):
    def __init__(self, code, name):
        self.code = code
        super().__init__(f"{code}: {name}")


def overrides(items, filename):
    values = {}
    if filename is not None:
        path = lexical(filename)
        if not path.is_absolute():
            path = Path.cwd() / path
        values = json.loads(contents(path, path.parent))
        if not isinstance(values, dict):
            raise ValueError("工具覆盖须为 JSON 对象")
    for item in items or []:
        name, sep, value = item.partition("=")
        if not sep or name in values:
            raise ValueError("工具覆盖重复或格式错误 " + name)
        values[name] = value
    for name, value in values.items():
        if name not in TOOLS:
            raise ValueError("未知工具 " + name)
        if value is not None:
            executable(value)
    return values


def executable(value):
    p = lexical(value)
    local(p)
    if p.suffix.lower() != ".exe" or "windowsapps" in str(p).lower().split("\\"):
        raise ValueError("需要本地 exe，拒绝 WindowsApps")
    return p


def python_registry():
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Python\PythonCore\3.14\InstallPath") as key:
                yield Path(winreg.QueryValueEx(key, "ExecutablePath")[0])
        except OSError:
            continue


def hints(name, *, report=False):
    spec = TOOLS[name]
    for hint in spec["discover"]:
        if hint == "interpreter":
            yield Path(sys.executable), "interpreter"
        elif hint == "python_core" and report:
            for p in python_registry():
                yield p, "registry"
        elif hint == "winget":
            root = (LOCAL or local_app_data()) / "Microsoft/WinGet"
            yield root / "Links" / (name + ".exe"), "winget"
            if "package" in spec:
                package = spec["package"] + "_Microsoft.Winget.Source_8wekyb3d8bbwe"
                yield root / "Packages" / package / (name + ".exe"), "winget"
        elif hint == "path_candidate" and report:
            for entry in os.environ.get("PATH", "").split(";"):
                try:
                    folder = lexical(entry)
                    local(folder)
                    if not folder.is_relative_to(Path.cwd()) and not folder.is_relative_to(ROOT):
                        yield folder / (name + ".exe"), "path_candidate"
                except (OSError, ValueError):
                    continue
        elif "/" in hint:
            kind, rel = hint.split("/", 1)
            if kind == "program_files":
                base = known_folder("905E63B6-C1BF-494E-B29C-65B732D3D21A")
            elif kind == "system32":
                base = known_folder("1AC14E77-02E7-4E5D-B744-2EB1AE5198B7")
            elif kind == "python_dir":
                base = Path(sys.executable).parent
            else:
                base = LOCAL or local_app_data()
            yield base / rel, "known_folder"


@contextmanager
def inspect_exe(value, source):
    path = executable(value)
    target = executable(path.resolve(strict=True))
    if source == "path_candidate" and (
        target.is_relative_to(Path.cwd()) or target.is_relative_to(ROOT)
    ):
        raise ValueError("忽略工作区 PATH 候选")
    if source == "winget" and not target.is_relative_to((LOCAL or local_app_data()) / "Microsoft/WinGet"):
        raise ValueError("WinGet 目标越界")
    if source == "known_folder" and path != target:
        raise ValueError("固定位置指向其他路径")
    with open_file(target, base=target.parent, linked=True) as f:
        token = identity(msvcrt.get_osfhandle(f.fileno()))
        yield dict(path=str(path), resolvedPath=str(target), source=source, **token,
                   sha256=hashlib.file_digest(f, "sha256").hexdigest())


def candidates(name, explicit, *, report=False):
    seen = set()
    if name in explicit:
        if explicit[name] is None:
            return
        with inspect_exe(explicit[name], "explicit") as row:
            seen.add(Path(row["path"]))
            yield row
        if not report:
            return
    for path, source in hints(name, report=report):
        if path in seen:
            continue
        seen.add(path)
        try:
            with inspect_exe(path, source) as row:
                yield row
        except (ValueError, OSError):
            continue


def discover(explicit):
    tools = {}
    missing: list[str] = []
    optional: list[str] = []
    for name in TOOLS:
        rows = list(candidates(name, explicit, report=True))
        selected = next((r for r in rows if r["source"] != "path_candidate"), None)
        tools[name] = dict(required=name in CORE, candidates=rows, selected=selected)
        if not selected:
            (missing if name in CORE else optional).append(name)
    return dict(readOnly=True, tools=tools, missingCore=missing, missingOptional=optional,
                status="FAIL" if missing else "WARN" if optional else "PASS")


def canonical(tools):
    return data({"schema": 1, "tools": {k: dict(sorted(v.items())) for k, v in sorted(tools.items())}})


def validate_python(row):
    policy = TOOLS["python"]
    flags = policy["flags"]
    path = Path(row["resolvedPath"])
    if path == Path(sys.executable).resolve():
        if ".".join(map(str, sys.version_info[:2])) != policy["version"]:
            raise ValueError("需要 Python " + policy["version"])
        return
    # 只有明确指定或已绑定且通过身份核验的解释器才能运行版本探针。
    code = ("import sys;f=sys.flags;print('%d.%d'%(sys.version_info[:2]) "
            "if f.isolated and f.dont_write_bytecode and f.no_site and f.utf8_mode else '')")
    result = subprocess.run([path, *flags, "-c", code], cwd=ROOT, input=b"",
                            capture_output=True, timeout=12)
    if result.returncode or result.stdout.strip() != policy["version"].encode():
        raise ValueError("解释器必须支持 Python 3.14 -I -B -S -X utf8")


NODE_PACKAGES = {"npm": "npm", "npx": "npm", "yarn": "yarn", "pnpm": "pnpm", "eslint": "eslint"}


def node_entry(node, name, pins):
    """只接受绑定 node 同级固定包，按 package.json 的 bin 归属锁定入口。"""
    package = NODE_PACKAGES[name]
    root = node.parent / "node_modules" / package

    def pin(path):
        f = pins.enter_context(open_file(path, base=root))
        h = msvcrt.get_osfhandle(f.fileno())
        streams(h)
        return f, identity(h)

    doc, manifest = pin(root / "package.json")
    raw = doc.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        raise ValueError("工具清单过大")
    spec = json.loads(raw)
    if not isinstance(spec, dict) or spec.get("name") != package:
        raise ValueError("包名不符")
    entry = spec.get("bin")
    if isinstance(entry, dict):
        entry = entry.get(name)
    elif name != package:
        raise ValueError("缺少独立入口")
    if not isinstance(entry, str):
        raise ValueError("缺少脚本入口")
    rel = lexical(entry)
    if rel.anchor or rel.suffix.lower() not in (".js", ".mjs", ".cjs"):
        raise ValueError("拒绝未知脚本布局")
    script, token = pin(root / rel)
    return dict(path=str(root / rel), manifest=dict(**manifest, sha256=sha(raw)),
                **token, sha256=hashlib.file_digest(script, "sha256").hexdigest())


def adapters(row):
    result = {}
    for name in NODE_PACKAGES:
        try:
            with ExitStack() as pins:
                result[name] = node_entry(Path(row["resolvedPath"]), name, pins)
        except (OSError, ValueError, RecursionError):
            continue
    return result


def node_cli(name):
    node = resolve_tool("node")
    row = runtime_tools()["node"] if INSTALLED else {}
    entry = row.get("adapters", {}).get(name)
    if not entry:
        raise ToolError("MISSING_OPTIONAL", name)
    return node, entry["path"]


@contextmanager
def verified(name, row):
    with ExitStack() as stack:
        try:
            current = stack.enter_context(inspect_exe(row["path"], row["source"]))
            if name == "node" and "adapters" in row:
                current["adapters"] = {
                    key: node_entry(Path(current["resolvedPath"]), key, stack)
                    for key in row["adapters"]
                }
        except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
            raise ToolError("TOOL_DRIFT", name) from exc
        if row != current:
            raise ToolError("TOOL_DRIFT", name)
        yield Path(row["resolvedPath"])


def snapshot(explicit, previous=None, *, rebind=False):
    tools = {}
    for name in TOOLS:
        old = (previous or {}).get(name)
        if old and name not in explicit and not rebind:
            with verified(name, old) as bound:
                if (name == "python" and old["source"] == "interpreter"
                        and bound != Path(sys.executable).resolve(strict=True)):
                    tools[name] = next(candidates(name, {}))
                else:
                    tools[name] = old
        else:
            selected = None
            if old and name not in explicit and name != "python":
                try:
                    with inspect_exe(old["path"], old["source"]) as row:
                        selected = row
                except FileNotFoundError:
                    pass
            if not selected and (previous is None or name in explicit or rebind):
                selected = next(candidates(name, explicit), None)
            if selected:
                if name == "node" and (scripts := adapters(selected)):
                    selected["adapters"] = scripts
                tools[name] = selected
        if name in CORE and name not in tools:
            raise ToolError("MISSING_CORE", name)
    return canonical(tools)


def load(root, release=None):
    try:
        pointer_id, raw = read_file(root / "active.json", root)
        pointer = json.loads(raw)
        key = pointer["binding"]
        if (set(pointer) != {"release", "binding"} or not HEX.fullmatch(key)
                or not HEX.fullmatch(pointer["release"]) or raw != data(pointer)
                or (release and release != pointer["release"])):
            raise ValueError("活动指针无效")
        filename = f"bindings/{key}.json"
        lock_id, raw = read_file(root / filename, root)
        tools = json.loads(raw)["tools"]
        if (sha(raw) != key or raw != canonical(tools)
                or not CORE <= tools.keys() <= TOOLS.keys()):
            raise ValueError("绑定快照无效")
        control = control_root(root)
        _, owner_raw = read_file(control / "ownership.json", control)
        owner = json.loads(owner_raw)
        if (owner["release"] != pointer["release"] or owner["binding"] != key
                or owner["identities"]["active.json"] != pointer_id
                or owner["identities"][filename] != lock_id):
            raise ValueError("活动指针或绑定归属不符")
        return key, tools
    except (OSError, ValueError, AttributeError, TypeError, KeyError) as exc:
        raise ToolError("TOOL_DRIFT", "active.json / binding") from exc


_active: ContextVar[dict | None] = ContextVar("active", default=None)


def control_root(root):
    if root.name == "host" and root.parent.parent.name == ".sandbox":
        return root.parent / "control"
    return root / "control"


def runtime_tools():
    current = _active.get()
    return current["tools"] if current else load(STATE_ROOT, ROOT.name)[1]


@contextmanager
def running():
    """在入口持有共享租约和已校验的程序文件句柄，直至 Job 完成。"""
    with lease(STATE_ROOT), ExitStack() as pins:
        control = control_root(STATE_ROOT)
        if stat_or_none(checked("pending.json", control)):
            raise ValueError("TRANSACTION_PENDING")
        tools = runtime_tools()
        token = _active.set(dict(tools=tools, pins=pins, paths={}))
        try:
            python = resolve_tool("python")
            if python != Path(sys.executable).resolve(strict=True):
                raise ToolError("TOOL_DRIFT", "python")
            yield
        finally:
            _active.reset(token)


def resolve_tool(name, tools=None):
    if name not in TOOLS:
        raise ValueError("未固定的工具请提供工作区路径或绝对 exe 路径")
    if INSTALLED:
        row = (tools if tools is not None else runtime_tools()).get(name)
        if row:
            active = _active.get()
            if active:
                if name not in active["paths"]:
                    active["paths"][name] = active["pins"].enter_context(verified(name, row))
                return active["paths"][name]
            with verified(name, row) as path:
                return path
    else:
        row = next(candidates(name, {}), None)
        if row:
            return Path(row["resolvedPath"])
    raise ToolError("MISSING_CORE" if name in CORE else "MISSING_OPTIONAL", name)
