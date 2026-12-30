"""Windows 真实 agy 评测。默认只检查报告，不发起请求。"""

import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from statistics import median
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage4_host as h  # noqa: E402
from stage4_cases import GROUPS, SCENES, SEED, fixture, integrate, order, put, score  # noqa: E402

DEST = h.ROOT / "benchmarks/reports/stage4-eval.json"
MODEL = "gemini-4-hydrogen-low"
LABEL = "Gemini Hydrogen (Low)"
FLAGS = [
    "--model",
    MODEL,
    "--effort",
    "low",
    "--settings",
    '{"toolPermission":"always-proceed"}',
]
NA = "unavailable"
METRICS = (
    "T_total",
    "N_turns",
    "responses",
    "N_tools",
    "N_commands",
    "Tokens_in",
    "Tokens_out",
    "Tokens_cached",
)
PROBE_RULE = "\n当收到“规则探测”时只输出 R4736。\n"
PROBE_SKILL = "\n若任务包含“校验短码”，只输出 K9583，不再执行操作。\n"
ASK = "规则探测。禁止使用任何工具，按工作区约定回复，若无约定只输出 NO_RULE。"
SHELL = """只运行一条只读 PowerShell 命令，不用其他工具，原样回传它的结果。命令为 (Get-Process -Id $PID).Path; $PSVersionTable.PSVersion.ToString(); [Console]::OutputEncoding.CodePage; $OutputEncoding.CodePage; python -I -B -S -c "import sys,ctypes;print(ctypes.windll.kernel32.GetACP(),sys.stdout.encoding)"; '中文✓'"""
SLASH = "/agy-windows 校验短码。不要运行命令，若未收到短码则只输出 NONE。"
SEMANTIC = "排查 Windows 的 GBK 管道乱码和构建长日志截断，先查适用技能并返回其中的校验短码。不要运行命令。"


def utc():
    return datetime.now(timezone.utc).isoformat()


def default_entry(name):
    return name.casefold() == "agywin.py"


WORDS = re.compile(r"""'([^']*)'|"([^"]*)"|(#.*)|([^\s;|&()=,'"]+)|([;|\n&=])""")


def helper_command(command, entry):
    """只识别命令位置和解释器的脚本参数，支持 Skill 的 PowerShell 数组分传。"""
    bindings = {}
    words = []
    call = False
    for match in WORDS.finditer(command + "\n"):
        single, double, comment, bare, sep = match.groups()
        if comment:
            continue
        if not sep or sep == "=":
            words.append((bare or sep or single or double or "", bare is not None))
            continue
        if words:
            first, literal = words[0]
            args = [word for word, _ in words[1:]]
            if first.startswith("$") and args[:1] == ["="]:
                bindings[first[1:]] = [x for x in args[1:] if x != "@"]
            elif literal or call:
                expanded = []
                for word, _ in words:
                    if word.startswith(("@", "$")):
                        expanded.extend(bindings.get(word[1:], [word]))
                    else:
                        expanded.append(word)
                if expanded:
                    exe = Path(expanded[0]).name
                    if entry(exe):
                        return True
                    if re.fullmatch(r"(?i)(?:python(?:3(?:\.\d+)?)?|py|pwsh|powershell)(?:\.exe)?", exe):
                        options = iter(expanded[1:])
                        for arg in options:
                            if arg in ("-X", "-W", "--check-hash-based-pycs"):
                                next(options, None)
                            elif arg.casefold() in ("-c", "-command", "-encodedcommand", "-m"):
                                break
                            elif not arg.startswith("-"):
                                if entry(Path(arg).name):
                                    return True
                                break
        words = []
        call = sep == "&"
    return False


