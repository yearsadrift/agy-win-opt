"""诊断与运行存证的对抗样本。"""

import json
import os
from unittest.mock import patch

from agywin.common import DEFAULTS, data, lock, project_id, ROOT, sha
from agywin.diagnostics import Preview, clean
from agywin.store import Capture, locate, prune, reading, records
from support import Case, PY


def view(*chunks):
    p = Preview("diagnostic")
    for chunk in chunks:
        p.feed(chunk.encode() if isinstance(chunk, str) else chunk)
    return p.result()


class Logs(Case):
    def test_L01_zero_counts(self):
        for line in ("0 error(s)", "0 errors", "0 failed", "Failed: 0", "0 个错误", "NO ERROR",
                     "0 failures", "Errors: 0", "失败：0"):
            with self.subTest(line=line):
                self.assertIsNone(view(line)["firstError"])

    def test_L02_real_after_zero(self):
        for line in ("0 errors; fatal: root", "0 个错误，但异常: root", "Failed: 0; error: root",
                     "10 errors: root", "NO ERROR; failure: root"):
            self.assertIn("root",view(line)["firstError"])

    def test_L03_long(self):
        for offset in (1000, 4093, 65534, 200000):
            d = view("x"*offset+" error TS2322: root "+"x"*5000)
            self.assertIn("root", d["firstError"])
            self.assertLessEqual(len(d["firstError"]),768)
            self.assertLessEqual(len(d["preview"]),8192)

    def test_L04_bad_prefix(self):
        for tail in (b"\xff",b"\0",b"\xe4"):
            good = "error: 中\n".encode()
            d = view(good[:8], good[8:]+tail)
            self.assertEqual(d["issueOffset"],len(good))
            self.assertEqual(d["firstError"],"error: 中")
        d = view(b"\xef\xbb\xbfok\n\xe4",b"x")
        self.assertEqual(d["issueOffset"],6)
        self.assertIn("ok",d["preview"])

    def test_L05_quoted(self):
        for line in ('{"password": "two words"}', "api-key='two words'", "Authorization: token two", 'secret="two \\"words\\""',
                     'Authorization: Bearer "two words"', 'access_token=two'):
            self.assertNotIn("two", clean(line))
            self.assertNotIn("words", clean(line))
        self.assertEqual(clean("token=0"),"token=0")

    def test_L06_invisible(self):
        for separator in ("\x01", "\u200b", "\u2066", "\x1b[31m", "\x9b0m"):
            d = view("error: pass"+separator+"word=hidden")
            self.assertNotIn("hidden",str(d))
            self.assertIn("[REDACTED]",d["firstError"])

    def test_L07_private(self):
        d = view("-----BEGIN RSA PRIVATE KEY-----\r\nerror: hidden\n","hidden\n-----END RSA ",
                 "PRIVATE KEY-----\nerror: public")
        self.assertNotIn("hidden",str(d))
        self.assertEqual(d["firstError"],"error: public")

    def test_L08_controls(self):
        d = view("\x1b]8;;hidden", "\x1b\\ok\x9dhidden\x9c\n",
                 "\x90hidden\x9c\x9b31merror: here\x1b[0m\n")
        self.assertNotIn("hidden",str(d))
        self.assertEqual(d["firstError"],"error: here")
        self.assertIn("ok",d["preview"])
        self.assertNotIn("hidden",view("\x1b]"+"x"*9000+"hidden\x07")["preview"])

    def test_L09_statistics(self):
        d = view("a\rb\r", "\nerror: same\nerror: same\n\nlast")
        self.assertEqual([d[k] for k in ("physicalLines","frames","matchedLines","uniqueMatches")],
                         [5,6,2,1])

    def test_L10_strict(self):
        d = self.diag(*PY,"-c","print('hidden')",opts=["--redact-strict"])
        self.assertNotIn("hidden",str(d))
        self.assertNotIn("views",d)
        self.assertGreater(d["bytes"]["stdout"],0)
        self.assertFalse((self.base / "runs").exists())


