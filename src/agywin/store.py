"""按项目挑选记录，存储区共享总锁。先取得总锁，再尝试运行租约，禁止反向等待。"""

import _winapi as win
from contextlib import contextmanager, ExitStack
import hashlib
import json
import math
import msvcrt
import os
import re
import stat
import time
import uuid

from .common import (
    AREA_ROOT, DEFAULTS, STATE_ROOT, WORK_ROOT, area, atomic, checked, data, lock, locked_file, open_file, ordinary, project_id,
    sha, stat_or_none, verify_file, ID, limits, pinned, final_path,
)
from .managed_io import delete_on_close, directory_id, dispose_handle, identity, streams as check_streams

from .archive import encode, file_id as file_id, index_rows, require, validate, verify_stream_id
from .encoding import ANCHOR, Decoder, ENCODINGS
HASH = re.compile("[0-9a-f]{64}")
STREAM = re.compile(r"stdout|stderr(?:[1-9]|1[0-5])?")
BLOCK = 1024 * 1024
CORE = {"meta.json", "lease"}


class StorageFull(ValueError):
    def __init__(self, message, issues):
        super().__init__(message)
        self.issues = issues


def runs_root(base):
    # 仅允许默认状态区或单层命名沙箱。后续 I/O 的边界收紧到 runs。
    if base != STATE_ROOT and (base.parent != AREA_ROOT or area(base.name) != base):
        raise ValueError("未授权的运行状态区")
    return checked("runs", base)


