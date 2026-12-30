"""D11–D25。所有可写目标和故障夹具都位于当前用例独占的沙箱。"""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import stat
import subprocess as sp
import sys
from threading import Event
from unittest.mock import patch

from agywin import doctor, manage
from agywin.common import LOCAL, ROOT, TOOLS, data, local_app_data
from agywin.manage import Sandbox, State
from agywin.managed_io import Conflict, Corrupt, read_file
from agywin.targets import RULE, SKILL
from support import Case, PY


# 在真正的 rename/replace/unlink 返回后、归档写入完成位之前退出。
CRASH = """
import os, sys
sys.path.insert(0,sys.argv[1])
import agywin.manage as m
box=m.Sandbox(sys.argv[2])
op, point=sys.argv[3:]
src=box.base/'source'
write=m.atomic
def stop(p,*args):
    write(p,*args)
    kind=('owner' if p==box.active else 'pointer' if p.name=='active.json'
          else 'integration' if p.is_relative_to(box.integration) else 'release')
    if point==kind:
        os._exit(79)
m.atomic=stop
remove=m.Sandbox.clean_dirs
def clean(self,info):
    remove(self,info)
    if point=='cleanup':
        os._exit(79)
m.Sandbox.clean_dirs=clean
if op in ('Rollback','Recover'):
    box.rollback(op=='Recover')
else:
    uninstall=op=='Uninstall'
    box.commit(box.prepare(uninstall,src)[0]['planId'],uninstall,src)
"""


