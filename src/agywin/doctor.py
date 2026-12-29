"""Doctor 只读宿主固定白名单与本项目，不启动 agy，不扫描用户工作树。"""

import ctypes
import json
import mmap
import os
from pathlib import Path
import platform
import re
import subprocess as sp
import sys
from typing import Any
import winreg

from .common import (
    ROOT,
    INSTALLED,
    area,
    LOCAL,
    TOOLS,
    checked,
    digest,
    lexical,
    local,
    open_file,
    stat_or_none,
)
from .audit import audit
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
CORE = {"python", "pwsh", "cmd", "git", "node", "rg"}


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
                [str(TOOLS["node"]), "-e", "process.stdout.write('中文😀')"], env, mode
            ),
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
    g = Path.home() / ".gemini"
    cfg, cli = g / "config", g / "antigravity-cli"

    settings = safe_json(cfg / "config.json").get("userSettings", {})

    def entries(p):
        if stat_or_none(checked(p, g)) is not None:
            yield from p.iterdir()

    def dirs(p):
        return sum(
            1
            for d in entries(p)
            if not d.is_junction() and not d.is_symlink() and d.is_dir()
        )

    out = {
        "appPresent": APP.is_file(),
        "cliPresent": CLI.is_file(),
        "rules": sum(1 for d in entries(cfg / "rules") if d.suffix.lower() == ".md"),
        "skills": dirs(cfg / "skills"),
        "plugins": dirs(cfg / "plugins"),
        "cliSkills": dirs(cli / "skills"),
        "sharedHooks": len(safe_json(cfg / "hooks.json")),
        "mcpServers": len(safe_json(cfg / "mcp_config.json").get("mcpServers", {})),
        "app": {
            k: settings.get(k)
            for k in (
                "permissionPreset",
                "enableTerminalSandbox",
                "nonWorkspaceFileAccessPolicy",
                "autoExecutionPolicy",
            )
        },
        "cliPermission": safe_json(cli / "settings.json").get("toolPermission"),
    }
    if not quick and CLI.is_file():
        out["cliSha256"] = digest(CLI, CLI.parent)
        with (
            open_file(CLI, base=CLI.parent) as f,
            mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as b,
        ):
            out["binaryMarkersOnly"] = [s for s in FLAGS if b.find(s.encode()) >= 0]
        logs = sorted(
            (p for p in entries(cli / "log") if p.match("cli-*.log")), reverse=True
        )[:10]
        evidence = set()
        for path in logs:
            if not path.is_symlink():
                with open_file(path, base=cli) as file:
                    evidence.update(
                        re.findall(
                            rb"Language server version: [\d.]+|loaded \d+ named hooks from \d+ hooks\.json",
                            file.read(512 * 1024),
                        )
                    )
        out["historicalEvidence"] = sorted(line.decode() for line in evidence)
    return out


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
        release = box.ownership()["release"]
        report["integrity"]["release"] = release
        if not quick:
            actual = fingerprint(inventory(checked("releases/" + release, box.host)))
            report["integrity"]["installedSha256"] = actual
            if actual != release:
                report["status"] = "FAIL"
    return report


def doctor(quick=False, sandbox=None):
    try:
        if INSTALLED:
            # 独立入口不依赖源码树、管理脚本、宿主配置或当前项目内的策略。
            actual = fingerprint(inventory())
            storage = area(sandbox)
            checked("runs", storage)
            return dict(
                status="PASS" if actual == ROOT.name else "FAIL",
                mode="installed",
                activeProbes={"enabled": False},
                budget=audit(),
                integrity=dict(installedSha256=actual, installRoot=str(ROOT),
                               stateRoot=str(storage)),
            )
        return report_host(quick, sandbox)
    except (OSError, TypeError, ValueError, KeyError) as exc:
        return dict(status="UNKNOWN", error=type(exc).__name__, message=str(exc))


def report_host(quick, sandbox):
    if sandbox and quick:
        # 沙箱验收只读模拟部署和安装清单，不探测宿主。
        try:
            return dict(
                status="PASS",
                mode="static",
                budget=audit(),
                integrity=dict(
                    sourceSha256=fingerprint(inventory()),
                    sandbox="verified" if Sandbox(sandbox).verify() else "empty",
                ),
            )
        except (ValueError, KeyError, OSError) as exc:
            return dict(status="FAIL", integrity=dict(error=str(exc)))
    k = ctypes.windll.kernel32
    env = clean()
    nls = r"SYSTEM\CurrentControlSet\Control\Nls\CodePage"
    host = {
        "os": platform.version(),
        "machine": platform.machine(),
        "cpus": os.cpu_count(),
        "python": platform.python_version(),
        "ACP": reg(LM, nls, "ACP"),
        "OEMCP": reg(LM, nls, "OEMCP"),
        "win32ACP": k.GetACP(),
        "console": [k.GetConsoleCP(), k.GetConsoleOutputCP()],
        "longPaths": reg(
            LM, r"SYSTEM\CurrentControlSet\Control\FileSystem", "LongPathsEnabled"
        ),
        "locale": reg(CU, r"Control Panel\International", "LocaleName"),
    }
    layers = {
        "machine": safe_vars(lambda n: reg(LM, MACHINE, n)),
        "user": safe_vars(lambda n: reg(CU, "Environment", n)),
        "inherited": safe_vars(os.environ.get),
        "cleanSpec": safe_vars(env.get),
        "pathCounts": [
            len(p.split(";")) if p else 0
            for p in (
                reg(LM, MACHINE, "Path"),
                reg(CU, "Environment", "Path"),
                os.environ.get("PATH", ""),
                env["PATH"],
            )
        ],
    }
    report: dict[str, Any] = {
        "status": "PASS",
        "mode": "static" if quick else "static+active",
        "activeProbes": {"enabled": not quick, "timeoutSec": TIMEOUT},
        "host": host,
        "environment": layers,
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
    for name, action in (
        ("antigravity", lambda: agy_surface(quick)),
        ("budget", audit),
        (
            "integrity",
            lambda: {
                "sourceSha256": fingerprint(inventory()),
                "sandbox": ("verified" if Sandbox(sandbox).verify() else "empty")
                if sandbox
                else "not_selected",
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
    if not quick:
        report["resolution"] = {
            "inherited": resolution(os.environ.get("PATH", "")),
            "clean": resolution(env["PATH"]),
        }
        report["capabilities"] = capabilities(env)
        report["encoding"] = enc = probes(env)
        report["activeProbes"]["groups"] = ["capabilities", "encoding"]
        for tool, record in report["capabilities"].items():
            if record["status"] == "PASS":
                continue
            if tool in CORE:
                if record["status"] == "UNKNOWN":
                    report["unknown"].append(tool)
                else:
                    report["status"] = "FAIL"
            report["warnings"].append("版本探针异常 " + tool)
        for group, rows in enc.items():
            probes_in_group = {group: rows} if "status" in rows else rows
            for tool, record in probes_in_group.items():
                if record["status"] != "PASS":
                    report["warnings"].append(f"编码探针异常 {group}/{tool}")
    if report["missingOptional"]:
        report["warnings"].append("部分可选工具不可用")
    if layers["inherited"] != layers["cleanSpec"]:
        report["warnings"].append("继承环境与持久化设置有差异")
    if report["missingCore"]:
        report["status"] = "FAIL"
    elif report["status"] == "PASS":
        if report["unknown"]:
            report["status"] = "UNKNOWN"
        elif report["warnings"]:
            report["status"] = "WARN"
    return report