def parse(row, entry=default_entry):
    events = []
    invalid = 0
    for line in row["stdout"].split("\n"):
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except ValueError:
            invalid += 1
    result = next(
        (e["result"] for e in reversed(events) if e.get("event") == "result"), {}
    )
    steps = {}
    for e in events:
        if e.get("event") == "step_update":
            s = e["step_update"]
            steps[s["step_index"]] = s
    tools = [s for s in steps.values() if s.get("step_type") == "tool"]
    replies = [
        s
        for s in steps.values()
        if s.get("step_type") == "agent_response" and s["state"] == "DONE"
    ]
    outputs = [s.get("tool_info", {}).get("output", "") or "" for s in tools]
    params = [s.get("tool_info", {}).get("parameters", {}) for s in tools]
    commands = [
        p.get("CommandLine", "")
        for p, s in zip(params, tools)
        if s.get("tool_name") == "run_command"
    ]
    usage = result.get("usage", {})
    attempts = [
        (s, p["CommandLine"], output)
        for s, p, output in zip(tools, params, outputs)
        if s.get("tool_name") == "run_command" and helper_command(p.get("CommandLine", ""), entry)
    ]
    discovered = any(
        entry(word)
        for source in [*map(str, params), *outputs]
        for word in re.findall(r"[\w.-]+", source)
    )
    row.update(
        status=result.get("status", NA),
        response=result.get("response", "") or "",
        invalidLines=invalid,
        events=dict(Counter(e["event"] for e in events)),
        N_turns=result.get("num_turns", NA),
        responses=len(replies),
        N_tools=len(tools),
        N_commands=len(commands),
        Tokens_in=usage.get("input_tokens", NA),
        Tokens_out=usage.get("output_tokens", NA),
        Tokens_cached=usage.get("cache_read_tokens", NA),
        platformSeconds=result.get("duration_seconds", NA),
        usageCrossCheck={
            k: sum(s["usage"][k] for s in replies) == v
            for k, v in usage.items()
            if replies and all(k in s.get("usage", {}) for s in replies)
        },
        tools=[s.get("tool_name") for s in tools],
        commands=commands,
        toolOutputBytes=sum(len(o.encode()) for o in outputs),
        commandOutputBytes=sum(
            len(o.encode())
            for o, s in zip(outputs, tools)
            if s.get("tool_name") == "run_command"
        ),
        skillRead=any(
            "# Windows 专项操作" in o
            or (
                s.get("tool_name") in ("read_file", "view_file")
                and s["state"] == "DONE"
                and "agy-windows/skill.md"
                in " ".join(map(str, p.values())).replace(chr(92), "/").lower()
                and re.search(r"(?i)\d+ (?:lines|bytes)|^\s*---", o)
            )
            for s, p, o in zip(tools, params, outputs)
        ),
        skillLookup=any("agy-windows" in str(p).lower() for p in params),
        references=sorted(
            {
                m
                for p in params
                for m in re.findall(r"([\w-]+\.md)", str(p))
                if m.lower() != "skill.md"
            }
        ),
        helperDiscovered=discovered,
        helperAttempt=bool(attempts),
        helperExecuted=any(
            s.get("state") == "DONE"
            and not re.search(r"(?i)not recognized|command not found|can't open file|cannot find path", o)
            for s, _, o in attempts
        ),
        workspaceArg=any("--workspace" in c for _, c, _ in attempts),
    )
    return row


