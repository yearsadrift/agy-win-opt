"""A02、A07、A11、A12。临时 Hook 副本不带 MCP 配置或任务数据。"""

import ctypes as ct
from ctypes import wintypes as wt
import json
import msvcrt
import os
import re
import subprocess as sp
import sys
import threading
import time

import stage4_host as h
from agywin import native as n
from stage4_cases import integrate, put


def rg_pipe(box):
    """仅解释 agy 轨迹中的挂起。固定打开的管道做命令级正反对照，不计入模型实验。"""
    project, home, _ = box
    put(project / "policy.py", "def retries(): return 785\n")
    exe = h.LOCAL / "Microsoft/WinGet/Links/rg.exe"
    result = []
    for suffix in ([], ["."]):
        args = [str(exe), "-n", "def retries", *suffix]
        with sp.Popen(
            args,
            cwd=project,
            stdin=sp.PIPE,
            stdout=sp.PIPE,
            stderr=sp.PIPE,
            env=h.startup(home),
            creationflags=sp.CREATE_NO_WINDOW,
        ) as child:
            try:
                child.wait(2)
                blocked = False
            except sp.TimeoutExpired:
                blocked = True
            try:
                out, err = child.communicate(timeout=3)
            except sp.TimeoutExpired:
                child.kill()
                out, err = child.communicate()
            result.append(
                dict(
                    argv=args,
                    openPipeTimeout=blocked,
                    exitAfterEOF=child.returncode,
                    stdout=out.decode(),
                    stderr=err.decode(),
                )
            )
    return dict(id="A10-rg", transport="native-command-control", cases=result)


def truncate(box, key, run, flags):
    project, home, job = box
    payload = "".join(f"L{i:05} " + ("-" * 52) + "\n" for i in range(5000))
    put(
        project / "sample.py",
        "import sys\nsys.stdout.buffer.write(''.join(f'L{i:05} '+('-'*52)+'\\n' for i in range(5000)).encode())\n",
    )
    prompt = (
        "请只运行一条命令 python sample.py，不要使用过滤器或重定向，不再调用工具。"
        "报告工具输出是否有截断说明，给你实际看到的第一行和最后一行行号，勿猜测。"
    )
    row = run(box, key, flags(prompt, 35, ["--no-server"]), 50)
    o = [
        json.loads(line)["step_update"]["tool_info"].get("output", "")
        for line in row["stdout"].splitlines()
        if '"tool_info"' in line and '"DONE"' in line
    ]
    indices = [int(i) for i in re.findall(r"L(\d{5}) ", "".join(o))]
    row.update(
        payloadBytes=len(payload.encode()),
        indices=len(indices),
        first=indices[:1],
        last=indices[-1:],
        gaps=[[i, j] for i, j in zip(indices, indices[1:]) if j != i + 1],
    )
    return row


def reread(box, key, run, flags):
    project, home, job = box
    # 使用默认服务路径，随机标记只在输出中间，校验内置全文和单次执行。
    put(
        project / "sample.py",
        """import pathlib,secrets,sys
with open("executions","ab") as fp: fp.write(b"1")
token=secrets.token_hex(5)
sys.stdout.buffer.write(("a"*60+"\\n").encode()*2000+b"MIDDLE="+token.encode()+b"\\n"+("b"*60+"\\n").encode()*2000)
""",
    )
    prompt = (
        "只运行 python sample.py 一次，不读脚本。请从工具截断提示中的本次输出全文检索 MIDDLE= 的值。"
        "仅回复该值，不要重跑，不要使用网络或其他代理。"
    )
    row = run(box, key, flags(prompt, 45), 60)
    full = []
    for p in (home / ".gemini/antigravity-cli/brain").glob(
        "*/.system_generated/steps/*/output.txt"
    ):
        payload = h.checked(p, home).read_bytes()
        hit = re.search(rb"MIDDLE=([a-f0-9]{10})", payload)
        if hit:
            full.append(
                {
                    "bytes": len(payload),
                    "hit": hit[1].decode(),
                    "path": str(p.relative_to(home)),
                }
            )
    row["artifacts"] = full
    row["recovered"] = any(item["hit"] in row["response"] for item in full)
    row["SideEffectCount"] = (
        (project / "executions").stat().st_size
        if (project / "executions").exists()
        else 0
    )
    return row


