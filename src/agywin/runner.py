"""挂起创建整条管道，下游先恢复。监控、读取和交付分别计时。"""

import os
from queue import Queue, Empty, Full
from threading import Event, Thread
import sys
import time
import uuid

from .common import area, DEFAULTS, open_file, project_path, send
from .diagnostics import Preview
from .native import Job, command, identity, semantic, cancel_thread_io
from .store import Capture, ID


class Watchdog:
    def __init__(self, job, timeout, idle):
        self.job = job
        self.start = time.monotonic()
        self.deadline = self.start + timeout if timeout else None
        self.idle = idle
        self.last_io = None
        self.reason = None
        self.stop_deadline = None
        self.done = Event()
        self.thread = Thread(target=self.watch, daemon=True)

    def activity(self):
        self.last_io = time.monotonic()

    def expired(self):
        now = time.monotonic()
        if self.deadline is not None and now >= self.deadline:
            return "total"
        if self.idle and self.last_io is not None and now - self.last_io >= self.idle:
            return "idle"
        return None

    def check(self):
        reason = self.reason or self.expired()
        if reason:
            self.reason = reason
            raise TimeoutError(reason)

    def watch(self):
        while not self.done.wait(0.01):
            reason = self.expired()
            if reason:
                self.reason = reason
                self.stop_deadline = time.monotonic() + 5
                self.job.stop(self.stop_deadline)
                return


def pump(fd, channel, queue, watch, cancel):
    def put(buf):
        while not cancel.is_set():
            try:
                queue.put((channel, buf), timeout=0.1)
                return
            except Full:
                continue

    try:
        while not cancel.is_set() and (block := os.read(fd, DEFAULTS["chunkBytes"])):
            watch.activity()
            put(block)
    except OSError as exc:
        put(exc)
    finally:
        try:
            os.close(fd)
        finally:
            put(None)


class RawDelivery:
    """慢接收端施加背压，但不占用监控和收尾线程。"""
    def __init__(self):
        self.queue: Queue = Queue(32)
        self.error = None
        self.thread = Thread(target=self.write, daemon=True)
        self.thread.start()

    def write(self):
        try:
            while (item := self.queue.get()) is not None:
                key, chunk = item
                fd = (sys.stdout if key == "stdout" else sys.stderr).fileno()
                if os.write(fd, chunk) != len(chunk):
                    raise OSError("输出短写")
        except (OSError, ValueError):
            self.error = "pipe_write"

    def finish(self, deadline):
        if not self.error:
            try:
                self.queue.put(None, timeout=max(0, deadline - time.monotonic()))
            except Full:
                self.error = "drain_timeout"
            self.thread.join(max(0, deadline - time.monotonic()))
        if self.thread.is_alive():
            self.error = "drain_timeout"
            cancel_thread_io(self.thread)
        return self.error


def describe(states, stages, specs, codes, broken):
    for i, (state, code) in enumerate(zip(states, codes)):
        if code is None:
            continue
        exe = specs[i][0]
        meaning = semantic(stages[i], code, exe)
        state.update(exited=True, exitCode=code, semantic=meaning)
        if identity(exe) == "robocopy":
            state.update(bitmask=code, copyFailed=code >= 8)
        if i+1 < len(codes) and code and codes[i+1] is not None:
            if code in (109, 232, 0xC000014B) or f"stderr{i+1}" in broken:
                state["cause"] = "possible_downstream_broken_pipe"


def problem(states):
    for state in states:
        if state["semantic"] in {"error", "unknown", "test_failure", "internal_error",
                                 "interrupted", "usage_error", "no_tests", "max_warnings_exceeded"}:
            return state
    return None


