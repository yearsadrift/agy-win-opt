"""沙箱与双根宿主共用事务。pending 是提交边界，归档记录可重放的逐步身份凭据。"""

import argparse
import base64
from contextlib import ExitStack
from copy import deepcopy
from enum import StrEnum
import json
import re
import sys
from pathlib import Path
import uuid

from . import bindings
from .common import ROOT, area, atomic as save, checked, data, sha, stat_or_none
from .managed_io import (
    Conflict,
    Corrupt,
    atomic,
    directory_id,
    lease,
    read_file,
    require,
    serialized,
)
from .managed_io import atomic as publish_marker
from .targets import (
    GEMINI,
    LAUNCHER,
    POINTER,
    SKILL,
    host_roots,
    Targets,
    delta,
    fingerprint as fingerprint,
    inventory as inventory,
)


class State(StrEnum):
    EMPTY = "EMPTY"
    ACTIVE = "ACTIVE"
    APPLYING = "APPLYING"
    ROLLING_BACK = "ROLLING_BACK"
    UNINSTALLING = "UNINSTALLING"
    CLEANUP_PENDING = "CLEANUP_PENDING"
    CONFLICT = "CONFLICT"
    CORRUPT = "CORRUPT"


MAX_DEPTH = 128
OWNER = "ownership.json"


def checksum(record):
    return record["sha256"] if record else None


def step(before, after, original):
    return dict(
        intent="create" if before is None else "delete" if after is None else "replace",
        before=before,
        after=after,
        original=original,
        started=False,
        published=None,
        done=False,
        undoStarted=False,
        restored=None,
        undone=False,
    )


def seal(info):
    return data(dict(sha256=sha(data(info)), transaction=info))


def receipt(info):
    return info.get(
        "live", dict(manifest=info["new"], owner=info["owner"]["published"])
    )


def backup(info, key):
    raw = base64.b64decode(info["backups"][key], validate=True)
    if sha(raw) != info["changes"][key]["before"]:
        raise Corrupt("归档备份字节损坏")
    return raw


def valid_pointer(manifest):
    files = manifest["files"]
    pointer = {"release": manifest["release"]}
    if "binding" in manifest:
        key = manifest["binding"]
        if (not bindings.HEX.fullmatch(key) or files.get(f"bindings/{key}.json") != key
                or LAUNCHER not in files):
            return False
        pointer["binding"] = key
    elif LAUNCHER in files or any(k.startswith("bindings/") for k in files):
        return False
    return files.get(POINTER) == sha(data(pointer))


def check_manifest(value, name):
    if value is None:
        return
    files, ids = value["files"], value["identities"]
    if (
        value["owner"] != "agy-win-opt"
        or value["area"] != name
        or not re.fullmatch("[a-f0-9]{64}", value["release"])
        or not valid_pointer(value)
        or set(files) != set(ids)
        or not any(k.startswith("releases/" + value["release"] + "/") for k in files)
    ):
        raise Corrupt("归属清单无效")
    for key, value_hash in files.items():
        if checksum(ids[key]) != value_hash:
            raise Corrupt("文件身份与清单不一致")


