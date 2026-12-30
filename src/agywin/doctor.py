"""Doctor 只读宿主固定白名单与本项目，不启动 agy，不扫描用户工作树。"""

import json
import os
import re
import subprocess as sp
import sys
from typing import Any
from pathlib import Path
import winreg

from .common import (
    ROOT,
    INSTALLED,
    area,
    LOCAL,
    TOOLS,
    ToolPaths,
    checked,
    lexical,
    local,
    open_file,
    stat_or_none,
)
from . import bindings
from .audit import audit
from .managed_io import read_file, require, lease
from .targets import LAUNCHER, render_launcher
from .manage import Sandbox, State, fingerprint, inventory

LM, CU = winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER
MACHINE = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
VARS = [
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "PYTHONUTF8",
    "PYTHONIOENCODING",
    "PYTHONLEGACYWINDOWSSTDIO",
    "NO_COLOR",
    "TERM",
    "PAGER",
    "GIT_PAGER",
]
CLI = LOCAL / "agy/bin/agy.exe"
APP = LOCAL / "Programs/Antigravity/Antigravity.exe"
FLAGS = [
    "--help",
    "--version",
    "--print",
    "--input-format",
    "--output-format",
    "--json-schema",
    "--settings",
    "--no-server",
    "--print-timeout",
    "--disable-slash-commands",
]


