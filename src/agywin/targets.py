"""逻辑清单与物理双根的映射。宿主路径不接受命令行覆盖。"""

import json
import re
import stat

from . import bindings
from .common import LOCAL, ROOT, checked, config, contents, data, profile_dir, sha, stat_or_none
from .managed_io import Conflict, Corrupt, directory_id, lease_name, read_file

GEMINI = "gemini/config/"
RULE = GEMINI + "rules/agy-windows.md"
SKILL = GEMINI + "skills/agy-windows"
POINTER = "active.json"
LAUNCHER = "d.ps1"


def render_launcher(template, root, control):
    return (template.decode("utf-8")
            .replace("@LEASE@", lease_name(root))
            .replace("@CONTROL@", str(control).replace("'", "''"))
            .encode("utf-8"))


def inventory(source=ROOT):
    policy = config("managed-files")
    if policy.get("schema") != 2 or policy.get("owner") != "agy-win-opt":
        raise Corrupt("受管文件策略无效")
    blobs = {}

    def visit(p, key):
        checked(p, source)
        if stat.S_ISDIR(p.stat().st_mode):
            for f in sorted(p.iterdir()):
                if f.name != "__pycache__":
                    visit(f, key + "/" + f.name)
        else:
            blobs[key] = contents(p, source)

    for item in policy["release"]:
        visit(source / item, item)
    for item, key in policy["integration"].items():
        visit(source / item, key)
    return blobs


def fingerprint(blobs):
    return sha(data({p: sha(b) for p, b in sorted(blobs.items())}))


def order(key):
    rank = 4 if key == POINTER else 3 if key == LAUNCHER else (
        2 if key.startswith(GEMINI) else 1 if key.startswith("bindings/") else 0
    )
    return rank, key


def delta(previous, new):
    actions = {}
    for key in sorted(previous.keys() | new.keys(), key=order):
        before, after = previous.get(key), new.get(key)
        if before != after:
            intent = (
                "create" if before is None else "delete" if after is None else "replace"
            )
            actions[key] = dict(intent=intent, before=before, after=after)
    return actions


class Targets:
    def __init__(self, name, base, host, integration, state):
        self.name = name
        self.base = base
        self.host = checked(host, host)
        self.integration = checked(integration, integration)
        self.state = checked(state, state)
        self.active = checked(state / "ownership.json", state)
        self.pending = checked(state / "pending.json", state)

    def target(self, key):
        if not re.fullmatch(
            r"(?:releases/[a-f0-9]{64}/.+|gemini/config/(?:rules/agy-windows\.md|"
            r"skills/agy-windows/.+)|bindings/[a-f0-9]{64}\.json|d\.ps1|active\.json)",
            key,
        ):
            raise Corrupt("清单目标无效")
        root, rel = (
            (self.integration, key[len(GEMINI) :])
            if key.startswith(GEMINI)
            else (self.host, key)
        )
        path = checked(rel, root)
        if path.relative_to(root).as_posix() != rel:
            raise Corrupt("非规范清单目标")
        return path

    def file(self, key):
        path = self.target(key)
        return read_file(
            path, self.integration if key.startswith(GEMINI) else self.host
        )[0]

    def reserved(self):
        # 只枚举项目独占的子树。其他规则、技能和配置完全不参与清理。
        def walk(path, base, key):
            s = stat_or_none(checked(path, base))
            if s is None:
                return
            if stat.S_ISDIR(s.st_mode):
                directory_id(path, base)
                for child in path.iterdir():
                    yield from walk(child, base, key + "/" + child.name)
            else:
                yield key

        for tree in ("releases", "bindings"):
            yield from walk(self.host / tree, self.host, tree)
        yield from walk(
            self.integration / "skills/agy-windows", self.integration, SKILL
        )
        for key in (POINTER, RULE, LAUNCHER):
            if stat_or_none(self.target(key)) is not None:
                yield key

    def payload(self, source, snapshot=None):
        if snapshot is None:
            snapshot = bindings.snapshot({})
        binding = sha(snapshot)
        python = json.loads(snapshot)["tools"]["python"]["resolvedPath"]
        policy = config("managed-files")
        blobs = inventory(source)
        version = fingerprint(blobs)
        release = f"releases/{version}/"
        payload = {
            k if k.startswith(GEMINI) else release + k: v for k, v in blobs.items()
        }
        entry, skill = release + policy["entry"], policy["skill"]
        if entry not in payload:
            raise Corrupt("缺少发行入口")
        text = payload[skill].decode("utf-8")
        for token, path in (
            ("@AGYWIN_ENTRY@", self.target(entry)),
            ("@PYTHON_EXE@", python),
        ):
            if text.count(token) != 1:
                raise Corrupt("Skill 入口模板无效")
            text = text.replace(token, str(path).replace("'", "''"))
        payload[skill] = text.encode("utf-8")
        template = blobs.get(policy["launcher"])
        if template is None:
            template = contents(ROOT / policy["launcher"])
        payload[LAUNCHER] = render_launcher(template, self.host, self.state)
        payload[f"bindings/{binding}.json"] = snapshot
        payload[POINTER] = data({"release": version, "binding": binding})
        return version, payload

    def plan(self, old, uninstall, source, *, explicit=None, rebind=False):
        previous = old["files"] if old else {}
        binding = None
        if rebind and (uninstall or not old or "binding" not in old):
            raise ValueError("Rebind 需要带工具锁的活动发行")
        if uninstall:
            version, payload, new = None, {}, {}
        else:
            prior = bindings.load(self.host, old["release"])[1] if old and "binding" in old else None
            snapshot = bindings.snapshot(explicit or {}, prior, rebind=rebind)
            binding = sha(snapshot)
            if rebind:
                source = checked("releases/" + old["release"], self.host)
            version, payload = self.payload(source, snapshot)
            if rebind and version != old["release"]:
                raise Corrupt("Rebind 不能切换发行")
            new = {k: v for k, v in previous.items() if k.startswith(("releases/", "bindings/"))}
            for k, blob in payload.items():
                value = sha(blob)
                if k.startswith(("releases/", "bindings/")) and k in previous and previous[k] != value:
                    raise Corrupt("禁止改写不可变发行")
                new[k] = value
        changes = delta(previous, new)
        inspected = set()
        for key in changes:
            path = self.target(key)
            if key not in previous and self.file(key) is not None:
                raise Conflict("未受管文件冲突 " + key)
            root = self.integration if key.startswith(GEMINI) else self.host
            for parent in path.parents:
                if parent in inspected:
                    break
                directory_id(parent, root)
                inspected.add(parent)
                if parent == root:
                    break
        plan = dict(
            area=self.name,
            state="ACTIVE" if old else "EMPTY",
            roots=dict(release=str(self.host), integration=str(self.integration)),
            before=sha(data(old)) if old else None,
            release=version,
            sourceSha256=version,
            bindingId=binding,
            tools=json.loads(snapshot)["tools"] if binding else {},
            launcher=str(self.target(LAUNCHER)),
            action="Uninstall" if uninstall else "RebindApply" if rebind else "Apply",
            changes=changes,
        )
        plan["planId"] = sha(data(plan))
        return plan, old, new, payload


def host_roots():
    return LOCAL / "AgyWin", profile_dir() / ".gemini/config"
