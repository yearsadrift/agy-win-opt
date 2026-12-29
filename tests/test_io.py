import io
import subprocess as sp

from agywin.encoding import BOMS, CHUNK, inspect, read, splice
from agywin.common import sha
from agywin.diagnostics import Preview
from support import Case, PY


class Encoding(Case):
    def roundtrip(self, name, mark=b""):
        text = "中文\r\nA\n冬\r尾"
        raw = mark + text.encode(name)
        file = self.put(raw)
        info = inspect(file, name)
        self.assertEqual(info["sha256"], sha(raw))
        self.assertEqual(info["bom"], mark.hex())
        self.assertEqual(info["newlines"], dict(crlf=1, lf=1, cr=1, terminal=False))
        output = io.BytesIO()
        read(file, output, name)
        self.assertEqual(output.getvalue(), text.encode())
        a = len(mark) + len("中文\r\n".encode(name))
        b = a + len("A".encode(name))
        splice(file, sha(raw), a, b, "修改", name)
        self.assertEqual(file.read_bytes(), raw[:a] + "修改".encode(name) + raw[b:])

    def test_E01_utf8(self):
        self.roundtrip("utf-8")

    def test_E02_bom(self):
        self.roundtrip(*reversed(BOMS[-1]))

    def test_E03_gbk(self):
        self.roundtrip("gbk")
        f = self.put("中文".encode("gbk"))
        self.assertEqual(inspect(f)["kind"], "ambiguous")
        self.assertEqual(self.invoke("read", "--encoding", "gbk", f).stdout, "中文".encode())
        self.invoke("read", f, rc=125)

    def test_E04_gb18030(self):
        self.roundtrip("gb18030")
        f = self.put("𠀀😀".encode("gb18030"))
        self.assertEqual(inspect(f)["encoding"], "gb18030")

    def test_E05_utf16(self):
        for mark, name in BOMS[2:4]:
            self.roundtrip(name, mark)
            self.assertEqual(inspect(self.put(mark + "中".encode(name)))["encoding"], name)

    def test_E06_utf32(self):
        for mark, name in BOMS[:2]:
            self.roundtrip(name, mark)
            self.assertEqual(inspect(self.put(mark + "中".encode(name)))["encoding"], name)

    def test_bomless_utf16(self):
        f = self.put("ABC中文".encode("utf-16-le"))
        self.assertIn("utf-16-le", inspect(f)["unicodeHints"])
        self.assertEqual(
            self.invoke("read", "--encoding", "utf-16-le", f).stdout, "ABC中文".encode()
        )

    def test_E07_ascii(self):
        for s in [b"", b"ascii\r\n", b"1\n2"]:
            f = self.put(s)
            self.assertEqual(inspect(f)["kind"], "ascii")
            out = io.BytesIO()
            read(f, out)
            self.assertEqual(out.getvalue(), s)

    def test_E08_invalid(self):
        f = self.put(b"abc\xff\xfe")
        p = self.invoke("read", "--encoding", "utf-8", f, rc=125)
        self.assertEqual(p.stdout, b"")
        self.assertIn(b"UnicodeDecodeError", p.stderr)
        view = Preview("text")
        view.feed(b"ok\n\xffabc")
        self.assertTrue(view.result()["issue"])

    def test_E09_mixed_stream(self):
        d = self.diag(
            *PY,
            "-c",
            "import os;os.write(1,'中文'.encode('gbk'));os.write(2,'错误😀'.encode())",
            opts=["--encoding", "gbk", "--stderr-encoding", "utf-8"],
        )
        self.assertEqual(d["views"]["stdout"]["preview"], "中文")
        self.assertEqual(d["views"]["stderr"]["preview"], "错误😀")

    def test_E10_incremental(self):
        for mark, name in BOMS:
            p = Preview("text")
            for b in mark + "中文😀".encode(name):
                p.feed(bytes([b]))
            self.assertEqual(p.result()["preview"], "中文😀")

    def test_E11_unicode(self):
        raw = "😀𠀀e\u0301\r\n".encode()
        self.assertEqual(self.invoke("read", "--encoding", "utf-8", self.put(raw)).stdout, raw)

    def test_E12_binary(self):
        buf = bytes(range(256)) * 512
        file = self.put(buf)
        self.assertEqual(inspect(file)["kind"], "binary_or_invalid")
        self.assertEqual(self.invoke("read", "--raw", file).stdout, buf)
        p = self.invoke(
            "run",
            "--data",
            "binary",
            "--stdin",
            file,
            "--",
            *PY,
            "-c",
            "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read())",
        )
        self.assertEqual(p.stdout, buf)

    def test_E13_crlf_boundary(self):
        raw = b"x" * (CHUNK - 1) + b"\r\nB\nC\rZ"
        f = self.put(raw)
        self.assertEqual(inspect(f)["newlines"]["crlf"], 1)
        out = io.BytesIO()
        read(f, out, lines="2:3")
        self.assertEqual(out.getvalue(), b"B\nC\r")
        with self.assertRaises(ValueError):
            splice(f, sha(raw), CHUNK, CHUNK, "!", "utf-8")

    def test_E14_progress(self):
        view = Preview("diagnostic")
        view.feed(b"1%\r" * 5000 + b"100%\rdone\n")
        self.assertEqual(view.result()["preview"], "1%\n100%\ndone")

    def test_E15_no_eol_drift(self):
        f = self.put("a中")
        with self.assertRaises(UnicodeDecodeError):
            splice(f, sha(f.read_bytes()), 2, 3, "a", "utf-8")
        with self.assertRaises(ValueError):
            splice(f, "old", 0, 1, "t", "utf-8")
        self.assertEqual(f.read_bytes(), "a中".encode())

    def test_E16_python_isolation(self):
        for flag in ("-I", "-E"):
            p = self.invoke(
                "run",
                "--no-store",
                "--",
                "python",
                flag,
                "-B",
                "-S",
                "-X",
                "utf8",
                "-c",
                "print('中文😀',end='')",
            )
            self.assertEqual(p.stdout, "中文😀".encode())

    def test_E17_detached(self):
        for flag in (sp.DETACHED_PROCESS, sp.CREATE_NO_WINDOW):
            p = self.invoke(
                "run",
                "--no-store",
                "--",
                *PY,
                "-c",
                "print('😀',end='');exit_code=17;raise SystemExit(exit_code)",
                rc=17,
                flags=flag,
            )
            self.assertEqual(p.stdout, "😀".encode())
