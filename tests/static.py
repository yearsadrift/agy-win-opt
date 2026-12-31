"""只读静态检查。无需安装类型检查器，不生成 pyc。"""

import ast
from collections import Counter
import json
from pathlib import Path
import re
import subprocess as sp
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from agywin.audit import audit  # noqa: E402
from agywin.common import TOOLS, checked  # noqa: E402


def members(directory):
    for p in directory.iterdir():
        if directory == ROOT and p.name in (
            ".sandbox",
            ".work",
            ".git",
            "dist",
            ".ruff_cache",
            ".mypy_cache",
        ):
            continue
        if checked(p).is_dir():
            yield from members(p)
        else:
            yield p


def main():
    counts: Counter[str] = Counter()
    ids = []
    handoff = None
    assets = ROOT / "docs/assets"
    for p in members(ROOT):
        raw = p.read_bytes()
        if p.parent == assets and p.suffix in (".mp4", ".gif"):
            if len(raw) > 4 << 20:
                raise ValueError("展示媒体文件超过 4 MiB " + str(p))
            if p.suffix == ".mp4" and raw[4:8] != b"ftyp":
                raise ValueError("MP4 魔数无效 " + str(p))
            if p.suffix == ".gif" and not raw.startswith((b"GIF87a", b"GIF89a")):
                raise ValueError("GIF 魔数无效 " + str(p))
            counts[p.suffix] += 1
            continue
        text = raw.decode("utf-8")
        if text.startswith("\ufeff") or "\r" in text or not text.endswith("\n"):
            raise ValueError("文本必须 UTF-8 无 BOM，使用 LF 和末尾换行 " + str(p))
        if p == ROOT / "HANDOFF.md":
            handoff = {"bytes": len(raw), "lines": text.count("\n")}
            if handoff["bytes"] > 12_000 or handoff["lines"] > 180:
                raise ValueError("交接基线超出 12 KB 或 180 行")
        counts[p.suffix or p.name] += 1
        if p.suffix == ".py":
            tree = ast.parse(text, str(p))
            compile(tree, str(p), "exec")
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and re.match(
                    r"test_[EPXDALSTCGR]\d\d_", node.name
                ):
                    ids.append(node.name[5:8])
        if p.suffix == ".json":
            json.loads(text)
    if handoff is None:
        raise ValueError("缺少 HANDOFF.md")
    expected = {
        f"{letter}{n:02}"
        for letter, last in zip("EPXDALSTCGR", [26, 20, 35, 25, 20, 10, 12, 8, 16, 12, 19], strict=True)
        for n in range(13 if letter == "A" else 1, last + 1)
    }
    if expected != set(ids) or len(ids) != len(expected):
        raise ValueError("矩阵编号缺失或重复")
    ps = """
$ErrorActionPreference = 'Stop'
foreach ($file in Get-ChildItem -LiteralPath './management','./src/agywin' -File -Filter '*.ps1') {
    $tokens = $null
    $issues = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile(
        $file.FullName, [ref]$tokens, [ref]$issues)
    if ($issues.Count) { throw $issues[0].Message }
}
"""
    sp.run(
        [TOOLS["pwsh"], "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", ps],
        cwd=ROOT,
        check=True,
        timeout=15,
    )
    print(
        json.dumps(
            {"syntax": dict(counts), "matrix": len(ids), "audit": audit(), "handoff": handoff},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
