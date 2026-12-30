import re

from . import location

FRAME = re.compile(r'File "([^"]{1,512})", line (\d{1,9})')
EXCEPTION = re.compile(r"([\w.]{0,120}(?:Error|Exception|Interrupt|Exit|Warning)|[\w.]{1,128})(?::|$)")
RULE = re.compile(r"(?:(?:.{1,300}\.pyi?):\d{1,9}(?::\d{1,9})?:\s*)?([A-Z]{1,4}\d{3,5})\s")
MYPY = re.compile(r".{1,300}\.pyi?:\d{1,9}(?::\d{1,9})?: error: ")
TEST = re.compile(r"_+ (.+?) _+$")


def parse(ctx, s):
    if s.startswith("Traceback ("):
        ctx.trace = True
        ctx.frame_location = {}
    elif m := FRAME.match(s):
        path = m[1].replace("\\", "/").lower()
        if not ctx.frame_location or not any(p in path for p in ("/site-packages/", "/lib/python", "/lib/", "<frozen")):
            ctx.frame_location = dict(file=m[1], line=int(m[2]))
    elif m := TEST.match(s):
        ctx.node = m[1][:160]
    elif s.startswith("FAILED ") and "::" in s:
        node = s.split(" - ", 1)[0][7:167]
        if ctx.last and ctx.last["family"] == "pytest" and node.endswith(ctx.last.get("test", "")):
            ctx.last["test"] = node
        else:
            ctx.emit("pytest", "FAILED", test=node)
    elif s.startswith("E "):
        label = s[2:].strip()
        ctx.emit("pytest", label.split(":", 1)[0][:64] if "Error:" in label else "AssertionError",
                 test=ctx.node or "", start=ctx.indent)
    elif MYPY.match(s):
        code = re.search(r"\[([\w-]{1,80})\]$", s)
        ctx.emit("mypy", code[1] if code else None, **location(s))
    elif m := RULE.match(s):
        ctx.emit("ruff", m[1], **location(s))
    elif s.startswith("-->") and ctx.last and ctx.last["family"] == "ruff":
        ctx.last.update(location(s[3:]))
    elif (m := EXCEPTION.match(s)) and (ctx.trace and not ctx.indent or m[1].endswith(("Error", "Exception"))):
        if m[1] in ("Error", "TypeError", "SyntaxError", "ReferenceError", "RangeError") and not ctx.trace:
            return False
        ctx.emit("python", m[1], **ctx.frame_location)
        ctx.trace = False
        ctx.frame_location = {}
    elif ".py:" in s and ctx.last and ctx.last["family"] == "pytest":
        ctx.last.update(location(s))
    else:
        return False
    return True
