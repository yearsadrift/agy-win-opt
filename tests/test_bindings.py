"""Wave 2A 的独立发现、真实进程绑定及双向迁移。"""

import io
import json
from pathlib import Path
import shutil
import subprocess as sp
import sys
from unittest.mock import patch
import venv
import zipfile

from agywin import bindings, manage
from agywin.common import ROOT, TOOLS, data, sha
from agywin.managed_io import read_file
from agywin.targets import SKILL
from support import Case, PY


def minimal():
    return dict.fromkeys(bindings.TOOLS.keys() - bindings.CORE)


def admin(box, action, *args):
    return manage.main([action, "--area", box.name, *args])


def python_copy(folder):
    venv.EnvBuilder(symlinks=False, with_pip=False).create(folder)
    return folder / "Scripts/python.exe"


class Discovery(Case):
    def setUp(self):
        super().setUp()
        self.box = manage.Sandbox(self.key)

    def test_policy(self):
        self.assertEqual(bindings.CORE, {"python", "pwsh", "cmd", "git"})
        self.assertEqual(len(bindings.TOOLS), 18)
        self.assertNotRegex(str(bindings.POLICY), "[A-Za-z]:")
        for spec in bindings.TOOLS.values():
            self.assertEqual(spec["kind"], "exe")
            self.assertIn("explicit", spec["discover"])

    def test_six_layouts(self):
        exe = python_copy(self.base / "中文 用户 [A]")
        bait = self.put("bait", "workspace/python.exe")
        rg = self.put("v1", "local/Microsoft/WinGet/Links/rg.exe")
        ids = set()
        digest = manage.fingerprint(manage.inventory())
        for case in range(6):
            options = minimal()
            with patch.object(bindings, "LOCAL", self.base / "local"):
                if case == 0:
                    options["python"] = sys.executable
                if case == 1:
                    options["python"] = str(exe)
                if case in (3, 4):
                    del options["rg"]
                if case == 4:
                    rg.rename(self.base / "previous.exe")
                    rg.write_bytes(b"v2")
                if case == 5:
                    options["node"] = str(self.put("node", "用户 甲/node.exe"))
                plan, _, _, payload = self.box.prepare(explicit=options)
                self.assertEqual(plan["sourceSha256"], digest)
                key = plan["bindingId"]
                ids.add(key)
                raw = payload[f"bindings/{key}.json"]
                self.assertEqual(sha(raw), key)
                lock = json.loads(raw)["tools"]
                self.assertNotIn(str(bait), str(lock))
                if case == 2:
                    self.assertEqual(lock.keys(), bindings.CORE)
                if case in (3, 4):
                    self.assertEqual(lock["rg"]["source"], "winget")
                    self.assertEqual(lock["rg"]["sha256"], sha(rg.read_bytes()))
                for row in lock.values():
                    self.assertRegex(row["volumeSerial"], "^[a-f0-9]{16}$")
                    self.assertRegex(row["fileId"], "^[a-f0-9]{32}$")
        self.assertEqual(len(ids), 6)
        self.assertFalse(self.box.host.exists())

    def test_winget_retarget(self):
        # 用解析夹具切换链接终点，不创建真实重解析点。
        local = self.base / "local"
        link = local / "Microsoft/WinGet/Links/rg.exe"
        first, second = [self.put("same", f"local/Microsoft/WinGet/Packages/{v}/rg.exe")
                         for v in ("old", "new")]
        target = first
        resolve = Path.resolve
        def redirected(path, *args, **kwargs):
            return target if path == link else resolve(path, *args, **kwargs)
        with patch.object(bindings, "LOCAL", local), patch.object(Path, "resolve", redirected):
            row = next(bindings.candidates("rg", {}))
            self.assertEqual(row["resolvedPath"], str(first))
            target = second
            with self.assertRaisesRegex(bindings.ToolError, "TOOL_DRIFT"):
                with bindings.verified("rg", row):
                    self.fail("不应执行新目标")
            self.assertEqual(next(bindings.candidates("rg", {}))["resolvedPath"], str(second))

    def test_path_advisory(self):
        outside = self.put("no", "external/node.exe")
        bait = self.put("bait", "workspace/node.exe")
        self.put("stub", "WindowsApps/node.exe")
        path = ";".join(map(str, (bait.parent, outside.parent, self.base / "WindowsApps", ".")))
        with (patch.object(bindings, "ROOT", bait.parent), patch.object(Path, "cwd", return_value=bait.parent),
              patch.object(bindings.os, "environ", {"PATH": path}),
              patch.object(bindings, "known_folder", return_value=self.base / "empty"),
              patch.object(bindings, "python_registry", return_value=[]),
              patch.object(sp, "run", side_effect=AssertionError)):
            result = bindings.discover({})
            node = result["tools"]["node"]
            self.assertIsNone(node["selected"])
            self.assertEqual([r["source"] for r in node["candidates"]], ["path_candidate"])
            self.assertEqual(node["candidates"][0]["path"], str(outside))
            self.assertIn("node", result["missingOptional"])
            self.assertIn("git", result["missingCore"])
            self.assertRaisesRegex(bindings.ToolError, "MISSING_CORE", bindings.snapshot, {})

    def test_discover_compat(self):
        options = self.put(data({"rg": None}), "options.json")
        for entry in ("admin.py", "manage.py"):
            result = sp.run([*PY, ROOT / "management" / entry, "Discover", "--area", self.key,
                             "--tools-json", options, "--tool", "git=" + str(TOOLS["git"])],
                            cwd=self.base, capture_output=True, timeout=25, check=True)
            self.assertEqual(len(result.stdout.splitlines()), 1)
            row = json.loads(result.stdout)
            self.assertTrue(row["readOnly"])
            self.assertIn("rg", row["missingOptional"])
            self.assertEqual(row["tools"]["git"]["selected"]["source"], "explicit")
        self.assertEqual(list(self.base.iterdir()), [options])

    def test_override_rejections(self):
        for item in ("git=git.exe", "git=C:git.exe", "x=y", "git=C:\\x:bad.exe",
                     "git=\\\\server\\git.exe", "git=C:\\WindowsApps\\git.exe"):
            self.assertRaises(ValueError, bindings.overrides, [item], None)
        self.assertRaises(ValueError, admin, self.box, "Verify", "--tool", "git=git.exe")
        self.assertEqual(admin(self.box, "RebindPlan")["status"], "FAIL")

    def test_plan_apply_file_swap(self):
        tool = self.put("one", "custom.exe")
        options = dict(minimal(), node=str(tool))
        plan = self.box.prepare(explicit=options)[0]
        tool.rename(self.base / "old")
        tool.write_bytes(b"one")
        self.assertRaisesRegex(ValueError, "计划已变化", self.box.commit, plan["planId"], explicit=options)
        self.assertFalse(self.box.pending.exists())
        self.assertFalse(self.box.host.exists())

    def test_stale_python_not_probed(self):
        second = python_copy(self.base / "second")
        opts = dict(minimal(), python=str(second))
        plan = self.box.prepare(explicit=opts)[0]
        second.rename(self.base / "previous.exe")
        second.write_bytes(b"bait")
        with patch.object(sp, "run", side_effect=AssertionError):
            self.assertRaisesRegex(ValueError, "计划已变化", self.box.commit, plan["planId"], explicit=opts)

    def test_sandbox_target_position(self):
        script = (f". '{ROOT / 'management/_common.ps1'}'; "
                  "function Get-AgyBoundPython { throw 'WRONG_HOST' }; "
                  "function Resolve-AgyPython { throw 'SANDBOX' }; "
                  "Invoke-AgyAdmin -Items @('Plan','--area','--host')")
        proc = sp.run([TOOLS["pwsh"], "-NoProfile", "-Command", script], cwd=self.base,
                      capture_output=True, timeout=20)
        self.assertEqual(json.loads(proc.stdout)["message"], "SANDBOX")

    def test_explicit_interpreter(self):
        second = python_copy(self.base / "Py [二]")
        def ps(action, python, *args):
            result = sp.run([TOOLS["pwsh"], "-NoProfile", "-NonInteractive", "-File",
                             ROOT / f"management/{action}.ps1", "-Sandbox", self.key,
                             "-PythonExe", python, *args], cwd=self.base, capture_output=True,
                            timeout=60)
            self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
            return json.loads(result.stdout)

        first = ps("Plan", sys.executable)
        plan = ps("Plan", second)
        self.assertEqual(first["release"], plan["release"])
        self.assertNotEqual(first["bindingId"], plan["bindingId"])
        ps("Apply", second, "-PlanId", plan["planId"])
        row = bindings.load(self.box.host)[1]["python"]
        self.assertEqual(row["resolvedPath"], str(second))
        script = (f". '{ROOT / 'management/_common.ps1'}'; "
                  f"Get-AgyBoundPython '{self.box.host}' '{self.box.state}'")
        selected = sp.check_output([TOOLS["pwsh"], "-NoProfile", "-Command", script], cwd=self.base)
        self.assertEqual(selected.decode().strip(), str(second))
        run = sp.run([TOOLS["pwsh"], "-NoProfile", "-File", self.box.host / "d.ps1",
                      "python", "-c", "import sys;sys.stdout.buffer.write(sys.executable.encode())"],
                     cwd=self.base, capture_output=True, timeout=25)
        self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
        self.assertEqual(json.loads(run.stdout)["views"]["stdout"]["preview"], str(second))


