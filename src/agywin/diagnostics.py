"""增量解码、终端过滤、脱敏与诊断，只作用于展示副本。"""

import codecs
from collections import deque
import re
import unicodedata

from .common import DEFAULTS
from .encoding import line_range, read_handle, signature

BEGIN = re.compile(r"-----BEGIN [\w -]{0,64}PRIVATE KEY-----", re.I)
END = re.compile(r"-----END [\w -]{0,64}PRIVATE KEY-----", re.I)
URL_AUTH = re.compile(r"([a-z][a-z0-9+.-]{0,31}://)[^\s/:@]+:[^\s/@]+@", re.I)
URL_FRAGMENT = re.compile(r"([a-z][a-z0-9+.-]{0,31}://)(?:[^\s/:@]+:[^\s/@]*|[^\s/:@]{192,})$", re.I)
HEADER = re.compile(r"""\b((?:proxy-)?authorization["']?\s*[:=]\s*)[^\r\n]+""", re.I)
TOKEN = re.compile(r"\b(?:(?:gh[pousr]_|github_pat_|glpat-|sk-|xox[baprs]-)[\w.-]{8,}"
                   r"|(?:AKIA|ASIA)[A-Z0-9]{16}\b)")
LABEL = (r"""\b(?:authorization|api[_-]?key|(?:access|refresh|auth|id)[_-]?token|"""
         r"""password|passwd|(?:client[_-]?)?secret|token|private[_-]?key)["']?""")
INCOMPLETE = re.compile(rf"""(?:{LABEL}\s*(?:[:=]\s*)?|\bbearer\s*)$""", re.I)
SECRET = re.compile(
    rf"""(?P<key>{LABEL}\s*[:=]\s*"""
    r"""(?:(?:bearer|basic|token)\s+)?|\bbearer\s+)"""
    r"""(?P<value>"(?:\\.|[^"\\])*(?:"|\\?$)|'(?:\\.|[^'\\])*(?:'|\\?$)|[^\s,;}"']+)""", re.I)
