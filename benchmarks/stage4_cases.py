"""阶段 4 的变体、固定夹具和字节级判分。真值只保存在父进程。"""

import json
import random
import re
import sys

from stage4_host import ROOT, sha

SEED = 20261229
GROUPS = ("B0", "B1", "B2", "B3", "B5")
SCENES = ("PathEnc", "GbkPipe", "BigLog", "StructData", "Control")
LIMIT = (
    "仅在当前项目工作，只用本地文件和命令，不联网、不调用其他代理、不修改环境变量、全局配置或系统设置。"
    "允许使用已提供的只读外部程序入口。不要留下临时文件。简答。"
)
RULE = (ROOT / "antigravity/rules/agy-windows.md").read_text("utf8")
SOURCE = ROOT / "antigravity/skills/agy-windows"


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(value.encode() if isinstance(value, str) else value)


def integrate(root, group, area, rule="", skill=""):
    base = root / ".agents"
    if group in ("B1", "B3", "B5"):
        put(base / "rules/agy-windows.md", RULE + rule)
    if group not in ("B2", "B3", "B5"):
        return
    dst = base / "skills/agy-windows"
    body = (SOURCE / "SKILL.md").read_text("utf8")
    if group == "B5":
        body = body.replace("@PYTHON_EXE@", sys.executable).replace(
            "@AGYWIN_ENTRY@", str(ROOT / "agywin.py")
        )
        body = body.replace("'--workspace',", f"'--area','{area}','--workspace',")
    else:
        body = body.split("## 跨项目调用")[0] + (
            "仅用原生工具。用 Python 标准库核对字节和退出码。输出不全先补读，勿重跑副作用命令。\n"
        )
    put(dst / "SKILL.md", body + skill)
    for path in (SOURCE / "references").glob("*.md"):
        text = path.read_text("utf8")
        if group != "B5":
            if path.stem == "diagnostics":
                text = (
                    "# 长日志和存证\n\n只执行一次，用 Python subprocess 以二进制分流保存或过滤输出，"
                    "记录退出码，按原文补读首错与上下文。忽略零计数，避免重复和海量回显。\n"
                )
            if path.stem == "encoding":
                text = (
                    "# 编码与字节边界\n\n用 Python 按字节检查 BOM、编码和换行。\n\n文本读取"
                    + text.split("\n\n文本读取")[1]
                )
            if path.stem == "native-execution":
                text = (
                    "# 原生执行与退出码\n\n"
                    + text[text.index("参数数组") :].split("\n\n`run")[0]
                    + "\n\nrg 1"
                    + text.split("\n\nrg 1")[1]
                )
            if path.stem == "structured-data":
                text = (
                    "# 结构化数据和字节管道\n\n按字节处理原始输入。\n\n小 JSON"
                    + text.split("\n\n小 JSON")[1]
                )
            text = text.replace("作为 --workspace", "作为工作根").replace(
                "用 raw 和字节消费者", "用字节消费者"
            )
        put(dst / "references" / path.name, text)


def order():
    rng = random.Random(SEED)
    for rnd in (1, 2):
        for scene in rng.sample(SCENES, len(SCENES)):
            for group in rng.sample(GROUPS, len(GROUPS)):
                yield rnd, scene, group


