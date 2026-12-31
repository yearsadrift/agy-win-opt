"""增量解码、终端过滤、脱敏与诊断，只作用于展示副本。"""

from collections import deque
import re
import unicodedata

from .common import DEFAULTS, data
from .encoding import line_range, read_handle, Decoder

BEGIN = re.compile(r"-----BEGIN [\w -]{0,64}PRIVATE KEY-----", re.I)
END = re.compile(r"-----END [\w -]{0,64}PRIVATE KEY-----", re.I)
URL_AUTH = re.compile(r"([a-z][a-z0-9+.-]{0,31}://)[^\s/:@]+:[^\s/@]+@", re.I)
URL_FRAGMENT = re.compile(r"([a-z][a-z0-9+.-]{0,31}://)(?:[^\s/:@]+:[^\s/@]*|[^\s/:@]{192,})$", re.I)
HEADER = re.compile(r"""\b((?:proxy-)?authorization["']?\s*[:=]\s*)[^\r\n]+""", re.I)
TOKEN = re.compile(r"\b(?:(?:gh[pousr]_|github_pat_|glpat-|sk-|xox[baprs]-)[\w.-]{8,}"
                   r"|(?:AKIA|ASIA)[A-Z0-9]{16}\b)")
# 下划线也是单词字符。只在完整标签或环境变量的后缀处识别，避免命中普通单词。
LABEL = (r"""(?:\b|(?<=_))(?:authorization|api[_-]?key|(?:access|refresh|auth|id)[_-]?token|"""
         r"""secret[_-]?access[_-]?key|"""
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
    prefixed = match.start() > 0 and match.string[match.start() - 1] == "_"
    if not prefixed and key.lower().startswith("token") and value == "0":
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
            sensitive |= bool(INCOMPLETE.search(line.rstrip()))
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


def safe_read(src, out, info, lines, *, bounds=None, physical=False):
    """从流首扫描，选区外仍推进 PEM、控制串和凭据状态。"""
    start, end = line_range(lines)
    redactor = Filter()
    index = 1
    pending = ""

    cursor = len(bytes.fromhex(info["bom"]))
    held = ""

    def emit(part, separator=None):
        nonlocal cursor, held
        text, _ = redactor.apply(part, separator is not None, separator == "\r")
        if index < start or (end is not None and index > end):
            return
        if bounds is None:
            out.write((text + (separator or "")).encode())
            return
        # 在原始编码的坐标系选区。先过滤整个窗，不能从秘密中段重启过滤器。
        raw = held + part
        held = raw[-256:] if separator is None else ""
        raw = raw[:len(raw)-len(held)]
        codec = info["encoding"]
        for source, visible in ((raw, text), (separator or "", separator or "")):
            buf = source.encode(codec)
            left, right = max(0, bounds[0]-cursor), min(len(buf), bounds[1]-cursor)
            cursor += len(buf)
            if left >= right:
                continue
            if left == 0 and right == len(buf):
                out.write(visible.encode())
            elif source == visible:
                buf[:left].decode(codec)
                out.write(buf[left:right].decode(codec).encode())
            elif visible:
                # 只切可对齐的明文前后缀，不能还原被折叠的原文。
                prefix, _, suffix = visible.partition("[REDACTED]")
                if suffix:
                    suffix = visible.rpartition("[REDACTED]")[2]
                if (source.startswith(prefix) and right <= len(prefix.encode(codec))
                        or suffix and source.endswith(suffix) and left >= len(buf)-len(suffix.encode(codec))):
                    out.write(buf[left:right].decode(codec).encode())
                else:
                    out.write(b"[REDACTED]")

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
                index += int(not physical or match[0].endswith("\n"))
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


class Preview(Decoder):
    def __init__(self, mode, encoding="auto", *, stream="stdout", stage=0, tool="", budget=None, index=False):
        super().__init__(encoding, index=index)
        self.mode = mode
        self.events = None
        if mode == "diagnostic":
            from .parsers import Events
            self.events = Events(stream, stage, tool, budget)
        self.byte = self.char = 0
        self.raw_tail = self.line_end = ""
        self.progress = 0
        self.parsed = False
        self.shared = budget
        self.fragment = self.overlap = ""
        self.window = self.hit = ""
        self.head, self.hits = [], []
        self.primary: list[str] = []
        self.tail: deque[str] = deque(maxlen=6)
        self.latest: deque[str] = deque(maxlen=5)
        self.unique: set[int] = set()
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

    def advance(self, part):
        self.byte += len(part) if part.isascii() and not self.encoding.startswith(("utf-16", "utf-32")) else len(part.encode(self.encoding))
        self.char += len(part)

    def consume(self, text, final):
        if self.skip_lf and text:
            if text.startswith("\n"):
                self.advance("\n")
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
                if parts:
                    if self.batch(parts, text):
                        self.advance("\n".join(parts) + "\n")
                    else:
                        for part in parts:
                            self.frame(part)
                            self.advance("\n")
                            self.end_line()
                self.append(rest)
            else:
                pos = 0
                for match in BREAK.finditer(text):
                    self.frame(text[pos:match.start()], cr=match[0] == "\r")
                    self.advance(match[0])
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
                    or re.search(r"(?m)^[A-Z]{1,4}\d{3,5}\s", lines) or "___" in lines or "npm " in lines or "vite" in folded or "webpack" in folded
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
        self.progress = 0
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
        prior = self.raw_tail
        self.raw_tail = "" if last else part[-512:]
        if self.overlap or not last or len(value) > DISPLAY:
            self.line_end = value[-192:]
        if self.overlap:
            value = self.overlap + value
            folded = value.lower()
        if not self.window:
            self.window = value[:SCAN if self.mode == "text" else DISPLAY]
        found = None if self.hit else find_error(value, folded)
        if found:
            start = max(0, min(found.start() - 160, len(value) - DISPLAY))
            self.hit = value[start:start+DISPLAY].strip()
        if self.events and value and not self.parsed and (
                found or ":" in value or self.events.trace or value.lstrip().startswith(
                    ("E ", "___", "FAILED ", "Execution failed", "at ", "-->", "npm ", ">", "BUILD FAILED", "+ ", "[plugin:", "Module "))
                or (value[:1].isupper() and any(c.isdigit() for c in value[:8]))
                or value.endswith((".js", ".ts", ".tsx", ".jsx"))):
            # 展示串若已变形，只在原始窗中能明确找回的区间给出位置。
            def position(start, count):
                raw = prior + part
                offset = raw.find(value)
                if offset >= 0:
                    offset += start
                else:
                    needle = value[start:start+count].split("[REDACTED]", 1)[0]
                    offset = raw.find(needle) if needle else -1
                    if offset >= 0 and raw.find(needle, offset + 1) >= 0:
                        offset = -1
                    count = len(needle)
                b = c = end = stop = None
                if offset >= 0:
                    c = self.char - len(prior) + offset
                    b = self.byte + len(self.mark) - len(prior.encode(self.encoding)) + len(raw[:offset].encode(self.encoding))
                    end = b + len(raw[offset:offset+count].encode(self.encoding))
                    stop = c + count
                return dict(physicalLine=self.lines+1, frame=self.frames+1,
                            byteStart=b, byteEnd=end, charStart=c, charEnd=stop)

            before = self.events.budget.order
            self.events.scan(value, position, found)
            self.events.position = None
            self.parsed = before != self.events.budget.order
        self.advance(part)
        if not last:
            self.clipped = True
            self.overlap = value[-256:]

    def frame(self, part, cr=False):
        self.in_line = True
        self.append(part)
        line, self.fragment = self.fragment, ""
        cacheable = not (cr or self.window or self.overlap or self.filter.private or self.filter.state
                         or self.filter.bridge or self.filter.hidden or self.filter.pending)
        if self.mode == "diagnostic" and cacheable and line == self.previous:
            self.advance(line)
            self.frames += 1
            if self.previous_hit and not self.matched:
                self.matches += 1
                self.matched = True
            self.clipped = True
            return
        self.scan(line, True, cr)
        self.frames += 1
        parsed, self.parsed = self.parsed, False
        self.previous = line if cacheable and not self.filter.state and not self.filter.private else None
        self.previous_hit = bool(self.hit)
        value = self.window if self.mode == "text" else self.hit or self.window.strip()
        matched_value = self.hit
        self.clipped |= len(line) > DISPLAY
        if self.line_end and self.mode == "diagnostic":
            if self.window[:160] not in value and len(self.head) < 2:
                self.head.append(self.window[:160])
            if self.line_end not in value:
                self.tail.append(self.line_end)
        self.line_end = self.window = self.hit = self.overlap = ""
        if cr and not (self.previous_hit or parsed):
            self.progress += 1
            if self.progress > 1:
                self.clipped = True
                if self.tail:
                    self.tail[-1] = value[:384]
                return
        if not value:
            return
        if self.previous_hit:
            if not self.matched:
                self.matches += 1
                self.matched = True
            if self.first_error is None:
                self.first_error = matched_value
            key = hash(matched_value)
            if len(self.unique) < 4096 and (not self.shared or self.shared.unique < 4096):
                if key not in self.unique:
                    self.unique.add(key)
                    if self.shared:
                        self.shared.unique += 1
            if len(self.primary) < 8 and value not in self.primary:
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
        if len(self.head) < 2 and (not self.progress or not self.head):
            self.head.append(value[:320])
        if parsed and len(self.primary) < 8 and value not in self.primary:
            self.primary.append(value)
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
            **self.metadata(), **(self.events.result() if self.events else {}),
            terminalSequenceIncomplete=bool(self.filter.state),
            lines=self.lines, matches=self.matches, physicalLines=self.lines, frames=self.frames,
            matchedLines=self.matches, uniqueMatches=len(self.unique),
            uniqueLimitReached=len(self.unique) == 4096 or bool(self.shared and self.shared.unique >= 4096), firstError=self.first_error,
            reduced=self.clipped or self.filter.truncated or len(view)>limit or
                self.frames > view.count("\n")+1, preview=view[:limit],
        )


