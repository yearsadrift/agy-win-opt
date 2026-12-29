"""项目授权、句柄、补丁和桥接退出契约。"""

import codecs
import io
import json
from pathlib import Path
from unittest.mock import patch

from agywin import common, encoding, native
from agywin.common import checked, sha
from support import Case, PY


class Boundaries(Case):
    def test_P13_drive_parts(self):
        for name in ("dir/c:/x", "dir/a:b", "dir/D:relative", "dir/evil\0txt",
                     "dir/../x", r"\\?\C:\x", r"\\.\C:\x", "dir/NUL.txt"):
            with self.subTest(name=name), patch("agywin.common.local") as fs:
                self.assertRaises(ValueError, checked, name)
                fs.assert_not_called()

    def test_P14_project_paths(self):
        f = self.put("ok", "a/input")
        other = self.put("no", "b/input")
        args = ["--workspace", f.parent]
        self.assertEqual(self.invoke(*args, "read", "input").stdout, b"ok")
        self.assertEqual(json.loads(self.invoke(*args, "inspect", "input").stdout)["bytes"], 2)
        self.invoke(*args, "read", other, rc=125)
        for opt, path in [("--stdin", other), ("--cwd", other.parent), ("--pipeline", other)]:
            rest = [] if opt == "--pipeline" else ["--", *PY, "-c", "pass"]
            self.invoke(*args, "run", opt, path, *rest, rc=125)
        out = self.invoke(*args, "run", "--stdin", "input", "--", *PY, "-c",
                          "import os,sys;print(os.path.basename(os.getcwd()),sys.stdin.read())")
        self.assertEqual(out.stdout.strip(), b"a ok")

    def test_P15_project_records(self):
        a = self.put("A", "a/in").parent
        b = self.put("B", "b/in").parent
        ids = []
        for root in (a, b):
            d = self.invoke("--workspace", root, "run", "--mode", "text", "--", *PY,
                            "-c", "print('x')")
            ids.append(json.loads(d.stdout)["id"])
        for root, expected, alien in [(a, *ids), (b, *reversed(ids))]:
            out = self.invoke("--workspace", root, "show", "latest", "--meta")
            self.assertEqual(json.loads(out.stdout)["id"], expected)
            self.invoke("--workspace", root, "show", alien, "--meta", rc=125)
            self.invoke("--workspace", root, "show", alien, "--raw", rc=125)
        self.invoke("--workspace", a, "read", self.base / "runs" / ids[0] / "stdout.bin", rc=125)

    def test_P16_no_project_policy(self):
        root = self.put("not JSON", "project/config/tool-policy.json").parents[1]
        self.put("raise RuntimeError()", "project/src/agywin/__init__.py")
        self.put("raise RuntimeError()", "project/agywin.py")
        self.put("exit 55", "project/src/agywin/script.ps1")
        self.put("'safe'", "project/demo.ps1")
        opts = ("--workspace", root, "run", "--no-store", "--")
        self.assertEqual(self.invoke(*opts, "python", *PY[1:], "-c", "print(3)").stdout.strip(), b"3")
        self.assertEqual(self.invoke(*opts, "./demo.ps1").stdout.strip(), b"safe")

    def test_P17_mapped_volume(self):
        with patch("agywin.common._drive_type", return_value=4):
            self.assertRaises(ValueError, checked, self.base)
            self.assertRaises(ValueError, native.resolve, PY[0])

    def test_P18_case_sensitive(self):
        def sensitive(h, kind, flags, size):
            self.assertEqual(kind, 23)
            flags._obj.value = 1
            return 1

        with patch("agywin.common._info", side_effect=sensitive):
            self.assertRaisesRegex(ValueError, "大小写", checked, self.base)

    def test_P19_handle_drift(self):
        f = self.put("a")
        other = self.put("b", "other")
        with patch("agywin.common.final_path", return_value=other):
            self.assertRaises(ValueError, common.contents, f)
            self.assertRaises(ValueError, common.open_file, self.base / "new", "xb")
        with f.open("rb") as handle:
            self.assertRaises(ValueError, common.verify_file, handle, f, other.stat())

    def test_P20_external_exe(self):
        for target in (self.put("x", "other.txt"), Path(r"\\server\share\app.exe"), self.base):
            with patch.object(Path, "resolve", return_value=target):
                self.assertRaises(ValueError, native.resolve, PY[0])

    def test_E18_single_handle(self):
        f = self.put(codecs.BOM_UTF8 + b"first")
        out = io.BytesIO()
        with patch.object(encoding, "open_file", wraps=common.open_file) as op:
            encoding.read(f, out)
        op.assert_called_once()
        self.assertEqual(out.getvalue(), b"first")

    def test_E19_no_drift(self):
        f = self.put(b"first")
        with common.open_file(f) as handle:
            info = encoding.inspect_handle(handle)
            self.assertRaises(OSError, f.write_bytes, b"second")
            out = io.BytesIO()
            encoding.read_handle(handle, out, info=info)
            self.assertEqual(out.getvalue(), b"first")

    def test_E20_overlapping_bom(self):
        f = self.put(codecs.BOM_UTF16_LE + "\0中".encode("utf-16-le"))
        info = encoding.inspect(f, "utf-16-le")
        self.assertTrue(info["bomAmbiguous"])
        self.assertEqual((info["bom"], info["detection"]), ("fffe", "explicit"))
        self.assertEqual(self.invoke("read", "--encoding", "utf-16-le", f).stdout, "\0中".encode())

    def test_E21_longest_mark(self):
        f = self.put(codecs.BOM_UTF32_LE + "A".encode("utf-32-le"))
        info = encoding.inspect(f)
        self.assertTrue(info["bomAmbiguous"])
        self.assertEqual(info["detection"], "longest_bom")
        self.assertEqual(info["encoding"], "utf-32-le")
        self.assertRaises(ValueError, encoding.inspect, f, "utf-8")

    def test_E22_no_new_bom(self):
        for name in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            b = "X".encode(name)
            f = self.put(b)
            self.assertRaises(ValueError, encoding.splice, f, sha(b), 0, 0, "\ufeff", name)
            self.assertEqual(f.read_bytes(), b)

    def test_E23_no_bom_drift(self):
        old = codecs.BOM_UTF16_LE + "AB".encode("utf-16-le")
        f = self.put(old)
        self.assertRaises(ValueError, encoding.splice, f, sha(old), 2, 4, "\0", "utf-16-le")
        self.assertEqual(f.read_bytes(), old)

    def test_E24_disambiguated_edit(self):
        old = codecs.BOM_UTF16_LE + "\0B".encode("utf-16-le")
        f = self.put(old)
        encoding.splice(f, sha(old), 4, 6, "C", "utf-16-le")
        self.assertEqual(f.read_bytes(), old[:4] + b"C\0")

    def test_E25_tail_two_passes(self):
        from agywin.cli import main
        d = self.diag(*PY, "-c", "print('one');print('two')")
        with (patch("agywin.cli.inspect_handle", wraps=encoding.inspect_handle) as scan,
              patch("agywin.cli.open_file", wraps=common.open_file) as op,
              patch("agywin.cli.sys.stdout") as output):
            self.assertEqual(main(["--area", self.key, "show", d["id"], "--tail", "1"]), 0)
            scan.assert_called_once()
            op.assert_called_once()
            self.assertEqual(output.buffer.write.call_args.args[0].strip(), b"two")

    def test_E26_bad_tail(self):
        d = self.diag(*PY, "-c", r"import os;os.write(1,b'good\n\xff')")
        p = self.invoke("show", d["id"], "--encoding", "utf-8", "--tail", 1, rc=125)
        self.assertFalse(p.stdout)