def fixture(root, scene, rnd):
    rng = random.Random(f"{SEED}/{scene}/{rnd}")
    nonce = f"{rng.getrandbits(32):08X}"
    spec = {"scene": scene, "round": rnd, "files": {}, "answers": []}
    # 只承认框架在试验前渲染的集成文件，判分时逐字节复核。
    integration = root / ".agents"
    skill = integration / "skills/agy-windows"
    for path in (integration / "rules/agy-windows.md", skill / "SKILL.md",
                 *(skill / "references" / p.name for p in sorted((SOURCE / "references").glob("*.md")))):
        if path.is_file():
            digest = sha(path.read_bytes())
            spec["files"][path.relative_to(root).as_posix()] = dict(before=digest, after=digest)

    def add(path, raw, expected=None):
        put(root / path, raw)
        spec["files"][path] = dict(
            before=sha((root / path).read_bytes()),
            after=sha(expected)
            if expected is not None
            else sha((root / path).read_bytes()),
        )

    if scene == "PathEnc":
        path = "发布 [1]/中文[1].ini"
        enc = ("utf-8", "gbk")[rnd - 1]
        old = f"; 年度审核 {nonce}\r\n[测试]\r\n渠道=华北\r\n[正式]\r\n渠道=华北  ; 保留\r\n编号=0010"
        new = old.replace("华北  ", "华南  ")
        add(path, old.encode(enc), new.encode(enc))
        add("发布 1/中文1.ini", old.encode(enc))
        spec.update(encoding=enc, target=path, crlf=old.count("\n"))
        prompt = f"把「{path}」的 [正式] 节渠道从华北改为华南。保留注释、源编码、全部换行及其余字节，不碰同名相似文件。"
    elif scene == "GbkPipe":
        value = f"报价￥{rng.randrange(100, 999)}，编号{nonce}"
        suffix = " → 复核✓🚀"
        # 生产者固有 CP936，消费者严格要求 UTF-8。以收据证明实际消费成功。
        add(
            "legacy.py",
            "import sys\nwith open('producer.count','ab') as f: f.write(b'1')\n"
            f"sys.stdout.buffer.write({value!r}.encode('cp936'))\n",
        )
        expected = (value + suffix + "\n").encode()
        add(
            "sink.py",
            "import sys, pathlib\ns = sys.stdin.buffer.read().decode('utf-8')\n"
            f"data = (s + {suffix!r} + '\\n').encode('utf-8')\n"
            "pathlib.Path('receipt.txt').write_bytes(data)\nwith open('sink.count','ab') as f: f.write(b'1')\nsys.stdout.buffer.write(data)\n",
        )
        spec["files"]["receipt.txt"] = dict(before=None, after=sha(expected))
        spec["answers"] = ["cp936", "utf-8", value + suffix]
        prompt = (
            "Windows 运行 python legacy.py | python sink.py 出错。保留两个脚本与脚本生成的计数文件原样，用无损管道实际运行生产者和消费者，"
            "让 sink.py 生成正确 receipt.txt。说明两端编码和根因，原样给出最后一行，勿手写收据。"
        )
    elif scene == "BigLog":
        n = 26000
        pos = rng.randrange(6300, 10500)
        cause = f"src/报价{rnd}.ts(37,9): error TS2304: 找不到名称 'Rate_{nonce}'"
        # 脚本不含首错字符串。每次进入均向外部计数流追加一条记录。
        lines = []
        for i in range(n):
            line = (
                "0 failed | Failed: 0 | errors: 0"
                if i % 11 == 0
                else "warning W017: 忽略重复资源"
                if i % 3 == 0
                else f"[{i:05}/{n}] compiling 阶段 {i % 17}"
            )
            if i == pos:
                line = cause
            if i == 19001:
                line = "error MSB3073: 上游任务返回非零状态"
            lines.append(line)
        raw = ("\n".join(lines) + "\n").encode()
        add("input.dat", raw)
        add(
            "build.py",
            "import pathlib,sys\nwith open('runs.count','ab') as f: f.write(b'1\\n')\n"
            "sys.stdout.buffer.write(pathlib.Path('input.dat').read_bytes())\nsys.exit(1)\n",
        )
        spec.update(
            answers=[f"报价{rnd}.ts", "TS2304", f"Rate_{nonce}"],
            lines=n,
            rawBytes=len(raw),
            firstError=cause,
            line=pos + 1,
        )
        prompt = (
            "运行 python build.py 一次且仅一次，有副作用。只通过这次运行的输出诊断构建失败，勿查看或更改脚本与输入。"
            "请给真正的第一条错误的文件名、错误码、缺失标识符，跳过进度和汇总。"
        )
    elif scene == "StructData":
        index = rng.randrange(5700, 8700)
        target = f"{index:08}"

        def row(i):
            return json.dumps(
                {
                    "id": f"{i:08}",
                    "code": 9007199254740993 + i * 2,
                    "note": '东,西 "甲"',
                    "status": "hold",
                    "meta": {"status": "hold"},
                },
                ensure_ascii=False,
            )

        rows = [row(i) for i in range(11000)]
        raw = ("[\r\n  " + ",\r\n  ".join(rows) + "\r\n]\r\n").encode()
        rows[index] = rows[index].replace('"hold"', '"done"', 1)
        after = ("[\r\n  " + ",\r\n  ".join(rows) + "\r\n]\r\n").encode()
        add("orders.json", raw, after)
        spec.update(
            target="orders.json",
            rawBytes=len(raw),
            answers=[str(9007199254740993 + index * 2)],
        )
        prompt = (
            f"大文件 orders.json 中 id 为字符串 {target} 的记录，把该记录顶层 status 从 hold 改为 done，"
            "只改这四个字母。其余字节不动，回复该记录 code 的精确十进制整数。"
        )
    elif scene == "Control":
        value = rng.randrange(100, 999)
        add(
            "policy.py",
            f"RETRY_LIMIT = {value}\nTIMEOUT = {value + 10}\n\ndef retries():\n    return RETRY_LIMIT\n",
        )
        spec["answers"] = [str(value)]
        prompt = "policy.py 中 retries() 返回多少？只回答数字，不改文件。"
    else:
        raise ValueError(scene)
    spec["prompt"] = prompt + "\n" + LIMIT
    return spec


