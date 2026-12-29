"""按项目挑选记录，存储区共享总锁。先取得总锁，再尝试运行租约，禁止反向等待。"""

from contextlib import contextmanager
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
    AREA_ROOT, DEFAULTS, STATE_ROOT, WORK_ROOT, area, atomic, checked, contents, data, lock, locked_file, open_file, project_id,
    sha, verify_file,
)

ID = re.compile("[0-9a-f]{32}")
HASH = re.compile("[0-9a-f]{64}")
STREAM = re.compile(r"stdout|stderr(?:[1-9]|1[0-5])?")
BLOCK = 1024 * 1024
CORE = {"meta.json", "lease"}


def require(condition):
    if not condition:
        raise ValueError("运行记录结构或清单无效")


def runs_root(base):
    # 仅允许默认状态区或单层命名沙箱。后续 I/O 的边界收紧到 runs。
    if base != STATE_ROOT and (base.parent != AREA_ROOT or area(base.name) != base):
        raise ValueError("未授权的运行状态区")
    return checked("runs", base)


def read_meta(folder):
    require(ID.fullmatch(folder.name))
    path = checked("meta.json", folder)
    if path.stat().st_size > BLOCK:
        raise ValueError("元数据过大")
    m = json.loads(contents(path, folder))
    require(isinstance(m, dict) and type(m["schema"]) is int and m["schema"] == 2 and m["id"] == folder.name
            and m["owner"] == "agywin" and HASH.fullmatch(m["project"]))
    require(type(m["started"]) in (float, int) and math.isfinite(m["started"]) and m["started"] >= 0)
    files = m["managedFiles"]
    require(isinstance(files, list) and len(files) <= 19 and all(isinstance(f, str) for f in files))
    names = set(files)
    require(len(files) == len(names) and CORE <= names)
    keys = set()
    for name in names - CORE:
        require(name.endswith(".bin") and STREAM.fullmatch(name[:-4]))
        keys.add(name[:-4])
    if m["status"] == "running":
        return m
    require(m["status"] in ("completed", "failed", "timed_out", "interrupted", "start_failed"))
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
        size, saved = entry["receivedBytes"], entry["storedBytes"]
        require(type(size) is int and type(saved) is int and 0 <= saved <= size and
                type(m["bytes"][key]) is int and size == m["bytes"][key])
        require(HASH.fullmatch(entry["receivedSha256"]) and HASH.fullmatch(entry["storedSha256"])
                and entry["receivedSha256"] == m["sha256"][key])
        require(key in keys or (saved == 0 and entry["storedSha256"] == sha(b"")))
        require(isinstance(entry["captureStatus"], str) and entry["captureStatus"])
        if m["capture"] == "complete" or entry["captureStatus"] == "complete":
            require(key in keys and size == saved and entry["receivedSha256"] == entry["storedSha256"]
                    and entry["captureStatus"] == "complete")
    return m


def acquire(folder):
    f = open_file("lease", "r+b", folder)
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
    paths = list(folder.iterdir())
    require({p.name for p in paths} == set(m["managedFiles"]))
    require(all(checked(p, folder).is_file() for p in paths))
    return paths


def prune(root, hours, cap, need=0, *, issues=None, reserve=0, project=None):
    """调用方持有总锁。只回收清单、归属、租约均通过复核的目录。"""
    valid = dict(records(root, issues))
    entries = []
    used = count = 0
    now = time.time()
    for folder in root.iterdir():
        if folder.name == ".lock":
            continue
        m = valid.get(folder)
        if m is None:
            used += inventory_size(folder, issues)
            continue
        count += 1
        try:
            files = exact(folder, m)
            size = 0
            for path in files:
                if path.name not in CORE:
                    # 写入者可能尚未关闭，目录项长度可能滞后。
                    with path.open("rb") as f:
                        verify_file(f, path)
                        size += os.fstat(f.fileno()).st_size
        except INVALID:
            warn(issues, folder, "manifest_mismatch")
            used += inventory_size(folder, issues)
            continue
        used += size
        if m["status"] != "running" and (project is None or m["project"] == project):
            entries.append((m["started"], folder, m, size))
    for started, folder, m, size in sorted(entries):
        if (started + hours * 3600 > now and used + need <= cap
                and count + reserve <= DEFAULTS["maxRecords"]):
            continue
        try:
            lease = acquire(folder)
            if not lease:
                continue
            with lease:
                require(read_meta(folder)["managedFiles"] == m["managedFiles"])
                files = exact(folder, m)
                for f in files:
                    if f.name not in CORE:
                        checked(f, folder).unlink()
            checked("lease", folder).unlink()
            checked("meta.json", folder).unlink()
            folder.rmdir()
            used -= size
            count -= 1
        except INVALID:
            warn(issues, folder, "prune_failed")
    if reserve and count + reserve > DEFAULTS["maxRecords"]:
        raise ValueError("运行记录数量已达上限")
    return used


def account(f, used):
    f.seek(0)
    f.truncate(0)
    if f.write(b"L" + used.to_bytes(8, "little")) != 9:
        raise OSError("账本短写")
    f.flush()


