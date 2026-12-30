import re

from . import location

CODE = re.compile(r"\b(?:CS|MSB|NETSDK)\d{4,6}\b")
PROJECT = re.compile(r"\[([^\]]{1,300}proj)\]\s*$", re.I)


def parse(ctx, s):
    match = CODE.search(s)
    if not match or ("error" not in s[:match.start()].lower() and "错误" not in s[:match.start()] and not s.startswith(match[0] + ":")):
        return False
    project = PROJECT.search(s)
    task = re.search(r'(?:task|任务)\s+"([^"]{1,80})"|"([^"]{1,80})" task', s, re.I)
    ctx.emit("dotnet", match[0], project=project[1] if project else None,
             task=(task[1] or task[2]) if task else None,
             role="wrapper" if match[0] in ("MSB4018", "MSB3073") else "error",
             **location(re.sub(r"^\d+>", "", s)))
    return True