def fit_result(result, field="views"):
    """按实际 UTF-8 JSON 字节压缩展示副本。保留首次命中优先于重复对象。"""
    views = result[field]
    limit = 8192 if len(views) <= 2 else 16384

    def fits():
        return len(data(result)) <= limit

    if fits():
        return
    result["displayTruncated"] = True
    if field == "views":
        result.pop("streams", None)
        if fits():
            return
        result.pop("sha256", None)
        if result.get("storageWarnings"):
            result["storageWarnings"] = result["storageWarnings"][:2]
    for size in (2048, 1024, 512, 256, 128, 64, 32):
        if fits():
            return
        for view in views.values():
            view["reduced"] = True
            if len(view.get("preview", "")) > size:
                view["preview"] = view["preview"][:size]
            if view.get("firstError"):
                view["firstError"] = view["firstError"][:size]
            events = view.get("diagnostics", [])
            if len(events) > size // 128:
                del events[size // 128:]
                view["diagnosticsTruncated"] = True
            for event in [view.get("firstDiagnostic"), view.get("rootCause"), *events]:
                if event:
                    for k, v in event.items():
                        if isinstance(v, str) and k in ("message", "file", "test", "project", "task", "target", "code"):
                            event[k] = v[:size]
                    if size < 256:
                        event.pop("context", None)
    # 极端多流时省略重复对象，按观察顺序优先保留最早事件。
    for name in ("rootCause", "firstDiagnostic"):
        for v in sorted(views.values(), key=lambda x: (x.get(name) or {}).get("observed", 0), reverse=True):
            if fits():
                return
            if v.get(name):
                v[name] = None
                v["diagnosticsTruncated"] = True
    for v in reversed(views.values()):
        if fits():
            return
        if "preview" in v:
            v["preview"] = ""
            if v["firstError"]:
                v["firstError"] = v["firstError"][:8]
