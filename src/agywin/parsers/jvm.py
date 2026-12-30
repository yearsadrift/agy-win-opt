import re

from . import location

EXCEPTION = re.compile(r"(?:[\w$]+\.)*[\w$]+(?:Exception|Error)\b")


def parse(ctx, s):
    line = s.removeprefix("[ERROR]").strip()
    caused = line.startswith("Caused by:")
    if (caused or s.startswith(("Exception in thread", "> Could not", "> Execution failed"))
            or EXCEPTION.match(line) or (".java:" in line and "error:" in line)):
        code = EXCEPTION.search(line)
        ctx.emit("jvm", code[0][:128] if code else None, role="cause" if caused else "error",
                 **location(line))
    elif s.startswith(("[ERROR]", "FAILURE:", "BUILD FAILED", "Execution failed for task")):
        if not line or line.startswith(("0 errors", "0 failures")):
            return True
        loc = location(re.sub(r":\[(\d+),(\d+)\]", r":\1:\2", line))
        ctx.emit("jvm", role="error" if loc else "wrapper", **loc)
    else:
        return False
    return True