def reg(hive, key, name):
    try:
        with winreg.OpenKey(hive, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except FileNotFoundError:
        return None


def clean():
    # 严格白名单。不传递父进程注入的语言、颜色、分页器。
    env = {
        k: os.environ[k]
        for k in (
            "SYSTEMROOT",
            "WINDIR",
            "USERPROFILE",
            "APPDATA",
            "SYSTEMDRIVE",
            "USERNAME",
            "COMSPEC",
            "HOMEDRIVE",
            "HOMEPATH",
            "PROGRAMFILES",
            "PROGRAMDATA",
            "TEMP",
            "TMP",
            "LOCALAPPDATA",
        )
        if k in os.environ
    }
    for h, key in ((LM, MACHINE), (CU, "Environment")):
        for var in VARS + ["PATHEXT"]:
            val = reg(h, key, var)
            if val is not None:
                env[var] = os.path.expandvars(val)
    env["PATH"] = os.path.expandvars(
        ";".join(
            reg(h, key, "Path") or "" for h, key in [(LM, MACHINE), (CU, "Environment")]
        )
    )
    return env


def safe_vars(get):
    return {
        k: (v if v is None or re.fullmatch(r"[-a-zA-Z0-9_.:]{0,32}", v) else "<已设置>")
        for k in VARS
        if (v := get(k)) is not None
    }


TIMEOUT = 12
JSON_LIMIT = 2 * 1024 * 1024
CORE = bindings.CORE


def safe_json(path):
    path = checked(path, path.parent)
    s = stat_or_none(path)
    if s is None:
        return {}
    if s.st_size > JSON_LIMIT:
        raise ValueError("配置超过大小上限 " + path.name)
    with open_file(path, base=path.parent) as f:
        raw = f.read(JSON_LIMIT + 1)
    if len(raw) > JSON_LIMIT:
        raise ValueError("配置超过大小上限 " + path.name)
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError("配置根须为对象 " + path.name)
    return obj


def run(argv, env, flags=0, *, expected=0):
    try:
        row = capture(argv, env, flags)
        status = "PASS" if row["exit"] == expected else "FAIL"
        return dict(row, status=status, timeoutSec=TIMEOUT)
    except sp.TimeoutExpired:
        return dict(status="UNKNOWN", error="Timeout", timeoutSec=TIMEOUT)
    except (OSError, sp.SubprocessError, ValueError) as exc:
        return dict(status="UNKNOWN", error=type(exc).__name__, timeoutSec=TIMEOUT)


def capture(argv, env, flags):
    proc = sp.run(
        argv,
        env=env,
        cwd=ROOT,
        creationflags=flags,
        input=b"",
        stdout=sp.PIPE,
        stderr=sp.PIPE,
        timeout=TIMEOUT,
    )
    return {
        "exit": proc.returncode,
        "out": proc.stdout.decode("ascii", "backslashreplace").strip(),
        "stderrBytes": len(proc.stderr),
    }


def probes(env):
    code = (
        "import sys,locale;print(sys.flags.utf8_mode,locale.getencoding(),"
        "sys.stdin.encoding,sys.stdout.encoding,sys.stderr.encoding);"
        "print('\\u4e2d\\u6587\\U0001f600')"
    )
    ps = [str(TOOLS["pwsh"]), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command"]
    fields = (
        "[Console]::InputEncoding.CodePage;[Console]::OutputEncoding.CodePage;"
        "$OutputEncoding.CodePage;$PSNativeCommandArgumentPassing;"
        "[Console]::Write('中文😀');exit 17"
    )
    py = [sys.executable, "-B", "-S"]
    src = (
        "import os,json;print(json.dumps({k:os.getenv(k) for k in "
        + repr(VARS)
        + " if os.getenv(k) is not None},ensure_ascii=True))"
    )
    actual = run(py + ["-I", "-c", src], env)
    if actual["status"] == "PASS":
        try:
            actual["variables"] = safe_vars(json.loads(actual["out"]).get)
        except ValueError, TypeError, AttributeError:
            actual.update(status="UNKNOWN", error="InvalidOutput")
    actual.pop("out", None)
    result = {"cleanChild": actual}
    try:
        node = TOOLS["node"]
    except bindings.ToolError:
        install = reg(LM, r"SOFTWARE\Node.js", "InstallPath")
        node = checked("node.exe", Path(install)) if install else None
    for label, mode in [
        ("pipe", 0),
        ("noWindow", sp.CREATE_NO_WINDOW),
        ("detached", sp.DETACHED_PROCESS),
    ]:
        result[label] = {
            "pwsh": run(ps + [fields], env, mode, expected=17),
            "python": run(py + ["-c", code], env, mode),
            "isolatedUtf8": run(py + ["-I", "-X", "utf8", "-c", code], env, mode),
            "node": run(
                [str(node), "-e", "process.stdout.write('中文😀')"], env, mode
            ) if node else dict(status="UNKNOWN", error="MISSING_OPTIONAL"),
            "git": run(
                [
                    str(TOOLS["git"]),
                    "-c",
                    "test.msg=中文😀",
                    "config",
                    "--get",
                    "test.msg",
                ],
                env,
                mode,
            ),
        }
    result["appVersion"] = run(
        ps
        + [
            "(Get-Item -LiteralPath '"
            + str(APP).replace("'", "''")
            + "').VersionInfo.FileVersion"
        ],
        env,
    )
    return result


def agy_surface(quick):
    """仅报告两个固定程序路径，不读取用户配置或历史日志。"""
    return {"appPresent": APP.is_file(), "cliPresent": CLI.is_file()}


def resolution(path):
    # 只检查已知可执行目录，拒绝当前目录与网络路径。
    candidates: dict[str, list] = {}
    names = list(TOOLS) + [
        "agy",
        "python3",
        "pip",
        "npm",
        "npx",
        "wsl",
        "cl",
        "go",
        "cargo",
    ]
    for i, item in enumerate((path or "").split(";")):
        try:
            d = lexical(item)
            local(d)
            checked(d, d)
        except ValueError, OSError:
            continue
        for name in names:
            for ext in (
                [".ps1", ".exe", ".bat", ".cmd"] if name in ("npm", "npx") else [".exe"]
            ):
                p = d / (name + ext)
                if p.is_file():
                    candidates.setdefault(name, []).append([i, str(p)])
    return candidates


def capabilities(env):
    """固定参数的离线版本检查；不执行应用别名、项目脚本或包下载。"""
    probes = {
        "python": ["-I", "-B", "-S", "--version"],
        "pwsh": ["-NoProfile", "--version"],
        "dotnet": ["--list-sdks"],
        "7z": ["i"],
        "cmd": ["/d", "/c", "ver"],
        "curl": ["-q", "--version"],
    }
    results = {}
    for name, exe in TOOLS.items():
        if name == "robocopy" or not exe.is_file():
            continue
        record = run(
            [str(exe), *probes.get(name, ["--version"])], env, sp.CREATE_NO_WINDOW
        )
        record["versionOrSdkList"] = record.pop("out", "").splitlines()[:1]
        results[name] = record
    return results


def check_binding(root, release):
    key, tools = bindings.load(root, release)
    control = bindings.control_root(root)
    if stat_or_none(checked("pending.json", control)):
        raise ValueError("TRANSACTION_PENDING")
    _, raw = read_file(control / "ownership.json", control)
    owner = json.loads(raw)
    launcher = require(root / LAUNCHER, owner["identities"][LAUNCHER], root)
    template = root / "releases" / release / "src/agywin/d.ps1"
    if launcher != render_launcher(read_file(template, root)[1], root, control):
        raise ValueError("d.ps1 漂移")
    for name, row in tools.items():
        with bindings.verified(name, row):
            pass
    return dict(bindingId=key, launcher=str(root / LAUNCHER), verifiedTools=sorted(tools),
                missingOptional=sorted(bindings.TOOLS.keys() - tools.keys()))


def managed_doctor(box, quick):
    """宿主管理只读授权的两个根。完整模式再重算活动发行指纹。"""
    state = box.diagnose()
    checked("runs", box.host)
    report = dict(
        status="PASS" if state in (State.EMPTY, State.ACTIVE) else "FAIL",
        state=state,
        mode="managed-quick" if quick else "managed",
        activeProbes={"enabled": False},
        roots=dict(release=str(box.host), integration=str(box.integration)),
        budget=audit(),
        integrity=dict(sourceSha256=fingerprint(inventory())),
    )
    if state == State.ACTIVE:
        owner = box.ownership()
        release = owner["release"]
        report["integrity"]["release"] = release
        if "binding" in owner:
            try:
                report["integrity"].update(check_binding(box.host, release))
            except (ValueError, KeyError, OSError, TypeError) as exc:
                report.update(status="FAIL", message=str(exc))
        if not quick:
            actual = fingerprint(inventory(checked("releases/" + release, box.host)))
            report["integrity"]["installedSha256"] = actual
            if actual != release:
                report["status"] = "FAIL"
    return report


def doctor(quick=False, sandbox=None):
    try:
        if sandbox is not None:
            box = Sandbox(sandbox)
            checked("runs", box.base)
            try:
                state = box.verify()
                integrity = dict(sandbox="verified" if state else "empty",
                                 sourceSha256=fingerprint(inventory()))
                if state and "binding" in state:
                    integrity.update(check_binding(box.host, state["release"]))
                if state and not quick:
                    release = state["release"]
                    actual = fingerprint(inventory(checked("releases/" + release, box.host)))
                    if actual != release:
                        raise ValueError("沙箱发行指纹漂移")
                    integrity["installedSha256"] = actual
                return dict(status="PASS", mode="sandbox", budget=audit(),
                            activeProbes={"enabled": False}, integrity=integrity)
            except (ValueError, KeyError, OSError) as exc:
                return dict(status="FAIL", integrity=dict(error=str(exc)))
        if INSTALLED:
            # 独立入口不依赖源码树、管理脚本、宿主配置或当前项目内的策略。
            try:
                with lease(bindings.STATE_ROOT):
                    integrity = check_binding(bindings.STATE_ROOT, ROOT.name)
                    actual = fingerprint(inventory())
            except (ValueError, KeyError, OSError, TypeError) as exc:
                return dict(status="FAIL", mode="installed", message=str(exc))
            storage = area(sandbox)
            checked("runs", storage)
            return dict(
                status="PASS" if actual == ROOT.name else "FAIL",
                mode="installed",
                activeProbes={"enabled": False},
                budget=audit(),
                integrity=dict(installedSha256=actual, installRoot=str(ROOT),
                               stateRoot=str(storage), **integrity),
            )
        return report_host(quick)
    except (OSError, TypeError, ValueError, KeyError) as exc:
        return dict(status="UNKNOWN", error=type(exc).__name__, message=str(exc))


def report_host(quick):
    # 仅统计本项目声明的工具路径。保留旧查询字段，零表示未扫描。
    report: dict[str, Any] = {
        "status": "PASS",
        "mode": "static",
        "activeProbes": {"enabled": False},
        "environment": {"checked": False, "pathCounts": [0, 0, 0, 0]},
        "warnings": [],
        "missingCore": [],
        "missingOptional": [],
        "unknown": [],
        "tools": {},
    }
    for name, path in TOOLS.items():
        try:
            present = path.stat().st_size > 0 and path.is_file()
        except FileNotFoundError:
            present = False
        except OSError:
            report["unknown"].append(name)
            present = None
        report["tools"][name] = dict(
            path=str(path), available=present, core=name in CORE
        )
        if present is False:
            report["missingCore" if name in CORE else "missingOptional"].append(name)
    if isinstance(TOOLS, ToolPaths):
        for name in bindings.TOOLS.keys() - report["tools"].keys():
            report["tools"][name] = dict(path=None, available=False, core=name in CORE)
            report["missingCore" if name in CORE else "missingOptional"].append(name)
    for name, action in (
        ("antigravity", lambda: agy_surface(quick)),
        ("budget", audit),
        (
            "integrity",
            lambda: {
                "sourceSha256": fingerprint(inventory()),
                "sandbox": "not_selected",
            },
        ),
    ):
        try:
            report[name] = action()
        except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
            report[name] = {"error": str(exc)}
            if name == "antigravity":
                report["unknown"].append(name)
            else:
                report["status"] = "FAIL"
    for label, path in (("Antigravity App", APP), ("agy CLI", CLI)):
        try:
            if not path.stat().st_size or not path.is_file():
                report["missingCore"].append(label)
        except FileNotFoundError:
            report["missingCore"].append(label)
        except OSError:
            report["unknown"].append(label)
    if report["missingOptional"]:
        report["warnings"].append("部分可选工具不可用")
    if report["missingCore"]:
        report["status"] = "FAIL"
    elif report["status"] == "PASS":
        if report["unknown"]:
            report["status"] = "UNKNOWN"
        elif report["warnings"]:
            report["status"] = "WARN"
    return report