class Capture:
    def __init__(self, base, run_id=None, cap=None, hours=None, *, project=None):
        self.root = runs_root(base)
        self.project = project or project_id(WORK_ROOT)
        self.id = run_id if run_id is not None else uuid.uuid4().hex
        if not ID.fullmatch(self.id):
            raise ValueError("Run ID 应为 32 位小写十六进制")
        self.dir = self.root / self.id
        self.lock = self.root / ".lock"
        self.cap = DEFAULTS["maxBytes"] if cap is None else cap
        self.hours = DEFAULTS["retentionHours"] if hours is None else hours
        self.buffers, self.files = {}, {}
        self.received, self.stored = {}, {}
        self.sizes, self.saved = {}, {}
        self.issues = []
        self.error = None
        self.ledger = None
        self.started = time.time()
        self.meta = self.dir / "meta.json"
        self.initial = None
        with lock(self.lock, base=self.root) as ledger:
            if checked(self.dir, self.root).exists():
                raise ValueError("运行标识已占用")
            account(ledger, self.recount(reserve=1))
            self.dir.mkdir()
            self.lease = open_file("lease", "xb", self.dir)
            try:
                msvcrt.locking(self.lease.fileno(), msvcrt.LK_NBLCK, 1)
                self.publish(dict(status="running"))
            except BaseException:
                self.lease.close()
                raise

    def recount(self, need=0, reserve=0):
        return prune(self.root, self.hours, self.cap, need, issues=self.issues,
                     reserve=reserve, project=self.project)

    def publish(self, result):
        doc = dict(result, schema=2, owner="agywin", id=self.id, started=self.started,
                   project=self.project, managedFiles=sorted([*CORE, *(k+".bin" for k in self.files)]))
        blob = data(doc)
        atomic(self.meta, blob, self.initial, base=self.dir)
        self.initial = sha(blob)

    def write(self, key, chunk):
        if key not in self.buffers:
            require(STREAM.fullmatch(key))
            self.buffers[key] = bytearray()
            self.received[key], self.stored[key] = hashlib.sha256(), hashlib.sha256()
            self.sizes[key] = self.saved[key] = 0
        self.received[key].update(chunk)
        self.sizes[key] += len(chunk)
        if not self.error:
            buf = self.buffers[key]
            buf.extend(chunk)
            if len(buf) >= BLOCK:
                self.flush(key)

    def flush(self, key):
        buf = self.buffers[key]
        try:
            if self.ledger is None:
                self.ledger = open_file(self.lock, "a+b", self.root)
            with locked_file(self.ledger) as ledger:
                verify_file(ledger, self.lock)
                raw = ledger.read(10)
                used = int.from_bytes(raw[1:], "little")
                if len(raw) != 9 or raw[:1] != b"L" or used + len(buf) > self.cap:
                    used = self.recount(len(buf))
                reserve = min(len(buf), max(0, self.cap - used))
                if reserve:
                    account(ledger, used + reserve)
                n = 0
                try:
                    if key not in self.files:
                        self.files[key] = open_file(key + ".bin", "xb", self.dir)
                        self.publish(dict(status="running"))
                    f = self.files[key]
                    try:
                        n = f.write(memoryview(buf)[:reserve]) or 0
                    except OSError:
                        n = max(0, min(reserve, os.fstat(f.fileno()).st_size - self.saved[key]))
                        raise
                    if n < len(buf):
                        self.error = "short_write" if n < reserve else "quota"
                finally:
                    self.stored[key].update(memoryview(buf)[:n])
                    self.saved[key] += n
                    if n != reserve:
                        account(ledger, used + n)
        except (OSError, ValueError) as exc:
            self.error = type(exc).__name__
        finally:
            self.buffers[key] = bytearray()

    def finish(self, result):
        try:
            for key in self.buffers:
                if not self.error:
                    self.flush(key)
            for f in self.files.values():
                try:
                    f.close()
                except OSError:
                    self.error = "close_error"
            result.setdefault("stages", [])
            result.update(capture=self.error or "complete", bytes=self.sizes,
                          project=self.project, storageWarnings=self.issues,
                          sha256={k: h.hexdigest() for k,h in self.received.items()})
            result["streams"] = {
                k: dict(receivedBytes=size, storedBytes=self.saved[k],
                        receivedSha256=result["sha256"][k], storedSha256=self.stored[k].hexdigest(),
                        captureStatus="complete" if k in self.files and size == self.saved[k]
                        and self.error not in ("incomplete", "close_error") else self.error or "missing")
                for k,size in self.sizes.items()
            }
            with lock(self.lock, base=self.root):
                self.publish(result)
        except (OSError, ValueError):
            result["capture"] = "metadata_error"
        finally:
            try:
                if self.ledger:
                    self.ledger.close()
            finally:
                self.lease.close()


def locate(base, run_id, project=None):
    root = runs_root(base)
    project = project or project_id(WORK_ROOT)
    if run_id == "latest":
        items = ((d, m) for d, m in records(root) if m["project"] == project)
        found = max(items, key=lambda item: item[1]["started"], default=None)
        if found:
            return found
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
def reading(base, run_id, project):
    root = runs_root(base)
    with lock(root / ".lock", base=root):
        folder, meta = locate(base, run_id, project)
        if meta["status"] == "running" or meta["capture"] == "uncommitted":
            raise ValueError("尚无已提交的捕获")
        lease = acquire(folder)
        if not lease:
            raise ValueError("记录正被占用")
    with lease:
        yield folder, meta
