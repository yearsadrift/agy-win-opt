"""真实进程与故障注入。"""

import json
import os
from queue import Queue
from threading import Event
import time
from unittest.mock import Mock, patch

from agywin import cli, native, runner
from agywin.diagnostics import Preview
from agywin.native import Job, semantic
from agywin.store import locate
from support import Case, PY


class Lifecycle(Case):
    def pipeline(self, stages, *extra):
        path = self.put(json.dumps(stages), "pipe.json")
        return ["--area", self.key, "run", "--mode", "diagnostic", "--cwd", str(self.base),
                *extra, "--pipeline", str(path)]

    def execute(self, stages, expected, *extra):
        with patch("agywin.runner.send") as send:
            self.assertEqual(cli.main(self.pipeline(stages, *extra)), expected)
            return send.call_args.args[0]

    def test_X19_at_creation(self):
        d = self.diag(*PY, "-c", "pass")
        self.assertEqual(d["jobAssignment"], "creation")
        self.assertTrue(all(d["stages"][0][k] for k in ("created", "resumed", "exited")))

    def test_X20_fallback(self):
        with patch("agywin.native.create_in_job", return_value=None):
            d = self.execute([[*PY, "-c", "print(42)"]], 0)
        self.assertEqual(d["jobAssignment"], "suspended_fallback")
        self.assertEqual(d["views"]["stdout"]["preview"], "42")

    def test_X21_terminate_failure(self):
        job = Job()
        self.addCleanup(job.close)
        with (patch("agywin.native.create_in_job", return_value=None),
              patch.object(native.win, "DuplicateHandle", side_effect=[11,12,13]),
              patch.object(native.win, "CreateProcess", return_value=(41,42,43,44)),
              patch("agywin.native.assign", return_value=False),
              patch.object(native.win, "TerminateProcess", side_effect=OSError),
              patch.object(native.win, "CloseHandle") as release):
            self.assertRaises(OSError, job.spawn, ("fake", ""), (0,1,2), self.base)
            self.assertCountEqual([c.args[0] for c in release.call_args_list], [41,42,11,12,13])
            self.assertEqual(job.unconfirmed, [43])

    def test_X22_one_deadline(self):
        j = Job()
        j.close()
        j.handles = list(range(16))
        j.pids = list(range(100,116))
        with (patch("agywin.native.terminate", return_value=True),
              patch("agywin.native.time.monotonic", side_effect=[100+i for i in range(17)]),
              patch.object(native.win, "WaitForSingleObject", return_value=258) as wait):
            j.stop()
            self.assertEqual([c.args[1] for c in wait.call_args_list], [4000,3000,2000,1000]+[0]*12)
        self.assertEqual(j.unconfirmed, j.pids)

    def test_X23_close_all(self):
        j = Job()
        j.close()
        j.handles, j.threads = [11,12], [13,14]
        with patch.object(native.win, "CloseHandle", side_effect=[OSError, None,None,None]) as close:
            j.close()
            j.close()
            self.assertEqual(close.call_count, 4)
            self.assertTrue(j.errors)

    def test_X24_creation_failure(self):
        bad = self.put(b"bad executable", "bad.exe")
        marker = self.base / "marker"
        d = self.execute([[*PY,"-c","open('marker','w').close()"],[str(bad)]], 125)
        self.assertEqual(d["status"], "start_failed")
        self.assertEqual(d["failedStage"], 1)
        self.assertFalse(marker.exists())
        self.assertTrue(d["stages"][0]["created"])
        self.assertFalse(any(s["resumed"] for s in d["stages"]))
        self.assertFalse(d["sideEffectsUncertain"])
        self.assertTrue(d["terminationConfirmed"])
        self.assertEqual(locate(self.base,d["id"])[1]["stages"], d["stages"])

    def test_X25_resume_order(self):
        order = []
        real = Job.start
        def resume(job, index):
            self.assertEqual(len(job.handles), 3)
            order.append(index)
            real(job,index)
        with patch.object(Job,"start",resume):
            self.execute([[*PY,"-c","pass"]]*3,0)
        self.assertEqual(order,[2,1,0])

    def test_X26_partial_resume(self):
        real = Job.start
        def resume(job, index):
            if not index:
                raise OSError()
            real(job,index)
        with patch.object(Job,"start",resume):
            d = self.execute([[*PY,"-c","import time;time.sleep(10)"]]*2,125)
        self.assertTrue(d["sideEffectsUncertain"])
        self.assertEqual([s["resumed"] for s in d["stages"]],[False,True])
        self.assertTrue(d["terminationConfirmed"])

    def test_X27_creation_deadline(self):
        real = Job.spawn
        def slow(job,*args):
            time.sleep(.12)
            return real(job,*args)
        with patch.object(Job,"spawn",slow):
            d = self.execute([[*PY,"-c","pass"]]*2,124,"--timeout",".08")
        self.assertEqual(d["timeout"],"total")
        self.assertFalse(any(s["resumed"] for s in d["stages"]))
        self.assertFalse(d["stages"][1]["created"])
        self.assertTrue(d["terminationConfirmed"])

    def test_X28_blocked_consumer(self):
        real = Preview.feed
        def slow(view, chunk, *args):
            if chunk:
                time.sleep(.65)
            real(view, chunk, *args)
        code = "import time;print('start',flush=True);time.sleep(.48);open('late','w').close()"
        with patch.object(Preview,"feed",slow):
            d = self.execute([[*PY,"-c",code]],124,"--timeout",".25")
        self.assertFalse((self.base / "late").exists())
        self.assertEqual(d["timeout"],"total")

    def test_X29_reader_clock(self):
        r,w = os.pipe()
        os.write(w,b"x")
        os.close(w)
        watch = Mock()
        queue: Queue = Queue()
        runner.pump(r,"stdout",queue,watch,Event())
        watch.activity.assert_called_once()
        self.assertEqual(queue.get_nowait(),("stdout",b"x"))
        self.assertEqual(queue.get_nowait(),("stdout",None))

    def test_X30_idle_activity(self):
        d = self.diag(*PY,"-c","import time\nfor i in range(8):print(i,flush=True);time.sleep(.05)",
                      opts=["--idle",".25"])
        self.assertIsNone(d["timeout"])
        self.assertEqual(d["delivery"],"complete")

    def test_X31_broken_pipe(self):
        code = "import os,time;time.sleep(.15)\nwhile True:os.write(1,b'x'*1024)"
        d = self.execute([[*PY,"-c",code],[*PY,"-c","pass"]],1)
        self.assertEqual(d["stages"][0]["cause"],"possible_downstream_broken_pipe")
        self.assertEqual(d["status"],"failed")
        self.assertTrue(d["terminationConfirmed"])

    def test_X32_git_scanning(self):
        for option in native.GIT_VALUES:
            self.assertEqual(semantic(["git",option,"arg","diff","--no-index","a","b"],1),"different")
        self.assertEqual(semantic(["git","diff","--","--no-index"],1),"error")
        self.assertEqual(semantic(["git","--","grep"],1),"error")
        self.assertEqual(semantic(["git","-c","grep","status"],1),"error")
        self.assertEqual(semantic(["git","merge-base","--","--is-ancestor"],1),"error")

    def test_X33_pytest_options(self):
        for flag in ("script.py","-c","--","-"):
            self.assertEqual(semantic(["python",flag,"-m","pytest"],5),"error")
        self.assertEqual(semantic([*PY,"-m","pytest"],6),"max_warnings_exceeded")
        self.assertEqual(semantic(["rg.ps1"],1),"error")
        self.assertEqual(semantic(["rg"],1,str(self.base / "rg.exe")),"error")

    def test_X34_no_tests(self):
        stages = [[*PY,"-m","pytest"], [*PY,"-c","pass"]]
        # 不加载项目包，用真实解释器模拟 pytest 的 5。
        real = native.command
        def fake(argv, work):
            return real([*PY,"-c","raise SystemExit(5)"] if argv==stages[0] else argv,work)
        with patch("agywin.runner.command",side_effect=fake):
            d = self.execute(stages,5)
        self.assertEqual(d["status"],"failed")
        self.assertEqual(d["stages"][0]["semantic"],"no_tests")
        self.assertEqual(d["stages"][1]["exitCode"],0)

    def test_X35_robocopy(self):
        for code in (0,1,7,8,9,16,31):
            states: list[dict] = [{}]
            runner.describe(states,[["robocopy"]],[("robocopy","")],[code],set())
            self.assertEqual(states[0]["bitmask"],code)
            self.assertEqual(states[0]["copyFailed"],code>=8)
            self.assertEqual(bool(runner.problem(states)),code>=8)
