"""挂起创建整条管道，下游先恢复。监控、读取和交付分别计时。"""

import os
import signal
from queue import Queue, Empty, Full
from threading import Event, Thread, current_thread, main_thread
import sys
import time
import uuid

from .bindings import ToolError
from .common import area, DEFAULTS, open_file, project_path, send, ID, limits
from .native import Job, command, identity, classification, contract, cancel_thread_io


class Watchdog:
    def __init__(self, job, deadline, idle, interrupt):
        self.job = job
        self.interrupt = interrupt
        self.deadline = deadline
        self.idle = idle
        self.blocked = set()
        self.backpressure = False
        self.last_io = None
        self.reason = None
        self.stop_deadline = None
        self.done = Event()
        self.thread = Thread(target=self.watch, daemon=True)

    def activity(self):
        self.last_io = time.monotonic()

    def pressure(self, channel, blocked):
        if blocked:
            self.backpressure = True
            self.blocked.add(channel)
        elif channel in self.blocked:
            self.activity()
            self.blocked.discard(channel)

    def expired(self):
        now = time.monotonic()
        if self.deadline is not None and now >= self.deadline:
            return "total"
        if (self.idle and not self.blocked and self.last_io is not None
                and now - self.last_io >= self.idle):
            return "idle"
        return None

    def check(self):
        if self.interrupt.is_set():
            raise KeyboardInterrupt
        reason = self.reason or self.expired()
        if reason:
            self.reason = reason
            raise TimeoutError(reason)

    def watch(self):
        while not self.done.wait(0.01):
            reason = self.expired()
            if reason or self.interrupt.is_set():
                self.reason = reason
                self.stop_deadline = time.monotonic() + 5
                self.job.stop(self.stop_deadline)
                return


def pump(fd, channel, queue, watch, cancel):
    def put(buf):
        try:
            queue.put_nowait((channel, buf))
        except Full:
            watch.pressure(channel, True)
            try:
                while not cancel.is_set():
                    try:
                        queue.put((channel, buf), timeout=0.05)
                        return
                    except Full:
                        continue
            finally:
                watch.pressure(channel, False)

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
        meaning, label, failed = classification(stages[i], code, exe)
        state.update(exited=True, exitCode=code, semantic=meaning, semanticClass=label, isFailure=failed)
        if stages[i][0].lower().endswith(("robocopy", "robocopy.exe")) and identity(exe) == "robocopy":
            state.update(bitmask=code, copyFailed=code >= 8)
        if i+1 < len(codes) and code and codes[i+1] is not None:
            if code in (109, 232, 0xC000014B) or f"stderr{i+1}" in broken:
                state["cause"] = "possible_downstream_broken_pipe"


def problem(states):
    for state in states:
        if state.get("isFailure", True):
            return state
    return None


def execute(opts, stages):
    # 真实 Ctrl+C 先请求停止，避免异步打断挂起进程登记或元数据发布。
    interrupt = Event()
    if current_thread() is not main_thread() or signal.getsignal(signal.SIGINT) != signal.default_int_handler:
        return run(opts, stages, interrupt)
    previous = signal.signal(signal.SIGINT, lambda *_: interrupt.set())
    try:
        return run(opts, stages, interrupt)
    finally:
        signal.signal(signal.SIGINT, previous)


