"""固定字节数、可流式生成的双流夹具。"""

import os
from pathlib import Path
import random
import sys
import threading
import time

ROOTS = (
    "Traceback (most recent call last):\nValueError: root-python",
    "error[E0308]: root-rust",
    "main.ts:8:4 error TS2322: root-ts",
    "panic: root-go",
    "app.cs(7,9): error CS1002: root-dotnet",
    "Caused by: IOException: root-java",
)
SEED = 20261229
REPEATED = tuple(f"error: root-duplicate-{i}" for i in range(4))


def slow_log(size, kind):
    if kind == "long_line":
        suffix = b" error: root-long-line\n"
        block = b"." * 65536
    else:
        suffix = b""
        block = b"".join(line.encode().ljust(255) + b"\n" for line in REPEATED) * 64
    remaining = size - len(suffix)
    while remaining:
        remaining -= os.write(1, block[:remaining])
    if suffix:
        os.write(1, suffix)
    sys.exit(1)


def log(size, varied=False):
    rng = random.Random(SEED)
    piece = ("compiling src/组" + str(rng.randrange(10000)) + " " + "." * 206 + "\n").encode()
    block = piece * 256
    remaining = size
    turn = 0
    for i, text in enumerate(ROOTS):
        tag = (text + "\n").encode()
        os.write(1, tag)
        remaining -= len(tag)
        n = remaining if i == len(ROOTS) - 1 else size // len(ROOTS) - 256
        while n > 0:
            k = min(n, len(block))
            if varied:
                block = b"".join(
                    f"{turn:08}/{n:03} build ".encode() + b"src/module-" + b"x" * 196 + b".ts\n"
                    for n in range(256)
                )
                turn += 1
                k = min(n, len(block))
            os.write(1, block[:k] if k == len(block) else block[: k - 1] + b"\n")
            remaining -= k
            n -= k
    sys.exit(1)


if __name__ == "__main__":
    cmd, *rest = sys.argv[1:]
    if cmd in ("log", "varied"):
        log(int(rest[0]), cmd == "varied")
    elif cmd in ("long_line", "many_errors"):
        slow_log(int(rest[0]), cmd)
    elif cmd == "dual":

        def emit(fd):
            for _ in range(128):
                os.write(fd, bytes([fd]) * 65536)

        t = threading.Thread(target=emit, args=(2,))
        t.start()
        emit(1)
        t.join()
    elif cmd == "side":
        with Path(rest[0]).open("ab") as f:
            f.write(b"1")
        os.write(1, b"one\r\ntwo\nthree\r")
        os.write(2, b"error: root\n")
    elif cmd == "grand":
        import subprocess

        child = subprocess.Popen(
            [sys.executable, "-I", "-B", "-S", "-c", "import time;time.sleep(60)"]
        )
        print(child.pid, flush=True)
        if rest:
            time.sleep(60)
    elif cmd == "idle":
        time.sleep(30)
