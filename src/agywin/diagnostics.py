"""增量解码、终端过滤、脱敏与诊断，只作用于展示副本。"""

import codecs
from collections import deque
import re
import unicodedata

from .common import DEFAULTS
from .encoding import signature

BEGIN = re.compile(r"-----BEGIN [\w -]{0,64}PRIVATE KEY-----", re.I)
END = re.compile(r"-----END [\w -]{0,64}PRIVATE KEY-----", re.I)
SECRET = re.compile(
    r"""(?P<key>\b(?:authorization|api[_-]?key|(?:access|refresh|auth|id)[_-]?token|"""
    r"""password|passwd|(?:client[_-]?)?secret|token|private[_-]?key)["']?\s*[:=]\s*"""
    r"""(?:(?:bearer|basic|token)\s+)?|\bbearer\s+)"""
    r"""(?P<value>"(?:\\.|[^"\\])*(?:"|$)|'(?:\\.|[^'\\])*(?:'|$)|[^\s,;}"']+)""", re.I)
ZERO = re.compile(
    r"(?<![\w.])0\s*(?:(?:errors?|fail(?:ed|ures?)?)(?:\(s\))?(?!\w)|个?\s*(?:错误|失败|异常))"
    r"|\b(?:failed|failures?|errors?)\s*[:=]\s*0(?![\w.])"
    r"|\bno\s+(?:errors?|failures?)\b|(?:错误|失败|异常)\s*[:：=]\s*0(?!\d)", re.I)
ERROR = re.compile(
    r"\b(?:fatal|errors?|panic|failed|failures?|traceback|exception|caused by|root cause|"
    r"during handling|the above exception|assertion failed)\b|(?:error|exception):|"
    r"(?:ts|cs|msb|lnk)\d{3,6}\b|错误|失败|异常|^fail\s", re.I)
LOCATION = re.compile(r'^\s*(?:File "|at |-->|E +|#\d+ )|:\d+:\d+', re.I)
BREAK = re.compile(r"\r\n?|\n")
HINTS = ("err", "fail", "fatal", "panic", "traceback", "exception", "caused", "root",
         "during", "above", "msb", "lnk", "错误", "失败", "异常")
CODES = re.compile(r"[tc]s\d")
SCAN = DEFAULTS["maxLineChars"]
DISPLAY = 768


def redact(match):
    key = match["key"]
    value = match["value"]
    if key.lower().startswith("token") and value == "0":
        return match[0]
    return key + "[REDACTED]"


class Filter:
    """跨块维护定长状态。控制串只丢弃，不缓存负载。"""
    def __init__(self):
        self.state = ""
        self.private = False
        self.truncated = False
        self.length = 0

    def terminal(self, line):
        if not self.state and line.isprintable():
            return line
        out = []
        for c in line:
            if self.state:
                self.length += 1
                if self.length > 4096:
                    self.truncated = True
                if c in "\x18\x1a\x9c":
                    self.state = ""
                elif self.state == "esc":
                    if c == "[":
                        self.state = "csi"
                    elif c in "]PX^_":
                        self.state = "string"
                    elif not " " <= c <= "/":
                        self.state = ""
                elif self.state == "csi":
                    if "@" <= c <= "~":
                        self.state = ""
                    elif c == "\x1b":
                        self.state = "esc"
                elif c == "\x07" or (self.state == "st" and c == "\\"):
                    self.state = ""
                else:
                    self.state = "st" if c == "\x1b" else "string"
                continue
            if c == "\x1b":
                self.state = "esc"
            elif c == "\x9b":
                self.state = "csi"
            elif c in "\x90\x98\x9d\x9e\x9f":
                self.state = "string"
            elif unicodedata.category(c) not in ("Cc", "Cf"):
                out.append(c)
            self.length = 0
        return "".join(out)

    def apply(self, line):
        line = self.terminal(line)
        if self.private:
            end = END.search(line)
            if not end:
                return "", ""
            self.private = False
            line = line[end.end():]
        folded = line.lower()
        if "private key" in folded:
            begin = BEGIN.search(line)
            if begin:
                self.private = not END.search(line, begin.end())
                line = line[:begin.start()] + "[REDACTED]"
        if "=" in line or ":" in line or "bearer" in folded:
            line = SECRET.sub(redact, line)
        return line, folded