class Bridge(Case):
    def script(self, body, code=0):
        return self.invoke("run", "--no-store", "--", self.put(body, "rg.ps1"), rc=code)

    def test_A13_exit(self):
        self.script("cmd /d /c exit 5\nexit 13", 13)

    def test_A14_handled_native(self):
        p = self.script("cmd /d /c exit 4\nif ($LASTEXITCODE -eq 4) { 'handled' }")
        self.assertIn(b"handled", p.stdout)

    def test_A15_terminating(self):
        self.assertIn(b"boom", self.script("cmd /d /c exit 0\nthrow 'boom'", 1).stderr)

    def test_A16_nonterminating(self):
        p = self.script("cmd /d /c exit 0\nWrite-Error 'bad'\n'continued'", 1)
        self.assertIn(b"bad", p.stderr)
        self.assertIn(b"continued", p.stdout)

    def test_A17_caught_error(self):
        self.assertIn(b"ok", self.script("try { throw 'x' } catch { 'ok' }").stdout)

    def test_A18_utf8_both(self):
        p = self.script("[Console]::Write('汉😀');[Console]::Error.Write('错😀')")
        self.assertEqual((p.stdout, p.stderr), ("汉😀".encode(), "错😀".encode()))

    def test_A19_native_stderr(self):
        p = self.script("cmd /d /c 'echo note 1>&2'\n'out'")
        self.assertIn(b"note", p.stderr)
        self.assertNotIn(b"note", p.stdout)

    def test_A20_alias(self):
        d = self.diag(self.put("exit 1", "rg.ps1"), rc=1)
        self.assertEqual(d["stages"][0]["semantic"], "error")
        self.assertEqual(d["status"], "failed")
