"""诊断与运行存证的对抗样本。"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import time
from unittest.mock import patch

from agywin.common import DEFAULTS, data, lock, project_id, ROOT, sha
from agywin.diagnostics import Preview, clean
from agywin.store import Capture, file_id, locate, prune, reading, records, StorageFull
from support import Case, PY


def view(*chunks):
    p = Preview("diagnostic")
    for chunk in chunks:
        p.feed(chunk.encode() if isinstance(chunk, str) else chunk)
    return p.result()


class Logs(Case):
    def test_batch_cache_boundaries(self):
        p = Preview("diagnostic")
        for n in (1, 2):
            p.feed("".join(f"build {n}-{i:02} ok\n" for i in range(24)).encode())
        p.feed(b"-----BEGIN SYNTHETIC PRIVATE KEY-----\n")
        p.feed(b"build 3-00 ok\n" * 24)
        p.feed(b"-----END SYNTHETIC PRIVATE KEY-----\n")
        p.feed(b"error: password=SYNTHETIC_VALUE\n")
        p.feed(b"error: password=SYNTHETIC_VALUE\n" * 24)
        p.feed(b"error: public\n")
        result = p.result()
        self.assertEqual((result["frames"], result["physicalLines"]), (100, 100))
        self.assertEqual((result["matchedLines"], result["uniqueMatches"]), (26, 2))
        self.assertIn("build 2-23 ok", result["preview"])
        self.assertNotIn("build 3", result["preview"])
        self.assertNotIn("SYNTHETIC_VALUE", str(result))
        self.assertIn("error: public", result["preview"])

    def test_secret_cut_points(self):
        sentinel = "SYNTHETIC_DO_NOT_PRINT"
        long_user = "."*3700 + " https://" + "u"*400 + ":" + sentinel + "@invalid.test error: hidden"
        self.assertNotIn(sentinel, str(view(long_user)))
        for label in ("password=", "Authorization: Bearer ", "Bearer ", "ghp_", "github_pat_",
                      "glpat-", "xoxb-", "sk-",
                      "https://fixture:", "client_secret="):
            secret = label + sentinel + ("@invalid.test" if "://" in label else "")
            for cut in range(1, len(secret)):
                prefix = "中" + "."*(4094-cut) + " "
                body = (prefix + secret + " error: root\n").encode()
                d = view(body[:2], body[2:4098], body[4098:])
                self.assertNotIn(sentinel, str(d), (label, cut))
                raw = (("x"*(65535-cut)) + " " + secret + "\n").encode()
                self.assertNotIn(sentinel, str(view(raw[:65536], raw[65536:])), (label, cut))
                cr = secret[:cut] + "\r" + secret[cut:]
                self.assertNotIn(sentinel, str(view("error: "+cr)), (label, cut))
        d = view("error: password=" + "x"*16000 + sentinel + " error: hidden\nerror: public")
        self.assertNotIn(sentinel, str(d))
        self.assertIn("public", str(d))

    def test_pem_cut_points(self):
        begin = "-----BEGIN SYNTHETIC PRIVATE KEY-----"
        end = "-----END SYNTHETIC PRIVATE KEY-----"
        for cut in range(1, len(begin)):
            for size in (4096, 65536):
                head = "中" + "."*(size-cut-1)
                text = head + begin + "\r\nerror: SYNTHETIC_BODY\r\n" + head + end + "\nerror: public"
                raw = text.encode()
                d = view(raw[:1], raw[1:size], raw[size:size+2], raw[size+2:])
                self.assertNotIn("SYNTHETIC_BODY", str(d), (size,cut))
                self.assertEqual(d["firstError"], "error: public")
            d = view(begin[:cut] + "\r", begin[cut:] + "\rSYNTHETIC_BODY\r" + end + "\nerror: public")
            self.assertNotIn("SYNTHETIC_BODY", str(d))
            self.assertIn("public", d["preview"])
            d = view(begin + "\nSYNTHETIC_BODY\n" + end[:cut] + "\r" + end[cut:] + "\nerror: public")
            self.assertEqual(d["firstError"], "error: public")

    def test_hidden_window_still_tracks_pem(self):
        for quote in ("'", '"'):
            self.assertNotIn("SYNTHETIC", str(view("error: password=" + quote + "SYNTHETIC_X\\")))
        for label in ("password=", "Bearer ", "ghp_"):
            for separator in ("\r", "\t"):
                raw = "progress" + separator + label + "SYNTHETIC_VALUE"
                self.assertNotIn("SYNTHETIC", str(view(raw)))
        for split in ("", "\r"):
            raw = ("password=fake ".ljust(4080, ".") + "-----BEGIN RSA P" + split +
                   "RIVATE KEY-----\nerror: SYNTHETIC_BODY\n" + "x"*4010 +
                   "SYNTHETIC_PREFIX-----END RSA PRIVATE KEY-----" + "y"*300 + "\n"
                   + "."*3700 + " password=" + " "*386 + "SYNTHETIC_VALUE error: hidden\n")
            self.assertNotIn("SYNTHETIC", str(view(raw)))
            c = Capture(self.base)
            c.write("stdout", raw.encode())
            c.finish(dict(status="completed"))
            self.assertNotIn(b"SYNTHETIC", self.invoke("show", c.id, "--safe").stdout)

    def test_environment_credentials(self):
        secret = "SYNTHETIC_ENV_VALUE"
        labels = ("DB_PASSWORD", "MYSQL_PASSWORD", "API_TOKEN", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY")
        line = "error: E_TEST " + " ".join(key + "=" + secret for key in labels)
        script = self.put(f"print({line!r})\n", "emit.py")
        for flags in (["--sensitive"], []):
            result = self.diag(*PY, script, opts=flags)
            self.assertNotIn(secret, str(result))
            stream = result["views"]["stdout"]
            for part in ("preview", "firstError", "firstDiagnostic", "rootCause"):
                self.assertIn("E_TEST", str(stream[part]))
                self.assertIn("[REDACTED]", str(stream[part]))
            if flags:
                self.assertEqual(result["capture"], "disabled")
                self.assertFalse((self.base / "runs").exists())
            else:
                self.assertEqual(result["capture"], "complete")
                show = ("show", result["id"])
                self.assertIn(secret.encode(), self.invoke(*show, "--raw").stdout)
                safe = self.invoke(*show, "--safe").stdout
                self.assertNotIn(secret.encode(), safe)
                self.assertEqual(safe.count(b"[REDACTED]"), len(labels))
                self.assertNotIn(secret.encode(), self.invoke(*show, "--diagnostics").stdout)

    def test_environment_window(self):
        sentinel = "SYNTHETIC_ENV_VALUE"
        for key in ("db_password", "App_API_TOKEN", "AWS_SECRET_ACCESS_KEY"):
            field = key + "='" + sentinel + "'"
            for cut in range(1, len(field)):
                raw = "." * (4095-cut) + " " + field + " error: end\n"
                self.assertNotIn(sentinel, str(view(raw)), (key, cut))
                self.assertNotIn(sentinel, str(view(field[:cut] + "\r" + field[cut:])), (key, cut))
            long = ("error: " + key + " " * 200 + "=").ljust(4096) + sentinel + "\nerror: public\n"
            self.assertNotIn(sentinel, str(view(long)))
            c = Capture(self.base)
            c.write("stdout", long.encode())
            c.finish(dict(status="completed"))
            safe = self.invoke("show", c.id, "--safe").stdout
            self.assertNotIn(sentinel.encode(), safe)
            self.assertIn(b"public", safe)
        plain = "token=0 tokenizer=ok passwordless=ok mytoken=x AWS_SECRET_ACCESS_KEY_ID=x"
        self.assertEqual(clean(plain), plain)
        self.assertEqual(clean("API_TOKEN=0"), "API_TOKEN=[REDACTED]")

    def test_no_false_redaction(self):
        from fixture import ROOTS
        for line in (*ROOTS, "token=0", "GET https://localhost:8080/api 200",
                     "cargo build --release", "npm test: 0 errors", "编译 src/模块.cs"):
            for frame in line.splitlines():
                self.assertEqual(clean(frame), frame)
            self.assertNotIn("[REDACTED]", view(line)["preview"])
        d = view(("build passed\n"*15) + "ghp_SYNTHETIC_SAMPLE\n")
        self.assertNotIn("SYNTHETIC_SAMPLE", str(d))

    def test_show_safe(self):
        c = Capture(self.base)
        raw = ("."*4090 + "-----BEGIN SYNTHETIC PRIVATE KEY-----\n"
               "SYNTHETIC_BODY\n-----END SYNTHETIC PRIVATE KEY-----\r\n"
               "Authorization: Bearer SYNTHETIC_AUTH\r"
               "https://user:SYNTHETIC_URL@invalid.test\n"
               "\x1b]8;;SYNTHETIC_OSC\x07公开😀\n").encode()
        c.write("stdout", raw)
        c.finish(dict(status="completed"))
        args = ["show", c.id, "--safe", "--encoding", "utf-8"]
        for options in ([], ["--lines", "2:6"], ["--tail", "5"]):
            out = self.invoke(*args, *options).stdout.decode()
            self.assertNotIn("SYNTHETIC", out)
            self.assertIn("公开😀", out)
            self.assertNotIn("\x1b", out)
        self.assertEqual(self.invoke(*args, "--lines", "2:2").stdout, b"\n")
        self.assertEqual(self.invoke("show", c.id, "--raw").stdout, raw)
        denied = self.invoke("show", c.id, "--safe", "--raw", rc=125)
        self.assertIn("--safe", json.loads(denied.stderr)["message"])

    def test_safe_long_line_and_control_boundaries(self):
        c = Capture(self.base)
        body = ("."*65525 + " password=" + "x"*90000 + "SYNTHETIC_TAIL\r\n"
                + "normal 😀\r\n" + "plain"*16000).encode()
        c.write("stdout", body)
        c.finish(dict(status="completed"))
        out = self.invoke("show", c.id, "--encoding", "utf-8", "--safe").stdout
        self.assertNotIn(b"SYNTHETIC_TAIL", out)
        self.assertTrue(out.endswith(("normal 😀\r\n"+"plain"*16000).encode()))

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

    def test_eight_projects_full_region(self):
        projects = [f"{n:064x}" for n in range(10, 18)]
        template = self.complete(b"x", project=projects[0])
        doc = json.loads(template.meta.read_bytes())
        ids = {template.id}
        for i in range(1, 512):
            rid = f"{i:032x}"
            ids.add(rid)
            folder = template.root / rid
            folder.mkdir()
            (folder / "lease").touch()
            for key, content in (("stdout", b"x"), ("stderr", b"")):
                with (folder / (key + ".bin")).open("xb") as f:
                    f.write(content)
                    doc["streams"][key].update(file_id(f))
            (folder / "meta.json").write_bytes(data(dict(doc, id=rid, project=projects[i % 8])))
        counts = {}
        for rid in ids:
            owner = json.loads((template.root / rid / "meta.json").read_bytes())["project"]
            counts[owner] = counts.get(owner, 0) + 1
        self.assertEqual(counts, dict.fromkeys(projects, 64))
        with self.assertRaises(StorageFull):
            Capture(self.base, hours=0, project="b"*64)
        self.assertEqual({p.name for p in template.root.iterdir()}, ids | {".lock"})
        old = json.loads(template.meta.read_bytes())
        template.meta.write_bytes(data(dict(old, started=time.time()-90000)))
        after = self.complete(project="b"*64)
        self.assertEqual({p.name for p in template.root.iterdir()},
                         (ids - {template.id}) | {".lock", after.id})

    def test_replaced_or_modified_stream_is_preserved(self):
        a, b = self.complete(), self.complete()
        stream = a.dir / "stdout.bin"
        foreign = stream.rename(self.base / "original")
        stream.write_bytes(foreign.read_bytes())
        (b.dir / "stdout.bin").write_bytes(b"other")
        after = self.complete(hours=0)
        for c in (a, b):
            self.assertIn(dict(id=c.id, reason="evidence_drift"), after.issues)
            self.assertEqual(len(list(c.dir.iterdir())), 4)
            self.invoke("show", c.id, "--raw", rc=125)
        with self.assertRaises(StorageFull):
            Capture(self.base, cap=10, hours=0)

    def test_legacy_streams(self):
        c = self.complete()
        doc = json.loads(c.meta.read_bytes())
        doc["schema"] = 2
        for entry in doc["streams"].values():
            for field in ("compression", "originalBytes", "originalSha256"):
                entry.pop(field)
            self.assertEqual(len(entry.pop("volumeSerial")), 16)
            self.assertEqual(len(entry.pop("fileId")), 32)
        c.meta.write_bytes(data(doc))
        self.assertEqual(self.invoke("show", c.id, "--raw").stdout, b"hello")
        self.complete(hours=0)
        self.assertFalse(c.dir.exists())

    def test_hard_limits_and_foreign_capacity(self):
        for flag, value in (("--hours", 25), ("--max-bytes", 1 + (1 << 30))):
            self.invoke("run", flag, value, "--", *PY, "-c", "pass", rc=125)
        self.assertFalse((self.base / "runs").exists())
        c = self.complete(b"abc", project="a"*64)
        with self.assertRaises(ValueError):
            Capture(self.base, cap=0, project="a"*64)
        self.assertTrue(c.meta.exists())
        with self.assertRaisesRegex(StorageFull, "容量"):
            Capture(self.base, cap=3, hours=0, project="b"*64)
        self.assertTrue(c.meta.exists())
        old = json.loads(c.meta.read_bytes())
        c.meta.write_bytes(data(dict(old, started=1)))
        with reading(self.base, c.id, "a"*64), self.assertRaises(StorageFull):
            Capture(self.base, cap=3, hours=0, project="b"*64)
        self.complete(b"def", cap=3, project="b"*64)
        self.assertFalse(c.meta.exists())

    def test_concurrent_projects(self):
        jobs = [Capture(self.base, cap=1000, project=f"{i:064x}") for i in range(4)]
        def send(c):
            c.write("stdout", b"x"*400)
            c.finish(dict(status="completed"))
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(send, jobs))
        self.assertEqual(sum(c.saved["stdout"] for c in jobs), 1000)
        self.assertTrue(all(c.meta.is_file() for c in jobs))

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
        for key, value in (("started","0"), ("started",True), ("status",[]), ("schema",4),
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

    def test_interrupt_during_finalize(self):
        c = Capture(self.base)
        c.write("stdout", b"saved")
        with patch("agywin.store.lock", side_effect=[KeyboardInterrupt, lock(c.lock)]):
            c.finish(dict(id=c.id, status="completed"))
        m = locate(self.base, c.id)[1]
        self.assertTrue(m["cancelled"])
        self.assertEqual(m["exitCode"], 130)
        self.assertEqual(self.invoke("show", c.id, "--raw").stdout, b"saved")

    def test_interrupt_during_flush(self):
        for partial in (False, True):
            c = Capture(self.base)
            c.write("stdout", b"")
            c.flush("stdout")
            f = c.files["stdout"]
            write = f.write
            def interrupt(buf):
                if partial:
                    write(buf[:13])
                raise KeyboardInterrupt
            payload = b"x" * (1 << 20)
            with patch.object(f, "write", interrupt):
                self.assertRaises(KeyboardInterrupt, c.write, "stdout", payload)
            c.finish(dict(status="cancelled", cancelled=True, cancelReason="KeyboardInterrupt",
                          exitCode=130, id=c.id))
            self.assertEqual(locate(self.base, c.id)[1]["capture"], "complete")
            self.assertEqual((c.dir / "stdout.bin").read_bytes(), payload)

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
