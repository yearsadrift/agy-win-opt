"""从真实 CLI 及句柄边界验证只读路径、补丁和快照。"""

import codecs
from contextlib import ExitStack
import json
import os
from pathlib import Path
import stat
import subprocess as sp
from unittest.mock import patch

from agywin import paths
from agywin.common import sha
from support import Case


class Workspace(Case):
    def setUp(self):
        super().setUp()
        self.work = self.base / "项目 [a]"
        self.work.mkdir()
        self.app.extend(["--workspace", self.work])

    def send(self, *args, rc=0):
        p = self.invoke(*args, rc=rc)
        self.assertFalse(p.stderr)
        return json.loads(p.stdout)

    def info(self, *args, rc=0):
        return self.send("inspect", "--path-info", *args, rc=rc)


class Paths(Workspace):
    def test_T01_default(self):
        self.put("ok\n", self.work / "f")
        normal = self.send("inspect", "f")
        self.assertEqual(normal["sha256"], sha(b"ok\n"))
        self.assertNotIn("absolutePath", normal)
        self.assertEqual(self.info()["absolutePath"], str(self.work))

    def test_T02_identity(self):
        p = self.put("hello", self.work / "[中] 🤗")
        info = self.send("inspect", p, "--path-info")
        self.assertEqual((info["relativePath"], info["wildcards"]), (p.name, ["[", "]"]))
        self.assertTrue(info["exists"] and info["safe"] and info["nonAscii"])
        self.assertEqual(info["length"], len(str(p)) + 1)
        self.assertEqual(len(info["volumeSerial"]), 16)
        self.assertEqual(info["attributes"], p.lstat().st_file_attributes)
        p.rename(self.work / "old")
        p.write_bytes(b"hello")
        self.assertNotEqual(info["fileId"], self.info(p)["fileId"])

    def test_T03_max_path(self):
        for n in (259, 260, 261):
            info = self.info("missing/" + "x" * (n - len(str(self.work)) - 9))
            self.assertEqual(info["maxPathExceeded"], n >= 260)
            self.assertEqual(info["length"], n)
            self.assertFalse(info["exists"])
            self.assertTrue(info["safe"])
        self.assertFalse((self.work / "missing").exists())

    def test_T04_invalid(self):
        for name, attr in [("a/NUL.txt", "reservedNames"), ("Com¹.txt", "reservedNames"),
                           ("file:stream", "ads"), ("file.txt. ", "trailingDotSpace"),
                           ("*.?", "invalidChars"), ("a|<", "invalidChars")]:
            info = self.info(name, rc=1)
            self.assertTrue(info[attr], name)
            self.assertIsNone(info["exists"])
        self.assertEqual(self.info("a[1]*?", rc=1)["wildcards"], ["*", "?", "[", "]"])

    def test_T05_lexical(self):
        with patch.object(paths, "walk", side_effect=AssertionError("提前探测")):
            for name in ("../other", r"\\server\test", "C:foo", r"\\?\C:\test", str(self.base),
                         "folder/C:/escape", "NUL", "a.", "a/file:stream"):
                self.assertFalse(paths.path_info(self.work, name)["safe"], name)
            self.assertFalse(paths.path_info(self.base, "runs/abc")["safe"])

    def test_T06_ads_links(self):
        p = self.put("x", self.work / "test")
        Path(str(p) + ":extra").write_bytes(b"ads")
        self.assertTrue(self.info(p, rc=1)["ads"])
        Path(str(p) + ":extra").unlink()
        os.link(p, self.work / "second")
        self.assertEqual(self.info(p, rc=1)["links"], 2)

    def test_T07_reparse(self):
        p = self.work / "redirect"
        p.symlink_to(self.base, target_is_directory=True)
        try:
            info = self.info("redirect/secret", rc=1)
            self.assertTrue(info["symlink"] and info["reparsePoint"])
            self.assertEqual(info["blockedAt"], str(p))
            self.assertIsNone(info["exists"])
            self.assertIsNone(info["fileId"])
            with patch.object(paths, "attributes", return_value=paths.AttributeTag(
                    stat.FILE_ATTRIBUTE_REPARSE_POINT, stat.IO_REPARSE_TAG_MOUNT_POINT)):
                self.assertTrue(paths.path_info(self.work, ".")["junction"])
        finally:
            p.unlink()

    def test_T08_pin(self):
        child = self.put("hello", self.work / "child/file")
        with paths.project_root(self.work), paths.project_file(self.work, child) as f:
            self.assertRaises(OSError, child.write_bytes, b"drift")
            self.assertRaises(OSError, child.rename, self.work / "other")
            self.assertRaises(OSError, child.parent.rename, self.work / "displaced")
            self.assertEqual(f.read(), b"hello")
        with patch.object(paths, "final_path", return_value=self.base), ExitStack() as stack:
            self.assertRaises(ValueError, stack.enter_context, paths.project_file(self.work, child))


