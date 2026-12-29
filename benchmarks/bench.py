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
from fixture import ROOTS, SEED  # noqa: E402

PY = [sys.executable, "-I", "-B", "-S", "-X", "utf8"]
APP = PY + [str(ROOT / "agywin.py")]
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
            raise RuntimeError(err[:500])
        return elapsed, info.peak, p.returncode, out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-report", action="store_true")
    parser.add_argument("--samples", type=int, default=30)
    parser.add_argument("--mib", type=int, nargs="+", default=[1, 100, 1024])
    args = parser.parse_args()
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
    with tempfile.TemporaryDirectory(prefix="bench-", dir=parent) as tmp:
        work = Path(tmp)
        if area(work.name) != work:
            raise ValueError("沙箱校验失败")
        cmd = APP + ["--area", work.name]
        simple = PY + ["-c", "pass"]
        cases = {
            "python": simple,
            "agywin_help": APP + ["--help"],
            "run_no_store": cmd + ["run", "--no-store", "--", *simple],
            "run_default": cmd + ["run", "--", *simple],
        }
        samples: dict[str, list[float]] = {name: [] for name in cases}
        rng = random.Random(SEED)
        for _ in range(args.samples + 1):
            keys = list(cases)
            rng.shuffle(keys)
            for key in keys:
                ms, _, rc, _ = measure(cases[key], work)
                if rc:
                    raise RuntimeError(key)
                samples[key].append(round(ms, 3))
        for k, (first, *warm) in samples.items():
            report["startup"][k] = {
                "firstMs": first,
                "medianMs": round(statistics.median(warm), 3),
                "p95Ms": sorted(warm)[math.ceil(0.95 * len(warm)) - 1],
                "warmMs": warm,
            }
        print({k: v["medianMs"] for k, v in report["startup"].items()}, flush=True)
        for kind, size in [(k, s) for s in args.mib for k in ("log", "varied")]:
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
                hits = sum(
                    ("root-" + x.split("root-")[-1]) in result["views"]["stdout"]["preview"]
                    for x in ROOTS
                )
                record = dict(
                    mib=size,
                    kind=kind,
                    store=save,
                    wallMs=round(ms, 3),
                    mibPerSec=round(1000 * size / ms, 2),
                    peakWorkingSetBytes=peak,
                    previewBytes=len(out),
                    reduction=round(1 - len(out) / (size << 20), 9),
                    roots=hits,
                    expected=len(ROOTS),
                    capture=result["capture"],
                )
                print(record, flush=True)
                report["logs"].append(record)
                if (
                    hits < len(ROOTS)
                    or peak > (128 << 20)
                    or (save and result["capture"] != "complete")
                ):
                    raise RuntimeError("根因、内存或捕获验收失败")
    dest = checked(ROOT / "benchmarks/reports" / ("runtime-after.json" if args.runtime_report else "micro.json"))
    atomic(
        dest,
        (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode(),
        digest(dest) if dest.exists() else None,
    )


if __name__ == "__main__":
    main()
