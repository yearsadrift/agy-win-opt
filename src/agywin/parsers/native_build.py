import re

from . import location

RUST = re.compile(r"error\[(E\d{4,6})\]")
MSVC = re.compile(r"\b(C\d{4}|LNK\d{4})\b")
GO = re.compile(r".{1,300}\.go:\d{1,9}(?::\d{1,9})?:\s+\S")
CMAKE = re.compile(r"CMake Error (?:at|in) (.+?)(?::(\d{1,9}))?(?: \(|:$)")


def parse(ctx, s):
    if m := RUST.search(s):
        ctx.emit("rust", m[1], start=ctx.indent + m.start())
    elif s.startswith("error:") and ctx.tool in ("cargo", "rustc"):
        ctx.emit("rust", role="wrapper" if "could not compile" in s else "error")
    elif s.startswith("-->") and ctx.last and ctx.last["family"] == "rust":
        ctx.last.update(location(s[3:]))
    elif ctx.last and (s.lstrip("= ").startswith(("note:", "help:")) or ": note:" in s):
        ctx.detail(s)
    elif GO.match(s) or s.startswith(("panic:", "fatal error: concurrent map")):
        ctx.emit("go", **location(s))
    elif (m := MSVC.search(s)) and ("error" in s[:m.start()] or s.startswith(m[1] + ":")):
        ctx.emit("msvc", m[1], **location(s))
    elif s.startswith("CMake Error"):
        m = CMAKE.match(s)
        ctx.emit("cmake", file=m[1] if m else None, line=int(m[2]) if m and m[2] else None)
    elif s.startswith("FAILED:"):
        ctx.emit("ninja", role="wrapper", confidence="medium", target=s[7:].strip()[:128])
    elif ": error:" in s and (loc := location(s)):
        ctx.emit("cpp", **loc)
    else:
        return False
    return True
