"""仅支持本项目的简单 YAML 键值子集。估算结果不能替代平台 usage。"""

import math
import re
from typing import Any

from .common import ROOT, DEFAULTS, checked


def tokens(text):
    # ASCII 约 3 字符一个，非 ASCII 约 1.2 个。按完整文本上取整。
    ascii_count = sum(c.isascii() for c in text)
    return math.ceil(ascii_count / 3 + (len(text) - ascii_count) * 1.2)


def frontmatter(text):
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        raise ValueError("frontmatter 缺失")
    header, body = text[4:].split("\n---\n", 1)
    fields = {}
    for line in header.splitlines():
        m = re.fullmatch(r"([a-z-]+): ([^ #!&*|>{}\[\],%@'\"].*)", line)
        if not m or m[1] in fields or ": " in m[2] or " #" in m[2]:
            raise ValueError("frontmatter 标量、缩进或键无效")
        fields[m[1]] = m[2]
    if not body.strip() or not fields.get("description"):
        raise ValueError("描述或正文缺失")
    return fields


def audit():
    rule = ROOT / "antigravity/rules/agy-windows.md"
    skill = ROOT / "antigravity/skills/agy-windows/SKILL.md"
    info: dict[str, Any] = {}
    for name, path in [("rule", rule), ("skill", skill)]:
        b = checked(path).read_bytes()
        text = b.decode("utf8")
        fields = frontmatter(text)
        key, value = ("trigger", "always_on") if name == "rule" else ("name", "agy-windows")
        if fields.get(key) != value or set(fields) != {key, "description"}:
            raise ValueError("错误触发器或 Skill 名称")
        info[name] = dict(bytes=len(b), estimatedTokens=tokens(text))
        if tokens(text) > DEFAULTS[name + "Tokens"]:
            raise ValueError("正文预算超限 " + name)
    refs = {checked(skill.parent / x, skill.parent) for x in re.findall(r"\]\(([^)]+)\)", text)}
    if len(refs) != 6 or refs != set((skill.parent / "references").glob("*.md")):
        raise ValueError("参考资料有遗漏或断链")
    if not all(p.is_file() and p.read_text("utf8").strip() for p in refs):
        raise ValueError("缺少参考资料")
    info["references"] = len(refs)
    info["residentEstimate"] = info["rule"]["estimatedTokens"] + tokens(
        fields["name"]
        + " "
        + fields["description"]
        + " ~/.gemini/config/skills/agy-windows/SKILL.md"
    )
    if info["residentEstimate"] > DEFAULTS["residentTokens"]:
        raise ValueError("常驻预算超限")
    return info