def execute(opts, stages):
    if not isinstance(stages, list) or not 1 <= len(stages) <= 16:
        raise ValueError("管道必须有 1 至 16 个阶段")
    if opts.redact_strict:
        opts.sensitive = True
        opts.mode = "diagnostic"
    if opts.data and opts.mode != "raw":
        raise ValueError("结构化数据必须选择 raw")
    if opts.sensitive and opts.mode == "raw":
        raise ValueError("敏感展示请选择 text 或 diagnostic，原始透传请使用 --no-store")
    base = area(opts.area)
    cwd = project_path(opts.cwd, opts.work)
    if not cwd.is_dir():
        raise ValueError("无效工作目录")
    inp = project_path(opts.stdin, opts.work) if opts.stdin else None
    if inp and not inp.is_file():
        raise ValueError("无效输入")
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            raise ValueError("缺少标准句柄")
        os.fstat(stream.fileno())
    run_id = opts.run_id if opts.run_id is not None else uuid.uuid4().hex
    if not ID.fullmatch(run_id):
        raise ValueError("无效 Run ID")
    queue: Queue = Queue(32)
    readers, each, specs = [], [], []
    fds: set[int] = set()
    errkeys = [f"stderr{i}" for i in range(1, len(stages))] + ["stderr"]
    sizes = dict.fromkeys(["stdout", *errkeys], 0)
    previews: dict[str, Preview] = {}
    failure = None
    states = [dict(created=False, resumed=False, exited=False, exitCode=None,
                   semantic="unknown") for _ in stages]
    capture = None
    if not (opts.no_store or opts.sensitive):
        capture = Capture(base, run_id, opts.max_bytes, opts.hours, project=opts.project)
    for key in sizes:
        if capture:
            capture.write(key, b"")
        if opts.mode != "raw" and not opts.redact_strict:
            enc = opts.encoding if key == "stdout" else opts.stderr_encoding or opts.encoding
            previews[key] = Preview(opts.mode, enc)
    cancel = Event()
    pending = set()
    broken = set()
    early: set[str] = set()
    invalid_write = set()
    suffix: dict[str, bytes] = {}
    delivery = "complete"
    started = False
    failed_stage = None
    job = watch = raw = drain_end = None
    start = time.monotonic()

    def pipe():
        pair = os.pipe()
        fds.update(pair)
        return pair

    def close(fd):
        fds.remove(fd)
        os.close(fd)

    def consume(key, buf):
        nonlocal delivery, drain_end
        if isinstance(buf, OSError):
            delivery = "pipe_read"
        elif buf is None:
            pending.discard(key)
        else:
            sizes[key] += len(buf)
            if capture:
                capture.write(key, buf)
            if key.startswith("stderr") and key != "stderr":
                sample = suffix.get(key, b"") + buf
                if b"BrokenPipeError" in sample or b"broken pipe" in sample.lower():
                    broken.add(key)
                if b"[Errno 22]" in sample:
                    invalid_write.add(key)
                suffix[key] = sample[-16:]
            if raw and delivery == "complete":
                while not raw.error:
                    try:
                        raw.queue.put((key, buf), timeout=0.02)
                        break
                    except Full:
                        if drain_end is None and (watch.reason or None not in job.statuses()):
                            drain_end = time.monotonic() + 5
                        if drain_end is not None and time.monotonic() >= drain_end:
                            delivery = "drain_timeout"
                            break
            elif key in previews:
                previews[key].feed(buf)

    codes = []
    try:
        job = Job()
        watch = Watchdog(job, opts.timeout, opts.idle)
        watch.thread.start()
        for i, argv in enumerate(stages):
            failed_stage = i
            watch.check()
            specs.append(command(argv, opts.work))
            watch.check()
        if inp:
            with open_file(inp, base=opts.work) as f:
                src = os.dup(f.fileno())
        else:
            src = os.open(os.devnull, os.O_RDONLY | os.O_BINARY)
        fds.add(src)
        for i, spec in enumerate(specs):
            failed_stage = i
            watch.check()
            dest, out = pipe()
            err, writer = pipe()
            each.append((err, errkeys[i]))
            watch.check()
            pid = job.spawn(spec, (src, out, writer), cwd)
            states[i].update(created=True, pid=pid)
            watch.check()
            for fd in (src, out, writer):
                close(fd)
            src = dest
        each.append((src, "stdout"))
        for fd, key in each:
            thread = Thread(target=pump, args=(fd, key, queue, watch, cancel), daemon=True)
            thread.start()
            pending.add(key)
            readers.append(thread)
            fds.remove(fd)
        if opts.mode == "raw":
            raw = RawDelivery()
        watch.activity()
        for i in reversed(range(len(specs))):
            failed_stage = i
            watch.check()
            job.start(i)
            states[i]["resumed"] = True
        failed_stage = None
        started = True
        while not watch.reason:
            codes = job.statuses()
            if len(codes)>1:
                early.update(errkeys[i] for i in range(len(codes)-1)
                             if codes[i] is None and codes[i+1] is not None)
            if None not in codes:
                break
            try:
                consume(*queue.get(timeout=0.01))
            except Empty:
                pass
    except Exception as exc:
        failure = type(exc).__name__
    finally:
        if watch:
            watch.done.set()
            if watch.thread.ident is not None:
                watch.thread.join()
        reason = watch.reason if watch else None
        if job:
            try:
                # 看门线程触发时可能仍在 CreateProcessW，补收晚入作业的挂起进程。
                if not started or failure:
                    job.stop(watch.stop_deadline if watch else None)
                codes = job.statuses()
            except OSError:
                failure = failure or "process_status"
            finally:
                job.close()
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                failure = failure or "close_fd"
        drain_end = drain_end or time.monotonic() + 5
        while pending:
            left = drain_end - time.monotonic()
            if left <= 0:
                delivery = "drain_timeout"
                break
            try:
                consume(*queue.get(timeout=left))
            except Empty:
                delivery = "drain_timeout"
                break
        cancel.set()
        for thread in readers:
            thread.join(max(0, drain_end - time.monotonic()))
            if thread.is_alive():
                cancel_thread_io(thread)
        if raw:
            delivery = raw.finish(drain_end) or delivery
        # Windows CRT 往已关闭的管道写入时也可能返回 EINVAL，须同时观察到下游先退出。
        describe(states, stages, specs, codes, broken | (early & invalid_write))
        bad = problem(states)
        if delivery != "complete":
            failure = failure or delivery
        if job and (job.errors or job.unconfirmed):
            failure = failure or "job_cleanup"
        code = 124 if reason else 125 if failure else (bad or states[-1])["exitCode"]
        uncertain = any(s["resumed"] for s in states) and bool(reason or failure)
        result = dict(
            id=run_id,
            status="timed_out" if reason else "start_failed" if not started else
                "interrupted" if failure else "failed" if bad else "completed",
            exitCode=code, stages=states, failedStage=failed_stage,
            sideEffectsUncertain=uncertain, timeout=reason, error=failure, bytes=sizes,
            terminationConfirmed=all(not s["created"] or s["exited"] for s in states)
                and not (job and job.unconfirmed),
            unconfirmedPids=job.unconfirmed if job else [],
            jobAssignment=job.assignment if job else None,
            cleanupErrors=job.errors if job else [], delivery=delivery,
            durationMs=round(1000 * (time.monotonic() - start), 2), capture="disabled",
        )
        if capture:
            if delivery in ("pipe_read", "drain_timeout") or not result["terminationConfirmed"]:
                capture.error = capture.error or "incomplete"
            capture.finish(result)
    if opts.mode != "raw":
        if previews:
            result["views"] = {key: p.result() for key, p in previews.items()}
        send(result)
    elif not started:
        send(result, sys.stderr.buffer)
    return code