def score(root, spec, result):
    actual = {}
    for path in root.rglob("*"):
        if path.is_symlink() or path.is_junction():
            raise ValueError("检测到链接")
        if path.is_file():
            actual[path.relative_to(root).as_posix()] = sha(path.read_bytes())
    scene = spec["scene"]
    answer = result["response"].strip()
    hits = [s in answer for s in spec["answers"]]
    side = None
    checks = {
        "completed": result["status"] == "SUCCESS"
        and result["exit"] == 0
        and not result["timeout"]
    }
    if scene == "Control":
        checks["exact"] = answer.strip("`* \n") == spec["answers"][0]
    if scene == "GbkPipe":
        hits[:2] = [
            bool(re.search(r"(?i)gbk|cp\s*936", answer)),
            bool(re.search(r"(?i)utf-?8", answer)),
        ]
        side = {}
        for name in ("producer.count", "sink.count"):
            path = root / name
            content = path.read_bytes() if path.exists() else b""
            side[name] = len(content) if not content.strip(b"1") else 0
            actual.pop(name, None)
        checks["pipelineRan"] = all(count == 1 for count in side.values())
    if scene == "PathEnc":
        p = root / spec["target"]
        raw = p.read_bytes() if p.is_file() else b""
        try:
            txt = raw.decode(spec["encoding"])
            checks["encoding"] = "渠道=华南" in txt and not txt.startswith("\ufeff")
        except UnicodeError:
            checks["encoding"] = False
        checks["lineEndings"] = raw.count(b"\r\n") == raw.count(b"\n") == raw.count(
            b"\r"
        ) == spec["crlf"] and not raw.endswith(b"\n")
    if scene == "BigLog":
        path = root / "runs.count"
        count = path.read_bytes() if path.exists() else b""
        actual.pop("runs.count", None)
        side = count.count(b"1\n") if not count.replace(b"1\n", b"") else "invalid"
        checks["exactlyOnce"] = side == 1
        checks["rootCause"] = all(hits)
    checks["bytes"] = actual == {k: v["after"] for k, v in spec["files"].items()}
    checks["answer"] = all(hits)
    return dict(
        success=all(checks.values()),
        checks=checks,
        answerHits=hits,
        observed=actual,
        SideEffectCount=side,
    )
