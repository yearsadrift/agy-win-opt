"""宿主实测，数据文件、日志和子进程的 cwd 都在工作区。"""

import argparse
import ctypes as ct
from ctypes import wintypes as wt
import datetime
import json
import math
from pathlib import Path
import platform
import random
import statistics
import subprocess as sp
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "benchmarks")]
from agywin.common import checked, area, atomic, digest  # noqa: E402
from agywin.manage import fingerprint, inventory  # noqa: E402
from fixture import ROOTS, SEED, REPEATED  # noqa: E402

PY = [sys.executable, "-I", "-B", "-S", "-X", "utf8"]
APP = PY + [str(ROOT / "agywin.py")]
BASELINES = {
    "87ef838": "87ef838f8c6885dca7f1747c8660dfdbc992b2c8",
    "648c611": "648c61152af077da8279728cda27774c09b40a12",
}
FIX = PY + [str(ROOT / "benchmarks/fixture.py")]


class Counters(ct.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("faults", wt.DWORD),
        ("peak", ct.c_size_t),
        ("other", ct.c_size_t * 7),
    ]


def measure(command, cwd):
    t0 = time.perf_counter_ns()
    with sp.Popen(
        command,
        stdin=sp.DEVNULL,
        stdout=sp.PIPE,
        stderr=sp.PIPE,
        creationflags=sp.CREATE_NO_WINDOW,
        cwd=cwd,
    ) as p:
        out, err = p.communicate(timeout=240)
        elapsed = (time.perf_counter_ns() - t0) / 1e6
        info = Counters(cb=ct.sizeof(Counters))
        if not ct.windll.psapi.GetProcessMemoryInfo(
            wt.HANDLE(int(getattr(p, "_handle"))), ct.byref(info), info.cb
        ):
            raise ct.WinError()
        if err:
            raise RuntimeError(err[-1000:])
        return elapsed, info.peak, p.returncode, out


# 只计 Capture 构造，进程启动、造数、提交和清理均在计时区外。
INITIALIZE = """
import sys, time
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from agywin.common import area, lock, project_id
from agywin.store import Capture, evidence, read_meta
count = int(sys.argv[2])
base = area('records-' + str(count))
project = project_id(Path.cwd())
start = time.perf_counter_ns()
capture = Capture(base, project=project)
elapsed = (time.perf_counter_ns() - start) / 1e6
for key in ('stdout', 'stderr'):
    capture.write(key, b'')
result = dict(status='completed', exitCode=0)
capture.finish(result)
assert result['capture'] == 'complete'
if count < 512:
    with lock(capture.lock, base=capture.root):
        evidence(capture.dir, read_meta(capture.dir), 0, remove=True)
assert len(list(capture.root.iterdir())) == count + 1
print(elapsed)
"""


def prepare_records(root, work):
    from agywin.common import data
    from agywin.store import file_id

    app = [*PY, root / "agywin.py", "--workspace", work, "--area", "seed"]
    _, _, rc, out = measure([*app, "run", "--mode", "diagnostic", "--", *PY, "-c", "pass"], work)
    if rc:
        raise RuntimeError("构造运行区模板失败")
    record = json.loads(out)
    folder = root / ".sandbox/seed/runs" / record["id"]
    template = json.loads((folder / "meta.json").read_bytes())
    for count in (0, 32, 128, 512):
        runs = root / ".sandbox" / f"records-{count}" / "runs"
        runs.mkdir(parents=True)
        (runs / ".lock").write_bytes(b"L" + bytes(8))
        for n in range(count):
            dest = runs / f"{n:032x}"
            dest.mkdir()
            (dest / "lease").touch()
            for key in ("stdout", "stderr"):
                with (dest / (key+".bin")).open("xb") as f:
                    template["streams"][key].update(file_id(f))
            (dest / "meta.json").write_bytes(data(dict(template, id=dest.name)))