def read_meta(folder):
    require(ID.fullmatch(folder.name))
    with open_file("meta.json", base=folder) as f:
        blob = f.read(BLOCK + 1)
    if len(blob) > BLOCK:
        raise ValueError("元数据过大")
    m = json.loads(blob)
    require(isinstance(m, dict) and type(m["schema"]) is int and m["schema"] in (2, 3) and m["id"] == folder.name
            and m["owner"] == "agywin" and HASH.fullmatch(m["project"]))
    require(type(m["started"]) in (float, int) and math.isfinite(m["started"]) and m["started"] >= 0)
    for k in ("finished", "durationMs"):
        if k in m:
            require(type(m[k]) in (float, int) and math.isfinite(m[k]) and m[k] >= 0)
    files = m["managedFiles"]
    require(isinstance(files, list) and len(files) <= 36 and all(isinstance(f, str) for f in files))
    names = set(files)
    require(len(files) == len(names) and CORE <= names)
    keys: set[str] = set()
    indexes: set[str] = set()
    for name in names - CORE:
        require(name.endswith((".bin", ".idx")) and STREAM.fullmatch(name[:-4]))
        (indexes if name.endswith(".idx") else keys).add(name[:-4])
    require(indexes <= keys)
    if m["status"] == "running":
        require(not indexes)
        return m
    require(m["status"] in ("completed", "failed", "timed_out", "interrupted", "start_failed", "cancelled"))
    if "cancelled" in m:
        require(type(m["cancelled"]) is bool and m["cancelled"] == (m["status"] == "cancelled"))
    if m["status"] == "cancelled":
        require(m["cancelled"] and m["exitCode"] == 130 and isinstance(m["cancelReason"], str))
    if m.get("jobActiveProcesses") is not None:
        require(type(m["jobActiveProcesses"]) is int and m["jobActiveProcesses"] >= 0)
        require(not m["terminationConfirmed"] or m["jobActiveProcesses"] == 0)
    require(isinstance(m["capture"], str) and m["capture"])
    streams = m["streams"]
    require(isinstance(streams, dict) and keys <= streams.keys() and
            isinstance(m["bytes"], dict) and isinstance(m["sha256"], dict) and
            m["bytes"].keys() == streams.keys() == m["sha256"].keys())
    stages = m["stages"]
    require(isinstance(stages, list) and len(stages) <= 16)
    if stages:
        require(set(streams) == {"stdout", "stderr", *(f"stderr{i}" for i in range(1, len(stages)))})
        require(type(m["exitCode"]) is int and 0 <= m["exitCode"] <= 0xffffffff)
        require(m["timeout"] in (None, "total", "idle") and
                type(m["terminationConfirmed"]) is bool and type(m["sideEffectsUncertain"]) is bool and
                isinstance(m["delivery"], str) and isinstance(m["unconfirmedPids"], list))
        for stage in stages:
            require(isinstance(stage, dict) and isinstance(stage["semantic"], str) and
                    (stage["exitCode"] is None or type(stage["exitCode"]) is int) and
                    all(type(stage[k]) is bool for k in ("created", "resumed", "exited")))
    for key, entry in streams.items():
        require(STREAM.fullmatch(key) and isinstance(entry, dict))
        events = entry.get("diagnostics", [])
        require(isinstance(events, list) and len(events) <= 16)
        for event in [*events, entry.get("firstDiagnostic"), entry.get("rootCause")]:
            if event is not None:
                require(isinstance(event, dict) and event["stream"] == key
                        and type(event["physicalLine"]) is int and event["physicalLine"] > 0
                        and type(event["observed"]) is int)
        require(None not in events)
        size, saved = entry["receivedBytes"], entry["storedBytes"]
        require(type(size) is int and type(saved) is int and 0 <= saved <= DEFAULTS["maxBytes"]
                and type(m["bytes"][key]) is int and size == m["bytes"][key])
        original, digest = saved, entry["storedSha256"]
        if m["schema"] == 3:
            original, digest = entry["originalBytes"], entry["originalSha256"]
            require(type(original) is int and 0 <= original <= DEFAULTS["maxBytes"]
                    and HASH.fullmatch(digest) and entry["encoding"] in ENCODINGS)
            if entry["compression"] == "none":
                require((original, digest) == (saved, entry["storedSha256"]))
            else:
                require(entry["compression"] == "gzip" and original > 0 and saved > 0)
            require(key not in keys or {"volumeSerial", "fileId"} <= entry.keys())
        else:
            require(not {"compression", "originalBytes", "originalSha256"}.intersection(entry))
        require(original <= size)
        require(HASH.fullmatch(entry["receivedSha256"]) and HASH.fullmatch(entry["storedSha256"])
                and entry["receivedSha256"] == m["sha256"][key])
        require(key in keys or (saved == 0 and entry["storedSha256"] == sha(b"")))
        require(isinstance(entry["captureStatus"], str) and entry["captureStatus"])
        if "volumeSerial" in entry or "fileId" in entry:
            require(key in keys and re.fullmatch("[0-9a-f]{16}", entry["volumeSerial"])
                    and ID.fullmatch(entry["fileId"]))
        require(("index" in entry) == (key in indexes))
        if key in indexes:
            require(entry.get("encoding") in ENCODINGS)
            index = entry["index"]
            length = index["storedBytes"]
            require(type(length) is int and 0 < length <= min(original // 200, BLOCK)
                    and length % ANCHOR.size == 0 and HASH.fullmatch(index["storedSha256"])
                    and re.fullmatch("[0-9a-f]{16}", index["volumeSerial"]) and ID.fullmatch(index["fileId"]))
        if m["capture"] == "complete" or entry["captureStatus"] == "complete":
            require(key in keys and size == original and entry["receivedSha256"] == digest
                    and entry["captureStatus"] == "complete")
    return m


def acquire(folder, *, remove=False):
    try:
        f = open_file("lease", "delete" if remove else "r+b", folder)
    except PermissionError as exc:
        if getattr(exc, "winerror", None) == 32:
            return None
        raise
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        return None
    return f


def snapshot(folder):
    meta = read_meta(folder)
    if meta["status"] == "running":
        lease = acquire(folder)
        if lease:
            lease.close()
            meta.update(status="interrupted", capture="uncommitted")
    return meta


def warn(issues, folder, reason):
    if issues is not None and len(issues) < 32:
        entry = {"id": folder.name if ID.fullmatch(folder.name) else None, "reason": reason}
        if entry not in issues:
            issues.append(entry)


INVALID = (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError)


def records(root, issues=None):
    require(root == runs_root(root.parent))
    if not root.exists():
        return
    for folder in root.iterdir():
        if folder.name == ".lock":
            continue
        try:
            require(ID.fullmatch(folder.name) and checked(folder, root).is_dir())
            m = snapshot(folder)
        except INVALID:
            warn(issues, folder, "invalid_or_orphan")
            continue
        yield folder, m


def inventory_size(path, issues):
    """未知文件、孤儿和子目录也计费，绝不跟随重解析点。"""
    total = 0
    stack = [path]
    while stack:
        item = stack.pop()
        try:
            s = item.lstat()
            if s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                warn(issues, path, "reparse_point")
            elif stat.S_ISDIR(s.st_mode):
                stack.extend(checked(item, path).iterdir())
            elif stat.S_ISREG(s.st_mode):
                total += s.st_size
        except INVALID:
            warn(issues, path, "unreadable")
    return total


def exact(folder, m):
    paths = sorted(folder.iterdir())
    require({p.name for p in paths} == set(m["managedFiles"]))
    # 路径均为已核验目录的单层固定文件名。只对目录项做无跟随统计，
    # 补读和回收仍对每个实际打开的文件执行完整路径、句柄及身份检查。
    return paths


def usage(root, issues, deadline=None, *, scoped_project=None):
    """分开统计有效记录、未完成写入与孤儿。已知记录的元数据不占流配额。"""
    entries: list[tuple] = []
    counts: dict[str, dict] = {}
    used = count = 0
    if stat_or_none(root) is None:
        return entries, counts, used, count
    for folder in sorted(root.iterdir()):
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("运行区清点超时")
        if folder.name == ".lock":
            continue
        try:
            require(ID.fullmatch(folder.name))
            meta = read_meta(folder)  # open_file 同时核验全部父目录
        except INVALID:
            if scoped_project is None:
                count += 1
                warn(issues, folder, "invalid_or_orphan")
                used += inventory_size(folder, issues)
            continue
        if scoped_project is not None and meta["project"] != scoped_project:
            continue
        count += 1
        try:
            size = 0
            for path in exact(folder, meta):
                info = path.lstat()
                ordinary(info)
                if path.name in CORE:
                    continue
                if meta["status"] == "running":
                    # Windows 写入者关闭句柄前目录项长度可能滞后。
                    with checked(path, folder).open("rb") as f:
                        verify_file(f, path)
                        size += os.fstat(f.fileno()).st_size
                else:
                    size += info.st_size
            entries.append((meta["started"], folder, meta, size))
        except INVALID:
            if scoped_project is not None:
                # 只有完整通过 read_meta 的记录才有可用于项目回收的归属。
                issues.append(dict(id=folder.name, reason="manifest_mismatch"))
                size = inventory_size(folder, None)
            else:
                warn(issues, folder, "manifest_mismatch")
                warn(issues, folder, "evidence_drift")
                size = inventory_size(folder, issues)
        used += size
        stats = counts.setdefault(meta["project"], dict(records=0, bytes=0))
        stats["records"] += 1
        stats["bytes"] += size
    return sorted(entries), counts, used, count


class Busy(ValueError):
    pass


def evidence(folder, meta, size, *, remove=False, expected=None):
    """持有区域锁，固定记录目录。目录、租约与所有文件都按原句柄删除。"""
    handle = win.CreateFile(str(folder), 0x10081 if remove else 0x81, 1, 0, 3, 0x02200000, 0)
    try:
        require(final_path(handle) == folder)
        proof = checked_evidence(folder, meta, size, handle, remove, expected)
        if remove:
            dispose_handle(handle)
        return proof
    finally:
        win.CloseHandle(handle)


def checked_evidence(folder, meta, size, directory, remove, expected):
    lease = acquire(folder, remove=remove)
    if not lease:
        raise Busy("active_lease")
    with lease, ExitStack() as handles:
        require(meta["status"] != "running")
        files = exact(folder, meta)
        for path in files:
            ordinary(path.lstat())
        mode = "delete" if remove else "rb"
        doc = handles.enter_context(open_file("meta.json", mode, folder))
        blob = doc.read(BLOCK + 1)
        require(len(blob) <= BLOCK and json.loads(blob) == meta)
        proof = dict(directory=directory_id(folder, folder), meta=file_id(doc),
                     digest=sha(blob), lease=file_id(lease), streams={})
        require(all(proof["directory"][k] == v for k, v in identity(directory).items()))
        require(os.fstat(lease.fileno()).st_size == 0)
        for handle in (lease, doc):
            check_streams(msvcrt.get_osfhandle(handle.fileno()))
        opened = {}
        actual = 0
        for path in files:
            if path.name in CORE:
                continue
            f = handles.enter_context(open_file(path, mode, folder))
            entry = meta["streams"][path.stem]
            if path.suffix == ".idx":
                entry = entry["index"]
            proof["streams"][path.name] = verify_stream_id(f, entry)
            actual += entry["storedBytes"]
            opened[path.name] = f
        for key, entry in meta["streams"].items():
            if key + ".bin" in opened:
                rows = index_rows(opened[key + ".idx"], entry) if "index" in entry else []
                validate(opened[key + ".bin"], entry, rows)
        require(actual == size)
        token = sha(data(proof))
        if not remove:
            return token
        require(expected is None or expected == token)
        exact(folder, meta)
        for f in opened.values():
            delete_on_close(f)
        delete_on_close(doc)
        delete_on_close(lease)
    return token


def prune(root, hours, cap, need=0, *, issues=None, reserve=0, project=None, deadline=None):
    """本项目按请求留存期淘汰。其他项目只能在容量不足时按区域留存期回收。"""
    require(root == runs_root(root.parent))
    entries, _, used, count = usage(root, issues, deadline)
    now = time.time()
    # 先过期，再按需淘汰本项目最早的记录。租约失败不阻塞其他候选。
    def priority(row):
        started, _, m, _ = row
        own = project is None or m["project"] == project
        expired = started + (hours if own else DEFAULTS["retentionHours"]) * 3600 <= now
        return 0 if own and expired else 1 if expired else 2 if own else 3

    candidates = [r for r in entries if r[2]["status"] != "running" and priority(r) < 3]
    if reserve and (used + need - sum(r[3] for r in candidates) > cap
                    or count + reserve - len(candidates) > DEFAULTS["maxRecords"]):
        raise StorageFull("运行记录容量或数量不足，存在不可淘汰记录，请用 RunsPlan 检查", issues)
    for row in sorted(candidates, key=priority):
        if deadline is not None and time.monotonic() >= deadline:
            raise TimeoutError("运行区回收超时")
        level = priority(row)
        if level and used + need <= cap and count + reserve <= DEFAULTS["maxRecords"]:
            break
        _, folder, meta, size = row
        try:
            evidence(folder, meta, size, remove=True)
        except Busy:
            warn(issues, folder, "active_lease")
        except INVALID:
            warn(issues, folder, "evidence_drift")
        else:
            used -= size
            count -= 1
    if reserve and (count + reserve > DEFAULTS["maxRecords"] or used + need > cap):
        kind = "数量" if count + reserve > DEFAULTS["maxRecords"] else "容量"
        raise StorageFull(f"运行记录{kind}已达上限，其他项目未过期、租约占用或存证异常，请用 RunsPlan 检查", issues)
    return used


def runs_plan(root, project, run_id, expired, *, scoped=False):
    issues: list[dict] = []
    if scoped:
        require(project and HASH.fullmatch(project))
    entries, counts, used, total = usage(root, issues, scoped_project=project if scoped else None)
    now = time.time()
    matches, skipped = [], []
    for started, folder, meta, size in entries:
        if project and meta["project"] != project or run_id and folder.name != run_id:
            continue
        reason = None
        try:
            proof = evidence(folder, meta, size)
        except Busy:
            reason = "active_lease"
        except INVALID:
            reason = "evidence_drift"
        else:
            if expired and started + DEFAULTS["retentionHours"] * 3600 > now:
                reason = "not_expired"
        if reason:
            skipped.append(dict(id=folder.name, reason=reason))
        else:
            matches.append(dict(id=folder.name, project=meta["project"], bytes=size, proof=proof))
    skipped.extend(entry for entry in issues if scoped or entry["reason"] != "manifest_mismatch")
    plan = dict(area=str(root.parent), project=project, runId=run_id, expired=expired,
                matches=matches, skipped=skipped, releaseBytes=sum(m["bytes"] for m in matches),
                projects=counts, usedBytes=used, records=total)
    if scoped:
        plan["projects"] = {project: counts.get(project, dict(records=0, bytes=0))}
    plan["planId"] = sha(data(plan))
    return plan


def manage_runs(base, args):
    if args.project is not None and not HASH.fullmatch(args.project):
        raise ValueError("项目标识应为 64 位小写十六进制")
    if args.run_id is not None and not ID.fullmatch(args.run_id):
        raise ValueError("运行标识应为 32 位小写十六进制")
    root = checked("runs", base)
    # 默认只选过期记录。显式指定单条运行或项目时可以预演定向清理。
    expired = args.expired or not (args.project or args.run_id)
    path = checked(".lock", root)
    with ExitStack() as locks:
        ledger = None
        if stat_or_none(path) is not None:
            ledger = locks.enter_context(open_file(path, "r+b", root))
            locks.enter_context(locked_file(ledger))
        scoped = getattr(args, "scoped", False)
        plan = runs_plan(root, args.project, args.run_id, expired, scoped=scoped)
        if args.action == "RunsPlan":
            return dict(plan, status="PASS", readOnly=True)
        if plan["planId"] != args.plan_id:
            raise ValueError("回收计划已变化，请重新 RunsPlan")
        if plan["matches"] and ledger is None:
            raise ValueError("运行区缺少总锁")
        for row in plan["matches"]:
            folder = checked(row["id"], root)
            evidence(folder, read_meta(folder), row["bytes"], remove=True, expected=row["proof"])
        if plan["matches"]:
            remaining = usage(root, [])[2] if scoped else plan["usedBytes"] - plan["releaseBytes"]
            account(ledger, remaining)
        return dict(status="PASS", planId=plan["planId"], removed=len(plan["matches"]),
                    releasedBytes=plan["releaseBytes"], skipped=plan["skipped"])


def gc(base, project, plan_id):
    """普通入口只允许回收本项目已过期记录，计划不创建运行区或锁。"""
    from types import SimpleNamespace
    args = SimpleNamespace(action="RunsPlan" if plan_id is None else "RunsPrune",
                           project=project, run_id=None, expired=True, plan_id=plan_id, scoped=True)
    result = manage_runs(base, args)
    result.pop("projects", None)
    return result


def account(f, used):
    f.seek(0)
    f.truncate(0)
    if f.write(b"L" + used.to_bytes(8, "little")) != 9:
        raise OSError("账本短写")
    f.flush()


class Capture:
    def __init__(self, base, run_id=None, cap=None, hours=None, *, project=None, deadline=None):
        limits(cap, hours)
        self.root = runs_root(base)
        self.project = project or project_id(WORK_ROOT)
        self.id = run_id if run_id is not None else uuid.uuid4().hex
        if not ID.fullmatch(self.id):
            raise ValueError("Run ID 应为 32 位小写十六进制")
        self.dir = self.root / self.id
        self.lock = self.root / ".lock"
        self.cap = DEFAULTS["maxBytes"] if cap is None else cap
        self.hours = DEFAULTS["retentionHours"] if hours is None else hours
        self.buffers, self.files, self.identities = {}, {}, {}
        self.received, self.stored, self.original = {}, {}, {}
        self.physical, self.methods = {}, {}
        self.decoders: dict[str, Decoder] = {}
        self.indexes: dict[str, dict] = {}
        self.summaries: dict[str, dict] = {}
        self.sizes, self.saved = {}, {}
        self.issues = []
        self.error = None
        self.ledger = None
        self.started = time.time()
        self.meta = self.dir / "meta.json"
        self.initial = None
        with lock(self.lock, base=self.root, deadline=deadline) as ledger, pinned(self.root):
            if checked(self.dir, self.root).exists():
                raise ValueError("运行标识已占用")
            # 账本并不证明磁盘无漂移。非空区域须重新核对文件清单、租约和配额。
            raw = ledger.read(10)
            empty = not any(item.name != ".lock" for item in self.root.iterdir())
            used = 0 if empty else self.recount(need=1, reserve=1, deadline=deadline)
            if raw != b"L" + used.to_bytes(8, "little"):
                account(ledger, used)
            self.dir.mkdir()
            self.lease = open_file("lease", "xb", self.dir)
            try:
                msvcrt.locking(self.lease.fileno(), msvcrt.LK_NBLCK, 1)
                self.publish(dict(status="running"))
            except BaseException:
                self.lease.close()
                raise

    def recount(self, need=0, reserve=0, deadline=None):
        return prune(self.root, self.hours, self.cap, need, issues=self.issues,
                     reserve=reserve, project=self.project, deadline=deadline)

    def publish(self, result):
        doc = dict(result, schema=3, owner="agywin", id=self.id, started=self.started,
                   project=self.project, managedFiles=sorted(
                       [*CORE, *(k+".bin" for k in self.files), *(k+".idx" for k in self.indexes)]))
        if "streams" in doc:
            doc["finished"] = time.time()
            doc["streams"] = {k: dict(entry, **self.summaries[k]) for k, entry in doc["streams"].items()}
        blob = data(doc)
        atomic(self.meta, blob, self.initial, base=self.dir)
        self.initial = sha(blob)

    def write(self, key, chunk):
        if key not in self.buffers:
            require(STREAM.fullmatch(key))
            self.buffers[key] = bytearray()
            if key not in self.decoders:
                self.decoders[key] = Decoder(index=True)
            self.received[key], self.stored[key] = hashlib.sha256(), hashlib.sha256()
            self.sizes[key] = self.saved[key] = self.physical[key] = 0
            self.original[key] = hashlib.sha256()
        self.received[key].update(chunk)
        self.sizes[key] += len(chunk)
        if not self.error:
            buf = self.buffers[key]
            buf.extend(chunk)
            if len(buf) >= BLOCK:
                self.flush(key)
        if chunk:
            self.decoders[key].feed(chunk)

    def flush(self, key):
        buf = self.buffers[key]
        before = self.saved[key]
        if key in self.files and not buf:
            return
        try:
            limit = DEFAULTS["maxBytes"] - before
            portion = buf if len(buf) <= limit else buf[:limit]
            method, payload = encode(portion, self.methods.get(key))
            if not portion:
                method, payload = "none", portion
            if self.ledger is None:
                self.ledger = open_file(self.lock, "a+b", self.root)
            with locked_file(self.ledger) as ledger:
                verify_file(ledger, self.lock)
                raw = ledger.read(10)
                used = int.from_bytes(raw[1:], "little")
                if len(raw) != 9 or raw[:1] != b"L" or used + len(payload) > self.cap:
                    used = self.recount(len(payload))
                available = max(0, self.cap - used)
                if method == "gzip" and len(payload) > available and not before:
                    method, payload = "none", portion
                reserve = min(len(payload), available)
                if method == "gzip" and reserve < len(payload):
                    reserve = 0
                if reserve:
                    account(ledger, used + reserve)
                n = 0
                try:
                    if key not in self.files:
                        self.files[key] = open_file(key + ".bin", "xb", self.dir)
                        self.identities[key] = file_id(self.files[key])
                        self.publish(dict(status="running"))
                    f = self.files[key]
                    self.methods.setdefault(key, method)
                    try:
                        n = f.write(memoryview(payload)[:reserve]) or 0
                    except (OSError, KeyboardInterrupt):
                        n = max(0, min(reserve, os.fstat(f.fileno()).st_size - self.physical[key]))
                        raise
                    if n < len(payload) or len(portion) < len(buf):
                        self.error = "short_write" if n < reserve else "quota"
                finally:
                    if method == "gzip" and 0 < n < len(payload):
                        # 仅撤销本句柄未完成的成员，不能发布截断的压缩流。
                        f.seek(self.physical[key])
                        f.truncate()
                        n = 0
                    if not before and not n:
                        self.methods[key] = "none"
                    logical = len(portion) if n == len(payload) else n
                    self.stored[key].update(memoryview(payload)[:n])
                    self.physical[key] += n
                    self.original[key].update(memoryview(portion)[:logical])
                    self.saved[key] += logical
                    if n != reserve:
                        account(ledger, used + n)
        except KeyboardInterrupt:
            # 保留未写部分供排空阶段提交，已经计入哈希的前缀不能再写一次。
            self.buffers[key] = buf[self.saved[key] - before:]
            raise
        except (OSError, ValueError) as exc:
            self.error = type(exc).__name__
        self.buffers[key] = bytearray()

    def save_index(self, ledger, key, decoder):
        blob = decoder.anchors
        if not blob or self.error or decoder.issue or key in self.indexes:
            return
        require(len(blob) * 200 <= self.saved[key])
        ledger.seek(0)
        raw = ledger.read(10)
        if len(raw) != 9 or raw[:1] != b"L":
            return
        used = int.from_bytes(raw[1:], "little")
        # 辅助索引不得挤掉原始数据或额外触发淘汰。
        if used + len(blob) > self.cap:
            return
        account(ledger, used + len(blob))
        with open_file(key + ".idx", "xb", self.dir) as f:
            if f.write(blob) != len(blob):
                raise OSError("索引短写")
            self.indexes[key] = dict(**file_id(f), storedBytes=len(blob), storedSha256=sha(blob))

    def finalize(self, result, interrupt):
        for key in self.buffers:
            if not self.error and (key not in self.files or not self.files[key].closed):
                self.flush(key)
        for f in self.files.values():
            try:
                f.close()
            except OSError:
                self.error = "close_error"
        if self.saved != self.sizes or self.sizes.keys() != self.files.keys():
            self.error = self.error or "incomplete"
        result.setdefault("stages", [])
        result.update(capture=self.error or "complete", bytes=self.sizes,
                      project=self.project, storageWarnings=self.issues,
                      sha256={k: h.hexdigest() for k,h in self.received.items()})
        result["streams"] = {
            k: dict(**self.identities.get(k, {}), receivedBytes=size, storedBytes=self.physical[k],
                    originalBytes=self.saved[k], originalSha256=self.original[k].hexdigest(),
                    compression=self.methods.get(k, "none"),
                    receivedSha256=result["sha256"][k], storedSha256=self.stored[k].hexdigest(),
                    captureStatus="complete" if k in self.files and size == self.saved[k]
                    and self.error not in ("incomplete", "close_error") else self.error or "missing")
            for k,size in self.sizes.items()
        }
        for key, decoder in self.decoders.items():
            if key not in self.summaries:
                self.summaries[key] = dict(**decoder.metadata(), parserVersion=None, diagnostics=[])
        with lock(self.lock, base=self.root) as ledger:
            for key, decoder in self.decoders.items():
                self.save_index(ledger, key, decoder)
                if key in self.indexes:
                    result["streams"][key]["index"] = self.indexes[key]
            # 压缩提交前从真实落盘句柄读回，两层摘要及索引均通过才发布。
            with ExitStack() as pins:
                for key in self.files:
                    entry = dict(result["streams"][key], **self.summaries[key])
                    if entry["compression"] != "gzip" and key not in self.indexes:
                        continue
                    f = pins.enter_context(open_file(key + ".bin", base=self.dir))
                    rows = []
                    if key in self.indexes:
                        idx = pins.enter_context(open_file(key + ".idx", base=self.dir))
                        rows = index_rows(idx, entry)
                    validate(f, entry, rows)
                if interrupt and interrupt.is_set():
                    set_cancelled(result)
                self.publish(result)

    def finish(self, result, interrupt=None):
        try:
            try:
                with pinned(self.dir):
                    self.finalize(result, interrupt)
            except KeyboardInterrupt:
                set_cancelled(result)
                self.finalize(result, interrupt)
        except (OSError, ValueError):
            result["capture"] = "metadata_error"
        finally:
            try:
                if self.ledger:
                    self.ledger.close()
            finally:
                self.lease.close()


def set_cancelled(result):
    result.update(status="cancelled", cancelled=True, exitCode=130, error="KeyboardInterrupt",
                  cancelReason="KeyboardInterrupt", drainReason="cancelled",
                  sideEffectsUncertain=any(s["resumed"] for s in result.get("stages", [])))


def project_runs(base, project):
    return sorted(((d, m) for d, m in records(runs_root(base)) if m["project"] == project),
                  key=lambda item: (item[1]["started"], item[0].name), reverse=True)


def list_runs(base, project, limit):
    if not 1 <= limit <= DEFAULTS["maxRecords"]:
        raise ValueError("limit 须在 1 至区域记录上限之间")
    fields = ("id", "status", "exitCode", "started", "bytes", "capture")
    rows = []
    for _, m in project_runs(base, project)[:limit]:
        row = {k: m.get(k) for k in fields}
        if m["status"] == "running" or m.get("capture") == "uncommitted":
            row.update(exitCode=None, bytes=None, capture=None if m["status"] == "running" else "uncommitted")
        rows.append(row)
    return rows


def locate(base, run_id, project=None):
    root = runs_root(base)
    project = project or project_id(WORK_ROOT)
    if run_id == "latest":
        items = project_runs(base, project)
        if items:
            latest = items[0][1]["started"]
            candidates = [d.name for d, m in items if m["status"] == "running" or m["started"] == latest
                          or m.get("finished", m["started"] + m.get("durationMs", 0) / 1000) >= latest]
            if len(candidates) > 1:
                raise ValueError("latest 存在并发或时间歧义，请按 ID 补读，候选 " + ", ".join(candidates[:10]))
            return items[0]
    elif ID.fullmatch(run_id):
        folder = checked(run_id, root)
        try:
            meta = snapshot(folder)
            if meta["project"] == project:
                return folder, meta
        except INVALID:
            pass
    raise ValueError("未找到本项目的有效运行记录")


@contextmanager
def reading(base, run_id, project, *, meta_only=False):
    root = runs_root(base)
    with lock(root / ".lock", base=root):
        folder, meta = locate(base, run_id, project)
        if meta["status"] == "running" or meta["capture"] == "uncommitted":
            if meta_only:
                yield folder, meta
                return
            raise ValueError("尚无已提交的捕获")
        lease = acquire(folder)
        if not lease:
            raise ValueError("记录正被占用")
    with lease:
        yield folder, meta