ZERO = re.compile(
    r"(?<![\w.])0\s*+(?:(?:errors?|fail(?:ed|ures?)?)(?:\(s\))?(?!\w)|(?:个\s*)?(?:错误|失败|异常))"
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
MASK_DIGITS = str.maketrans("123456789", "000000000")


def redact(match):
    key = match["key"]
    value = match["value"]
    if key.lower().startswith("token") and value == "0":
        return match[0]
    return key + "[REDACTED]"


def token_hint(text):
    # 批量快路径和单帧使用同一前缀筛选，避免逐个前缀扫描整块。
    return (("_" in text and ("gh" in text or "github_pat_" in text))
            or ("A" in text and ("AKIA" in text or "ASIA" in text))
            or ("-" in text and (("g" in text and "glpat-" in text)
                                 or ("k" in text and "sk-" in text)
                                 or "xox" in text)))


class Filter:
    """跨块维护定长状态。控制串只丢弃，不缓存负载。"""
    def __init__(self):
        self.state = ""
        self.private = False
        self.pending = self.bridge = ""
        self.hidden = False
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
            elif c == "\t":
                out.append(" ")
            elif unicodedata.category(c) not in ("Cc", "Cf"):
                out.append(c)
            self.length = 0
        return "".join(out)

    def sanitize(self, line, partial):
        if self.private:
            end = END.search(line)
            if not end:
                return "", ""
            self.private = False
            line = line[end.end():]
        folded = line.lower()
        if "private key" in folded:
            pieces: list[str] = []
            pos = 0
            while begin := BEGIN.search(line, pos):
                pieces.extend((line[pos:begin.start()], "[REDACTED]"))
                end = END.search(line, begin.end())
                if not end:
                    self.private = True
                    pos = len(line)
                    break
                pos = end.end()
            if pieces:
                line = "".join(pieces) + line[pos:]
        if "://" in line:
            line = URL_AUTH.sub(r"\1[REDACTED]@", line)
            if partial:
                line = URL_FRAGMENT.sub(r"\1[REDACTED]", line)
        if "authorization" in folded:
            line = HEADER.sub(r"\1[REDACTED]", line)
        if "=" in line or ":" in line or "bearer" in folded:
            line = SECRET.sub(redact, line)
        if token_hint(line):
            line = TOKEN.sub("[REDACTED]", line)
        return line, folded

    def apply(self, part, last=True, cr=False):
        # 重叠区保留去控制串后的原文，拼接后统一识别 BEGIN、END 和凭据。
        bridge = self.bridge
        line = bridge + self.pending + self.terminal(part)
        self.bridge = self.pending = ""
        was_private = self.private
        value, folded = self.sanitize(line, not last or cr)
        if was_private and not self.private and (end := END.search(line)):
            # END 之前的正文不能再次作为下一窗的明文前缀。
            line = line[end.end():]
            bridge = ""
        if bridge and not was_private and not self.private and value.startswith(bridge):
            # 裸 CR 既可能拆开一个词，也可能紧接新帧的首个凭据。
            frame = value[len(bridge):]
            if ":" in frame or "=" in frame or "bearer" in frame.lower() or token_hint(frame):
                value = bridge + self.sanitize(frame, not last or cr)[0]
        masked = self.hidden
        sensitive = self.private or "[REDACTED]" in value
        if not last or cr:
            sensitive |= bool(INCOMPLETE.search(line.rstrip()[-128:]))
        if not last:
            # 即使此窗已隐藏，尾部也可能是另一段 PEM 的开头或结尾。
            self.pending = line[-256:]
            if not sensitive:
                value = value[:-256]
            self.hidden = masked or sensitive
        else:
            self.hidden = cr and (masked or sensitive)
            if cr:
                self.bridge = line[-256:]
        if masked:
            return "", ""
        if bridge:
            value = value[len(bridge):] if value.startswith(bridge) else "[REDACTED]"
        return value, folded


def clean(line):
    return Filter().apply(line)[0]


def safe_read(src, out, info, lines):
    """从流首扫描，选区外仍推进 PEM、控制串和凭据状态。"""
    start, end = line_range(lines)
    redactor = Filter()
    index = 1
    pending = ""

    def emit(part, separator=None):
        text, _ = redactor.apply(part, separator is not None, separator == "\r")
        if index >= start and (end is None or index <= end):
            out.write((text + (separator or "")).encode())

    class Writer:
        def write(self, chunk):
            nonlocal pending, index
            text = pending + chunk.decode("utf-8")
            pending = ""
            if chunk and text.endswith("\r"):
                text, pending = text[:-1], "\r"
            offset = 0
            for match in BREAK.finditer(text):
                while match.start() - offset > SCAN:
                    emit(text[offset:offset+SCAN])
                    offset += SCAN
                emit(text[offset:match.start()], match[0])
                index += 1
                offset = match.end()
            while len(text) - offset > SCAN:
                emit(text[offset:offset+SCAN])
                offset += SCAN
            pending = text[offset:] + pending

    read_handle(src, Writer(), info=info)
    if pending:
        emit(pending, "")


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
        self.plain_batches: deque[str] = deque(maxlen=4)
        self.follow = self.matches = self.lines = self.frames = 0
        self.in_line = self.matched = self.skip_lf = False
        self.issue = self.offset = None
        self.clipped = self.finished = False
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
                self.filter.bridge = ""
                self.filter.hidden = False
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
                    self.frame(text[pos:match.start()], cr=match[0] == "\r")
                    if match[0].endswith("\n"):
                        self.end_line()
                    pos = match.end()
                self.append(text[pos:])
        if final:
            self.finished = True
            if self.fragment or self.window or self.overlap or self.filter.pending:
                self.frame("")
            if self.in_line:
                self.end_line()

    def batch(self, parts, text):
        """整块排除诊断、位置、凭据和控制序列后，只处理可见首尾。"""
        if (len(parts) < 12 or self.mode != "diagnostic" or self.in_line
                or self.window or self.overlap or self.filter.state or self.filter.private
                or self.filter.pending or self.filter.bridge or self.filter.hidden):
            return False
        # 与 frame 的相邻重复行分支等价。只复用已完整处理且没有跨行状态的行。
        if self.previous is not None and parts.count(self.previous) == len(parts):
            self.lines += len(parts)
            self.frames += len(parts)
            if self.previous_hit:
                self.matches += len(parts)
            self.clipped = True
            return True
        if self.follow or not text.isascii() or not parts[0].isascii():
            return False
        # 首行可能有上一块的前缀。
        lines = "\n".join(parts) + "\n"
        # 以下排除条件均不依赖 ASCII 数字取值。仅缓存通过全部检查的块，
        # 比较完整字符串，输出仍使用本次原文。控制串、私钥及凭据永不入缓存。
        shape = lines.translate(MASK_DIGITS)
        if shape not in self.plain_batches:
            if (not lines.replace("\n", "").isprintable() or ":" in lines or "=" in lines
                    or "#" in lines or "-->" in lines or token_hint(lines)):
                return False
            folded = lines.lower()
            if (any(k in folded for k in HINTS) or "bearer" in folded or "private key" in folded
                    or folded.count("ts") != folded.count("ts\n") or folded.count("cs") != folded.count("cs\n")
                    or "file " in folded or "at " in folded or "\ne " in folded
                    or folded.lstrip().startswith("e ") or max(map(len, parts)) > DISPLAY):
                return False
            if len(shape) <= DEFAULTS["chunkBytes"] + DISPLAY:
                self.plain_batches.append(shape)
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

    def scan(self, part, last, cr=False):
        value, folded = self.filter.apply(part, last, cr)
        if self.overlap:
            value = self.overlap + value
            folded = value.lower()
        if not self.window:
            self.window = value[:SCAN if self.mode == "text" else DISPLAY]
        if not self.hit and (found := find_error(value, folded)):
            start = max(0, min(found.start() - 160, len(value) - DISPLAY))
            self.hit = value[start:start+DISPLAY].strip()
        if not last:
            self.clipped = True
            self.overlap = value[-256:]

    def frame(self, part, cr=False):
        self.frames += 1
        self.in_line = True
        self.append(part)
        line, self.fragment = self.fragment, ""
        cacheable = not (cr or self.window or self.overlap or self.filter.private or self.filter.state
                         or self.filter.bridge or self.filter.hidden or self.filter.pending)
        if self.mode == "diagnostic" and cacheable and line == self.previous:
            if self.previous_hit and not self.matched:
                self.matches += 1
                self.matched = True
            self.clipped = True
            return
        self.scan(line, True, cr)
        self.previous = line if cacheable and not self.filter.state and not self.filter.private else None
        self.previous_hit = bool(self.hit)
        value = self.window if self.mode == "text" else self.hit or self.window.strip()
        matched_value = self.hit
        self.clipped |= len(line) > DISPLAY
        self.window = self.hit = self.overlap = ""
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