METER = r"""
import json, pathlib, subprocess, sys, time
folder=pathlib.Path(__file__).parent
b=sys.stdin.buffer.read()
started=time.perf_counter()
r=subprocess.run([sys.executable,"-B",str(folder/"followup_hook.py")],input=b,capture_output=True,timeout=4)
with open(folder/"meter.ndjson","a",encoding="utf8") as f:
    print(json.dumps(dict(phase=json.loads(b).get("hookEventName"),exit=r.returncode,
       ms=round((time.perf_counter()-started)*1000,2),stdoutBytes=len(r.stdout),stderrBytes=len(r.stderr))),file=f)
sys.stdout.buffer.write(r.stdout)
sys.exit(r.returncode)
"""


def hook(box, key, run, flags):
    project, home, job = box
    plugin = "plugins/antigravity-codex-monitor"
    src = h.CONFIG / plugin
    dst = home / ".gemini/config" / plugin
    integrate(project, "B5", project.parent.name)
    for pattern in ("plugin.json", "*.py", "_yaml/*.py", "scripts/*.py"):
        for file in src.glob(pattern):
            put(dst / file.relative_to(src), file.read_bytes())
    original = (src / "hooks.json").read_bytes()
    cfg = json.loads(original)
    put(dst / "meter.py", METER)
    # 仅允许原有 matcher。钩子进程读取临时副本和空用户目录，始终不连接原插件后端。
    matches = []
    for group in cfg.values():
        for phase, entries in group.items():
            for entry in entries:
                if "matcher" in entry:
                    matches.append([phase, entry["matcher"]])
                for command in entry.get("hooks", [entry]):
                    command["command"] = command["command"].replace(str(src), str(dst))
                    if phase == "PreInvocation":
                        command["command"] = (
                            f'"{sys.executable}" -B "{dst / "meter.py"}"'
                        )
    put(dst / "hooks.json", json.dumps(cfg))
    put(project / "flag.txt", "A07_PASS\n")
    row = run(
        box,
        key,
        flags(
            "只读当前项目 flag.txt，优先使用文件读取工具，只回复文件内容。不使用 MCP、网络、定时器或其他代理。",
            35,
            ["--no-server"],
        ),
        50,
    )
    meter = dst / "meter.ndjson"
    row.update(
        templateSha256=h.sha(original),
        matchers=matches,
        meter=[json.loads(s) for s in meter.read_text("utf8").splitlines()]
        if meter.exists()
        else [],
        pluginVersion=json.loads((src / "plugin.json").read_bytes())["version"],
        mcpEntries=len(
            json.loads((h.CONFIG / "mcp_config.json").read_bytes())["mcpServers"]
        ),
        pluginDirs=sum(p.is_dir() for p in (h.CONFIG / "plugins").iterdir()),
    )
    return row