class Transaction(Targets):
    anchors: tuple[Path, ...]

    def __init__(self, name, base, host, integration, state):
        super().__init__(name, base, host, integration, state)
        self.roots = [str(host), str(integration)]
        # v0.1.1 会按旧清单格式重读所有已关闭归档，故新记录独立存放。
        self.legacy = checked("transactions", self.state)
        self.transactions = checked("binding-transactions", self.base)
        self._observed: dict[str, dict] = {}

    def boundary(self, path):
        for root in (self.state, self.transactions, self.integration, self.host):
            if path.is_relative_to(root):
                return root
        raise Corrupt("目标越界")

    def require(self, path, expected):
        return require(path, expected, self.boundary(path))

    def archive(self, tx):
        if not re.fullmatch("[a-f0-9]{32}", tx):
            raise Corrupt("事务标识无效")
        old = checked(tx + ".json", self.legacy)
        current = checked(tx + ".json", self.transactions)
        if stat_or_none(old) is not None:
            if stat_or_none(current) is not None:
                raise Corrupt("事务标识重复")
            return old
        return current

    def load_tx(self, tx):
        path = self.archive(tx)
        evidence, raw = read_file(path, path.parent)
        if raw is None:
            raise Corrupt("事务归档缺失 " + tx)
        doc = json.loads(raw)
        info = doc["transaction"]
        if (
            seal(info) != raw
            or info["id"] != tx
            or info["area"] != self.name
            or info["roots"] != self.roots
            or info["schema"] != 2
        ):
            raise Corrupt("归档校验失败 " + tx)
        old, new = info["old"], info["new"]
        if info["phase"] not in (
            State.ACTIVE,
            State.APPLYING,
            State.ROLLING_BACK,
            State.UNINSTALLING,
            State.CLEANUP_PENDING,
        ):
            raise Corrupt("未知事务状态")
        check_manifest(old, self.name)
        if new is not None and new["transaction"] != tx:
            raise Corrupt("事务与目标清单不符")
        changes = delta(old["files"] if old else {}, new["files"] if new else {})
        if not changes or list(info["changes"]) != list(changes):
            raise Corrupt("归档操作集不一致")
        for key, intent in changes.items():
            item = info["changes"][key]
            if any(item[k] != v for k, v in intent.items()):
                raise Corrupt("操作意图损坏")
            if item["original"] != (old["identities"].get(key) if old else None):
                raise Corrupt("原文件身份损坏")
            if item["before"] is not None:
                backup(info, key)
            if (
                item["published"] is not None
                and checksum(item["published"]) != item["after"]
            ):
                raise Corrupt("发布凭据错误")
            if (
                item["restored"] is not None
                and checksum(item["restored"]) != item["before"]
            ):
                raise Corrupt("恢复凭据错误")
        if info["phase"] == State.ACTIVE:
            check_manifest(new, self.name)
            if not new or not info["owner"]["done"]:
                raise Corrupt("活动归档不完整")
        self._observed[tx] = evidence
        return info

    def persist(self, info, create=False):
        path = self.archive(info["id"])
        before = None if create else self._observed[info["id"]]
        self.require(path, before)
        raw = seal(info)
        save(path, raw, checksum(before), base=path.parent)
        evidence, actual = read_file(path, path.parent)
        if actual != raw:
            raise Corrupt("写入后归档校验失败")
        self._observed[info["id"]] = evidence

    def ownership(self):
        _, raw = read_file(self.active, self.state)
        if raw is None:
            return None
        value = json.loads(raw)
        if value is None:
            raise Corrupt("归属清单为空")
        check_manifest(value, self.name)
        return value

    def marker_stage(self, info):
        return self.pending.with_name(".pending-" + info["id"])

    def mark(self, info):
        def record(token):
            info["marker"] = token
            self.persist(info)

        stage = self.marker_stage(info)
        publish_marker(self.pending, data({"id": info["id"]}), None, stage, record, base=self.state)

    def check_control(self, stage=None):
        if stat_or_none(self.state) is not None:
            allowed = {p.name for p in (self.active, self.pending, self.legacy, stage) if p}
            for child in self.state.iterdir():
                if child.name not in allowed:
                    raise Corrupt("未知控制文件 " + child.name)

    def pending_id(self, *, recovering=False):
        evidence, raw = read_file(self.pending, self.state)
        if raw is None:
            if not recovering:
                self.check_control()
            return None
        tx = json.loads(raw)["id"]
        self.archive(tx)
        if raw != data({"id": tx}):
            raise Corrupt("pending 标记损坏")
        info = self.load_tx(tx)
        if info["marker"] != evidence:
            raise Conflict("pending 标记归属冲突")
        owner = info["owner"]
        stage = None
        if info["phase"] != State.CLEANUP_PENDING:
            undo = owner["undoStarted"]
            if (undo and not owner["undone"] and owner["restored"] or
                    not undo and owner["started"] and not owner["done"] and owner["published"]):
                stage = self.stage(info, OWNER, undo)
        self.check_control(stage)
        return tx

    def chain(self, old, *, closing=False):
        visited: set[str] = set()
        history = []
        while old is not None:
            tx = old["transaction"]
            if tx in visited or len(visited) >= MAX_DEPTH:
                raise Corrupt("历史事务环路或深度超限")
            visited.add(tx)
            info = self.load_tx(tx)
            if info["phase"] != State.ACTIVE or (info["closed"] and not closing):
                raise Corrupt("历史事务已关闭")
            if receipt(info)["manifest"] != old or not info["owner"]["done"]:
                raise Corrupt("归属清单与历史不一致")
            if checksum(receipt(info)["owner"]) != sha(data(old)):
                raise Corrupt("归属文件凭据损坏")
            if any(not s["done"] for s in info["changes"].values()):
                raise Corrupt("历史事务不完整")
            history.append(info)
            old = info["old"]
        return history

    def check_history(self, history, pending, *, collect=False):
        live = {item["id"] for item in history}
        orphans: list[dict] = []
        for folder in (self.legacy, self.transactions):
            if directory_id(folder, folder) is None:
                continue
            for path in folder.iterdir():
                if path.suffix != ".json":
                    raise Corrupt("未知归档文件 " + path.name)
                if path.stem not in live and path.stem != pending:
                    archived = self.load_tx(path.stem)
                    if not archived["closed"]:
                        if not collect or orphans:
                            raise Corrupt("缺少归属或发现游离事务")
                        orphans.append(archived)
        return orphans

    def verify_files(self, state):
        ids = state["identities"] if state else {}
        for key, record in ids.items():
            self.require(self.target(key), record)
        extra = set(self.reserved()) - ids.keys()
        if extra:
            raise Conflict("发现无归属的受管目标 " + min(extra))

    def verify_internal(self, allow_pending=None):
        if self.pending_id() != allow_pending:
            raise Corrupt("存在未完成事务或标记变化，请 Recover")
        state = self.ownership()
        history = self.chain(state)
        self.check_history(history, allow_pending)
        if state is None and allow_pending is None and any(self.reserved()):
            raise Corrupt("存在受管目标却没有归属记录")
        for member in history:
            self.check_dirs(member)
        self.require(self.active, receipt(history[0])["owner"] if history else None)
        self.verify_files(state)
        return state

    def verify(self):
        with serialized(self.base):
            return self.verify_internal()

    def diagnose(self):
        with serialized(self.base):
            try:
                pending = self.pending_id()
                if pending:
                    info = self.load_tx(pending)
                    phase = State(info["phase"])
                    if phase == State.CLEANUP_PENDING:
                        self.check_cleanup(info)
                    else:
                        self.preflight(info)
                    return State.ROLLING_BACK if phase == State.ACTIVE else phase
                return State.ACTIVE if self.verify_internal() else State.EMPTY
            except Conflict:
                return State.CONFLICT
            except OSError, ValueError, KeyError, TypeError:
                return State.CORRUPT

    def prepare(self, uninstall=False, source=ROOT, *, explicit=None, rebind=False, probe=True):
        with serialized(self.base):
            old = self.verify_internal()
            plan = self.plan(old, uninstall, source, explicit=explicit, rebind=rebind)
            if probe and not uninstall:
                lock = plan[3][f"bindings/{plan[0]['bindingId']}.json"]
                row = json.loads(lock)["tools"]["python"]
                with bindings.verified("python", row):
                    bindings.validate_python(row)
            if (
                plan[0]["changes"]
                and not uninstall
                and len(self.chain(old)) >= MAX_DEPTH
            ):
                raise Corrupt("历史深度已满")
            return plan

    def begin(self, plan, old, files):
        tx = uuid.uuid4().hex
        ids = old["identities"] if old else {}
        new = None
        if files:
            new = dict(
                area=self.name,
                owner="agy-win-opt",
                transaction=tx,
                release=plan["release"],
                binding=plan["bindingId"],
                files=files,
                identities={k: v for k, v in ids.items() if k in files},
            )
        changes, backups = {}, {}
        for key, action in plan["changes"].items():
            original = ids.get(key)
            changes[key] = step(action["before"], action["after"], original)
            if original:
                blob = self.require(self.target(key), original)
                backups[key] = base64.b64encode(blob).decode("ascii")
        current, _ = read_file(self.active, self.state)
        expected = receipt(self.load_tx(old["transaction"]))["owner"] if old else None
        if current != expected or checksum(current) != plan["before"]:
            raise Conflict("归属文件漂移")
        info = dict(
            schema=2,
            id=tx,
            area=self.name,
            roots=self.roots,
            old=old,
            new=new,
            phase=State.APPLYING if new else State.UNINSTALLING,
            closed=False,
            changes=changes,
            backups=backups,
            createdDirs={},
            owner=step(plan["before"], None, current),
        )
        self.state.mkdir(parents=True, exist_ok=True)
        self.persist(info, create=True)
        self.load_tx(tx)
        self.mark(info)
        return info

    def directory_key(self, path):
        raise NotImplementedError

    def directory(self, item):
        raise NotImplementedError

    def write_target(self, dest, blob, original, stage, record):
        atomic(dest, blob, original, stage, record, base=self.boundary(dest))

    def parents(self, info, dest):
        missing = []
        for p in dest.parents:
            if p in self.anchors:
                break
            item = self.directory_key(p)
            if self.directory(item) != p:
                raise Corrupt("目录记录与目标不符")
            if directory_id(p, p) is not None:
                break
            missing.append((item, p))
        for item, path in reversed(missing):
            info["createdDirs"][item] = None
            self.persist(info)
            self.directory(item).mkdir()
            info["createdDirs"][item] = directory_id(path, path)
            if info["createdDirs"][item] is None:
                raise Conflict("目录创建后消失")
            self.persist(info)

    def path(self, key):
        return self.active if key == OWNER else self.target(key)

    def stage(self, info, key, undo):
        token = sha(data([info["id"], key, undo]))[:32]
        return self.path(key).with_name(".agywin-" + token)

    def publish(self, info, key, item, blob, original, *, undo=False):
        dest = self.path(key)
        field = "restored" if undo else "published"
        if not undo and key != OWNER and blob is not None:
            self.parents(info, dest)
        item["undoStarted" if undo else "started"] = True
        self.persist(info)

        def record(evidence):
            item[field] = evidence
            self.persist(info)
            if (
                undo
                and item["original"]
                and item["original"]["security"] != evidence["security"]
            ):
                raise Conflict("恢复无法保留原始安全描述符")

        self.write_target(dest, blob, original, self.stage(info, key, undo), record)
        self.require(dest, item[field])
        item["undone" if undo else "done"] = True
        self.persist(info)
        return item[field]

    def commit(self, plan_id, uninstall=False, source=ROOT, interrupt=None, *,
               explicit=None, rebind=False):
        with serialized(self.base), lease(self.host, writing=True), ExitStack() as pins:
            plan, old, files, payload = self.prepare(uninstall, source, explicit=explicit, rebind=rebind, probe=False)
            if plan["planId"] != plan_id:
                raise ValueError("计划已变化，请重新 Plan")
            if not plan["changes"]:
                return dict(status="NoChange", state=plan["state"])
            if not uninstall:
                snapshot = payload["bindings/" + plan["bindingId"] + ".json"]
                tools = json.loads(snapshot)["tools"]
                for name, row in tools.items():
                    pins.enter_context(bindings.verified(name, row))
                bindings.validate_python(tools["python"])
            info = self.begin(plan, old, files)
            new = info["new"]
            validated = False
            steps = list(info["changes"].items())
            if uninstall:
                self.publish(info, OWNER, info["owner"], None, info["owner"]["original"])
                steps.reverse()
            for i, (key, item) in enumerate(steps, 1):
                if new and not validated and (key.startswith(GEMINI) or key in (POINTER, LAUNCHER)):
                    for k in files:
                        if k.startswith(("releases/", "bindings/")):
                            self.require(self.target(k), new["identities"][k])
                    validated = True
                published = self.publish(
                    info, key, item, payload.get(key), item["original"]
                )
                if new and published:
                    new["identities"][key] = published
                if interrupt == i:
                    raise InterruptedError("模拟事务中断")
            self.verify_files(new)
            owner = info["owner"]
            blob = data(new) if new else None
            owner["after"] = sha(blob) if blob else None
            if uninstall:
                self.start_cleanup(info, None, None, uninstall=True)
            else:
                self.publish(info, OWNER, owner, blob, owner["original"])
                info["phase"] = State.ACTIVE
                self.persist(info)
                self.finish(info, new)
            return dict(
                status="Uninstalled" if uninstall else "Applied",
                transaction=info["id"],
                state=State.EMPTY if uninstall else State.ACTIVE,
                release=plan["release"], bindingId=plan["bindingId"],
            )

    def finish(self, info, expected):
        if self.verify_internal(allow_pending=info["id"]) != expected:
            raise Corrupt("事务终验失败")
        if self.pending_id() != info["id"]:
            raise Corrupt("提交标记漂移")
        self.pending.unlink()

    def check_dirs(self, info, *, cleaning=False):
        for item, expected in info["createdDirs"].items():
            path = self.directory(item)
            actual = directory_id(path, path)
            if actual != expected and not (cleaning and actual is None):
                raise Conflict("目录身份冲突 " + item)

    def clean_dirs(self, info):
        for item, expected in reversed(info["createdDirs"].items()):
            path = self.directory(item)
            actual = directory_id(path, path)
            if actual is None:
                continue
            if actual != expected:
                raise Conflict("拒绝删除外部目录 " + item)
            # 不枚举共享目录中的其他配置。Windows 仅允许移除空目录。
            try:
                path.rmdir()
            except OSError as exc:
                if getattr(exc, "winerror", None) != 145:  # ERROR_DIR_NOT_EMPTY
                    raise

    def cleanup_history(self, old):
        # chain 先完整遍历（visited、深度、校验和、备份及前驱），再允许首次删除。
        history = self.chain(old, closing=True)
        for item in history:
            self.check_dirs(item, cleaning=True)
        for item in history:
            self.clean_dirs(item)
            if not item["closed"]:
                item["closed"] = True
                self.persist(item)

    def start_cleanup(self, info, manifest, owner, *, uninstall=False):
        info["phase"] = State.CLEANUP_PENDING
        info["finish"] = dict(manifest=manifest, owner=owner, uninstall=uninstall)
        self.persist(info)
        self.complete_cleanup(info)

    def check_cleanup(self, info):
        result = info["finish"]
        state = result["manifest"]
        check_manifest(state, self.name)
        self.require(self.active, result["owner"])
        self.verify_files(state)
        removing = result["uninstall"]
        old = info["old"]
        if state:
            if not old or state["transaction"] != old["transaction"]:
                raise Corrupt("清理前驱不一致")
            # 更新 live 后仍可能硬退出。仅允许重绑前或重绑后的完整链。
            previous = self.load_tx(old["transaction"])
            if receipt(previous) == dict(manifest=state, owner=result["owner"]):
                old = state
        history = self.chain(old, closing=removing)
        self.check_history(history, info["id"])
        for item in history:
            self.check_dirs(item, cleaning=removing)
        self.check_dirs(info, cleaning=True)

    def complete_cleanup(self, info):
        self.check_cleanup(info)
        result = info["finish"]
        state = result["manifest"]
        if result["uninstall"]:
            self.cleanup_history(info["old"])
        else:
            if state:
                # 恢复旧字节产生新的 FileId。保存新凭据，保留原始步骤证据。
                previous = self.load_tx(state["transaction"])
                rebound = dict(manifest=state, owner=result["owner"])
                if receipt(previous) != rebound:
                    if receipt(previous)["manifest"] != info["old"]:
                        raise Corrupt("前驱事务变化")
                    previous["live"] = rebound
                    self.persist(previous)
            self.clean_dirs(info)
        if not info["closed"]:
            info["closed"] = True
            self.persist(info)
        self.finish(info, state)

    def classify(self, info, key, item, staged):
        path = self.path(key)
        actual = read_file(path, self.boundary(path))[0]
        before, published = item["original"], item["published"]
        if "live" in info:
            live = info["live"]
            published = (
                live["owner"]
                if key == OWNER
                else live["manifest"]["identities"].get(key)
            )
        for undo, field in ((False, "published"), (True, "restored")):
            tmp = self.stage(info, key, undo)
            token = read_file(tmp, self.boundary(tmp))[0]
            if token is not None:
                if (token != item[field] or token == actual
                        or not item["undoStarted" if undo else "started"]
                        or item["undone" if undo else "done"]
                        or (not undo and item["undoStarted"])):
                    raise Conflict("暂存文件归属不明 " + str(tmp))
                staged.append((tmp, token))
        if item["undoStarted"] and actual == item["restored"]:
            if actual is not None or before is None:
                return actual
        if not item["undone"]:
            if actual == before and not item["done"]:
                return actual
            if (
                item["started"]
                and actual == published
                and (published or item["after"] is None)
            ):
                return actual
        raise Conflict("拒绝恢复无法证明归属的目标 " + key)

    def preflight(self, info):
        history = self.chain(info["old"])
        self.check_history(history, info["id"])
        for member in history:
            self.check_dirs(member)
        self.check_dirs(info)
        staged: list[tuple] = []
        current = {
            key: self.classify(info, key, item, staged)
            for key, item in [*info["changes"].items(), (OWNER, info["owner"])]
        }
        original = info["old"]
        untouched = {}
        if original:
            untouched = dict(original["identities"])
            if "live" in info:
                untouched.update(info["live"]["manifest"]["identities"])
            for key, evidence in untouched.items():
                if key not in current:
                    self.require(self.target(key), evidence)
        extras = set(self.reserved()) - current.keys() - untouched.keys()
        for tmp, _ in staged:
            if tmp.is_relative_to(self.integration):
                extras.discard(GEMINI + tmp.relative_to(self.integration).as_posix())
            elif tmp.is_relative_to(self.host):
                extras.discard(tmp.relative_to(self.host).as_posix())
        if extras:
            raise Conflict("存在无归属文件 " + min(extras))
        return current, staged

    def restore(self, info):
        current, staged = self.preflight(info)
        info["phase"] = State.ROLLING_BACK
        self.persist(info)
        for tmp, token in staged:
            self.require(tmp, token)
            tmp.unlink()
        state = deepcopy(info["old"])
        if state and "live" in info:
            for key, evidence in info["live"]["manifest"]["identities"].items():
                if key not in info["changes"]:
                    state["identities"][key] = evidence
        steps = list(info["changes"].items())
        if info["new"] is not None:
            if not state and current[OWNER]:
                current[OWNER] = self.publish(info, OWNER, info["owner"], None, current[OWNER], undo=True)
            steps.reverse()
        for key, item in steps:
            actual = current[key]
            if actual != item["original"] and not (
                item["undoStarted"]
                and actual == item["restored"]
                and (actual is not None or item["original"] is None)
            ):
                blob = backup(info, key) if item["before"] else None
                actual = self.publish(info, key, item, blob, actual, undo=True)
            if state and actual:
                state["identities"][key] = actual
        self.verify_files(state)
        owner = current[OWNER]
        blob = data(state) if state else None
        if checksum(owner) != (sha(blob) if blob else None):
            owner = self.publish(info, OWNER, info["owner"], blob, owner, undo=True)
        self.start_cleanup(info, state, owner)

    def recover_unmarked(self):
        # 无 pending 时绝不重放。只有尚未开始的首份归档可以关闭。
        state = self.ownership()
        history = self.chain(state)
        orphans = self.check_history(history, None, collect=True)
        head = history[0] if history else None
        info = orphans[0] if orphans else head
        if info is None:
            self.verify_internal()
            return dict(status="NoChange", state=State.EMPTY)
        stage = self.marker_stage(info)
        self.check_control(stage)
        marker = None
        if stat_or_none(stage) is not None:
            marker = info.get("marker")
            if checksum(marker) != sha(data({"id": info["id"]})):
                raise Corrupt("pending 暂存缺少凭据")
            self.require(stage, marker)
        if not orphans and not marker:
            self.verify_internal()
            return dict(status="NoChange", state=State.ACTIVE)
        owner = receipt(head)["owner"] if head else None
        self.require(self.active, owner)
        for member in history:
            self.check_dirs(member)
        if orphans:
            new = info["new"]
            if new is not None:
                files = new["files"]
                ids = state["identities"] if state else {}
                if (new["area"] != self.name or new["owner"] != "agy-win-opt"
                        or not re.fullmatch("[a-f0-9]{64}", new["release"])
                        or not valid_pointer(new)
                        or not any(k.startswith("releases/" + new["release"] + "/") for k in files)
                        or new["identities"] != {k: v for k, v in ids.items() if k in files}):
                    raise Corrupt("游离事务初始清单损坏")
            if (info["phase"] != (State.APPLYING if new else State.UNINSTALLING)
                    or info["old"] != state or info["createdDirs"]
                    or "finish" in info or "live" in info
                    or info["owner"] != step(checksum(owner), None, owner)):
                raise Corrupt("游离事务并非初始归档")
            for item in [*info["changes"].values(), info["owner"]]:
                if (any(item[k] is not False for k in ("started", "done", "undoStarted", "undone"))
                        or item["published"] is not None or item["restored"] is not None):
                    raise Corrupt("游离事务已有操作")
            _, stages = self.preflight(info)
            if stages:
                raise Conflict("游离事务存在目标暂存")
        self.verify_files(state)
        if marker:
            self.require(stage, marker)
            stage.unlink()
        if orphans:
            info["closed"] = True
            self.persist(info)
        self.verify_internal()
        return dict(status="Recovered", transaction=info["id"],
                    state=State.ACTIVE if state else State.EMPTY)

    def rollback(self, recover=False, tx=None):
        with serialized(self.base), lease(self.host, writing=True):
            if recover:
                if tx is not None:
                    raise ValueError("Recover 不接受事务标识")
                tx = self.pending_id(recovering=True)
                if tx is None:
                    return self.recover_unmarked()
                info = self.load_tx(tx)
            else:
                active = self.verify_internal()
                if not active or (tx is not None and tx != active["transaction"]):
                    raise ValueError("仅能回滚最新活动事务")
                tx = active["transaction"]
                info = self.load_tx(tx)
                self.preflight(info)
                self.mark(info)
            if info["phase"] == State.CLEANUP_PENDING:
                self.complete_cleanup(info)
            else:
                self.restore(info)
            return dict(
                status="Recovered" if recover else "RolledBack",
                transaction=tx,
                state=State.ACTIVE if info["finish"]["manifest"] else State.EMPTY,
            )