def run(opts, stages, interrupt):
    start = time.monotonic()
    deadline = start + opts.timeout if opts.timeout else None
    if not isinstance(stages, list) or not 1 <= len(stages) <= 16:
        raise ValueError("管道必须有 1 至 16 个阶段")
    limits(opts.max_bytes, opts.hours)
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
    encodings = {key: opts.encoding if key == "stdout" else opts.stderr_encoding or opts.encoding
                 for key in sizes}
    if opts.stream_encoding:
        from .encoding import ENCODINGS
        seen = set()
        for item in opts.stream_encoding:
            name, _, encoding = item.partition("=")
            if name not in sizes or name in seen or encoding not in ("auto", *ENCODINGS):
                raise ValueError("流不存在、重复或编码无效")
            encodings[name] = encoding
            seen.add(name)
    previews: dict[str, Preview] = {}
    failure = None
    tool_error = None
    states = [dict(created=False, resumed=False, exited=False, exitCode=None, jobAssignment=None,
                   semantic="unknown", semanticClass="unknown", isFailure=True) for _ in stages]
    capture = None
    storing = not (opts.no_store or opts.sensitive)
    init_error = None
    cancelled = False
    active = None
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
                        watch.pressure("delivery", True)
                        if drain_end is None and (watch.reason or interrupt.is_set() or None not in job.statuses()):
                            drain_end = time.monotonic() + 5
                        if drain_end is not None and time.monotonic() >= drain_end:
                            delivery = "drain_timeout"
                            break
                watch.pressure("delivery", False)
            elif not capture and key in previews:
                previews[key].feed(buf)

    codes = []
    try:
        if storing:
            from .store import Capture
            capture = Capture(base, run_id, opts.max_bytes, opts.hours,
                              project=opts.project, deadline=deadline)
        budget = None
        if opts.mode == "diagnostic" and not opts.redact_strict:
            from .parsers import Budget
            budget = Budget()
        for key in sizes:
            if opts.mode != "raw" and not opts.redact_strict:
                from .diagnostics import Preview
                stage = len(stages)-1 if key == "stdout" else errkeys.index(key)
                previews[key] = Preview(opts.mode, encodings[key], stream=key, stage=stage,
                                        budget=budget, index=storing)
            if capture:
                from .encoding import Decoder
                capture.decoders[key] = previews.get(key) or Decoder(encodings[key], index=True)
                capture.write(key, b"")
        job = Job()
        watch = Watchdog(job, deadline, opts.idle, interrupt)
        watch.check()
        watch.thread.start()
        for i, argv in enumerate(stages):
            failed_stage = i
            watch.check()
            if (opts.mode == "diagnostic" and isinstance(argv, list) and argv
                    and isinstance(argv[0], str) and argv[0].lower().endswith(".ps1")):
                specs.append(command(argv, opts.work, diagnostic=True))
            else:
                specs.append(command(argv, opts.work))
            states[i]["contract"] = contract(argv)
            for key in ([errkeys[i], "stdout"] if i == len(stages)-1 else [errkeys[i]]):
                if key in previews and (events := previews[key].events):
                    from pathlib import Path
                    events.tool = Path(argv[0]).stem.lower()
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
            states[i].update(created=True, pid=pid, jobAssignment=job.assignments[i])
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
    except (KeyboardInterrupt, Exception) as exc:
        failure = type(exc).__name__
        if isinstance(exc, ToolError):
            failure, tool_error = exc.code, str(exc)
        cancelled = isinstance(exc, KeyboardInterrupt)
        if storing and capture is None:
            init_error = exc
    finally:
        if watch:
            watch.done.set()
            if watch.thread.ident is not None:
                watch.thread.join()
        reason = watch.reason if watch else None
        if interrupt.is_set():
            cancelled, failure = True, "KeyboardInterrupt"
        if not watch and deadline is not None and time.monotonic() >= deadline:
            reason = "total"
        if job:
            stop_end = (watch.stop_deadline if watch else None) or time.monotonic() + 5
            try:
                # 正常退出的直接子进程也可能留下持有管道的孙进程。
                if not started or failure or reason or job.active():
                    job.stop(stop_end)
                active = job.wait_empty(stop_end)
            except OSError:
                job.errors.append("job_accounting")
                job.stop(stop_end)
            try:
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
            except KeyboardInterrupt:
                cancelled = True
                failure = "KeyboardInterrupt"
            except Exception as exc:
                failure = failure or type(exc).__name__
                delivery = "drain_error"
        cancel.set()
        for thread in readers:
            thread.join(max(0, drain_end - time.monotonic()))
            if thread.is_alive():
                cancel_thread_io(thread)
        if raw:
            delivery = raw.finish(drain_end) or delivery
        # Windows CRT 往已关闭的管道写入时也可能返回 EINVAL，须同时观察到下游先退出。
        describe(states, stages, specs, codes, broken | (early & invalid_write))
        if interrupt.is_set():
            cancelled, failure = True, "KeyboardInterrupt"
        bad = problem(states)
        if delivery != "complete":
            failure = failure or delivery
        if job and (job.errors or job.unconfirmed or active != 0):
            failure = failure or "job_cleanup"
        code = 130 if cancelled else 124 if reason else 125 if failure else (bad or states[-1])["exitCode"]
        if code is None:
            code, failure = 125, "process_status"
        uncertain = any(s["resumed"] for s in states) and bool(reason or failure)
        result = dict(
            id=run_id,
            status="cancelled" if cancelled else "timed_out" if reason else "start_failed" if not started else
                "interrupted" if failure else "failed" if bad else "completed",
            exitCode=code, stages=states, failedStage=failed_stage,
            sideEffectsUncertain=uncertain, timeout=reason, error=failure, bytes=sizes,
            cancelled=cancelled, cancelReason="KeyboardInterrupt" if cancelled else None,
            terminationScope="job" if job else "none", jobActiveProcesses=active,
            backpressure=bool(watch and watch.backpressure),
            drainReason=delivery if delivery != "complete" else "cancelled" if cancelled
                else reason or failure or "eof",
            terminationConfirmed=all(not s["created"] or s["exited"] for s in states)
                and (not job or active == 0 and not job.unconfirmed),
            unconfirmedPids=job.unconfirmed if job else [],
            jobAssignment=job.assignment if job else None,
            cleanupErrors=job.errors if job else [], delivery=delivery,
            durationMs=round(1000 * (time.monotonic() - start), 2), capture="disabled",
        )
        if tool_error:
            result["message"] = tool_error
        if init_error:
            result.update(capture="init_failed", message=str(init_error)[:500],
                          storageWarnings=getattr(init_error, "issues", []))
        views = {key: p.result() for key, p in previews.items()}
        if capture:
            for key, view in views.items():
                capture.summaries[key] = {k: v for k, v in view.items() if k not in ("preview", "firstError")}
            if delivery in ("pipe_read", "drain_timeout", "drain_error") or not result["terminationConfirmed"]:
                capture.error = capture.error or "incomplete"
            capture.finish(result, interrupt)
            code = result["exitCode"]
    if opts.mode != "raw":
        if previews:
            result["views"] = views
            if opts.mode == "diagnostic":
                from .diagnostics import fit_result
                fit_result(result)
        send(result)
    elif not started:
        send(result, sys.stderr.buffer)
    return code