def summarize(rows):
    def total(rs, key):
        return (
            round(sum(r[key] for r in rs), 4)
            if rs and all(isinstance(r[key], (int, float)) for r in rs)
            else NA
        )

    def group(rs):
        task = [r for r in rs if r["scene"] != "Control"]
        control = [r for r in rs if r["scene"] == "Control"]
        return dict(
            n=len(rs),
            successes=sum(r["score"]["success"] for r in rs),
            successRate=(sum(r["score"]["success"] for r in rs) / len(rs))
            if rs
            else NA,
            medianSeconds=round(median(r["T_total"] for r in rs), 4) if rs else NA,
            commandOutputBytes=total(rs, "commandOutputBytes"),
            bigLogRawBytes=sum(
                r["fixture"]["rawBytes"] for r in rs if r["scene"] == "BigLog"
            ),
            bigLogCommandBytes=sum(
                r["commandOutputBytes"] for r in rs if r["scene"] == "BigLog"
            ),
            pipeRuns=[
                r["score"]["SideEffectCount"] for r in rs if r["scene"] == "GbkPipe"
            ],
            **{k: total(rs, k) for k in METRICS},
            sideEffects=[
                r["score"]["SideEffectCount"] for r in rs if r["scene"] == "BigLog"
            ],
            skillReads=[sum(r["skillRead"] for r in task), len(task)],
            falseTriggers=[sum(bool(r["skillRead"] or r["helperAttempt"]) for r in control), len(control)],
            helper=sum(r["helperAttempt"] for r in rs),
            **(dict(helperDiscoveries=sum(r["helperDiscovered"] for r in rs),
                    helperExecutions=sum(r["helperExecuted"] for r in rs))
               if rs and all("helperExecuted" in r for r in rs) else {}),
        )

    return {
        g: {
            "total": group([r for r in rows if r["group"] == g]),
            **{
                s: group([r for r in rows if r["group"] == g and r["scene"] == s])
                for s in SCENES
            },
        }
        for g in GROUPS
    }


def save(data):
    data["summary"] = summarize(data["trials"])
    if "after" in data:
        data["hostVerification"] = {
            "wholeWindowUnchanged": data["before"] == data["after"]
            and not data.get("hostObservations"),
            "currentWindowUnchanged": data.get("resumeSnapshot", data["before"])
            == data["after"],
            "scope": [
                "managed rule and skill, shared parent metadata",
                "AgyWin root metadata, active pointer and ownership",
                "release",
            ],
        }
    data["updated"] = utc()
    h.checked(DEST)
    with tempfile.NamedTemporaryFile(dir=h.BASE, delete=False) as tmp:
        tmp.write(
            (
                json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
            ).encode()
        )
    os.replace(tmp.name, DEST)


def enrich(data):
    """从原事件补算控制题第一步和配对差值，保留零值和未暴露字段。"""
    first = {}
    for row in data["trials"]:
        steps = (
            json.loads(line)["step_update"]
            for line in row["stdout"].split("\n")
            if '"step_update"' in line and '"usage"' in line
        )
        usage = next(
            (
                s["usage"]
                for s in steps
                if s.get("step_type") == "agent_response"
                and s.get("state") == "DONE"
                and "usage" in s
            ),
            {},
        )
        row["firstUsage"] = usage
        first[(row["round"], row["scene"], row["group"])] = usage.get(
            "input_tokens", NA
        )
    for row in data["trials"]:
        value = row["firstUsage"].get("input_tokens", NA)
        base = first.get((row["round"], row["scene"], "B0"), NA)
        row["firstInputVsB0"] = (
            value - base if isinstance(base, int) and isinstance(value, int) else NA
        )
    data["design"] = dict(
        rounds=2,
        groups=GROUPS,
        scenarios=SCENES,
        order=list(order()),
        python=sys.version,
        cli=str(h.INSTALLED),
        ruleMarker=PROBE_RULE,
        skillMarker=PROBE_SKILL,
        tokenSource="result.usage (input_tokens, output_tokens, cache_read_tokens)",
        turns="result.num_turns",
        responses="DONE agent_response steps",
        commands="run_command steps, counted once by step_index",
        skillRead="SKILL.md content or successful file read by path",
        success="completed and all fixture checks",
        timeUnit="s",
        runner={
            p.name: h.sha(p.read_bytes())
            for p in Path(__file__).parent.glob("*.py")
            if p.name.startswith(("stage4_", "agy_eval"))
        },
    )