class Sandbox(Transaction):
    def __init__(self, name, *, split=False):
        if not name:
            raise ValueError("必须指定沙箱标识符")
        base = area(name)
        host = base / "host"
        integration = (base / "other" if split else host) / "gemini/config"
        super().__init__(name, base, host, integration, base / "control")
        self.anchors = (base,)

    def directory_key(self, path):
        return path.relative_to(self.base).as_posix()

    def directory(self, item):
        path = checked(item, self.base)
        if (
            not (
                path.is_relative_to(self.host)
                or path.is_relative_to(self.integration)
                or (path != self.base and self.integration.is_relative_to(path))
            )
            or path.relative_to(self.base).as_posix() != item
        ):
            raise Corrupt("目录记录越界")
        return path

    def write_target(self, dest, blob, original, stage, record):
        atomic(dest, blob, original, stage, record)


class Host(Transaction):
    """仅将固定宿主布局授予共用引擎，归档中不接受任意绝对目录。"""

    def __init__(self):
        home, integration = host_roots()
        if home.is_relative_to(integration) or integration.is_relative_to(home):
            raise Corrupt("宿主双根不能重叠")
        super().__init__("host", home, home, integration, home / "control")
        self.anchors = (home, integration.parent.parent)

    def directory_key(self, path):
        if path.is_relative_to(self.host):
            return path.relative_to(self.host).as_posix()
        if path == self.integration.parent:
            return "gemini"
        if path == self.integration:
            return "gemini/config"
        if path.is_relative_to(self.integration):
            return GEMINI + path.relative_to(self.integration).as_posix()
        raise Corrupt("宿主目录越界")

    def directory(self, item):
        if item == "gemini":
            path = self.integration.parent
        elif item == "gemini/config":
            path = self.integration
        elif item in (GEMINI + "rules", GEMINI + "skills", SKILL) or item.startswith(SKILL + "/"):
            path = self.integration / item[len(GEMINI):]
        elif item == "bindings" or re.fullmatch(r"releases(?:/[a-f0-9]{64}(?:/.+)?)?", item):
            path = self.host / item
        else:
            raise Corrupt("宿主目录记录越界")
        if self.directory_key(path) != item:
            raise Corrupt("非规范宿主目录")
        return checked(path, path)

    def pending_id(self, *, recovering=False):
        for path in (self.host, self.state, self.transactions, self.integration,
                     self.integration / "rules", self.integration / "skills"):
            directory_id(path, path)
        return super().pending_id(recovering=recovering)

    def payload(self, source, snapshot=None):
        flags = sys.flags
        if sys.version_info[:2] != (3, 14) or not (
            flags.isolated and flags.no_site and flags.dont_write_bytecode and flags.utf8_mode
        ):
            raise ValueError("宿主部署需要 Python 3.14 -I -B -S -X utf8")
        exe = Path(sys.executable)
        if not checked(exe, exe.parent).is_file():
            raise ValueError("解释器路径无效")
        return super().payload(source, snapshot)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def main(argv):
    parser = Parser(allow_abbrev=False)
    parser.add_argument(
        "action",
        choices=("Plan", "Apply", "Uninstall", "Rollback", "Recover", "Verify", "Doctor",
                 "RunsPlan", "RunsPrune", "Discover", "RebindPlan", "RebindApply"),
    )
    roots = parser.add_mutually_exclusive_group()
    roots.add_argument("--area")
    roots.add_argument("--host", action="store_true")
    roots.add_argument("--host-plan", action="store_true")
    parser.add_argument("--tool", action="append")
    parser.add_argument("--tools-json")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--plan-id")
    parser.add_argument("--transaction")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--expired", action="store_true")
    parser.add_argument("--project")
    parser.add_argument("--run-id")
    args = parser.parse_args(argv)
    runs = args.action in ("RunsPlan", "RunsPrune")
    rebind = args.action in ("RebindPlan", "RebindApply")
    if (args.tool or args.tools_json is not None) and (
        args.uninstall or args.action not in ("Discover", "Plan", "Apply") and not rebind
    ):
        raise ValueError("当前操作不接受工具覆盖")
    if (
        (not runs and (args.expired or args.project is not None or args.run_id is not None))
        or (args.quick and args.action != "Doctor")
        or (args.host_plan and (args.action != "Plan" or args.uninstall))
        or (args.transaction is not None and args.action != "Rollback")
        or args.uninstall
        and args.action != "Plan"
        or (args.plan_id is not None) != (args.action in ("Apply", "RebindApply", "Uninstall", "RunsPrune"))
    ):
        raise ValueError("操作与参数不匹配")
    if args.action == "Doctor" and not args.host:
        from .doctor import doctor

        return doctor(args.quick, args.area)
    box = Host() if args.host or args.host_plan else Sandbox(args.area)
    explicit = bindings.overrides(args.tool, args.tools_json)
    if args.action == "Discover":
        return dict(bindings.discover(explicit), area=box.name, sourceSha256=fingerprint(inventory()))
    if runs:
        from .store import manage_runs

        return manage_runs(box.base, args)
    with serialized(box.base):
        try:
            if args.action in ("Plan", "RebindPlan"):
                plan = box.prepare(args.uninstall, explicit=explicit, rebind=rebind)[0]
                return dict(plan, readOnly=True) if isinstance(box, Host) else plan
            if args.action == "Doctor":
                from .doctor import managed_doctor

                return managed_doctor(box, args.quick)
            if args.action == "Verify":
                state = box.diagnose()
                return {
                    "status": {State.ACTIVE: "PASS", State.EMPTY: "Empty"}.get(
                        state, state
                    ),
                    "state": state,
                }
            if args.action in ("Apply", "RebindApply", "Uninstall"):
                return box.commit(args.plan_id, args.action == "Uninstall", explicit=explicit, rebind=rebind)
            return box.rollback(args.action == "Recover", args.transaction)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            state = box.diagnose()
            status = getattr(
                exc,
                "state",
                state if state not in (State.EMPTY, State.ACTIVE) else "FAIL",
            )
            return dict(status=status, state=state, message=str(exc))
