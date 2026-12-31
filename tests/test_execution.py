import ctypes as ct
import json
import time
from unittest.mock import patch

from agywin import cli, native
from agywin.common import digest, lock, sha
from agywin.diagnostics import Preview
from agywin.native import semantic
from agywin.store import Capture, locate
from support import Case, PY, FIX
from fixture import ROOTS


class Execute(Case):
    def inline(self, *args, rc=0):
        with patch("agywin.runner.send") as send:
            actual = cli.main(["--area", self.key, "run", "--mode", "diagnostic",
                               "--cwd", str(self.base), *map(str, args)])
        self.assertEqual(actual, rc)
        return send.call_args.args[0]

    def test_cancel_grandchild_and_query(self):
        real = Preview.feed
        def interrupt(view, chunk, *args):
            real(view, chunk, *args)
            if chunk:
                raise KeyboardInterrupt
        with patch.object(Preview, "feed", interrupt):
            d = self.inline("--timeout", 8, "--", *FIX, "grand", "wait", rc=130)
        m = json.loads(self.invoke("show", d["id"], "--meta").stdout)
        self.assertEqual((m["status"], m["exitCode"], m["cancelled"]), ("cancelled", 130, True))
        self.assertEqual((m["jobActiveProcesses"], m["terminationScope"]), (0, "job"))
        self.assertEqual(m["cancelReason"], "KeyboardInterrupt")
        self.assertTrue(m["terminationConfirmed"] and m["sideEffectsUncertain"])
        self.assertEqual(m["capture"], "complete")
        self.assertEqual(m["stages"], d["stages"])
        self.assertIsInstance(m["stages"][0]["exitCode"], int)
        pid = int(self.invoke("show", d["id"], "--raw").stdout)
        ker = ct.windll.kernel32
        ker.OpenProcess.restype = ct.c_void_p
        if h := ker.OpenProcess(0x100000, False, pid):
            try:
                self.assertEqual(ker.WaitForSingleObject(ct.c_void_p(h), 1000), 0)
            finally:
                ker.CloseHandle(ct.c_void_p(h))

    def test_job_query_failure(self):
        with patch.object(native, "query_info", return_value=False):
            d = self.inline("--", *PY, "-c", "pass", rc=125)
        self.assertFalse(d["terminationConfirmed"])
        self.assertIsNone(d["jobActiveProcesses"])
        self.assertIn("job_accounting", d["cleanupErrors"])

    def test_stage_assignment_partial_failure(self):
        real = native.create_in_job
        calls = []
        def mixed(*args):
            calls.append(True)
            return None if len(calls) == 1 else real(*args)
        stages = [[*PY, "-c", "pass"], [*PY, "-c", "import time;time.sleep(20)"]]
        path = self.put(json.dumps(stages), "pipe.json")
        start = native.Job.start
        def partial(job, i):
            if not i:
                raise OSError
            start(job, i)
        with patch.object(native, "create_in_job", mixed), patch.object(native.Job, "start", partial):
            d = self.inline("--pipeline", path, rc=125)
        self.assertEqual([s["jobAssignment"] for s in d["stages"]], ["suspended_fallback", "creation"])
        self.assertEqual([s["resumed"] for s in d["stages"]], [False, True])
        self.assertTrue(d["terminationConfirmed"])
        self.assertEqual(d["jobActiveProcesses"], 0)

    def test_idle_queue_backpressure(self):
        real = Preview.feed
        paused = False
        def slow(view, chunk, *args):
            nonlocal paused
            if chunk and not paused:
                paused = True
                time.sleep(.6)
            real(view, chunk, *args)
        with patch.object(Preview, "feed", slow):
            d = self.inline("--idle", .25, "--no-store", "--", *FIX, "dual")
        self.assertTrue(d["backpressure"])
        self.assertIsNone(d["timeout"])
        self.assertEqual(d["delivery"], "complete")

    def test_signal_cancellation(self):
        import signal

        real = Preview.feed
        previous = signal.getsignal(signal.SIGINT)
        def stop(view, chunk, *args):
            real(view, chunk, *args)
            if chunk:
                signal.raise_signal(signal.SIGINT)
        with patch.object(Preview, "feed", stop):
            d = self.inline("--timeout", 5, "--", *FIX, "grand", "wait", rc=130)
        self.assertEqual(signal.getsignal(signal.SIGINT), previous)
        self.assertEqual(d["jobActiveProcesses"], 0)
        self.assertEqual(locate(self.base, d["id"])[1]["exitCode"], 130)

    def test_capture_lock_timeout(self):
        marker = self.base / "late"
        with lock(self.base / "runs/.lock"):
            d = self.diag(*PY, "-c", "open('late','w').close()", rc=124,
                          opts=["--timeout", ".12"])
        self.assertFalse(marker.exists())
        self.assertEqual((d["capture"], d["timeout"]), ("init_failed", "total"))
        self.assertLess(d["durationMs"], 2000)

    def test_quota_init_failure(self):
        self.put(b"123", "runs/foreign")
        d = self.diag(*PY, "-c", "open('late','w').close()", rc=125, opts=["--max-bytes", "3"])
        self.assertFalse((self.base / "late").exists())
        self.assertEqual((d["status"], d["capture"]), ("start_failed", "init_failed"))
        self.assertTrue(d["storageWarnings"])
        self.assertIn("RunsPlan", d["message"])

    def test_X01_success(self):
        d = self.diag(*PY, "-c", "print('ok')")
        self.assertEqual((d["status"], d["exitCode"], d["capture"]), ("completed", 0, "complete"))
        self.assertEqual(
            json.loads(self.invoke("show", d["id"], "--meta").stdout)["bytes"], d["bytes"]
        )

    def test_X02_upstream(self):
        stages = [
            [*PY, "-c", "import sys;print('a');print('warning',file=sys.stderr);sys.exit(7)"],
            [*PY, "-c", "import sys;print(sys.stdin.read().strip())"],
        ]
        manifest = self.put(json.dumps(stages), "pipeline.json")
        p = self.invoke("run", "--mode", "text", "--pipeline", manifest, rc=7)
        d = json.loads(p.stdout)
        self.assertEqual([s["exitCode"] for s in d["stages"]], [7, 0])
        self.assertEqual(d["views"]["stdout"]["preview"], "a")
        self.assertIn("warning", d["views"]["stderr1"]["preview"])

    def test_X03_no_match(self):
        d = self.diag("rg", "unknown", "-", rc=1)
        self.assertEqual(d["stages"][0]["semantic"], "no_match")
        self.assertEqual(d["status"], "completed")

    def test_X04_git(self):
        a, b = self.put("a", "a"), self.put("b", "b")
        d = self.diag("git", "--no-pager", "diff", "--no-index", "--exit-code", a, b, rc=1)
        self.assertEqual(d["stages"][0]["semantic"], "different")
        self.assertEqual(semantic(["git", "status"], 1), "error")
        self.assertEqual(semantic(["robocopy"], 7), "copied_extra_mismatch")
        self.assertEqual(semantic(["robocopy"], 8), "error")
        self.assertEqual(semantic(["python", "-m", "pytest"], 5), "no_tests")

    def test_X05_stderr_success(self):
        d = self.diag(*PY, "-c", "import sys;print('warning',file=sys.stderr)")
        self.assertEqual(d["status"], "completed")
        self.assertIn("warning", d["views"]["stderr"]["preview"])

    def test_X06_dual_stream(self):
        d = self.diag(*FIX, "dual")
        self.assertEqual(d["bytes"], dict(stdout=8 << 20, stderr=8 << 20))
        folder, meta = locate(self.base, d["id"])
        for key, byte in (("stdout", 1), ("stderr", 2)):
            stream = meta["streams"][key]
            self.assertEqual(digest(folder / (key + ".bin")), stream["storedSha256"])
            actual = self.invoke("show", d["id"], "--stream", key, "--raw").stdout
            self.assertEqual(sha(actual), sha(bytes([byte]) * (8 << 20)))
            self.assertEqual(stream["originalSha256"], sha(actual))

    def test_X07_large(self):
        d = self.diag(*FIX, "log", 1 << 20, rc=1)
        self.assertEqual(d["bytes"]["stdout"], 1 << 20)
        self.assertLess(len(d["views"]["stdout"]["preview"]), 8193)

    def test_X08_data(self):
        for kind, buf in [
            ("json", b'{"text":"' + b"x" * (2 << 20) + b'","n":12345678901234567890}'),
            ("ndjson", b'{"a":1}\r\n{"b":0}\n'),
            ("csv", b'a,b\r\n"foo\r\nbar",04\r\n'),
            ("xml", b"<a a='12' />"),
        ]:
            file = self.put(buf)
            p = self.invoke(
                "run",
                "--data",
                kind,
                "--stdin",
                file,
                "--",
                *PY,
                "-c",
                "import sys;sys.stdout.buffer.write(sys.stdin.buffer.read())",
            )
            self.assertEqual(p.stdout, buf)
            self.invoke(
                "run", "--data", kind, "--mode", "diagnostic", "--", *PY, "-c", "pass", rc=125
            )

    def test_X09_raw_json(self):
        p = self.invoke(
            "run",
            "--",
            "python",
            "-I",
            "-S",
            "-B",
            "-c",
            "import os;os.write(1,b'{}');os.write(2,b'\\x00test\\xff')",
        )
        self.assertEqual((p.stdout, p.stderr), (b"{}", b"\x00test\xff"))

    def test_X10_early_cause(self):
        d = self.diag(*FIX, "log", 4 << 20, rc=1)
        for root in ROOTS:
            self.assertIn("root-" + root.split("root-")[-1], d["views"]["stdout"]["preview"])

    def test_X11_chain(self):
        p = Preview("diagnostic")
        p.feed(
            b"Traceback (most recent call last):\nValueError: must keep\n"
            b"During handling of the above exception, another exception occurred:\n"
            b"RuntimeError: final error\n"
        )
        view = p.result()["preview"]
        self.assertIn("ValueError: must keep", view)
        self.assertIn("RuntimeError: final error", view)

    def test_first_error_after_locations(self):
        p = Preview("diagnostic")
        for i in range(50):
            p.feed(f"main.ts:{i}:4 warning\n".encode())
        p.feed(b"error: original\n")
        for i in range(30):
            p.feed(f"error: later-{i}\n".encode())
        self.assertIn("error: original", p.result()["preview"])

    def test_X12_progress(self):
        d = self.diag(*PY, "-c", "import os;os.write(1,b'10%\\r'*100000+b'done')")
        self.assertLess(len(d["views"]["stdout"]["preview"]), 30)
        self.assertEqual(len(self.invoke("show", d["id"], "--raw").stdout), 400004)

    def test_X13_input_idle(self):
        d = self.diag(*PY, "-c", "import sys;print(len(sys.stdin.buffer.read()))")
        self.assertEqual(d["views"]["stdout"]["preview"], "0")
        d = self.diag(*FIX, "idle", opts=["--idle", ".2"], rc=124)
        self.assertEqual(d["timeout"], "idle")

    def test_X14_inherited_handles(self):
        t0 = time.monotonic()
        d = self.diag(*FIX, "grand")
        self.assertLess(time.monotonic() - t0, 5)
        self.assertIsNone(d["error"])
        self.assertTrue(d["views"]["stdout"]["preview"].isdigit())

    def test_X15_job_timeout(self):
        d = self.diag(*FIX, "grand", "wait", rc=124, opts=["--timeout", "0.75"])
        self.assertEqual(d["timeout"], "total")
        self.assertTrue(d["terminationConfirmed"])
        self.assertEqual(d["jobActiveProcesses"], 0)
        pid = int(d["views"]["stdout"]["preview"])
        ker = ct.windll.kernel32
        ker.OpenProcess.restype = ct.c_void_p
        h = ker.OpenProcess(0x100000, False, pid)
        if h:
            try:
                self.assertEqual(ker.WaitForSingleObject(ct.c_void_p(h), 1500), 0)
            finally:
                ker.CloseHandle(ct.c_void_p(h))

    def test_X16_side_effect(self):
        count = self.base / "counter"
        d = self.diag(*FIX, "side", count)
        for _ in range(2):
            self.assertEqual(self.invoke("show", d["id"], "--lines", "2:2").stdout, b"two\n")
            self.assertEqual(self.invoke("show", d["id"], "--tail", "1").stdout, b"three\r")
            self.assertIn(b"root", self.invoke("show", d["id"], "--stderr", "--errors").stdout)
        self.invoke("run", "--run-id", d["id"], "--", *FIX, "side", count, rc=125)
        self.assertEqual(count.read_bytes(), b"1")

    def test_X17_quota_and_error(self):
        d = self.diag(*PY, "-c", "import os;os.write(1,b'z'*65536)", opts=["--max-bytes", "31"])
        self.assertEqual(d["capture"], "quota")
        folder, _ = locate(self.base, d["id"])
        self.assertEqual((folder / "stdout.bin").stat().st_size, 31)
        cap = Capture(self.base)
        cap.write("stdout", b"hello")
        with patch("agywin.store.account", side_effect=OSError(28, "disk full")) as fault:
            cap.flush("stdout")
            fault.assert_called_once()
        out = dict(status="completed", id=cap.id)
        cap.finish(out)
        self.assertEqual(out["capture"], "OSError")

    def test_X18_terminal(self):
        d = self.diag(
            *PY, "-c", r"import os;os.write(1,b'\x1b]0;hidden\x07\x1b[31merror: fail\x1b[0m')"
        )
        self.assertEqual(d["views"]["stdout"]["preview"], "error: fail")
        self.assertIn(b"\x1b", self.invoke("show", d["id"], "--raw").stdout)

    def test_sensitive(self):
        d = self.diag(
            *PY,
            "-c",
            "print('Authorization: Bearer fakecredential');print('password=fakecredential')",
            opts=["--sensitive"],
        )
        self.assertNotIn("fakecredential", str(d))
        self.assertFalse((self.base / "runs").exists())
        self.assertEqual(d["capture"], "disabled")

    def test_expiry(self):
        d = self.diag(*PY, "-c", "print('old')")
        d2 = self.diag(*PY, "-c", "print('new')", opts=["--hours", "0"])
        self.assertFalse((self.base / "runs" / d["id"]).exists())
        self.assertTrue((self.base / "runs" / d2["id"]).is_dir())

    def test_store_other_files(self):
        d = self.diag(*PY, "-c", "print('old')")
        unknown = self.put("keep", "runs/" + d["id"] + "/extra.txt")
        self.diag(*PY, "-c", "pass", opts=["--hours", "0"])
        self.assertEqual(unknown.read_bytes(), b"keep")

    def test_hash_drift(self):
        d = self.diag(*PY, "-c", "print('x')")
        path = self.base / "runs" / d["id"] / "stdout.bin"
        path.write_bytes(b"y")
        p = self.invoke("show", d["id"], "--raw", rc=125)
        self.assertEqual(p.stdout, b"")

    def test_active_quota(self):
        a = Capture(self.base, cap=100)
        b = Capture(self.base, cap=100)
        a.write("stdout", b"1" * 60)
        a.flush("stdout")
        b.write("stdout", b"2" * 60)
        b.flush("stdout")
        a.finish({"status": "completed", "id": a.id})
        b.finish({"status": "completed", "id": b.id})
        self.assertEqual(sum((f.dir / "stdout.bin").stat().st_size for f in (a, b)), 100)
        self.assertEqual(b.error, "quota")

    def test_ntstatus(self):
        code = 0xC0000005
        d = self.diag(
            *PY, "-c", "import ctypes;ctypes.windll.kernel32.ExitProcess(0xC0000005)", rc=code
        )
        self.assertEqual(d["exitCode"], code)
