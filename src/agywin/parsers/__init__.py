"""只接收已脱敏的展示窗。不同流共享限额和执行器观察序号。"""

from collections import deque
import re

VERSION = 1
LOCATION = re.compile(r"(?P<file>[^()\r\n]{1,260}?)(?:\(|:)(?P<line>\d{1,9})(?:[:,](?P<column>\d{1,9}))?\)?")
RULE = re.compile(r"^(?:[FEWBI]|RUF|UP|SIM|PL[RWEC]|ANN|D|N|S)\d{3,4}\s")


def location(text):
    match = LOCATION.match(text.strip())
    if not match:
        return {}
    return dict(file=match["file"].strip(), line=int(match["line"]),
                column=int(match["column"]) if match["column"] else None)


class Budget:
    def __init__(self):
        self.seen = set()
        self.unique = 0
        self.count = 0
        self.order = 0


class Events:
    def __init__(self, stream, stage, tool, budget):
        self.stream, self.stage, self.tool = stream, stage, tool
        self.budget = budget or Budget()
        self.context: deque[str] = deque(maxlen=8)
        self.events: list[dict] = []
        self.root: dict | None = None
        self.last: dict | None = None
        self.rank = 0
        self.trace = False
        self.frame_location: dict = {}
        self.node = None
        self.truncated = False

    def emit(self, family, code=None, *, start=0, role="error", confidence="high", **fields):
        start = max(self.indent, start)
        message = self.text[start:].strip()[:256]
        key = (self.stream, family, code, fields.get("file"), fields.get("line"), message)
        budget = self.budget
        if key in budget.seen:
            return
        budget.order += 1
        if len(budget.seen) < 256:
            budget.seen.add(key)
        rank = {"wrapper": 1, "error": 2 if confidence != "high" else 3, "cause": 4}[role]
        keep = len(self.events) < 16 and (budget.count < 64 or not self.events)
        promote = rank > self.rank or (role == "cause" and family == "jvm")
        if not keep:
            self.truncated = True
            if not promote:
                return
        pos = self.position(start, len(message))
        event = dict(stream=self.stream, stage=self.stage, observed=budget.order, **pos,
                     severity="error", family=family, code=code, file=None, line=None, column=None,
                     confidence=confidence, role=role, message=message)
        event.update(fields)
        if keep:
            budget.count += 1
            self.events.append(event)
        self.last = event
        if promote:
            self.rank, self.root = rank, event

    def detail(self, text):
        if self.last:
            items = self.last.setdefault("context", [])
            if len(items) < 3:
                items.append(text[:160])

    def scan(self, text, position, legacy):
        self.text, self.position = text, position
        line = text.strip()
        if not line:
            return
        self.indent = len(text) - len(text.lstrip())
        tool = self.tool
        previous = self.last["family"] if self.last else ""
        handled = False
        if (line.startswith(("Traceback ", 'File "', "E ", "___", "FAILED "))
                or self.trace or ".py:" in line or tool in ("pytest", "mypy", "ruff")
                or ("Error:" in line and (tool == "python" or "ValueError:" in line))
                or RULE.match(line) or previous == "ruff" and line.startswith("-->")):
            from . import python
            handled = python.parse(self, line)
        if not handled and ("TS" in line or ("Error" in line and not line.startswith(("java.", "CMake "))) or "npm " in line
                            or "vite" in line.lower() or "webpack" in line.lower()
                            or line.startswith(("ERROR in", "Module not found", "at "))
                            or any(x in line for x in (".js", ".tsx", ".ts:", " eslint"))
                            or tool in ("node", "eslint", "tsc", "npm", "vite", "webpack")
                            or previous in ("node", "eslint") or
                            (self.context and self.context[-1].endswith((".js", ".ts", ".jsx", ".tsx")))):
            from . import javascript
            handled = javascript.parse(self, line)
        if not handled and any(x in line for x in ("CS", "MSB", "NETSDK")):
            from . import dotnet
            handled = dotnet.parse(self, line)
        if not handled and (tool in ("java", "mvn", "gradle", "javac") or
                            line.startswith(("[ERROR]", "Caused by:", "FAILURE:", "Execution failed",
                                             "Exception in thread", "> ", "BUILD FAILED"))
                            or "Exception:" in line or line.startswith("java.") or ".java:" in line):
            from . import jvm
            handled = jvm.parse(self, line)
        if not handled and (tool in ("go", "cl", "ninja", "cmake", "rustc", "cargo")
                            or previous in ("rust", "msvc", "ninja", "cmake")
                            or any(x in line for x in (".go:", "panic:", "error[", ": error:", "LNK", "CMake", "FAILED:", "error C"))):
            from . import native_build
            handled = native_build.parse(self, line)
        if not handled:
            from . import generic
            generic.parse(self, line, legacy)
        self.context.append(line[:320])

    def result(self):
        return dict(parserVersion=VERSION, firstDiagnostic=self.events[0] if self.events else None,
                    rootCause=self.root, diagnostics=self.events, diagnosticsTruncated=self.truncated)
