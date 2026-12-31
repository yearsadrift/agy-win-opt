"""Git 使用临时仓库及直接构造的离线对象，不执行提交或网络操作。"""

import hashlib
import json
import os
import subprocess as sp
from unittest.mock import patch
import zlib

from agywin import bindings, cli, git_status
from agywin.common import TOOLS
from support import Case


class Git(Case):
    def setUp(self):
        super().setUp()
        self.work = self.base / "代码 [x]"
        self.work.mkdir()
        self.app.extend(["--workspace", self.work])
        self.gitdir = self.work / ".git"
        self.git("init", "-q", "-b", "main")
        self.file = self.put("old\n", self.work / "中文 [1].txt")

    def git(self, *args, raw=b""):
        return sp.run([TOOLS["git"], "-c", "core.autocrlf=false", *args],
                      cwd=self.work, env=git_status.environment(TOOLS["git"]),
                      input=raw, capture_output=True, timeout=10, check=True).stdout

    def obj(self, kind, value):
        raw = f"{kind} {len(value)}\0".encode() + value
        oid = hashlib.sha1(raw).hexdigest()
        self.put(zlib.compress(raw), self.gitdir / "objects" / oid[:2] / oid[2:])
        return oid

    def seed(self, *, conflict=False):
        blob = self.obj("blob", self.file.read_bytes())
        names = [self.file.name]
        if conflict:
            names.insert(0, self.file.name.upper())
        tree = self.obj("tree", b"".join(b"100644 " + name.encode() + b"\0" + bytes.fromhex(blob)
                                         for name in names))
        who = "Test <test@example.invalid> 1700000000 +0000"
        oid = self.obj("commit", f"tree {tree}\nauthor {who}\ncommitter {who}\n\nfixture\n".encode())
        self.put(oid + "\n", self.gitdir / "refs/heads/main")
        self.git("read-tree", "HEAD")
        return oid

    def status(self):
        return json.loads(self.invoke("git-status").stdout)

    def test_G01_unborn(self):
        before = (self.gitdir / "config").read_bytes()
        report = self.status()
        self.assertEqual(report["root"], str(self.work))
        self.assertEqual(report["branch"], "main")
        self.assertIsNone(report["head"])
        self.assertEqual(report["untracked"][0]["path"], self.file.name)
        self.assertFalse((self.gitdir / "index").exists())
        self.assertEqual(before, (self.gitdir / "config").read_bytes())

    def test_G02_staged_unstaged(self):
        self.seed()
        self.file.write_bytes(b"staged\n")
        self.git("add", "--", self.file.name)
        self.file.write_bytes(b"unstaged\n")
        idx = self.gitdir / "index"
        before = (idx.stat().st_mtime_ns, idx.read_bytes())
        status = self.status()
        self.assertEqual(status["staged"], status["unstaged"])
        self.assertEqual(status["staged"][0]["xy"], "MM")
        self.assertEqual(before, (idx.stat().st_mtime_ns, idx.read_bytes()))

    def test_G03_rename(self):
        self.seed()
        dest = self.file.rename(self.work / "新 名字[].txt")
        self.git("add", "-A")
        record = self.status()["staged"][0]
        self.assertEqual(record["kind"], "rename")
        self.assertEqual((record["path"], record["originalPath"]), (dest.name, self.file.name))
        row = json.loads(self.invoke("verify-change", "--head", dest.name).stdout)["files"][0]
        self.assertEqual(row["originalPath"], self.file.name)
        self.assertFalse(row["changed"])

    def test_G04_detached_upstream(self):
        oid = self.seed()
        self.put(oid + "\n", self.gitdir / "refs/remotes/origin/main")
        with (self.gitdir / "config").open("ab") as f:
            f.write(b'[remote "origin"]\n url = https://me:secret@example.invalid/a\n'
                    b' fetch = +refs/heads/*:refs/remotes/origin/*\n'
                    b'[branch "main"]\n remote = origin\n merge = refs/heads/main\n')
        report = self.status()
        self.assertEqual((report["upstream"], report["ahead"], report["behind"]), ("origin/main", 0, 0))
        self.assertNotIn("secret", str(report))
        self.put(oid + "\n", self.gitdir / "HEAD")
        report = self.status()
        self.assertTrue(report["detached"])
        self.assertIsNone(report["branch"])

    def test_G05_copy_conflict(self):
        raw = ("# branch.oid " + "1"*40 + "\0# branch.head dev\0# branch.ab +2 -5\0"
               "2 C. N... 100644 100644 100644 a b C90 副本 [a]\0? 旧名\0"
               "u UU N... 100644 100644 100644 100644 a b c 冲突\0").encode()
        doc = git_status.parse(raw, self.work)
        self.assertEqual((doc["ahead"], doc["behind"]), (2, 5))
        self.assertEqual(doc["conflicted"][0]["path"], "冲突")
        self.assertEqual(doc["staged"][0]["originalPath"], "? 旧名")
        self.assertEqual(doc["staged"][0]["kind"], "copy")
        self.assertRaises(ValueError, git_status.parse, raw[:-1], self.work)
        self.assertRaises(ValueError, git_status.parse, raw.partition(b"? ")[0], self.work)

    def test_G06_environment(self):
        for filename in ("git.exe", "git.cmd", "git.bat"):
            self.put(b"invalid", self.work / filename)
        env = dict(os.environ, PATH=str(self.work), GIT_DIR=str(self.base),
                   GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.fsmonitor",
                   GIT_CONFIG_VALUE_0="malicious")
        result = sp.run([*self.app, "git-status"], cwd=self.work, env=env,
                        capture_output=True, timeout=10, check=True)
        self.assertEqual(json.loads(result.stdout)["root"], str(self.work))
        self.assertFalse(result.stderr)

    def test_G07_missing(self):
        with patch.object(bindings, "candidates", return_value=iter(())), patch("subprocess.run") as run:
            self.assertRaisesRegex(bindings.ToolError, "MISSING_OPTIONAL", git_status.status, self.work)
            run.assert_not_called()
        with (patch.object(bindings, "candidates", return_value=iter(())),
              patch("agywin.cli.sys.stderr") as err):
            self.assertEqual(cli.main(["--workspace", str(self.work), "git-status"]), 125)
            self.assertEqual(json.loads(err.buffer.write.call_args.args[0])["error"], "MISSING_OPTIONAL")
        row = next(bindings.candidates("git", {}))
        with patch.object(bindings, "candidates", return_value=iter([dict(row, fileId="0"*32)])):
            self.assertRaisesRegex(bindings.ToolError, "TOOL_DRIFT", git_status.status, self.work)

    def test_G08_local_filter(self):
        with (self.gitdir / "config").open("ab") as f:
            f.write(b'[filter "bad"]\n clean = echo secret > leaked\n')
        self.put("* filter=bad\n", self.work / ".gitattributes")
        report = self.invoke("git-status", rc=125)
        self.assertNotIn(b"secret", report.stderr)
        self.assertFalse((self.work / "leaked").exists())

    def test_G09_reparse(self):
        (self.gitdir / "index").symlink_to(self.file)
        self.invoke("git-status", rc=125)
        self.invoke("verify-change", "--head", rc=125)
        (self.gitdir / "index").unlink()
        (self.work / "alias").symlink_to(self.file)
        self.invoke("verify-change", "--head", rc=125)

    def test_G10_verify_head(self):
        self.seed()
        self.file.write_bytes(b"newer\n")
        report = json.loads(self.invoke("verify-change", "--baseline", "HEAD").stdout)
        self.assertTrue(report["files"][0]["changed"])
        self.file.write_bytes(b"\xef\xbb\xbfnew\r\n")
        self.put("x\n", self.work / "other")
        report = json.loads(self.invoke("verify-change", "--head", self.file.name, rc=1).stdout)
        self.assertEqual({row["code"] for row in report["issues"]},
                         {"unexpected_file", "bom_changed", "newline_changed"})

    def test_G11_explicit_case(self):
        self.seed()
        self.assertFalse(self.status()["unstaged"])
        args = ("verify-change", "--head", self.file.name.upper())
        row = json.loads(self.invoke(*args).stdout)["files"][0]
        self.assertEqual(row["beforeSha256"], hashlib.sha256(self.file.read_bytes()).hexdigest())
        self.assertFalse(row["changed"])
        self.git("update-index", "--assume-unchanged", "--", self.file.name)
        self.file.write_bytes(b"\xef\xbb\xbfnew\r\n")
        report = json.loads(self.invoke(*args, rc=1).stdout)
        self.assertTrue(report["files"][0]["changed"])
        self.assertEqual({x["code"] for x in report["issues"]}, {"bom_changed", "newline_changed"})

    def test_G12_case_conflict(self):
        self.seed(conflict=True)
        for path in (self.file.name, self.file.name.title()):
            result = self.invoke("verify-change", "--head", path, rc=1)
            self.assertIn("ambiguous_head_path", {x["code"] for x in json.loads(result.stdout)["issues"]})