class Rebinding(Case):
    def test_drift_rebind_rollback(self):
        box = manage.Sandbox(self.key)
        tool = self.base / "custom.exe"
        shutil.copyfile(TOOLS["cmd"], tool)
        options = self.put(data(dict(minimal(), node=str(tool))), "tools.json")
        opts = ("--tools-json", str(options))
        plan = admin(box, "Plan", *opts)
        first = admin(box, "Apply", *opts, "--plan-id", plan["planId"])
        folder = box.host / "releases" / first["release"]
        self.app = [*PY, folder / "agywin.py"]
        before = {p: read_file(p)[0] for p in folder.rglob("*") if p.is_file()}

        def invoke(rc):
            result = self.invoke("run", "--mode", "diagnostic", "--", "node", "/d", "/c", "ver", rc=rc)
            row = json.loads(result.stdout)
            self.assertEqual(row["exitCode"], rc)
            if rc:
                self.assertEqual(row["error"], "TOOL_DRIFT")
                self.assertFalse(row["stages"][0]["created"])

        invoke(0)
        with tool.open("ab") as f:
            f.write(b"changed")
        invoke(125)
        self.assertIn("TOOL_DRIFT", str(admin(box, "Doctor")))
        self.assertIn(b"TOOL_DRIFT", self.invoke("doctor", rc=1).stdout)
        tool.rename(self.base / "saved")
        shutil.copyfile(TOOLS["cmd"], tool)
        invoke(125)
        relative = self.invoke("run", "--mode", "diagnostic", "--", ".\\custom.exe", rc=125)
        self.assertEqual(json.loads(relative.stdout)["error"], "TOOL_DRIFT")
        self.assertIn("TOOL_DRIFT", str(admin(box, "Plan")))
        new = admin(box, "RebindPlan", *opts)
        self.assertEqual(new["sourceSha256"], first["release"])
        self.assertNotEqual(new["bindingId"], first["bindingId"])
        self.assertEqual(set(new["changes"]), {"active.json", f"bindings/{new['bindingId']}.json"})
        self.assertEqual(admin(box, "Apply", *opts, "--plan-id", new["planId"])["status"], "FAIL")
        result = admin(box, "RebindApply", *opts, "--plan-id", new["planId"])
        self.assertEqual(result["status"], "Applied")
        invoke(0)
        self.assertEqual(before, {p: read_file(p)[0] for p in folder.rglob("*") if p.is_file()})
        self.assertEqual(len(list((box.host / "bindings").iterdir())), 2)
        pointer = box.host / "active.json"
        raw = pointer.read_bytes()
        try:
            pointer.write_bytes(data(dict(release=first["release"], binding=first["bindingId"])))
            self.assertRaisesRegex(bindings.ToolError, "TOOL_DRIFT", bindings.load, box.host)
        finally:
            pointer.write_bytes(raw)
        box.rollback(tx=result["transaction"])
        self.assertEqual(box.verify()["binding"], first["bindingId"])
        invoke(125)


