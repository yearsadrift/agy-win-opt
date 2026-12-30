import re

PS = re.compile(r"(?:所在位置 |(?:at |位于 )(?:[^,，]{1,120}[,，] *)?)(.{1,300}\.ps1): *(?:(?:line|行) )?(\d{1,9})(?:(?: char:| 字符:|:)(\d{1,9}))?", re.I)
ERROR = re.compile(r"(?:^|[\s:;])((?:fatal(?: error)?|errors?|panic|failed|failure|exception|root cause|错误|失败|异常)\s*[:：]\s*\S|\[error\]\s*\S)", re.I)


def parse(ctx, s, legacy):
    if s.startswith(("Write-Error:", "ErrorRecord:", "Exception:", "Write-Error :")):
        ctx.emit("powershell")
    elif m := PS.search(s):
        if not ctx.last or ctx.last["family"] != "powershell":
            ctx.emit("powershell", confidence="medium")
        if ctx.last and not ctx.last["file"]:
            ctx.last.update(file=m[1], line=int(m[2]), column=int(m[3]) if m[3] else None)
        ctx.detail(s)
    elif s.lstrip("+ ").startswith(("CategoryInfo", "FullyQualifiedErrorId", "ScriptStackTrace")):
        if not ctx.last or ctx.last["family"] != "powershell":
            ctx.emit("powershell")
        if ctx.last and "FullyQualifiedErrorId" in s:
            ctx.last["code"] = s.partition(":")[2].strip()[:96]
        ctx.detail(s)
    elif s.startswith(("fatal:", "git: ", "error: pathspec", "error: failed to push")) or (
            ctx.tool == "git" and s.startswith("error:")):
        if not s.startswith("git: ") or "not a git command" in s:
            ctx.emit("git")
    elif (s.startswith(("#", "ERROR:", "failed to solve")) and
          any(token in s for token in (" ERROR:", "failed to solve", "did not complete successfully"))):
        ctx.emit("docker", step=s.split()[0][:32] if s.startswith("#") else None)
    elif legacy and (m := ERROR.search(s)):
        ctx.emit("generic", confidence="medium", start=ctx.indent + m.start(1))
