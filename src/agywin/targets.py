"""逻辑清单与物理双根的映射。宿主路径不接受命令行覆盖。"""

import re
import stat
import sys

from .common import LOCAL, ROOT, checked, config, contents, data, profile_dir, sha, stat_or_none
from .managed_io import Conflict, Corrupt, directory_id, read_file

GEMINI = "gemini/config/"
RULE = GEMINI + "rules/agy-windows.md"
SKILL = GEMINI + "skills/agy-windows"
POINTER = "active.json"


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
    return (2 if key == POINTER else int(key.startswith(GEMINI)), key)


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
            r"skills/agy-windows/.+)|active\.json)",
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
        # 只枚举项目独占的两个子树。其他规则、技能和配置完全不参与清理。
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

        yield from walk(self.host / "releases", self.host, "releases")
        yield from walk(
            self.integration / "skills/agy-windows", self.integration, SKILL
        )
        for key in (POINTER, RULE):
            if stat_or_none(self.target(key)) is not None:
                yield key

    def payload(self, source):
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
            ("@PYTHON_EXE@", sys.executable),
        ):
            if text.count(token) != 1:
                raise Corrupt("Skill 入口模板无效")
            text = text.replace(token, str(path).replace("'", "''"))
        payload[skill] = text.encode("utf-8")
        payload[POINTER] = data({"release": version})
        return version, payload

    def plan(self, old, uninstall, source):
        previous = old["files"] if old else {}
        if uninstall:
            version, payload, new = None, {}, {}
        else:
            version, payload = self.payload(source)
            new = {k: v for k, v in previous.items() if k.startswith("releases/")}
            for k, blob in payload.items():
                value = sha(blob)
                if k.startswith("releases/") and k in previous and previous[k] != value:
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
            action="Uninstall" if uninstall else "Apply",
            changes=changes,
        )
        plan["planId"] = sha(data(plan))
        return plan, old, new, payload


def host_roots():
    return LOCAL / "AgyWin", profile_dir() / ".gemini/config"
