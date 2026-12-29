"""离线采集公开帮助与版本。使用独立临时用户目录参数，不发起模型请求。"""

import datetime
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from agywin.common import atomic, checked, digest  # noqa: E402
from agywin.doctor import CLI, doctor  # noqa: E402


def signature():
    g = Path.home() / ".gemini"
    return {
        f.name: (digest(f), f.stat().st_mtime_ns)
        for f in (
            g / "config/config.json",
            g / "config/hooks.json",
            g / "config/mcp_config.json",
            g / "antigravity-cli/settings.json",
        )
        if f.is_file()
    }


def help_probe():
    old = signature()
    base = checked(ROOT / ".sandbox")
    base.mkdir(exist_ok=True)
    result = {}
    with tempfile.TemporaryDirectory(dir=base, prefix="probe-") as tmp:
        root = checked(tmp, base)
        env = {
            k: os.environ[k]
            for k in (
                "WINDIR",
                "SYSTEMROOT",
                "COMSPEC",
                "SYSTEMDRIVE",
                "PROCESSOR_ARCHITECTURE",
                "PROGRAMFILES",
            )
            if k in os.environ
        }
        env.update(
            {
                k: tmp
                for k in (
                    "APPDATA",
                    "LOCALAPPDATA",
                    "USERPROFILE",
                    "HOME",
                    "TEMP",
                    "TMP",
                    "XDG_CONFIG_HOME",
                    "XDG_CACHE_HOME",
                )
            }
        )
        env.update(HOMEDRIVE=root.drive, HOMEPATH=tmp[2:], PATH=os.environ["WINDIR"] + r"\System32")
        for flag in ("--help", "--version"):
            proc = sp.run(
                [CLI, flag],
                cwd=root,
                env=env,
                stdin=sp.DEVNULL,
                capture_output=True,
                timeout=15,
                creationflags=sp.CREATE_NO_WINDOW,
            )
            output = (proc.stdout + proc.stderr).decode("utf-8", "replace")
            output = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output)
            result[flag] = dict(
                exit=proc.returncode, stdoutBytes=len(proc.stdout), stderrBytes=len(proc.stderr)
            )
            if flag == "--version":
                result[flag]["versions"] = re.findall(r"\b\d+\.\d+\.\d+\b", output)
            else:
                result[flag]["flags"] = sorted(set(re.findall(r"(?<!\w)--[a-z][a-z-]+", output)))
        result["temporaryFiles"] = sum(1 for f in root.rglob("*") if f.is_file())
    result["hostConfigUnchanged"] = signature() == old
    if not result["hostConfigUnchanged"]:
        raise RuntimeError("宿主配置发生变化")
    return result


if __name__ == "__main__":
    report = doctor()
    report["utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    if "--probe-help" in sys.argv:
        report["isolatedHelp"] = help_probe()
    dest = checked(ROOT / "benchmarks/reports/baseline.json")
    atomic(
        dest,
        (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode(),
        digest(dest) if dest.exists() else None,
    )
    print(
        json.dumps(
            {
                k: report.get(k)
                for k in ("status", "warnings", "isolatedHelp", "budget", "encoding")
            },
            ensure_ascii=False,
            indent=2,
        )
    )