def diff(path="f", body="@@ -1 +1 @@\n-old\n+new\n"):
    return f"--- a/{path}\n+++ b/{path}\n" + body


class Changes(Workspace):
    def setUp(self):
        super().setUp()
        self.target = self.put("old\n", self.work / "f")

    def check(self, text, *args, rc=1):
        p = sp.run([*self.app, "patch", "--check", *args, "-"], input=text.encode() if isinstance(
            text, str) else text, capture_output=True, cwd=self.base, timeout=10)
        self.assertEqual(p.returncode, rc, (p.stdout, p.stderr))
        report = json.loads(p.stdout)
        self.assertEqual(report["applicable"], rc == 0)
        return report

    def verify(self, *args, rc=0):
        return self.send("verify-change", *args, rc=rc)

    def snapshot(self, *names):
        doc = self.invoke("verify-change", *names).stdout
        return self.put(doc, self.work / "base.json")

    def test_C01_file(self):
        p = self.put("甲\r\n乙\r\n", self.work / "中 [1].txt")
        raw = p.read_bytes()
        text = diff(p.name, "@@ -1,2 +1,2 @@\n 甲\r\n-乙\r\n+丙\r\n")
        patch_file = self.put(text, self.work / "a.patch")
        before = p.stat()
        result = self.send("patch", "--check", "--encoding", "utf-8", patch_file)
        entry = result["files"][0]
        self.assertEqual(entry["after"]["sha256"], sha("甲\r\n丙\r\n".encode()))
        self.assertEqual((p.read_bytes(), p.stat().st_mtime_ns), (raw, before.st_mtime_ns))
        self.assertEqual(before.st_ino, p.stat().st_ino)

    def test_C02_multi(self):
        self.put("a\nb\nc\n", self.work / "g")
        text = "diff --git a/f b/f\nindex abc..def 100644\n" + diff()
        text += diff("g", "@@ -0,0 +1 @@\n+top\n@@ -2,2 +3,2 @@ title\n-b\n+B\n c\n")
        entries = self.check(text, rc=0)["files"]
        self.assertEqual(entries[1]["after"]["sha256"], sha(b"top\na\nB\nc\n"))
        self.assertEqual(entries[1]["hunks"], 2)
        self.assertEqual(self.target.read_bytes(), b"old\n")

    def test_C03_mismatch(self):
        issue = self.check(diff().replace("old", "secret"))["issues"][0]
        self.assertEqual((issue["code"], issue["hunk"], issue["patchLine"], issue["targetLine"]),
                         ("context_mismatch", 1, 4, 1))
        self.assertNotIn("secret", str(issue))
        self.assertEqual(issue["actualSha256"], sha(b"old\n"))

    def test_C04_malformed(self):
        for text in ("", b"\xff\n", diff()[:-1], diff() + diff(), diff() + "junk\n",
                     diff().replace("-1 ", "-5 "), diff().replace("+1 ", "+4 "),
                     diff().replace("-1 ", "-1,3 "), diff().replace("b/f", "b/g"),
                     diff(body="@@ -1 +1 @@\n old\n"), diff() + "@@ -1 +1 @@\n-old\n+X\n"):
            self.assertTrue(self.check(text)["issues"])

    def test_C05_boundary(self):
        self.put("old\n", self.base / "outside")
        for path in ("../outside", "C:/system", "NUL", "f:bad", "/outside", "no-such"):
            self.check(diff(path))
        self.send("patch", "--check", self.base / "outside", rc=1)
        self.invoke("patch", "f", rc=2)
        self.assertEqual(self.target.read_bytes(), b"old\n")

    def test_C06_no_follow(self):
        (self.work / "link").symlink_to(self.target)
        self.check(diff("link"))
        self.send("patch", "--check", "link", rc=1)
        self.verify("link", rc=1)
        Path(str(self.target) + ":hidden").write_bytes(b"secret")
        self.check(diff())
        self.verify("f", rc=1)

    def test_C07_bom(self):
        self.target.write_bytes(codecs.BOM_UTF16_LE + "old\n".encode("utf-16-le"))
        after = self.check(diff(), rc=0)["files"][0]["after"]
        self.assertEqual(after["sha256"], sha(codecs.BOM_UTF16_LE + "new\n".encode("utf-16-le")))
        self.check(diff(), "--encoding", "utf-8")
        self.target.write_bytes(b"old\n")
        self.check(diff().replace("new", "\ufeffnew"))

    def test_C08_roundtrip(self):
        self.target.write_bytes("旧\n".encode("gbk"))
        text = diff().replace("old", "旧")
        self.check(text, "--encoding", "gbk", rc=0)
        self.check(text.replace("new", "🙂"), "--encoding", "gbk")
        self.target.write_bytes(b"\x00old\n")
        self.check(diff())

    def test_C09_endings(self):
        self.check(diff().replace("+new\n", "+new\r\n"))
        self.check(diff().replace("-old\n", "-old\r\n"))
        marker = "\\ No newline at end of file\n"
        self.check(diff() + marker)
        self.target.write_bytes(b"old")
        self.check(diff().replace("+new", marker + "+new") + marker, rc=0)
        self.target.write_bytes(b"old\nlast\r\n")
        self.check(diff())

    def test_C10_hash(self):
        doc = self.verify("f", "--sha256", sha(b"old\n"))
        self.assertEqual(doc["files"][0]["bytes"], 4)
        self.assertEqual(self.verify("--sha256", "a"*64, "f", rc=1)["issues"][0]["code"], "hash_mismatch")
        self.invoke("verify-change", "--sha256", "bad", "f", rc=125)

    def test_C11_syntax(self):
        for name, text in (("x.py", "if :\n"), ("x.py", "# coding:missing\nx=1\n"),
                           ("x.json", '{"bad":}'), ("x.json", "NaN"), ("x.toml", "[a")):
            self.put(text, self.work / name)
            self.assertEqual(self.verify(name, rc=1)["issues"][0]["code"], "syntax_error")
        self.put("raise Exception('never execute')\n", self.work / "x.py")
        self.assertEqual(self.verify("x.py")["files"][0]["syntax"], "python")

    def test_C12_contract(self):
        baseline = self.snapshot("f")
        self.target.write_bytes(codecs.BOM_UTF8 + b"x\r\ny")
        report = self.verify("--baseline", baseline, "f", rc=1)
        self.assertEqual({x["code"] for x in report["issues"]},
                         {"bom_changed", "newline_changed", "terminal_changed"})
        self.target.write_bytes(b"\xff\n")
        self.assertEqual(self.verify("--baseline", baseline, "f", rc=1)["issues"][0]["code"],
                         "invalid_encoding")

    def test_C13_scope(self):
        other = self.put("x\n", self.work / "other")
        baseline = self.snapshot("f", "other")
        self.target.write_bytes(b"hello\n")
        self.verify("--baseline", baseline, rc=1)
        self.verify("--baseline", baseline, "f")
        other.write_bytes(b"y\n")
        report = self.verify("--baseline", baseline, "f", rc=1)
        self.assertEqual(report["issues"], [dict(path="other", code="unexpected_file")])
        other.unlink()
        self.assertEqual(self.verify("--baseline", baseline, "f", rc=1)["issues"][0]["code"], "missing_file")

    def test_C14_baseline_guard(self):
        p = self.snapshot("f")
        doc = json.loads(p.read_bytes())
        for path in ("../outside", "f:stream", "NUL"):
            doc["files"][0]["path"] = path
            p.write_text(json.dumps(doc))
            self.invoke("verify-change", "--baseline", p, rc=125)
        self.invoke("verify-change", "--baseline", self.base / "outside", rc=125)
        self.invoke("verify-change", "../outside", rc=125)

    def test_C15_ambiguity(self):
        self.target.write_bytes(b"\xc2\xa9")
        self.verify("f", rc=1)
        self.verify("--encoding", "utf-8", "f")
        self.target.write_bytes(b"a\r\nb\n")
        self.assertEqual(self.verify("f", rc=1)["issues"][0]["code"], "mixed_newlines")

    def test_C16_first_separator(self):
        self.target.write_bytes(b"old")
        baseline = self.snapshot("f")
        marker = "\\ No newline at end of file\n"
        for sep in ("\n", "\r\n"):
            body = "@@ -1 +1,2 @@\n-old\n" + marker + "+first" + sep + "+last" + sep
            self.target.write_bytes(b"old")
            prediction = self.check(diff("f", body + marker), rc=0)["files"][0]["after"]
            self.assertEqual(self.check(diff("f", body))["issues"][0]["code"], "terminal_changed")
            self.target.write_bytes(("first" + sep + "last").encode())
            row = self.verify("--baseline", baseline, "f")["files"][0]
            self.assertEqual(row["sha256"], prediction["sha256"])
            self.target.write_bytes(("first" + sep + "last" + sep).encode())
            issues = self.verify("--baseline", baseline, "f", rc=1)["issues"]
            self.assertEqual([i["code"] for i in issues], ["terminal_changed"])
        self.target.write_bytes(b"first\rlast")
        self.assertEqual(self.verify("--baseline", baseline, "f", rc=1)["issues"][0]["code"],
                         "newline_changed")