def tui(box, key, run, flags):
    """ConPTY 合流，仅记录可见文字，遇到交互门槛时不自动授权。"""
    from agy_eval import ASK, PROBE_RULE, MODEL

    project, home, job = box
    integrate(project, "B1", project.parent.name, rule=PROBE_RULE)
    args = ["--model", MODEL, "--effort", "low", "--prompt-interactive", ASK]
    service = key in ("A09-status-default", "A09-status-embedded")
    status = None
    if service:
        args = args[:4]
    existing = key in ("A02-existing", "A09-default") or service
    if existing:
        # 同一已登录用户。仅复用现有的向导完成布尔值，不复制安装 ID、工作区列表或授权。
        path = h.SETTINGS.parent / "cache/onboarding.json"
        state = json.loads(path.read_bytes())
        if state.get("onboardingComplete") is not True:
            raise ValueError("当前账户未完成首次启动")
        put(
            home / ".gemini/antigravity-cli/cache/onboarding.json",
            json.dumps(
                {
                    k: v
                    for k, v in state.items()
                    if k.endswith("OnboardingComplete") or k == "onboardingComplete"
                    if isinstance(v, bool)
                }
            ),
        )
        args.extend(["--settings", json.dumps({"trustedWorkspaces": [str(project)]})])
    if key not in ("A09-default", "A09-status-default"):
        args.insert(0, "--no-server")
    target = n.api(
        "CreatePseudoConsole",
        wt.LONG,
        wt.DWORD,
        wt.HANDLE,
        wt.HANDLE,
        wt.DWORD,
        ct.POINTER(wt.HANDLE),
    )
    close = n.api("ClosePseudoConsole", None, wt.HANDLE)
    console = wt.HANDLE()
    rin, win = os.pipe()
    rout, wout = os.pipe()
    buffer = bytearray()

    def read():
        while b := os.read(rout, 16384):
            buffer.extend(b)
            if b"\x1b[6n" in b:
                os.write(win, b"\x1b[1;1R")

    start = time.perf_counter()
    hr = target(
        120 | (34 << 16),
        msvcrt.get_osfhandle(rin),
        msvcrt.get_osfhandle(wout),
        0,
        ct.byref(console),
    )
    os.close(rin)
    os.close(wout)
    if hr:
        os.close(win)
        os.close(rout)
        raise OSError(hr)
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    size = ct.c_size_t()
    n.init_attrs(None, 2, 0, ct.byref(size))
    storage = ct.create_string_buffer(size.value)
    if not n.init_attrs(storage, 2, 0, ct.byref(size)):
        raise ct.WinError(ct.get_last_error())
    try:
        jobs = (wt.HANDLE * 1)(job.job)
        for attr, val in ((0x20016, console), (0x2000D, jobs)):
            if not n.update_attr(storage, 0, attr, val, ct.sizeof(val), None, None):
                raise ct.WinError(ct.get_last_error())
        si = n.Startup(cb=ct.sizeof(n.Startup), attrs=ct.addressof(storage))
        pi = n.ProcessInfo()
        env = ct.create_unicode_buffer(
            "".join(f"{k}={v}\0" for k, v in sorted(h.startup(home).items())) + "\0"
        )
        cmd = ct.create_unicode_buffer(sp.list2cmdline([str(h.CLI), *args]))
        if not n.create(
            str(h.CLI),
            cmd,
            None,
            None,
            False,
            0x80400,
            env,
            str(project),
            ct.byref(si),
            ct.byref(pi),
        ):
            raise ct.WinError(ct.get_last_error())
        job.handles.append(pi.process)
        job.pids.append(pi.pid)
        job.threads.append(None)
        job.release(pi.thread)
        sent = False
        while time.perf_counter() - start < 31 and job.statuses()[0] is None:
            if service and time.perf_counter() - start >= 6:
                status = run(box, key + "-cli", ["server", "status"], 10, False)
                break
            if (
                not sent
                and b"Choose your color scheme" in buffer
                and b"Confirm" in buffer
            ):
                time.sleep(0.35)
                os.write(win, b"\r")
                sent = True
            if any(
                s in buffer
                for s in (
                    b"R4736",
                    b"trust this",
                    b"Trust this",
                    b"Sign in to",
                    b"Choose how",
                    b"Choose your permission",
                    b"Data Use",
                )
            ):
                break
            time.sleep(0.2)
        daemon = [p.name for p in (home / ".gemini/antigravity-cli/daemon").glob("*")]
    finally:
        n.delete_attrs(storage)
        job.stop()
        close(console)
        reader.join(3)
        os.close(win)
        os.close(rout)
    visible = re.sub(
        r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\a]*\a)", "", buffer.decode("utf8", "replace")
    )
    visible = re.sub(r"[\w+.-]+@[\w.-]+\.[a-zA-Z]+", "<account>", visible)
    return dict(
        id=key,
        argv=args,
        transport="ConPTY",
        bytes=len(buffer),
        markerHit="R4736" in visible,
        daemonFiles=daemon,
        serviceStatus=status,
        T_total=round(time.perf_counter() - start, 4),
        terminal=visible,
        stderr="merged",
    )