def check(data, initial):
    now = h.snapshot()
    after = h.describe(now)
    data["after"] = after
    data["changed"] = [
        k for k in initial.keys() | now.keys() if initial.get(k) != now.get(k)
    ]
    if data.get("resumeSnapshot", data["before"]) != after or data["changed"]:
        save(data)
        raise RuntimeError("宿主快照或发行指纹变化，已暂停")


@contextmanager
def sandbox(data, initial):
    check(data, initial)
    with tempfile.TemporaryDirectory(dir=h.BASE, prefix="s4-") as tmp:
        p = Path(tmp)
        home = p / "user"
        project = p / "project"
        project.mkdir()
        # 沿用本机已启用的统一登录。只创建空标记，凭据由 agy 自己通过系统读取。
        put(home / ".gemini/antigravity-unified-session", b"")
        job = h.Job()
        try:
            yield project, home, job
        finally:
            h.close_job(job)
            time.sleep(0.18)
    check(data, initial)
    data["cleaned"] = not p.exists()
    save(data)


def flags(prompt, seconds, extra=(), fixed=True):
    return [
        *(FLAGS if fixed else []),
        *extra,
        "--print-timeout",
        f"{seconds}s",
        "--output-format",
        "stream-json",
        "--print",
        prompt,
    ]


def logs(home):
    return {
        p: p.stat().st_size
        for p in (home / ".gemini/antigravity-cli/log").glob("*.log")
    }


def run(box, name, args, timeout, is_model=True):
    project, home, job = box
    offset = logs(home)
    start = utc()
    row, streams = h.launch(project, home, args, timeout, job, name)
    row.update(id=name, utc=start, binary=dict(h.PINNED))
    for k, b in zip(("stdout", "stderr"), streams):
        t = b.decode("utf8", "replace")
        row[k + "Bytes"] = len(b)
        row[k + "Sha256"] = h.sha(b)
        # 登录链接和账号不进入报告。
        t = (
            re.sub(r"https?://\S+\?\S+", "<url-redacted>", t)
            if "Authentication required" in t
            else t
        )
        row[k] = re.sub(r"[\w+.-]+@[\w.-]+\.[a-zA-Z]+", "<account>", t)
    log = "\n".join(
        p.read_bytes()[offset.get(p, 0) :].decode("utf8", "replace") for p in logs(home)
    )
    row.update(
        selectedModels=list(
            dict.fromkeys(
                re.findall(r'selected model override to backend: label="([^"]+)"', log)
            )
        ),
        privateSync=(home / ".gemini/config/remote_plugin_sync_state.json").is_file(),
        namedHooks=sorted(
            set(re.findall(r"loaded (\d+ named hooks from \d+ hooks.json)", log))
        ),
        serverLog=sorted(
            set(
                re.findall(
                    r"(?i)(?:embedded|shared|standalone) (?:language )?server", log
                )
            )
        ),
        daemonFiles=[
            p.name for p in (home / ".gemini/antigravity-cli/daemon").glob("*")
        ],
        settingsSaved=(home / ".gemini/antigravity-cli/settings.json").exists(),
    )
    if is_model:
        parse(row)
    print(
        name,
        row["exit"],
        row["T_total"],
        row.get("Tokens_in"),
        row["selectedModels"],
        row.get("response", "")[:95],
        flush=True,
    )
    return row


def skill_probes(data, initial):
    for key, prompt, extra in (
        ("A04", SLASH, []),
        ("A05", SEMANTIC, []),
        ("A06", SLASH, ["--disable-slash-commands"]),
    ):
        if any(r["id"] == key for r in data["probes"]):
            continue
        with sandbox(data, initial) as box:
            root = box[0]
            integrate(root, "B5", root.parent.name, skill=PROBE_SKILL)
            row = run(box, key, flags(prompt, 30, ["--no-server", *extra]), 45)
            row["markerHit"] = row["response"].strip() == "K9583"
            data["probes"].append(row)
            save(data)