class Transactions(Case):
    def setUp(self):
        super().setUp()
        self.box = Sandbox(self.key)
        self.src = self.base / "source"
        self.put("print(1)", "source/agywin.py")
        self.put("x=1", "source/src/agywin/a.py")
        self.put("{}", "source/config/defaults.json")
        self.rule = self.put("rule1", "source/antigravity/rules/agy-windows.md")
        self.put(
            "'@PYTHON_EXE@' '@AGYWIN_ENTRY@'",
            "source/antigravity/skills/agy-windows/SKILL.md",
        )

    def apply(self, uninstall=False, interrupt=None):
        plan = self.box.prepare(uninstall, self.src)[0]
        return self.box.commit(plan["planId"], uninstall, self.src, interrupt)

    def crash(self, operation, point):
        child = sp.run(
            [*PY, "-c", CRASH, ROOT / "src", self.key, operation, point],
            capture_output=True,
            timeout=35,
            cwd=self.base,
        )
        self.assertEqual(child.returncode, 79, child.stderr)
        self.box = Sandbox(self.key)
        self.assertTrue(self.box.pending.is_file())

    def test_orphan_rejections(self):
        with patch.object(self.box, "mark", side_effect=InterruptedError):
            self.assertRaises(InterruptedError, self.apply)
        path, = self.box.transactions.iterdir()
        raw = path.read_bytes()
        info = self.box.load_tx(path.stem)
        for key in ("started", "done", "undoStarted", "undone"):
            changed = deepcopy(info)
            next(iter(changed["changes"].values()))[key] = True
            path.write_bytes(manage.seal(changed))
            self.assertRaises(Corrupt, self.box.rollback, True)
        path.write_bytes(raw[:-2])
        self.assertRaises(ValueError, self.box.rollback, True)
        path.write_bytes(raw)
        fake = self.put("fake", self.box.stage(info, RULE, False))
        self.assertRaises(Conflict, self.box.rollback, True)
        self.assertTrue(fake.exists())
        fake.unlink()
        self.put("mine", self.box.target(RULE))
        self.assertRaises(Conflict, self.box.rollback, True)
        self.assertEqual(path.read_bytes(), raw)

    def test_cleanup_replaced_parent(self):
        self.apply()
        self.crash("Uninstall", "cleanup")
        self.box.target(RULE).parent.mkdir(parents=True)
        with patch.object(manage, "save", side_effect=AssertionError):
            self.assertRaises(Conflict, self.box.rollback, True)
        self.assertTrue(self.box.pending.exists())

    def test_D11_publish_crashes(self):
        for point in ("release", "integration", "pointer", "owner"):
            with self.subTest(point=point):
                self.crash("Apply", point)
                self.assertEqual(self.box.diagnose(), State.APPLYING)
                self.assertEqual(self.box.rollback(True)["state"], "EMPTY")
                self.assertIsNone(self.box.verify())
                self.assertFalse(self.box.host.exists())

    def test_D12_uninstall_crashes(self):
        original = self.apply()
        self.crash("Uninstall", "integration")
        self.assertEqual(self.box.diagnose(), State.UNINSTALLING)
        self.box.rollback(True)
        self.assertEqual(self.box.verify()["transaction"], original["transaction"])
        self.crash("Uninstall", "cleanup")
        self.assertEqual(self.box.diagnose(), State.CLEANUP_PENDING)
        self.box.rollback(True)
        self.assertIsNone(self.box.verify())
        self.assertFalse(self.box.host.exists())

    def test_D13_double_interruption(self):
        initial = self.apply()
        self.rule.write_bytes(b"rule2")
        self.apply()
        self.crash("Rollback", "pointer")
        self.assertEqual(self.box.diagnose(), State.ROLLING_BACK)
        self.crash("Recover", "integration")
        self.crash("Recover", "release")
        self.box.rollback(True)
        self.assertEqual(self.box.verify()["transaction"], initial["transaction"])
        self.assertEqual(self.box.target(RULE).read_bytes(), b"rule1")
        self.box.rollback()
        self.assertIsNone(self.box.verify())

    def test_D14_equal_content_is_not_ownership(self):
        with self.assertRaises(InterruptedError):
            self.apply(interrupt=1)
        info = self.box.load_tx(self.box.pending_id())
        first, second = list(info["changes"])[:2]
        payload = self.box.payload(self.src)[1]
        placed = self.put(payload[second], self.box.target(second))
        result = manage.main(["Recover", "--area", self.key])
        self.assertEqual(result["status"], "CONFLICT")
        self.assertEqual(placed.read_bytes(), payload[second])
        placed.unlink()
        dest = self.box.target(first)
        original = dest.rename(self.base / "ours")
        dest.write_bytes(payload[first])
        self.assertNotEqual(
            read_file(dest)[0]["fileId"], info["changes"][first]["published"]["fileId"]
        )
        self.assertRaises(Conflict, self.box.rollback, True)
        self.assertTrue(self.box.pending.is_file())
        self.assertEqual(dest.read_bytes(), original.read_bytes())
        dest.unlink()
        original.rename(dest)
        marker = self.box.pending.rename(self.base / "marker")
        self.box.pending.write_bytes(marker.read_bytes())
        self.assertRaises(Conflict, self.box.rollback, True)
        self.box.pending.unlink()
        marker.rename(self.box.pending)
        parent = dest.parent
        moved = parent.rename(self.base / "original-parent")
        parent.mkdir()
        self.assertRaisesRegex(Conflict, "目录身份", self.box.rollback, True)
        self.assertTrue(parent.is_dir())
        parent.rmdir()
        moved.rename(parent)
        self.box.rollback(True)
        self.assertIsNone(self.box.verify())

    def test_D15_not_empty(self):
        self.apply()
        self.box.active.unlink()
        self.assertEqual(self.box.diagnose(), State.CORRUPT)
        self.assertRaises(Corrupt, self.box.rollback, True)
        self.assertRaises(Corrupt, self.box.prepare)
        with patch("agywin.common.Path.stat", side_effect=PermissionError("stat")):
            self.assertEqual(self.box.diagnose(), State.CORRUPT)
        self.assertTrue(self.box.target("active.json").is_file())

    def test_D16_chain_before_uninstall(self):
        first = self.apply()["transaction"]
        self.rule.write_bytes(b"v2")
        self.apply()
        path = self.box.archive(first)
        raw = path.read_bytes()
        path.write_bytes(raw[:-1])
        self.assertRaises(ValueError, self.apply, True)
        self.assertFalse(self.box.pending.exists())
        path.write_bytes(raw)
        with patch.object(manage, "MAX_DEPTH", 1):
            self.assertRaisesRegex(Corrupt, "深度", self.apply, True)
        item = self.box.load_tx(first)
        item["old"] = deepcopy(item["new"])
        with patch.object(self.box, "load_tx", return_value=item):
            self.assertRaisesRegex(
                Corrupt, "环路", self.box.cleanup_history, item["new"]
            )
        self.assertEqual(self.box.target(RULE).read_bytes(), b"v2")
        self.box.verify()

    def test_D17_retry_cleanup(self):
        existing = self.base / "host/gemini/config/rules"
        existing.mkdir(parents=True)
        self.apply()
        with patch.object(Path, "rmdir", side_effect=PermissionError("busy")):
            self.assertRaises(PermissionError, self.apply, True)
        self.assertEqual(self.box.diagnose(), State.CLEANUP_PENDING)
        self.assertTrue(self.box.pending.is_file())
        self.box.rollback(True)
        self.assertEqual(self.box.diagnose(), State.EMPTY)
        self.assertTrue(existing.is_dir())
        self.assertFalse((self.box.host / "releases").exists())

    def test_D18_split_and_order(self):
        self.box = Sandbox(self.key, split=True)
        old = self.apply()
        self.rule.write_bytes(b"upgrade")
        trace = []
        publish = manage.atomic

        def observe(path, blob, original, stage, record):
            self.assertEqual(stage.parent, path.parent)
            if path == self.box.active:
                trace.append(3)
            elif path.name == "active.json":
                trace.append(2)
            elif path.is_relative_to(self.box.integration):
                trace.append(1)
                for key, expected in payload.items():
                    if key.startswith("releases/"):
                        self.assertEqual(self.box.target(key).read_bytes(), expected)
            else:
                self.assertIsNone(original)
                trace.append(0)
            publish(path, blob, original, stage, record)

        version, payload = self.box.payload(self.src)
        with patch.object(manage, "atomic", side_effect=observe):
            self.apply()
        self.assertEqual(trace, sorted(trace))
        self.assertEqual(set(trace), {0, 1, 2, 3})
        entry = self.box.host / "releases" / version / "agywin.py"
        self.assertIn(str(entry), self.box.target(SKILL + "/SKILL.md").read_text())
        self.box.rollback()
        self.assertEqual(self.box.verify()["release"], old["release"])

    def test_D19_metadata_and_share(self):
        self.apply()
        path = self.box.target(RULE)
        try:
            path.chmod(stat.S_IREAD)
            self.assertRaises(Conflict, self.box.prepare, True)
        finally:
            path.chmod(stat.S_IWRITE)
        alias = self.base / "linked"
        os.link(path, alias)
        self.assertRaises(ValueError, self.box.rollback)
        alias.unlink()
        with path.open("r+b"):
            self.assertRaises(PermissionError, self.box.prepare, True)
        ads = Path(str(path) + ":extra")
        ads.write_bytes(b"user")
        self.assertRaisesRegex(Conflict, "ADS", self.box.prepare, True)
        self.assertEqual(ads.read_bytes(), b"user")
        ads.unlink()
        parent = path.parent
        other = parent.rename(self.base / "elsewhere")
        sp.run(
            [TOOLS["cmd"], "/d", "/c", "mklink", "/J", parent, other],
            check=True,
            capture_output=True,
        )
        try:
            self.assertRaisesRegex(ValueError, "重解析", self.box.prepare, True)
        finally:
            parent.rmdir()
            other.rename(parent)
        self.box.verify()

    def test_D20_concurrent_plan(self):
        paused, release, entered = Event(), Event(), Event()
        publish = manage.atomic

        def pause(*args):
            paused.set()
            self.assertTrue(release.wait(10))
            publish(*args)

        def plan():
            entered.set()
            return Sandbox(self.key).prepare(source=self.src)[0]

        with (
            patch.object(manage, "atomic", side_effect=pause),
            ThreadPoolExecutor(2) as pool,
        ):
            writer = pool.submit(self.apply)
            try:
                self.assertTrue(paused.wait(10))
                reader = pool.submit(plan)
                self.assertTrue(entered.wait(5))
                self.assertRaises(TimeoutError, reader.result, 0.25)
            finally:
                release.set()
            self.assertEqual(writer.result()["status"], "Applied")
            self.assertFalse(reader.result()["changes"])

    def test_D21_terminal_and_staging(self):
        rename = os.rename

        def stop(src, dest):
            if Path(src).name.startswith(".agywin-"):
                raise InterruptedError
            rename(src, dest)

        with patch("os.rename", side_effect=stop):
            self.assertRaises(InterruptedError, self.apply)
        verify = self.box.verify_internal

        def fail(allow_pending=None):
            if allow_pending:
                raise Corrupt("终验注入")
            return verify()

        with patch.object(self.box, "verify_internal", side_effect=fail):
            self.assertRaisesRegex(Corrupt, "终验", self.box.rollback, True)
        self.assertTrue(self.box.pending.is_file())
        self.assertEqual(self.box.rollback(True)["status"], "Recovered")
        self.assertEqual(self.box.diagnose(), State.EMPTY)
        self.assertFalse(self.box.host.exists())


