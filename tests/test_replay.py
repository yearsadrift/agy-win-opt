import codecs
import json
from unittest.mock import patch

from agywin import cli, replay
from agywin.common import project_id
from agywin.store import Capture, locate, runs_plan
from support import Case, PY


class Replay(Case):
    def complete(self, raw, **kwargs):
        c = Capture(self.base, **kwargs)
        c.write("stdout", raw)
        c.finish(dict(id=c.id, exitCode=0, status="completed"))
        return c

    def test_codecs(self):
        stages = [[*PY, "-c", "import os;os.write(2,'甲😀'.encode('gb18030'))"],
                  [*PY, "-c", "import os;os.write(1,'乙'.encode());os.write(2,'丙'.encode('gbk'))"]]
        output = self.invoke("run", "--mode", "diagnostic", "--encoding", "utf-16-le",
                             "--stderr-encoding", "gbk", "--stream-encoding", "stderr1=gb18030",
                             "--stream-encoding", "stdout=utf-8", "--pipeline-json", json.dumps(stages))
        run = json.loads(output.stdout)
        m = locate(self.base, run["id"])[1]
        for key, text, codec in (("stdout", "乙", "utf-8"), ("stderr", "丙", "gbk"),
                                 ("stderr1", "甲😀", "gb18030")):
            self.assertEqual(run["views"][key]["preview"], text)
            stream = m["streams"][key]
            self.assertEqual(stream["encoding"], codec)
            self.assertEqual(stream["requestedEncoding"], codec)
            self.assertEqual(stream["parserVersion"], 1)
            self.assertEqual(self.invoke("show", run["id"], "--stream", key).stdout.decode(), text)

    def test_bad_codecs(self):
        for flag in ("stderr1=gbk", "stderr=utf8", "stdout", "bad=utf-8"):
            self.invoke("run", "--stream-encoding", flag, "--", *PY, "-c", "pass", rc=125)
        self.invoke("run", "--stream-encoding", "stderr=gbk", "--stream-encoding", "stderr=utf-8",
                    "--", *PY, "-c", "pass", rc=125)
        self.assertFalse((self.base / "runs").exists())

    def test_encoding_issue(self):
        raw = b"head\n" + "中文".encode("gbk")
        c = self.complete(raw)
        row = locate(self.base, c.id)[1]["streams"]["stdout"]
        self.assertEqual(row["issueOffset"], 5)
        self.assertEqual(row["encoding"], "utf-8")
        self.invoke("show", c.id, rc=125)
        self.assertEqual(self.invoke("show", c.id, "--encoding", "gbk").stdout.decode(), "head\n中文")
        c = self.complete(codecs.BOM_UTF32_LE + "ok".encode("utf-32-le"))
        row = locate(self.base, c.id)[1]["streams"]["stdout"]
        self.assertTrue(row["bomAmbiguous"])
        self.assertEqual(row["bom"], "fffe0000")

    def test_diagnostics(self):
        d = self.diag(*PY, "-c", "import os;os.write(2,b'main.go:1:3: undefined: hello')")
        run = json.loads(self.invoke("show", d["id"], "--diagnostics").stdout)
        self.assertEqual(run["streams"].keys(), {"stdout", "stderr"})
        self.assertEqual(run["streams"]["stderr"]["rootCause"], d["views"]["stderr"]["rootCause"])
        one = json.loads(self.invoke("show", d["id"], "--stderr", "--diagnostics").stdout)
        self.assertEqual(one["streams"].keys(), {"stderr"})
        self.assertEqual(one["streams"]["stderr"]["rootCause"]["stage"], 0)

    def test_around(self):
        raw = b"0\r1\nerror: first\r\n2\npassword=hidden\nmain.go:2:4: undefined: x\n6\n7\n"
        c = self.complete(raw)
        args = ["show", c.id, "--around-error", "2", "--context", "1"]
        self.assertEqual(self.invoke(*args).stdout, b"password=hidden\nmain.go:2:4: undefined: x\n6\n")
        self.assertEqual(self.invoke(*args, "--safe").stdout, b"password=[REDACTED]\nmain.go:2:4: undefined: x\n6\n")
        self.assertEqual(self.invoke("show", c.id, "--around-error", 1, "--context", 0).stdout, b"error: first\r\n")
        for opts in (["--around-error", 0], ["--around-error", 3], ["--context", 3]):
            self.invoke("show", c.id, *opts, rc=125)

    def test_bytes(self):
        raw = "ab😀c\npassword=hidden\n".encode()
        c = self.complete(raw)
        self.assertEqual(self.invoke("show", c.id, "--raw", "--bytes", "2:5").stdout, raw[2:5])
        self.assertEqual(self.invoke("show", c.id, "--safe", "--bytes", "2:6").stdout, raw[2:6])
        self.assertNotIn(b"hidden", self.invoke("show", c.id, "--safe", "--bytes", "17:23").stdout)
        for spec in ("5:3", "0:9000", "2", ":4"):
            self.invoke("show", c.id, "--bytes", spec, "--raw", rc=125)
        self.invoke("show", c.id, "--bytes", "2:5", "--safe", rc=125)

    def test_safe_bytes_state(self):
        raw = b"-----BEGIN RSA PRIVATE KEY-----\nsecret\n-----END RSA PRIVATE KEY-----\n"
        c = self.complete(raw)
        begin = raw.index(b"secret")
        self.assertNotIn(b"secret", self.invoke("show", c.id, "--safe", "--bytes", f"{begin}:{begin+6}").stdout)

    def indexed(self):
        raw = ("a"*79 + "中😀\r\n").encode() * 26000 + b"first\nerror: end\n"
        c = Capture(self.base)
        for start in range(0, len(raw), 65536):
            c.write("stdout", raw[start:start+65536])
        c.finish(dict(status="completed", exitCode=0))
        return c, raw, c.dir / "stdout.idx"

    def test_anchors(self):
        c, raw, index = self.indexed()
        size = index.stat().st_size
        self.assertTrue(0 < size <= len(raw) * 0.005)
        plan = runs_plan(c.root, None, c.id, False)
        stored = (c.dir / "stdout.bin").stat().st_size
        self.assertLess(stored, len(raw))
        self.assertEqual(plan["releaseBytes"], stored + size)
        with patch("agywin.replay.read_handle", wraps=replay.read_handle) as read, patch("agywin.replay.sys.stdout") as out:
            self.assertEqual(cli.main(["--area", self.key, "show", c.id, "--tail", "2"]), 0)
            self.assertGreater(read.call_args.kwargs["anchor"][0], 1 << 20)
            self.assertEqual(b"".join(call.args[0] for call in out.buffer.write.call_args_list), b"first\nerror: end\n")
        self.assertEqual(self.invoke("show", c.id, "--around-error", 1, "--context", 0).stdout, b"error: end\n")
        self.complete(b"ok", hours=0)
        self.assertFalse(c.dir.exists())

    def test_index_drift(self):
        c, _, index = self.indexed()
        index.write_bytes(bytes(index.stat().st_size))
        for option in (["--tail", 2], ["--diagnostics"], ["--bytes", "0:1", "--raw"]):
            self.assertFalse(self.invoke("show", c.id, *option, rc=125).stdout)
        self.assertIn("evidence_drift", str(self.complete(b"ok", hours=0).issues))
        self.assertTrue(index.exists())

    def test_index_identity(self):
        c, _, index = self.indexed()
        prev = index.rename(self.base / "old")
        index.write_bytes(prev.read_bytes())
        self.invoke("show", c.id, "--raw", rc=125)

    def test_integrity_before_slice(self):
        c, _, _ = self.indexed()
        with (c.dir / "stdout.bin").open("r+b") as f:
            f.write(b"B")
        for args in (["--bytes", "100:101", "--raw"], ["--around-error", 1], ["--diagnostics"]):
            self.assertFalse(self.invoke("show", c.id, *args, rc=125).stdout)

    def test_quota(self):
        import zlib
        raw = b"x" * (1 << 20)
        c = self.complete(raw, cap=len(zlib.compress(raw, 1, wbits=31)))
        self.assertFalse((c.dir / "stdout.idx").exists())
        self.assertEqual(locate(self.base, c.id)[1]["capture"], "complete")

    def test_runs(self):
        work = self.put("input", "project/a").parent
        self.complete(b"other")
        def own():
            return self.complete(b"run", project=project_id(work))
        own()
        last = own()
        cmd = ["--workspace", work, "runs", "list"]
        rows = json.loads(self.invoke(*cmd, "--limit", 1).stdout)["runs"]
        self.assertEqual([r["id"] for r in rows], [last.id])
        self.assertEqual(set(rows[0]), {"id", "status", "exitCode", "started", "bytes", "capture"})
        self.assertEqual(len(json.loads(self.invoke(*cmd).stdout)["runs"]), 2)
        self.invoke(*cmd, "--limit", 0, rc=125)

    def test_latest(self):
        first, second = Capture(self.base), Capture(self.base)
        try:
            message = self.invoke("show", "latest", "--meta", rc=125).stderr.decode()
            self.assertIn("歧义", message)
            for c in (first, second):
                self.assertIn(c.id, message)
                c.write("stdout", b"done")
        finally:
            for c in (first, second):
                c.finish(dict(status="completed", exitCode=0))
        self.invoke("show", "latest", "--raw", rc=125)
        self.assertEqual(self.invoke("show", second.id, "--raw").stdout, b"done")
