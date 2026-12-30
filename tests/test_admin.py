import json
from pathlib import Path
from unittest.mock import patch
import subprocess as sp

from agywin.audit import audit, frontmatter
from agywin import doctor, manage
from agywin.common import ROOT, TOOLS, data, digest
from agywin.manage import Sandbox, inventory
from agywin.store import Capture, reading
from support import Case, PY


class Management(Case):
    def setUp(self):
        super().setUp()
        self.box = Sandbox(self.key)

    def apply(self, uninstall=False, source=ROOT, interrupt=None):
        plan = self.box.prepare(uninstall, source)[0]
        return self.box.commit(plan["planId"], uninstall, source, interrupt)

    def snapshot(self):
        return {
            p.relative_to(self.box.host): digest(p) for p in self.box.host.rglob("*") if p.is_file()
        }

    def version2(self):
        for key, b in inventory().items():
            if not key.startswith("gemini/"):
                self.put(b, "source/" + key)
        source = self.base / "source"
        rule = source / "antigravity/rules/agy-windows.md"
        rule.write_bytes(rule.read_bytes() + b"\n")
        return source

    def ps(self, name, *extra):
        process = sp.run(
            [
                TOOLS["pwsh"],
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                ROOT / "management" / (name + ".ps1"),
                "-Sandbox",
                self.key,
                *extra,
            ],
            cwd=self.base,
            stdin=sp.DEVNULL,
            capture_output=True,
            timeout=20,
            creationflags=sp.CREATE_NO_WINDOW,
        )
        self.assertEqual(process.returncode, 0, process.stderr[:600])
        return json.loads(process.stdout)

    def logs(self, action, *args, rc=0, compat=False):
        script = "manage.py" if compat else "admin.py"
        result = sp.run([*PY, ROOT / "management" / script, action, "--area", self.key, *args],
                        cwd=self.base, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, rc, (result.stdout[:500], result.stderr))
        self.assertEqual(len(result.stdout.splitlines()), 1)
        return json.loads(result.stdout)

    def test_runs_plan_prune(self):
        self.assertEqual(self.logs("RunsPlan", "--expired")["matches"], [])
        self.assertFalse(list(self.base.iterdir()))
        project = "a"*64
        current = Capture(self.base, project=project)
        current.write("stdout", b"keep")
        current.finish(dict(status="completed"))
        c = Capture(self.base, project=project)
        c.write("stdout", b"erase")
        c.started = 1
        c.finish(dict(status="completed"))
        opts = ("--expired", "--project", project)
        before = {p: p.stat().st_mtime_ns for p in self.base.rglob("*")}
        plan = self.logs("RunsPlan", *opts)
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in self.base.rglob("*")})
        self.assertEqual([m["id"] for m in plan["matches"]], [c.id])
        self.assertEqual(plan["projects"][project], dict(records=2, bytes=9))
        self.assertEqual(plan["releaseBytes"], 5)
        self.assertIn(dict(id=current.id, reason="not_expired"), plan["skipped"])
        self.logs("RunsPrune", *opts, rc=1)
        with reading(self.base, c.id, project):
            self.assertIn("active_lease", str(self.logs("RunsPlan", *opts)))
            self.logs("RunsPrune", *opts, "--plan-id", plan["planId"], rc=1)
        result = self.logs("RunsPrune", *opts, "--plan-id", plan["planId"], compat=True)
        self.assertEqual((result["removed"], result["releasedBytes"]), (1, 5))
        self.assertFalse(c.dir.exists())
        self.assertTrue(current.meta.exists())
        self.logs("RunsPrune", *opts, "--plan-id", plan["planId"], rc=1)

    def test_runs_stale_and_drift(self):
        records = []
        for _ in range(2):
            c = Capture(self.base)
            c.write("stdout", b"same")
            c.finish(dict(status="completed"))
            records.append(c)
        opts = ("--project", c.project)
        plan = self.logs("RunsPlan", *opts)
        self.assertEqual(len(plan["matches"]), 2)
        self.logs("RunsPrune", "--run-id", c.id, "--plan-id", plan["planId"], rc=1)
        stream = c.dir / "stdout.bin"
        stream.rename(self.base / "old")
        stream.write_bytes(b"same")
        self.logs("RunsPrune", *opts, "--plan-id", plan["planId"], rc=1)
        self.assertIn("evidence_drift", str(self.logs("RunsPlan", "--run-id", c.id)))
        self.assertTrue(all(item.meta.exists() for item in records))

    def test_doctor_scope(self):
        fake = self.put("tool", "tools/test.exe")
        with (patch.object(doctor, "APP", fake), patch.object(doctor, "CLI", fake),
              patch.object(doctor, "TOOLS", {"python": fake}),
              patch.object(Path, "home", side_effect=AssertionError("读取宿主目录")),
              patch.object(doctor, "clean", side_effect=AssertionError("环境")),
              patch.object(doctor, "reg", side_effect=AssertionError("注册表")),
              patch.object(doctor, "safe_json", side_effect=AssertionError("配置")),
              patch.object(doctor, "run", side_effect=AssertionError("主动探针"))):
            for opts in ([], ["--quick"]):
                report = manage.main(["Doctor", *opts])
                self.assertEqual(report["status"], "PASS")
                self.assertFalse(report["activeProbes"]["enabled"])
                with patch.object(doctor, "agy_surface", side_effect=AssertionError("宿主探针")):
                    simulated = manage.main(["Doctor", "--area", self.key, *opts])
                self.assertEqual(simulated["integrity"]["sandbox"], "empty")
                self.assertFalse(simulated["activeProbes"]["enabled"])
        self.assertEqual(self.ps("Doctor")["mode"], "sandbox")
        self.assertEqual(self.ps("Doctor", "-Quick")["mode"], "sandbox")

    def test_D01_plan(self):
        plan = self.box.prepare()[0]
        self.assertEqual(plan, self.box.prepare()[0])
        self.assertTrue(plan["changes"])
        self.assertEqual(list(self.base.iterdir()), [])
        self.assertRaises(ValueError, Sandbox, "D:\\outside")

    def test_D02_apply(self):
        plan = self.box.prepare()[0]
        tx = self.apply()
        self.assertEqual(tx["status"], "Applied")
        self.assertEqual({p.as_posix() for p in self.snapshot()}, set(plan["changes"]))
        self.assertEqual(self.box.verify()["transaction"], tx["transaction"])
        release = self.box.host / "releases" / tx["release"]
        self.assertEqual(
            sp.run([*PY, release / "agywin.py", "--help"], capture_output=True).returncode, 0
        )

    def test_D03_repeat(self):
        self.apply()
        before = self.snapshot()
        self.assertEqual(self.apply()["status"], "NoChange")
        self.assertEqual(before, self.snapshot())

    def test_D04_upgrade(self):
        first = self.apply()
        before = self.snapshot()
        second = self.apply(source=self.version2())
        self.assertNotEqual(first["release"], second["release"])
        self.assertTrue((self.box.host / "releases" / first["release"]).is_dir())
        self.box.rollback(tx=second["transaction"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.box.verify()["release"], first["release"])

    def test_D05_interrupt(self):
        before = self.apply()
        original = self.snapshot()
        source = self.version2()
        with self.assertRaises(InterruptedError):
            self.apply(source=source, interrupt=5)
        self.assertRaises(ValueError, self.box.verify)
        self.assertEqual(Sandbox(self.key).rollback(recover=True)["status"], "Recovered")
        self.assertEqual(original, self.snapshot())
        self.assertEqual(self.box.verify()["release"], before["release"])
        self.assertEqual(self.box.rollback(recover=True)["status"], "NoChange")

    def test_D06_drift(self):
        self.apply()
        target = self.box.host / "gemini/config/rules/agy-windows.md"
        target.write_bytes(b"user edit")
        self.assertRaises(ValueError, self.box.prepare)
        self.assertRaises(ValueError, self.box.rollback)
        self.assertRaises(ValueError, self.apply, True)
        self.assertEqual(target.read_bytes(), b"user edit")
        d = self.invoke("doctor", "--quick", rc=1)
        self.assertEqual(json.loads(d.stdout)["status"], "FAIL")

    def test_hard_exit_mid_commit(self):
        code = """
import sys,os
sys.path.insert(0,sys.argv[1])
import agywin.manage as manager
box=manager.Sandbox(sys.argv[2])
write=manager.atomic
def stop(p,*args):
    write(p,*args)
    if p.is_relative_to(box.host):
        os._exit(75)
manager.atomic=stop
manager.main(['Apply','--area',box.name,'--plan-id',box.prepare()[0]['planId']])
"""
        child = sp.run(
            [*PY, "-c", code, ROOT / "src", self.key],
            cwd=self.base,
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(child.returncode, 75, child.stderr)
        self.assertTrue(self.box.pending.exists())
        self.assertEqual(self.ps("Rollback", "-Recover")["status"], "Recovered")
        self.assertIsNone(self.box.verify())
        self.assertFalse(self.box.host.exists())

    def test_D07_collision(self):
        conflict = self.put("mine", "host/gemini/config/rules/agy-windows.md")
        self.assertRaises(ValueError, self.box.prepare)
        self.assertEqual(conflict.read_bytes(), b"mine")
        self.assertFalse(self.box.active.exists())

    def test_D08_rollback(self):
        tx = self.apply()
        self.assertRaises(ValueError, self.box.rollback, False, "0" * 32)
        self.box.rollback(tx=tx["transaction"])
        self.assertFalse(self.box.host.exists())
        self.assertIsNone(self.box.verify())

    def test_D09_uninstall(self):
        self.apply()
        self.apply(source=self.version2())
        f = self.put("user", "host/gemini/config/rules/manual.md")
        self.assertEqual(self.apply(True)["status"], "Uninstalled")
        self.assertEqual(list(self.snapshot()), [f.relative_to(self.box.host)])
        self.assertEqual(f.read_bytes(), b"user")
        self.assertIsNone(self.box.verify())

    def test_D10_noninterference(self):
        from agywin.doctor import LM, CU, MACHINE

        # 用非空哨兵文件模拟用户配置、注册表和 PATH，禁止实际访问宿主。
        home = self.base / "fixture"
        machine = self.put("machine-path", "fixture/machine")
        user = self.put("user-path", "fixture/user")
        env = self.put("process-path", "fixture/process")
        def reg(hive, key, name):
            return (machine if hive == LM else user).read_bytes()

        def host():
            paths = [
                home / ".gitconfig",
                home / ".gemini/config/config.json",
                home / ".gemini/config/hooks.json",
                home / ".gemini/config/mcp_config.json",
                home / ".gemini/antigravity-cli/settings.json",
                home / "Documents/PowerShell/Microsoft.PowerShell_profile.ps1",
            ]
            for f in paths:
                if not f.exists() and seed:
                    self.put("sentinel", f)
            return (
                reg(LM, MACHINE, "Path"),
                reg(CU, "Environment", "Path"),
                env.read_bytes(),
                [(f, digest(f) if f.is_file() else None) for f in paths],
                [p.resolve() for p in TOOLS.values()],
            )

        seed = True
        state = host()
        seed = False
        with (patch("winreg.OpenKey", side_effect=AssertionError("宿主注册表")),
              patch("os.putenv", side_effect=AssertionError("环境写入")),
              patch("os.unsetenv", side_effect=AssertionError("环境删除")),
              patch("pathlib.Path.home", return_value=home)):
            self.apply()
            self.apply(True)
        self.assertEqual(state, host())

    def test_ps_wrappers(self):
        plan = self.ps("Plan")
        self.assertEqual(list(self.base.iterdir()), [])
        tx = self.ps("Apply", "-PlanId", plan["planId"])
        self.assertEqual(self.ps("Verify")["status"], "PASS")
        self.assertEqual(self.ps("Doctor", "-Quick")["integrity"]["sandbox"], "verified")
        self.assertEqual(
            self.ps("Rollback", "-TransactionId", tx["transaction"])["status"], "RolledBack"
        )
        self.ps("Apply", "-PlanId", plan["planId"])
        plan = self.ps("Plan", "-Uninstall")
        self.assertEqual(self.ps("Uninstall", "-PlanId", plan["planId"])["status"], "Uninstalled")
        self.assertEqual(self.ps("Verify")["status"], "Empty")

    def test_stale_plan(self):
        plan = self.box.prepare()[0]
        self.assertRaises(ValueError, self.box.commit, plan["planId"], False, self.version2())
        self.assertFalse(self.box.host.exists())

    def test_archive_damage(self):
        tx = self.apply()
        path = self.box.archive(tx["transaction"])
        doc = json.loads(path.read_bytes())
        doc["transaction"]["old"] = {}
        path.write_bytes(data(doc))
        self.assertRaises(ValueError, self.box.rollback)
        self.assertTrue(self.box.host.exists())

    def test_audit(self):
        result = audit()
        self.assertLessEqual(result["rule"]["estimatedTokens"], 160)
        self.assertLessEqual(result["residentEstimate"], 300)
        self.assertEqual(result["references"], 6)
        for text in ("hello", "---\nname: a\nname: b\n---\nx", "---\ndescription: a: b\n---\nx"):
            self.assertRaises(ValueError, frontmatter, text)
