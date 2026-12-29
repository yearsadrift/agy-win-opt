import json
import os
import subprocess as sp

from agywin.common import checked, area
from agywin.native import command, resolve
from support import Case, PY


class Paths(Case):
    def test_P01_unicode(self):
        f = self.put("内容", "名字 🐈 空格.txt")
        self.assertEqual(self.invoke("read", "--raw", f).stdout, f.read_bytes())

    def test_P02_literals(self):
        f = self.put("value", "中['$" + chr(96) + "].txt")
        self.assertEqual(self.invoke("read", f).stdout, b"value")

    def test_P03_batch(self):
        f = self.put("data", "[a] & % ! ^ ( ).txt")
        self.assertEqual(self.invoke("read", f).stdout, b"data")
        for ext in [".bat", ".cmd"]:
            b = self.put(b"@echo off\r\necho [%~1]\r\n", "demo [1]" + ext)
            self.assertEqual(self.invoke("run", "--", "" + str(b), "a b").stdout, b"[a b]\r\n")
            for arg in ["%TEMP%", "a&b", "x|y", "x!", "^", 'a"b']:
                with self.assertRaises(ValueError):
                    command([str(b), arg])

    def test_P04_leading_minus(self):
        f = self.put("abc", "-x.txt")
        self.assertEqual(self.invoke("read", "--", f).stdout, b"abc")
        self.assertEqual(
            self.invoke(
                "run", "--", *PY, "-c", "import sys;print(sys.argv[1],end='')", "--mode"
            ).stdout,
            b"--mode",
        )

    def test_P05_argv(self):
        args = ["", "中文 [a]", 'a"b', "C:\\space here\\", "%TEMP%", "&|^!()", "-z", "𠀀"]
        p = self.invoke(
            "run", "--", *PY, "-c", "import sys,json;print(json.dumps(sys.argv[1:]))", *args
        )
        self.assertEqual(json.loads(p.stdout), args)

    def test_P06_long(self):
        f = self.put("long", ("deepfolder/" * 30) + "file.txt")
        self.assertGreater(len(str(f)), 260)
        self.assertEqual(self.invoke("read", f).stdout, b"long")

    def test_P07_cmdline(self):
        with self.assertRaisesRegex(ValueError, "过长"):
            command(["python", "😀" * 20000])

    def test_P08_junction_loop(self):
        link = self.base / "cycle"
        sp.run(
            ["C:\\Windows\\System32\\cmd.exe", "/d", "/c", "mklink", "/J", link, self.base],
            capture_output=True,
            check=True,
        )
        try:
            with self.assertRaisesRegex(ValueError, "重解析"):
                checked(link / "cycle")
        finally:
            link.rmdir()

    def test_P09_outside(self):
        link = self.base / "other"
        box = self.base / "inside"
        box.mkdir()
        sp.run(
            ["C:\\Windows\\System32\\cmd.exe", "/d", "/c", "mklink", "/J", link, box],
            capture_output=True,
            check=True,
        )
        try:
            with self.assertRaises(ValueError):
                checked(link / "new.txt", link)
        finally:
            link.rmdir()
        for bad in ("../a", "C:abc", "NUL", "a:b", "..\\b"):
            with self.assertRaises(ValueError):
                checked(bad)
        with self.assertRaises(ValueError):
            area("../../invalid")

    def test_P10_shell_resolution(self):
        f = self.put("[Console]::Write($args[0])\nexit 7\n", "same.ps1")
        self.put("@echo wrong", "same.cmd")
        self.put(b"wrong", "same.exe")
        p = self.invoke("run", "--", f, "hello a", rc=7)
        self.assertEqual(p.stdout, b"hello a")
        with self.assertRaises(ValueError):
            resolve("same")

    def test_P11_pinned(self):
        self.assertIn("WinGet", str(resolve("rg")))
        self.put(b"bad", "rg.exe")
        self.assertEqual(self.invoke("run", "--", "rg", "--version").stdout.split()[0], b"ripgrep")
        self.invoke("run", "--", "not-a-tool", rc=125)

    def test_ps1_utf8_and_named(self):
        f = self.put(
            "param([string]$A, [string]$B)\n[Console]::Write($A + '/' + $B)\n", "编码 [1].ps1"
        )
        p = self.invoke("run", "--", f, "-B", "B😀", "-A", "中 & 文")
        self.assertEqual(p.stdout, "中 & 文/B😀".encode())

    def test_P12_unsafe_or_locked(self):
        f = self.put("ok")
        os.link(f, self.base / "second")
        with self.assertRaises(ValueError):
            checked(f)
        with self.assertRaises(ValueError):
            checked(r"\\example.invalid\share\file")
        self.invoke("read", self.base / "absent", rc=125)

    def test_readonly_and_blocked(self):
        import msvcrt
        import stat

        f = self.put("contents")
        try:
            f.chmod(stat.S_IREAD)
            self.assertEqual(self.invoke("read", f).stdout, b"contents")
        finally:
            f.chmod(stat.S_IWRITE)
        with f.open("r+b") as owner:
            msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
            p = self.invoke("read", f, rc=125)
            self.assertIn(b"error", p.stderr)