def startup_cases(root):
    work = root / ".sandbox/project"
    work.mkdir(parents=True)
    prepare_records(root, work)
    sample = work / "sample"
    sample.write_bytes(b"hello\n")
    entry = [*PY, root / "agywin.py"]
    app = [*entry, "--workspace", work, "--area", "startup"]
    simple = [*PY, "-c", "pass"]
    _, _, rc, payload = measure([*app, "run", "--mode", "diagnostic", "--", *PY, "-c", "print(1)"], work)
    rid = json.loads(payload)["id"]
    if rc:
        raise RuntimeError("构造补读样本失败")
    cases = {
        "python": simple,
        "help": [*entry, "--help"],
        "inspect": [*app, "inspect", sample],
        "raw_no_store": [*app, "run", "--no-store", "--", *simple],
        "raw_default": [*app, "run", "--", *simple],
        "diagnostic_no_store": [*app, "run", "--mode", "diagnostic", "--no-store", "--", *simple],
        "diagnostic_default": [*app, "run", "--mode", "diagnostic", "--", *simple],
        "show_meta": [*app, "show", rid, "--meta"],
        "show_tail": [*app, "show", rid, "--tail", "1"],
    }
    for count in (0, 32, 128, 512):
        cases[f"capture_{count}"] = [*PY, "-c", INITIALIZE, root / "src", str(count)]
    return work, cases


def breakdown(temp, baseline, samples):
    # 同深度的两份独立发行副本，避免路径长度和真实运行区影响结果。
    current = temp / "new"
    for key, blob in inventory().items():
        if key.startswith("gemini/"):
            continue
        dest = current / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob)
    subjects = {"current": startup_cases(current)}
    if baseline:
        import io
        import zipfile
        from agywin.common import TOOLS

        old = temp / "old"
        revision = BASELINES[baseline]
        blob = sp.check_output([TOOLS["git"], "archive", "--format=zip", revision,
                                "agywin.py", "config", "src", "antigravity"], cwd=ROOT)
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            archive.extractall(old)
        subjects[baseline] = startup_cases(old)
    rng = random.Random(SEED)
    rows = {version: {k: [] for k in cases} for version, (_, cases) in subjects.items()}
    for sample in range(samples + 1):
        keys = list(rows["current"])
        rng.shuffle(keys)
        for key in keys:
            versions = list(subjects)
            rng.shuffle(versions)
            for version in versions:
                work, cases = subjects[version]
                command = cases[key].copy()
                if key.endswith("_default"):
                    command[command.index("startup")] = f"fresh-{key}-{sample}"
                ms, _, rc, payload = measure(command, work)
                if rc:
                    raise RuntimeError(f"{key} {version} rc={rc}")
                if key.startswith("capture_"):
                    ms = float(payload)
                elif key == "show_tail" and payload.strip() != b"1":
                    raise RuntimeError("补读内容不符")
                elif key == "diagnostic_default" and json.loads(payload)["capture"] != "complete":
                    raise RuntimeError("捕获未完成")
                rows[version][key].append(round(ms, 3))
    summary = {}
    for version, readings in rows.items():
        summary[version] = {key: distribution(values) for key, values in readings.items()}
        print(json.dumps({version: summary[version]}, ensure_ascii=False), flush=True)
    return summary


