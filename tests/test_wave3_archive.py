"""对混合版本、压缩流、索引与回收时序做磁盘级回归。"""

import gzip
import json
import os
from pathlib import Path
import subprocess as sp
import zlib
from unittest.mock import patch

from agywin import store
from agywin.common import ROOT, data, lock, open_file, sha
from agywin.encoding import ANCHOR
from support import Case, PY


class Archive(Case):
    raw = b"begin\npassword=hidden\n" + (b"log\n" * 8000) + b"error: test\nfinal\n"

    def complete(self, raw=None, **opts):
        c = store.Capture(self.base, **opts)
        c.write("stdout", self.raw if raw is None else raw)
        result = dict(status="completed", exitCode=0)
        c.finish(result)
        self.assertEqual(result["capture"], "complete", result)
        return c

    def legacy(self, raw):
        with patch.object(store, "encode", side_effect=lambda buf, method: ("none", buf)):
            c = self.complete(raw)
        doc = store.read_meta(c.dir)
        doc["schema"] = 2
        for entry in doc["streams"].values():
            for key in ("compression", "originalBytes", "originalSha256"):
                del entry[key]
        c.meta.write_bytes(data(doc))
        return c

    def expire(self, c):
        c.meta.write_bytes(data(dict(store.read_meta(c.dir), started=1)))

    def gc(self, *args, rc=0):
        result = self.invoke("runs", "gc", *args, rc=rc)
        return json.loads(result.stderr if rc else result.stdout)

    def admin(self, *args):
        p = sp.run([*PY, ROOT / "management/admin.py", *args, "--area", self.key],
                   cwd=ROOT, capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 0, p.stdout)
        return json.loads(p.stdout)

    def rejected(self, c):
        for flags in (["--meta"], ["--raw", "--bytes", "0:1"], ["--diagnostics"]):
            self.assertEqual(self.invoke("show", c.id, *flags, rc=125).stdout, b"")
        self.assertFalse(store.runs_plan(c.root, None, c.id, False)["matches"])
        self.complete(b"preserve", hours=0)
        self.assertTrue(c.meta.exists())

    def test_R01_schema(self):
        c = self.complete()
        m = json.loads(self.invoke("show", c.id, "--meta").stdout)
        s = m["streams"]["stdout"]
        disk = (c.dir / "stdout.bin").read_bytes()
        self.assertEqual((m["schema"], s["compression"]), (3, "gzip"))
        self.assertEqual(gzip.decompress(disk), self.raw)
        self.assertLess(len(disk), len(self.raw))
        self.assertEqual((s["storedBytes"], s["storedSha256"]), (len(disk), sha(disk)))
        for name in ("original", "received"):
            self.assertEqual((s[name + "Bytes"], s[name + "Sha256"]), (len(self.raw), sha(self.raw)))
        self.assertEqual(int.from_bytes(c.lock.read_bytes()[1:], "little"), len(disk))

    def test_R02_raw_fallback(self):
        for raw in (os.urandom(8192), b"", b"small"):
            c = self.complete(raw)
            s = store.read_meta(c.dir)["streams"]["stdout"]
            self.assertEqual(s["compression"], "none")
            self.assertEqual(self.invoke("show", c.id, "--raw").stdout, raw)

    def test_R03_all_modes(self):
        c = self.complete()
        def show(*args):
            return self.invoke("show", c.id, *args).stdout
        self.assertEqual(show("--raw"), self.raw)
        self.assertEqual(show("--bytes", "1:9", "--raw"), self.raw[1:9])
        self.assertEqual(show("--lines", "1:2"), b"begin\npassword=hidden\n")
        self.assertEqual(show("--safe", "--bytes", "6:21"), b"password=[REDACTED]")
        self.assertEqual(show("--tail", 2), b"error: test\nfinal\n")
        self.assertEqual(show("--around-error", 1, "--context", 1), b"log\nerror: test\nfinal\n")
        self.assertIn("error: test", json.loads(show("--errors"))["preview"])
        d = json.loads(show("--diagnostics"))["streams"]["stdout"]
        self.assertEqual(d["rootCause"]["physicalLine"], 8003)

    def test_R04_many_members(self):
        raw = ("😀文字\r\n" * 210000).encode() + b"finish\n"
        c = store.Capture(self.base)
        for start in range(0, len(raw), 65533):
            c.write("stdout", raw[start:start+65533])
        c.finish(dict(status="completed"))
        s = store.read_meta(c.dir)["streams"]["stdout"]
        self.assertGreaterEqual(s["index"]["storedBytes"], ANCHOR.size * 2)
        self.assertEqual(self.invoke("show", c.id, "--raw").stdout, raw)
        self.assertEqual(self.invoke("show", c.id, "--tail", 1).stdout, b"finish\n")

    def test_R05_truncated(self):
        c = self.complete()
        path = c.dir / "stdout.bin"
        disk = path.read_bytes()[:-1]
        path.write_bytes(disk)
        doc = store.read_meta(c.dir)
        doc["streams"]["stdout"].update(storedSha256=sha(disk), storedBytes=len(disk))
        c.meta.write_bytes(data(doc))
        self.rejected(c)

    def test_R06_digest(self):
        c = self.complete()
        doc = store.read_meta(c.dir)
        wrong = "0" * 64
        doc["sha256"]["stdout"] = wrong
        doc["streams"]["stdout"].update(originalSha256=wrong, receivedSha256=wrong)
        c.meta.write_bytes(data(doc))
        self.rejected(c)

    def test_R07_bounded(self):
        c = self.complete()
        doc = store.read_meta(c.dir)
        doc["bytes"]["stdout"] = 1
        doc["streams"]["stdout"].update(originalBytes=1, receivedBytes=1)
        c.meta.write_bytes(data(doc))
        self.rejected(c)

    def test_R08_replacement(self):
        c = self.complete()
        path = c.dir / "stdout.bin"
        old = path.rename(self.base / "old")
        path.write_bytes(old.read_bytes())
        self.rejected(c)

    def test_R09_anchor_semantics(self):
        c = self.complete(b"a\n" * (1 << 20))
        idx = c.dir / "stdout.idx"
        blob = idx.read_bytes()
        bad = ANCHOR.pack(ANCHOR.unpack_from(blob)[0], 1, 1) + blob[ANCHOR.size:]
        idx.write_bytes(bad)
        doc = store.read_meta(c.dir)
        doc["streams"]["stdout"]["index"]["storedSha256"] = sha(bad)
        c.meta.write_bytes(data(doc))
        self.rejected(c)

    def test_R10_ads(self):
        c = self.complete()
        Path(str(c.dir / "stdout.bin") + ":hidden").write_bytes(b"extra")
        self.rejected(c)

    def test_R11_gc(self):
        self.assertFalse(self.gc()["matches"])
        self.assertFalse((self.base / "runs").exists())
        own = self.complete()
        foreign = self.complete(project="a" * 64)
        current = self.complete()
        for c in (own, foreign):
            self.expire(c)
        before = {p: p.stat().st_mtime_ns for p in own.root.rglob("*")}
        plan = self.gc()
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in own.root.rglob("*")})
        self.assertNotIn(foreign.id, str(plan))
        self.assertEqual([row["id"] for row in plan["matches"]], [own.id])
        with store.reading(self.base, own.id, own.project):
            self.gc("--plan-id", plan["planId"], rc=125)
            self.assertIn("active_lease", str(self.gc()))
        result = self.gc("--plan-id", plan["planId"])
        self.assertEqual(result["removed"], 1)
        self.assertFalse(own.dir.exists())
        self.assertTrue(foreign.meta.exists() and current.meta.exists())
        self.assertEqual(int.from_bytes(own.lock.read_bytes()[1:], "little"),
                         store.usage(own.root, [])[2])
        self.gc("--plan-id", plan["planId"], rc=125)

    def test_R12_mixed(self):
        old = self.legacy(b"old\n" * 300000)
        new = self.complete()
        rows = json.loads(self.invoke("runs", "list").stdout)["runs"]
        self.assertEqual({row["id"] for row in rows}, {old.id, new.id})
        self.assertEqual(self.invoke("show", old.id, "--tail", 1).stdout, b"old\n")
        self.assertEqual(self.invoke("show", new.id, "--tail", 1).stdout, b"final\n")
        plan = self.admin("RunsPlan", "--project", old.project)
        self.assertEqual(len(plan["matches"]), 2)
        self.assertEqual(plan["releaseBytes"], sum(p.stat().st_size for p in old.root.glob("*/*")
                                                   if p.suffix in (".idx", ".bin")))
        result = self.admin("RunsPrune", "--project", old.project, "--plan-id", plan["planId"])
        self.assertEqual(result["removed"], 2)
        self.assertFalse(old.dir.exists() or new.dir.exists())

    def test_R13_automatic(self):
        old = self.legacy(b"old\n")
        new = self.complete()
        other = self.complete(project="b" * 64)
        self.complete(hours=0)
        self.assertFalse(old.dir.exists() or new.dir.exists())
        self.assertTrue(other.meta.exists())

    def test_R14_stale_plan(self):
        c = self.complete()
        self.expire(c)
        plan = self.gc()
        old = c.meta.rename(self.base / "old")
        c.meta.write_bytes(old.read_bytes())
        self.gc("--plan-id", plan["planId"], rc=125)
        self.assertTrue(c.meta.exists())

    def test_R15_handle_deletion(self):
        c = self.complete()
        self.expire(c)
        real = store.delete_on_close
        seen = []
        def deleting(f):
            if not seen:
                for p in (c.dir, c.dir / "stdout.bin", c.dir / "lease", c.meta):
                    self.assertRaises(OSError, p.rename, self.base / "swapped")
            seen.append(store.file_id(f))
            real(f)
        with patch.object(store, "delete_on_close", deleting), lock(c.lock):
            self.assertEqual(store.prune(c.root, 0, 0, project=c.project), 0)
        self.assertEqual(len(seen), 3)
        self.assertFalse(c.dir.exists())

    def test_R16_quota_prefix(self):
        buf = b"x" * store.BLOCK
        c = store.Capture(self.base, cap=len(zlib.compress(buf, 1, wbits=31)))
        c.write("stdout", buf)
        c.write("stdout", buf)
        c.finish(dict(status="completed"))
        row = store.read_meta(c.dir)["streams"]["stdout"]
        self.assertEqual(row["captureStatus"], "quota")
        self.assertEqual((row["originalBytes"], row["receivedBytes"]), (len(buf), 2 * len(buf)))
        self.assertEqual(self.invoke("show", c.id, "--raw", rc=125).stdout, buf)

    def test_R17_short_member(self):
        for first in (True, False):
            c = store.Capture(self.base)
            if not first:
                c.write("stdout", self.raw)
                c.flush("stdout")
            def short(path, mode="rb", *args, **kwargs):
                f = open_file(path, mode, *args, **kwargs)
                if mode == "xb" and path == "stdout.bin":
                    write = f.write
                    f.write = lambda buf: write(buf[:5])
                return f
            with patch.object(store, "open_file", short):
                if not first:
                    write = c.files["stdout"].write
                    c.files["stdout"].write = lambda buf: write(buf[:5])
                c.write("stdout", self.raw)
                c.finish(dict(status="completed"))
            self.assertEqual(store.read_meta(c.dir)["capture"], "short_write")
            self.assertEqual(self.invoke("show", c.id, "--raw", rc=125).stdout,
                             b"" if first else self.raw)

    def test_R18_write_validation(self):
        c = store.Capture(self.base)
        c.write("stdout", self.raw)
        c.flush("stdout")
        c.files["stdout"].close()
        p = c.dir / "stdout.bin"
        p.write_bytes(b"x" * p.stat().st_size)
        result = dict(status="completed")
        c.finish(result)
        self.assertEqual(result["capture"], "metadata_error")
        self.invoke("show", c.id, "--raw", rc=125)

    def test_R19_scoped_manifest(self):
        own = self.complete()
        foreign = self.complete(project="a" * 64)
        unknown = self.complete()
        for record in (own, foreign):
            self.expire(record)
            (record.dir / "extra.txt").write_bytes(b"keep")
        unknown.meta.write_bytes(b"{}")
        plan = self.gc()
        self.assertEqual(plan["records"], 1)
        self.assertFalse(plan["matches"])
        self.assertEqual(plan["skipped"], [dict(id=own.id, reason="manifest_mismatch")])
        for hidden in (foreign.id, foreign.project, unknown.id):
            self.assertNotIn(hidden, str(plan))
        result = self.gc("--plan-id", plan["planId"])
        self.assertEqual(result["removed"], 0)
        self.assertEqual(result["skipped"], plan["skipped"])
        self.assertTrue(all(c.meta.exists() for c in (own, foreign, unknown)))