def clean(line):
    return Filter().apply(line)[0]


def find_error(value, folded):
    if not any(k in folded for k in HINTS) and not CODES.search(folded):
        return None
    if "0" in folded or "no " in folded:
        value = ZERO.sub(lambda m: " " * len(m[0]), value)
    return ERROR.search(value)


class Preview:
    def __init__(self, mode, encoding="auto"):
        self.mode, self.encoding = mode, encoding
        self.decoder = None
        self.received = 0
        self.pending = b""
        self.fragment = self.overlap = ""
        self.window = self.hit = ""
        self.head, self.hits = [], []
        self.primary: list[str] = []
        self.tail: deque[str] = deque(maxlen=6)
        self.latest: deque[str] = deque(maxlen=5)
        self.unique: set[str] = set()
        self.first_error = None
        self.previous = None
        self.previous_hit = False
        self.follow = self.matches = self.lines = self.frames = 0
        self.in_line = self.matched = self.skip_lf = False
        self.issue = self.offset = None
        self.clipped = self.finished = self.hidden = False
        self.text_size = 0
        self.filter = Filter()

    def feed(self, chunk, final=False):
        if self.finished:
            return
        self.received += len(chunk)
        if self.decoder is None:
            self.pending += chunk
            if len(self.pending) < 4 and not final:
                return
            try:
                mark, declared, _ = signature(self.pending, self.encoding)
            except ValueError:
                self.issue, self.offset, self.finished = "BOM 冲突", 0, True
                return
            if self.encoding == "auto":
                self.encoding = declared or "utf-8"
            self.decoder = codecs.getincrementaldecoder(self.encoding)("strict")
            chunk, self.pending = self.pending[len(mark):], b""
        before = self.decoder.getstate()[0]
        base = self.received - len(chunk) - len(before)
        try:
            text = self.decoder.decode(chunk, final)
        except UnicodeDecodeError as exc:
            text = exc.object[:exc.start].decode(self.encoding, "strict")
            self.issue = "非法编码，请指定实际编码或 --raw"
            self.offset = base + exc.start
        if "\0" in text:
            text = text.partition("\0")[0]
            self.issue = "含 NUL，改用 --raw"
            self.offset = base + len(text.encode(self.encoding))
        final = final or self.issue is not None
        if self.skip_lf and text:
            if text.startswith("\n"):
                text = text[1:]
                self.end_line()
            self.skip_lf = False
        if text:
            self.skip_lf = text.endswith("\r")
            if "\r" not in text:
                parts = (self.fragment + text).split("\n")
                self.fragment = ""
                rest = parts.pop()
                if parts and not self.batch(parts, text):
                    for part in parts:
                        self.frame(part)
                        self.end_line()
                self.append(rest)
            else:
                pos = 0
                for match in BREAK.finditer(text):
                    self.frame(text[pos:match.start()])
                    if match[0].endswith("\n"):
                        self.end_line()
                    pos = match.end()
                self.append(text[pos:])
        if final:
            self.finished = True
            if self.fragment or self.window or self.overlap:
                self.frame("")
            if self.in_line:
                self.end_line()

    def batch(self, parts, text):
        """整块排除诊断、位置、凭据和控制序列后，只处理可见首尾。"""
        if (len(parts) < 12 or self.mode != "diagnostic" or self.follow or self.in_line
                or self.window or self.overlap or self.filter.state or self.filter.private
                or not text.isascii() or not parts[0].isascii()):
            return False
        # 首行可能有上一块的前缀。
        lines = "\n".join(parts) + "\n"
        if (not lines.replace("\n", "").isprintable() or ":" in lines or "=" in lines
                or "#" in lines or "-->" in lines):
            return False
        folded = lines.lower()
        if (any(k in folded for k in HINTS) or "bearer" in folded or "private key" in folded
                or folded.count("ts") != folded.count("ts\n") or folded.count("cs") != folded.count("cs\n")
                or "file " in folded or "at " in folded or "\ne " in folded
                or folded.lstrip().startswith("e ") or max(map(len, parts)) > DISPLAY):
            return False
        self.lines += len(parts)
        self.frames += len(parts)
        self.clipped = True
        for part in parts[:2]:
            if len(self.head) < 2 and part.strip():
                self.head.append(part.strip()[:320])
        self.tail.extend(p.strip()[:384] for p in parts[-6:] if p.strip())
        self.previous, self.previous_hit = parts[-1], False
        return True

    def end_line(self):
        self.lines += 1
        self.in_line = self.matched = False

    def append(self, part):
        part = self.fragment + part
        pos = 0
        while len(part) - pos > SCAN:
            self.scan(part[pos:pos+SCAN], False)
            pos += SCAN
        self.fragment = part[pos:]

    def scan(self, part, last):
        value, folded = self.filter.apply(part)
        if self.hidden:
            return
        if self.overlap:
            value = self.overlap + value
            value = SECRET.sub(redact, value)
            folded = value.lower()
        if not self.window:
            self.window = value[:SCAN if self.mode == "text" else DISPLAY]
        if not self.hit and (found := find_error(value, folded)):
            start = max(0, min(found.start() - 160, len(value) - DISPLAY))
            self.hit = value[start:start+DISPLAY].strip()
        if not last:
            self.clipped = True
            self.overlap = value[-256:]
            # 不能从被截断的凭据值中间恢复展示。
            if "[REDACTED]" in value or BEGIN.search(value):
                self.hidden = True

    def frame(self, part):
        self.frames += 1
        self.in_line = True
        self.append(part)
        line, self.fragment = self.fragment, ""
        if (self.mode == "diagnostic" and not self.window and not self.overlap
                and not self.filter.state and not self.filter.private and line == self.previous):
            if self.previous_hit and not self.matched:
                self.matches += 1
                self.matched = True
            self.clipped = True
            return
        cacheable = not (self.window or self.overlap or self.filter.private or self.filter.state)
        self.scan(line, True)
        self.previous = line if cacheable and not self.filter.state and not self.filter.private else None
        self.previous_hit = bool(self.hit)
        value = self.window if self.mode == "text" else self.hit or self.window.strip()
        matched_value = self.hit
        self.clipped |= len(line) > DISPLAY
        self.window = self.hit = self.overlap = ""
        self.hidden = False
        if not value:
            return
        if self.previous_hit:
            if not self.matched:
                self.matches += 1
                self.matched = True
            if self.first_error is None:
                self.first_error = matched_value
            if len(self.unique) < 4096:
                self.unique.add(matched_value)
            if len(self.primary) < 6 and value not in self.primary:
                self.primary.append(value)
            self.latest.append(value)
            self.follow = 3
        if self.mode == "text":
            room = DEFAULTS["previewChars"] - self.text_size
            if room > 0:
                self.head.append(value[:room])
                self.text_size += len(value) + 1
            self.clipped |= room < len(value)
            return
        if len(self.head) < 2:
            self.head.append(value[:320])
        if self.previous_hit or self.follow or ((":" in value or value.startswith(("File ", "at ", "-->", "E ", "#"))) and LOCATION.search(value)):
            if len(self.hits) < 20 and value not in self.hits:
                self.hits.append(value)
            if not self.previous_hit:
                self.follow = max(0, self.follow-1)
        self.tail.append(value[:384])

    def result(self):
        self.feed(b"", True)
        limit = DEFAULTS["previewChars"]
        if self.mode == "text":
            view = "\n".join(self.head)
        else:
            first = "\n".join(dict.fromkeys([*self.primary, *self.hits]))[:3400]
            last = "\n".join(x for x in self.latest if x not in first)[-2100:]
            rest = "\n".join(dict.fromkeys(
                x for x in [*self.head, *self.tail] if x not in first and x not in last))
            view = "\n".join(x for x in (first, last, rest) if x)
        return dict(
            encoding=self.encoding, issue=self.issue, issueOffset=self.offset,
            lines=self.lines, matches=self.matches, physicalLines=self.lines, frames=self.frames,
            matchedLines=self.matches, uniqueMatches=len(self.unique),
            uniqueLimitReached=len(self.unique) == 4096, firstError=self.first_error,
            reduced=self.clipped or self.filter.truncated or len(view)>limit or
                self.frames > view.count("\n")+1, preview=view[:limit],
        )