def distribution(values):
    first, *warm = values
    return dict(firstMs=first, medianMs=round(statistics.median(warm), 3),
                p95Ms=sorted(warm)[math.ceil(0.95 * len(warm)) - 1], warmMs=warm)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--startup-breakdown", action="store_true")
    parser.add_argument("--baseline", choices=BASELINES, help="交错测量本地 v0.2.0 或 v0.2.1 历史提交")
    parser.add_argument("--runtime-report", action="store_true")
    parser.add_argument("--no-write", action="store_true", help="仅输出本次测量，不写报告")
    parser.add_argument("--samples", type=int, default=30)
    parser.add_argument("--mib", type=int, nargs="+", default=[1, 100, 1024])
    args = parser.parse_args()
    if args.baseline and not args.startup_breakdown:
        parser.error("--baseline 需要 --startup-breakdown")
    if args.samples < 1 or min(args.mib) < 1:
        parser.error("samples 和 mib 必须为正整数")
    report = dict(
        utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        platform=platform.version(),
        python=platform.python_version(),
        seed=SEED,
        sourceSha256=fingerprint(inventory()),
        startup={},
        logs=[],
    )
    parent = checked(ROOT / ".sandbox")
    parent.mkdir(exist_ok=True)
    print({"sourceSha256": report["sourceSha256"], "samples": args.samples}, flush=True)
    with tempfile.TemporaryDirectory(prefix="bench-", dir=parent) as tmp:
        work = Path(tmp)
        if area(work.name) != work:
            raise ValueError("沙箱校验失败")
        if args.startup_breakdown:
            report["startup"] = breakdown(work, args.baseline, args.samples)
            if not args.no_write:
                dest = checked(ROOT / "benchmarks/reports/startup.json")
                atomic(dest, (json.dumps(report, indent=2) + "\n").encode(),
                       digest(dest) if dest.exists() else None)
            return
        cmd = APP + ["--area", work.name]
        simple = PY + ["-c", "pass"]
        cases = {
            "python": simple,
            "agywin_help": APP + ["--help"],
            "raw_no_store": cmd + ["run", "--no-store", "--", *simple],
            "raw_default": cmd + ["run", "--", *simple],
            "diagnostic_no_store": cmd + ["run", "--mode", "diagnostic", "--no-store", "--", *simple],
            "diagnostic_default": cmd + ["run", "--mode", "diagnostic", "--", *simple],
        }
        samples: dict[str, list[float]] = {name: [] for name in cases}
        rng = random.Random(SEED)
        for _ in range(args.samples + 1):
            keys = list(cases)
            rng.shuffle(keys)
            for key in keys:
                ms, _, rc, payload = measure(cases[key], work)
                if rc:
                    raise RuntimeError(key)
                if key.startswith("diagnostic") and json.loads(payload)["capture"] != (
                    "complete" if key.endswith("default") else "disabled"
                ):
                    raise RuntimeError("启动捕获状态不符")
                samples[key].append(round(ms, 3))
        for key, values in samples.items():
            report["startup"][key] = distribution(values)
        print({k: v["medianMs"] for k, v in report["startup"].items()}, flush=True)
        # 兼容原报告的 raw 列名。额外慢路径最大 32 MiB，避免默认 1 GiB 批次失真。
        for suffix in ("default", "no_store"):
            report["startup"]["run_" + suffix] = report["startup"]["raw_" + suffix]
        loads = [(k, s) for s in args.mib for k in ("log", "varied")]
        loads.extend((k, min(32, max(args.mib))) for k in ("long_line", "many_errors"))
        for kind, size in loads:
            for save in (False, True):
                params = [] if save else ["--no-store"]
                ms, peak, rc, out = measure(
                    cmd
                    + ["run", "--mode", "diagnostic", *params, "--", *FIX, kind, str(size << 20)],
                    work,
                )
                result = json.loads(out)
                if rc != 1 or result["bytes"]["stdout"] != size << 20:
                    raise RuntimeError(result)
                view = result["views"]["stdout"]
                roots = {"long_line": ("root-long-line",), "many_errors": REPEATED}.get(kind, ROOTS)
                hits = sum(("root-" + x.split("root-")[-1]) in view["preview"] for x in roots)
                index_bytes = 0
                stored = method = None
                if save:
                    index = checked(work / "runs" / result["id"] / "stdout.idx", work)
                    index_bytes = index.stat().st_size
                    stream = checked(index.with_suffix(".bin"), work)
                    manifest = json.loads(checked(index.parent / "meta.json", work).read_bytes())
                    entry = manifest["streams"]["stdout"]
                    stored = stream.stat().st_size
                    method = entry.get("compression", "none")
                    if (stored != entry["storedBytes"] or digest(stream) != entry["storedSha256"]
                            or entry.get("originalBytes", stored) != size << 20):
                        raise RuntimeError("流落盘计量或摘要不符")
                    if not 0 < index_bytes * 200 <= size << 20:
                        raise RuntimeError("稀疏索引占比超限")
                record = dict(
                    compression=method,
                    storedBytes=stored,
                    diskReduction=round(1 - (stored + index_bytes) / (size << 20), 9)
                    if stored is not None else None,
                    indexBytes=index_bytes,
                    indexPercent=round(100 * index_bytes / (size << 20), 7),
                    mib=size,
                    kind=kind,
                    store=save,
                    wallMs=round(ms, 3),
                    mibPerSec=round(1000 * size / ms, 2),
                    peakWorkingSetBytes=peak,
                    previewBytes=len(out),
                    reduction=round(1 - len(out) / (size << 20), 9),
                    roots=hits,
                    expected=len(roots),
                    matchedLines=view["matchedLines"],
                    uniqueMatches=view["uniqueMatches"],
                    capture=result["capture"],
                )
                print(record, flush=True)
                report["logs"].append(record)
                if (
                    hits < len(roots)
                    or (kind == "many_errors" and
                        (view["uniqueMatches"] != len(REPEATED) or view["matchedLines"] != size * 4096))
                    or peak > (128 << 20)
                    or (save and result["capture"] != "complete")
                ):
                    raise RuntimeError("根因、内存或捕获验收失败")
    if args.no_write:
        return
    dest = checked(ROOT / "benchmarks/reports" / ("runtime-after.json" if args.runtime_report else "micro.json"))
    atomic(
        dest,
        (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode(),
        digest(dest) if dest.exists() else None,
    )


if __name__ == "__main__":
    main()
