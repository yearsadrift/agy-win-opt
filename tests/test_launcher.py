"""通过 PowerShell 原生入口和已部署哈希入口验证短入口契约。"""

import json
import os
from pathlib import Path
import subprocess as sp
import tempfile
import time
import unittest

from agywin import bindings, manage
from agywin.common import ROOT, TOOLS, data
from support import PY
from test_bindings import minimal


class Launcher(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(dir=ROOT / ".sandbox", prefix="launch-")
        cls.addClassCleanup(tmp.cleanup)
        cls.box = box = manage.Sandbox(Path(tmp.name).name)
        cls.work = box.base / "外部 项目 [1]"
        cls.work.mkdir()
        options = minimal()
        plan = box.prepare(explicit=options)[0]
        box.commit(plan["planId"], explicit=options)
        cls.entry = box.host / "releases" / plan["release"] / "agywin.py"
        cls.short = box.host / "d.ps1"
        cls.ps = [TOOLS["pwsh"], "-NoProfile", "-NonInteractive", "-Command"]
        cls.call = "& '" + str(cls.short).replace("'", "''") + "' "

    def invoke(self, command, rc=0, prefix=""):
        script = prefix + self.call + command + ";exit $LASTEXITCODE"
        result = sp.run([*self.ps, script], cwd=self.work, capture_output=True, timeout=25)
        self.assertEqual(result.returncode, rc, (result.stdout, result.stderr))
        self.assertFalse(result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 1)
        row = json.loads(result.stdout)
        self.assertEqual(row["exitCode"], rc)
        return row

    def test_argv(self):
        values = ["-c", "--version", "-v", "-Verbose", "-Debug", "-ErrorAction", "--", "",
                  "a b", "--flag=a b", 'a"b', "'()", "[中文]", "a b\\", "& | % ^", "$(exit 99)"]
        (self.work / "args.py").write_text(
            "import json,sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="utf8", newline="\n")
        argv = " ".join("'" + x.replace("'", "''") + "'" if not x.startswith("-") or x.startswith("--")
                        else x for x in values)
        row = self.invoke("python args.py " + argv)
        self.assertEqual(json.loads(row["views"]["stdout"]["preview"]), values)
        self.assertEqual(row["capture"], "complete")
        self.assertEqual(len(row["stages"]), 1)

    def test_bare_separator(self):
        cmd = "python -c 'import json,sys;print(json.dumps(sys.argv[1:]))' -- -v --"
        row = self.invoke(cmd)
        self.assertEqual(json.loads(row["views"]["stdout"]["preview"]), ["--", "-v", "--"])

    def test_exit_codes(self):
        for code in (0, 1, 124, 125, 93):
            row = self.invoke(f"python -c 'raise SystemExit({code})'", code,
                              "$PSNativeCommandUseErrorActionPreference=$true;")
            self.assertEqual(row["stages"][0]["exitCode"], code)
            self.assertIsNone(row["timeout"])

    def test_workspace_and_hash_entry(self):
        (self.work / "python.exe").write_bytes(b"bait")
        (self.work / "build.py").write_bytes(b"import os,sys\nsys.stdout.buffer.write(os.getcwd().encode())\n")
        row = self.invoke("python build.py")
        self.assertEqual(row["views"]["stdout"]["preview"], str(self.work))
        direct = sp.check_output([*PY, self.entry, "--workspace", self.work, "show",
                                  row["id"], "--raw"], cwd=self.box.base)
        self.assertEqual(direct.decode().strip(), str(self.work))
        self.assertFalse((self.work / "runs").exists())

    def test_missing_optional(self):
        self.assertEqual(self.invoke("rg --version", 125)["error"], "MISSING_OPTIONAL")
        self.assertEqual(self.invoke("python --version")["status"], "completed")

    def test_guard(self):
        self.assertEqual(self.invoke("", 125)["error"], "MISSING_COMMAND")
        self.assertEqual(self.invoke("python -V", 125, "Set-Location Env:;")["error"],
                         "FILESYSTEM_REQUIRED")
        self.box.pending.write_bytes(b"{}")
        try:
            result = self.invoke("python -V", 125)
            self.assertEqual((result["status"], result["error"]), ("maintenance", "TRANSACTION_PENDING"))
        finally:
            self.box.pending.unlink()

    def test_lease(self):
        plan = self.box.prepare(True)[0]
        signal = self.work / "ready"
        done = self.work / "done"
        (self.work / "hold.py").write_bytes(
            b"from pathlib import Path\nimport time\nPath('ready').touch()\n"
            b"for _ in range(400):\n if Path('done').exists(): break\n time.sleep(.05)\n")
        proc = sp.Popen([*self.ps, self.call + "python hold.py;exit $LASTEXITCODE"],
                        cwd=self.work, stdout=sp.PIPE, stderr=sp.PIPE)
        try:
            deadline = time.monotonic() + 12
            while not signal.exists() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(.05)
            self.assertTrue(signal.exists())
            self.assertRaisesRegex(ValueError, "ACTIVE_LEASE", self.box.commit, plan["planId"], True)
            self.assertRaisesRegex(ValueError, "ACTIVE_LEASE", self.box.rollback)
            self.assertFalse(self.box.pending.exists())
            self.assertEqual(self.invoke("python -V")["exitCode"], 0)
        finally:
            done.touch()
            out, err = proc.communicate(timeout=25)
        self.assertEqual(proc.returncode, 0, (out, err))
        self.assertEqual(self.box.diagnose(), manage.State.ACTIVE)

    def test_pointer_and_lock(self):
        box = self.box
        pointer = box.host / "active.json"
        body = pointer.read_bytes()
        active = json.loads(body)
        lock = box.host / "bindings" / (active["binding"] + ".json")
        for path in (pointer, lock):
            alias = self.work / "alias"
            os.link(path, alias)
            try:
                self.assertRaisesRegex(bindings.ToolError, "TOOL_DRIFT", bindings.load, box.host)
            finally:
                alias.unlink()
            ads = Path(str(path) + ":unexpected")
            ads.write_bytes(b"bad")
            try:
                self.assertRaisesRegex(bindings.ToolError, "TOOL_DRIFT", bindings.load, box.host)
            finally:
                ads.unlink()
        try:
            pointer.write_bytes(data(dict(active, release="A"*64)))
            self.assertEqual(self.invoke("python -V", 125)["error"], "INVALID_POINTER")
        finally:
            pointer.write_bytes(body)
        self.assertIsNotNone(box.verify())

    def test_launcher_doctor(self):
        body = self.short.read_bytes()
        try:
            self.short.write_bytes(body + b"\n")
            result = sp.run([*PY, self.entry, "doctor"], cwd=self.work, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout)["status"], "FAIL")
            self.assertEqual(self.box.diagnose(), manage.State.CONFLICT)
        finally:
            self.short.write_bytes(body)