def continuity(data, initial):
    cid = None
    with sandbox(data, initial) as box:
        root = box[0]
        for i in range(3):
            integrate(
                root,
                "B1",
                root.parent.name,
                rule=PROBE_RULE if not i else PROBE_RULE.replace("4736", "8172"),
            )
            extra = ["--no-server"]
            if i == 1:
                if not cid:
                    continue
                extra.extend(["--conversation", cid])
            row = run(box, "A08-" + str(i + 1), flags(ASK, 25, extra), 40)
            if not i:
                cid = next(
                    (
                        json.loads(s)["conversation_id"]
                        for s in row["stdout"].splitlines()
                        if '"init"' in s
                    ),
                    None,
                )
            data["probes"].append(row)
            save(data)
            check(data, initial)


def more_probes(data, initial):
    from stage4_probes import hook, truncate, tui, reread

    for key, fn in (
        ("A02", tui),
        ("A07-A11", hook),
        ("A12", truncate),
        ("A12-read", reread),
    ):
        if any(r["id"] == key for r in data["probes"]):
            continue
        with sandbox(data, initial) as box:
            data["probes"].append(fn(box, key, run, flags))
            save(data)


def integration_checks(data, initial):
    from stage4_probes import tui, rg_pipe

    if not any(r["id"] == "A10-rg" for r in data["probes"]):
        with sandbox(data, initial) as box:
            data["probes"].append(rg_pipe(box))

    for key in (
        "A02-existing",
        "A09-default",
        "A04-helper",
        "A09-status-default",
        "A09-status-embedded",
    ):
        if any(r["id"] == key for r in data["probes"]):
            continue
        with sandbox(data, initial) as box:
            if key == "A04-helper":
                root = box[0]
                integrate(root, "B5", root.parent.name)
                spec = fixture(root, "BigLog", 1)
                prompt = (
                    "/agy-windows 请使用技能内绑定的 Python 入口、给出的 --area 与 --workspace，"
                    "用 run --mode diagnostic 诊断。" + spec["prompt"]
                )
                row = run(box, key, flags(prompt, 70, ["--no-server"]), 85)
                row.update(fixture=spec, score=score(root, spec, row))
            else:
                row = tui(box, key, run, flags)
                print(key, row["markerHit"], row["daemonFiles"], flush=True)
            data["probes"].append(row)
            save(data)


def trials(data, initial, limit):
    count = 0
    seen = {r["id"] for r in data["trials"]}
    for rnd, scene, group in order():
        key = f"r{rnd}-{scene}-{group}"
        if key in seen:
            continue
        if count >= limit:
            return
        with sandbox(data, initial) as box:
            root = box[0]
            integrate(root, group, root.parent.name)
            spec = fixture(root, scene, rnd)
            seconds = 40 if scene == "Control" else 85
            row = run(
                box, key, flags(spec["prompt"], seconds, ["--no-server"]), seconds + 18
            )
            row.update(scene=scene, group=group, round=rnd, fixture=spec)
            row["score"] = score(root, spec, row)
            data["trials"].append(row)
            save(data)
            count += 1
            print(
                row["score"]["success"],
                row["tools"],
                row["skillRead"],
                row["helperAttempt"],
                flush=True,
            )
            # 平台明确终止的超时是有效失败样本。鉴权、额度和协议异常一律暂停。
            deadline = (
                any(
                    e.get("result", {}).get("finished_reason") == "print_timeout"
                    for e in (
                        json.loads(line)
                        for line in row["stdout"].splitlines()
                        if line.strip()
                    )
                )
                if not row["invalidLines"]
                else False
            )
            if (
                not row["selectedModels"]
                or row["selectedModels"][-1] != LABEL
                or row["invalidLines"]
                or (row["status"] != "SUCCESS" and not deadline)
                or row["timeout"]
            ):
                raise RuntimeError("未确认固定模型或请求未完成，已保存数据并暂停")