class Evidence(Case):
    def complete(self, content=b"hello", **kwargs):
        c = Capture(self.base, **kwargs)
        c.write("stdout",content)
        c.write("stderr",b"")
        c.finish(dict(id=c.id,status="completed"))
        return c

    def test_S01_foreign_stream(self):
        for name in ("stderr16.bin","stderr99.bin","stderr1.bin","stderr00.bin","new.txt"):
            c = self.complete()
            extra = self.put(b"foreign",c.dir / name)
            after = self.complete(hours=0)
            self.assertEqual(extra.read_bytes(),b"foreign")
            self.assertIn("manifest_mismatch",str(after.issues))
            self.assertTrue(c.meta.exists())

    def test_S02_foreign_directory(self):
        c = self.complete()
        extra = self.put(b"x",c.dir / "sub" / "keep")
        after = self.complete(hours=0)
        self.assertTrue(after.issues)
        self.assertTrue(extra.exists())

    def test_S03_forged_manifest(self):
        c = self.complete()
        extra = self.put(b"x",c.dir / "stderr16.bin")
        m = json.loads(c.meta.read_bytes())
        m["managedFiles"].append(extra.name)
        c.meta.write_bytes(data(m))
        after = self.complete(hours=0)
        self.assertTrue(extra.exists())
        self.assertIn("invalid_or_orphan",str(after.issues))

    def test_S04_invalid_meta(self):
        for raw in (b"{",b"[]",b"null",b'{"id":true}'):
            c = self.complete()
            c.meta.write_bytes(raw)
            d = self.diag(*PY,"-c","print('ok')")
            self.assertEqual(d["capture"],"complete")
            self.assertTrue(d["storageWarnings"])
            self.assertEqual(locate(self.base,"latest")[1]["id"],d["id"])

    def test_S05_schema(self):
        c = self.complete()
        m = json.loads(c.meta.read_bytes())
        for key, value in (("started","0"), ("started",True), ("status",[]), ("schema",3),
                           ("managedFiles",[]), ("streams",{}), ("project","wrong")):
            c.meta.write_bytes(data(dict(m,**{key:value})))
            issues: list[dict] = []
            self.assertFalse(list(records(c.root,issues)))
            self.assertTrue(issues)

    def test_S06_orphan_quota(self):
        orphan = self.put(b"x"*21,"runs/"+"1"*32+"/nested/extra")
        c = self.complete(b"hello",cap=23)
        self.assertEqual((c.dir / "stdout.bin").read_bytes(),b"he")
        self.assertTrue(orphan.exists())

    def test_S07_interrupted(self):
        c = Capture(self.base)
        self.addCleanup(c.lease.close)
        self.assertEqual(locate(self.base,c.id)[1]["status"],"running")
        c.lease.close()
        self.assertEqual(locate(self.base,c.id)[1]["status"],"interrupted")
        self.invoke("show",c.id,"--raw",rc=125)

    def test_S08_two_hashes(self):
        c = self.complete(cap=3)
        m = locate(self.base,c.id)[1]
        s = m["streams"]["stdout"]
        self.assertEqual((s["receivedBytes"],s["storedBytes"]),(5,3))
        self.assertEqual((s["receivedSha256"],s["storedSha256"]),(sha(b"hello"),sha(b"hel")))
        self.assertEqual(s["captureStatus"],"quota")
        self.assertEqual(self.invoke("show",c.id,"--raw",rc=125).stdout,b"hel")

    def test_S09_prefix_drift(self):
        c = self.complete(cap=3)
        (c.dir / "stdout.bin").write_bytes(b"Hex")
        for flag in (["--raw"],["--errors"],["--tail","1"]):
            self.assertFalse(self.invoke("show",c.id,*flag,rc=125).stdout)

    def test_S10_short_write(self):
        for fail in (True,False):
            c = Capture(self.base,cap=10,hours=0)
            self.addCleanup(c.lease.close)
            c.write("stdout",b"")
            c.flush("stdout")
            f = c.files["stdout"]
            self.addCleanup(f.close)
            real = f.write

            def partial(buf):
                n = real(buf[:2])
                if fail:
                    raise OSError("disk full")
                return n

            with patch.object(f,"write",side_effect=partial):
                c.write("stdout",b"abcdef")
                c.flush("stdout")
            self.assertEqual(int.from_bytes(c.lock.read_bytes()[1:],"little"),2)
            c.finish({"status":"completed","id":c.id})
            self.assertEqual(locate(self.base,c.id)[1]["streams"]["stdout"]["storedSha256"],sha(b"ab"))

    def test_S11_lease(self):
        c = self.complete()
        with reading(self.base,c.id,project_id(ROOT)):
            with lock(c.lock):
                self.assertEqual(prune(c.root,0,0),5)
            self.assertTrue(c.meta.exists())
        with lock(c.lock):
            self.assertEqual(prune(c.root,0,0),0)
        self.assertFalse(c.dir.exists())

    def test_S12_record_count(self):
        with patch.dict(DEFAULTS,maxRecords=2):
            a = self.complete()
            b = self.complete()
            c = self.complete()
            self.assertFalse(a.dir.exists())
            self.assertTrue(b.dir.exists() and c.dir.exists())
            self.assertEqual(len(os.listdir(c.root)),3)