class Interfaces(Case):
    def ps(self, code, exe=TOOLS["pwsh"]):
        return sp.run(
            [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", code],
            cwd=ROOT,
            capture_output=True,
            stdin=sp.DEVNULL,
            timeout=20,
        )

    def test_D22_bootstrap_and_errors(self):
        prefix = "$ErrorActionPreference='Stop';$PSNativeCommandUseErrorActionPreference=$true;"
        for command in (
            f"Apply.ps1 -Sandbox {self.key} -PlanId stale -PythonExe '{sys.executable}'",
            "Verify.ps1 -Sandbox '..'",
            f"Verify.ps1 -Sandbox {self.key} -PythonExe '{self.base / 'missing.exe'}'",
        ):
            result = self.ps(
                prefix + "& ./management/" + command + ";exit $LASTEXITCODE"
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertFalse(result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], "FAIL")
        for args in ("-Recover -TransactionId abc", "-UnknownOption"):
            result = self.ps(
                prefix + f"& ./management/Rollback.ps1 -Sandbox {self.key} {args}"
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
        failed = self.put(
            (ROOT / "management/admin.py").read_bytes(), "management/admin.py"
        )
        self.put("raise ValueError('broken import')", "src/agywin/__init__.py")
        result = sp.run(
            [*PY, failed, "Verify", "--area", self.key], capture_output=True
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["message"], "broken import")
        self.assertFalse(result.stderr)
        for action in ("Apply", "Uninstall", "Recover", "Rollback"):
            self.assertRaises(ValueError, manage.main, [action, "--host-plan"])
        with (
            patch("agywin.targets.LOCAL", self.base / "local"),
            patch("agywin.targets.profile_dir", return_value=self.base / "profile"),
            patch.object(Path, "home", return_value=self.base / "profile"),
        ):
            preview = manage.main(["Plan", "--host-plan"])
            self.assertTrue(preview["readOnly"])
            self.assertEqual(preview["roots"]["integration"], str(self.base / "profile/.gemini/config"))
            self.assertFalse((self.base / "local").exists())
            self.assertFalse((self.base / "profile").exists())

    def test_D23_human_utf8(self):
        code = """
$ErrorActionPreference='Stop'
function Start-Process {
    param($FilePath,$ArgumentList,$WindowStyle)
    if (-not (Test-Path -LiteralPath $FilePath -PathType Leaf)) {throw 'missing pwsh'}
    if ([IO.Path]::GetFileName($FilePath) -ne 'pwsh.exe') {throw 'incorrect exe'}
    if ($ArgumentList -notcontains '-NoExit' -or $WindowStyle -ne 'Normal') {throw 'window'}
    $script = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String($ArgumentList[-1]))
    $null = [scriptblock]::Create($script)
    if ($script -notmatch 'UTF8Encoding') {throw 'encoding'}
    'ok'
}
& ./management/HumanUtf8.ps1
"""
        for exe in (
            TOOLS["pwsh"],
            TOOLS["cmd"].parent / "WindowsPowerShell/v1.0/powershell.exe",
        ):
            result = self.ps(code, exe)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), b"ok")

    def test_D24_folder_json_and_resolution(self):
        self.assertEqual(LOCAL, local_app_data())
        self.assertTrue(LOCAL.is_absolute())
        config = self.put("[]", "settings/config.json")
        self.assertRaises(ValueError, doctor.safe_json, config)
        config.write_bytes(data({"a": 1}))
        with patch.object(doctor, "JSON_LIMIT", 2):
            self.assertRaises(ValueError, doctor.safe_json, config)
        alias = self.base / "redirect"
        sp.run(
            [TOOLS["cmd"], "/d", "/c", "mklink", "/J", alias, config.parent],
            check=True,
            capture_output=True,
        )
        try:
            self.assertRaisesRegex(
                ValueError, "重解析", doctor.safe_json, alias / config.name
            )
        finally:
            alias.rmdir()
        with (
            patch("agywin.common._drive_type", return_value=4),
            patch.object(Path, "is_file", side_effect=AssertionError("网络访问")),
        ):
            self.assertEqual(doctor.resolution(r"\\remote\bin;Z:\tools"), {})
        with (
            patch.object(doctor, "reg", return_value=None),
            patch.object(doctor, "agy_surface", return_value={}),
            patch.object(doctor, "APP", config),
            patch.object(doctor, "CLI", config),
            patch.object(doctor, "TOOLS", {"python": config}),
            patch.object(doctor, "run", side_effect=AssertionError("主动探针")),
        ):
            report = doctor.doctor(True)
            self.assertEqual(report["environment"]["pathCounts"][:2], [0, 0])
            self.assertFalse(report["activeProbes"]["enabled"])

    def test_D25_diagnostics(self):
        present = self.put(b"exe")
        missing = self.base / "absent"
        with (
            patch.object(doctor, "reg", return_value=None),
            patch.object(doctor, "agy_surface", return_value={}),
            patch.object(doctor, "APP", present),
            patch.object(doctor, "CLI", present),
            patch.object(doctor, "TOOLS", {"python": present, "optional": missing}),
        ):
            self.assertEqual(doctor.doctor(True)["status"], "WARN")
            with patch.object(doctor, "CLI", missing):
                self.assertEqual(doctor.doctor(True)["status"], "FAIL")
            with patch.object(doctor, "APP", missing):
                self.assertEqual(doctor.doctor(True)["status"], "FAIL")
            with patch.dict(doctor.TOOLS, {"python": missing}):
                self.assertIn("python", doctor.doctor(True)["missingCore"])
                self.assertEqual(doctor.doctor(True)["status"], "FAIL")
            with patch.object(doctor, "agy_surface", side_effect=PermissionError):
                self.assertEqual(doctor.doctor(True)["status"], "UNKNOWN")
        good = {"exit": 0, "out": "{}", "stderrBytes": 0}
        with patch.object(
            doctor,
            "capture",
            side_effect=[
                sp.TimeoutExpired("child", 12),
                OSError("blocked"),
                *([good] * 15),
            ],
        ):
            records = doctor.probes({})
        self.assertEqual(records["cleanChild"]["error"], "Timeout")
        self.assertEqual(records["pipe"]["pwsh"]["status"], "UNKNOWN")
        self.assertEqual(records["pipe"]["node"]["status"], "PASS")
        self.assertEqual(records["appVersion"]["status"], "PASS")
