import re

from . import location

TS = re.compile(r"\bTS\d{3,6}\b(?=:|\s)")
NODE = re.compile(r"([\w.]*Error)(?: \[([A-Z_]+)\])?:\s")
ESLINT = re.compile(r"(\d{1,9}):(\d{1,9})\s+error\s+(.+?)\s+([@\w/-]+)$")
FRAME = re.compile(r"(?:^at (?:[^(]{0,120}\()?)(.+?:\d{1,9}:\d{1,9})\)?$")


def parse(ctx, s):
    if (m := TS.search(s)) and "warning" not in s[:m.start()].lower():
        ctx.emit("typescript", m[0], start=ctx.indent if location(s) else ctx.indent + m.start(),
                 **location(s))
    elif m := ESLINT.match(s):
        file = next((v for v in reversed(ctx.context) if v.endswith((".js", ".ts", ".jsx", ".tsx"))), None)
        ctx.emit("eslint", m[4], file=file, line=int(m[1]), column=int(m[2]))
    elif s.startswith(("npm ERR!", "npm error")):
        npm_code = re.match(r"npm (?:ERR!|error) code (\S+)", s)
        ctx.emit("npm", npm_code[1][:64] if npm_code else None, role="error" if npm_code else "wrapper")
    elif ("vite" in s.lower() and ("error:" in s.lower() or "internal server error" in s.lower() or "[plugin:" in s or "[vite:" in s)) or s.startswith("error during build:"):
        ctx.emit("vite", role="wrapper" if s.endswith("build:") else "error")
    elif s.startswith(("ERROR in ", "Module not found:", "Module build failed", "webpack ERROR")):
        ctx.emit("webpack", role="wrapper" if s.startswith("ERROR in ") else "error",
                 **location(s.removeprefix("ERROR in ")))
    elif m := NODE.match(s):
        code = m[2] or ("MODULE_NOT_FOUND" if "Cannot find module" in s else m[1])
        ctx.emit("node", code)
    elif ctx.last and ctx.last["family"] == "node" and (m := FRAME.match(s)):
        if not ctx.last["file"] and not m[1].startswith("node:"):
            ctx.last.update(location(m[1]))
    else:
        return False
    return True