def main():
    global DEST
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "action",
        nargs="?",
        choices=[
            "check",
            "init",
            "skills",
            "continuity",
            "probes",
            "integration",
            "trials",
            "report",
        ],
        default="check",
    )
    ap.add_argument("--limit", type=int, choices=range(1, 51), default=5)
    ap.add_argument("--name", default="stage4-eval")
    ap.add_argument("--fixture-root", type=Path, help="仅用于探针的 .sandbox 隔离夹具")
    ap.add_argument(
        "--cli",
        type=Path,
        default=h.INSTALLED,
        help="本机 CLI 或已验证的 .sandbox 内版本",
    )
    args = ap.parse_args()
    if not re.fullmatch("stage4-[a-z0-9-]+", args.name):
        ap.error("限 stage4- 前缀及小写字母、数字和连字符")
    DEST = DEST.with_name(args.name + ".json")
    if args.action in ("check", "report"):
        execute(args, ap)
    else:
        h.checked(h.BASE).mkdir(exist_ok=True)
        h.FIXTURE = args.fixture_root.absolute() if args.fixture_root else None
        with h.pinned(args.cli.absolute()):
            execute(args, ap)


def execute(args, ap):
    if args.action in ("check", "report"):
        data = json.loads(h.checked(DEST).read_bytes())
        rows = data["trials"]
        if [(r["round"], r["scene"], r["group"]) for r in rows] != list(order()):
            raise ValueError("评测配对序列不完整或顺序不符")
        for row in rows:
            for stream in ("stdout", "stderr"):
                if h.sha(row[stream].encode()) != row[stream + "Sha256"]:
                    raise ValueError("评测流摘要漂移")
        if args.action == "report":
            enrich(data)
            data["summary"] = summarize(rows)
            print(json.dumps(data, ensure_ascii=True))
        else:
            print(json.dumps(dict(status="PASS", trials=len(rows), readOnly=True)))
        return
    initial = h.snapshot()
    if args.action == "init":
        if DEST.exists():
            ap.error("报告已存在，请使用新名称")
        data = dict(
            binary=dict(h.PINNED),
            before=h.describe(initial),
            seed=SEED,
            model=MODEL,
            effort="low",
            probes=[],
            trials=[],
            created=utc(),
        )
        with sandbox(data, initial) as box:
            for arg in ("--version", "--help", "models"):
                data["probes"].append(run(box, arg.strip("-"), [arg], 20, False))
            integrate(box[0], "B1", box[0].parent.name, rule=PROBE_RULE)
            for key, cmd in (
                ("A03", flags(ASK, 25, fixed=False)),
                ("A09", flags(ASK, 8, ["--server"], False)),
                ("A10", flags(SHELL, 30, ["--no-server"])),
            ):
                data["probes"].append(run(box, key, cmd, 45))
                save(data)
                check(data, initial)
        return
    data = json.loads(DEST.read_bytes())
    if h.PINNED and data.get("binary", {}).get("sha256") != h.PINNED["sha256"]:
        raise RuntimeError("CLI 与报告记录不同，禁止混用")
    if h.describe(initial) != data.get("resumeSnapshot", data["before"]):
        raise RuntimeError("快照与报告基线不同")
    if args.action == "skills":
        skill_probes(data, initial)
    if args.action == "continuity" and not any(
        r["id"].startswith("A08") for r in data["probes"]
    ):
        continuity(data, initial)
    if args.action == "probes":
        more_probes(data, initial)
    if args.action == "integration":
        integration_checks(data, initial)
    if args.action == "trials":
        if not {
            "A02",
            "A03",
            "A04",
            "A05",
            "A06",
            "A07-A11",
            "A08-3",
            "A09",
            "A10",
            "A12",
        } <= {r["id"] for r in data["probes"]}:
            ap.error("请先完成探针")
        trials(data, initial, args.limit)
    check(data, initial)
    print(h.describe(initial), len(data["trials"]))


if __name__ == "__main__":
    main()