class Migration(Case):
    def test_original_manager_roundtrip(self):
        # 固定历史提交，直接运行其管理器，避免用新版模拟旧 Verify。
        revision = "2bc984e58654008af6d029721e272c7386bd060a"
        blob = sp.check_output([TOOLS["git"], "archive", "--format=zip", revision,
                                "agywin.py", "config", "antigravity", "src"], cwd=ROOT)
        legacy = self.base / "legacy"
        with zipfile.ZipFile(io.BytesIO(blob)) as files:
            files.extractall(legacy)
        host, cfg = self.base / "AgyWin", self.base / "profile/.gemini/config"
        cfg.parents[1].mkdir()
        script = """
import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from agywin import manage as m
m.host_roots=lambda:(Path(sys.argv[2]),Path(sys.argv[3]))
if sys.argv[4]=='install':
    box=m.Host()
    print(json.dumps(box.commit(box.prepare()[0]['planId'])))
else:
    print(json.dumps(m.main(['Verify','--host'])))
"""
        def old(action):
            return json.loads(sp.check_output([*PY, "-c", script, legacy / "src", host, cfg, action],
                                               cwd=self.base, timeout=90))
        with patch.object(manage, "host_roots", return_value=(host, cfg)):
            first = old("install")
            self.assertEqual(old("verify"), dict(status="PASS", state="ACTIVE"))
            box = manage.Host()
            original = box.verify()
            skill = box.target(SKILL + "/SKILL.md")
            text = skill.read_bytes()
            pointer = (host / "active.json").read_bytes()
            self.assertEqual(json.loads(pointer), {"release": first["release"]})
            plan = box.prepare()[0]
            tx = box.commit(plan["planId"])
            self.assertEqual(box.verify()["binding"], tx["bindingId"])
            self.assertTrue((host / "bindings" / (tx["bindingId"] + ".json")).is_file())
            build = self.put("print('done')", "项目 [外部]/build.py")
            output = sp.check_output([TOOLS["pwsh"], "-NoProfile", "-File", host / "d.ps1",
                                      "python", "build.py"], cwd=build.parent)
            self.assertEqual(json.loads(output)["views"]["stdout"]["preview"], "done")
            box.rollback(tx=tx["transaction"])
            self.assertEqual(original["files"], box.verify()["files"])
            self.assertEqual(original["transaction"], box.verify()["transaction"])
            self.assertEqual(pointer, (host / "active.json").read_bytes())
            self.assertEqual(text, skill.read_bytes())
            self.assertFalse((host / "d.ps1").exists())
            self.assertFalse((host / "bindings").exists())
            self.assertEqual(old("verify"), dict(status="PASS", state="ACTIVE"))
