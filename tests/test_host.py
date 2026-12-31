"""宿主适配器的写入和进程中断只在独占沙箱内发生。"""

import json
from pathlib import Path
import subprocess as sp
import sys
from unittest.mock import patch

from agywin import manage
from agywin.common import ROOT, TOOLS, checked
from agywin.managed_io import read_file
from agywin.targets import RULE, SKILL, inventory
from support import Case, PY


CRASH = """
import os, sys
sys.path.insert(0, sys.argv[1])
from agywin import manage as m
from agywin.common import area, checked
root = area(sys.argv[2])
home = checked('local/AgyWin', root)
cfg = checked('profile/.gemini/config', root)
m.host_roots = lambda: (home, cfg)
box = m.Host()
assert (box.host, box.integration) == (home, cfg)
source = root / 'upgrade'
op = sys.argv[3]
uninstall = op in ('Uninstall', 'Rule')
if op == 'Archive':
    box.mark = lambda info: os._exit(78)
if op == 'Marker':
    rename = os.rename
    def hold(src, dst):
        if dst == box.pending:
            os._exit(78)
        rename(src, dst)
    os.rename = hold
if op in ('Forward', 'Inverse'):
    replace = os.replace
    def hold(src, dst):
        if dst == box.active:
            os._exit(78)
        replace(src, dst)
    os.replace = hold
    if op == 'Inverse':
        box.rollback()
        raise AssertionError
plan = box.prepare(uninstall, source)[0]
write = m.atomic
def stop(path, *args, **kwargs):
    write(path, *args, **kwargs)
    if op == 'Rule' and path == box.target('gemini/config/rules/agy-windows.md'):
        os._exit(78)
    if op in ('Uninstall','Apply') and path == (box.target(m.SKILL + '/SKILL.md') if uninstall else box.active):
        os._exit(78)
m.atomic = stop
box.commit(plan['planId'], uninstall, source)
"""


class HostDeployment(Case):
    def setUp(self):
        super().setUp()
        self.home = checked("local/AgyWin", self.base)
        self.cfg = checked("profile/.gemini/config", self.base)
        self.home.parent.mkdir()
        self.cfg.parents[1].mkdir()
        self.enterContext(patch.object(manage, "host_roots", return_value=(self.home, self.cfg)))
        self.box = manage.Host()
        self.assertEqual((self.box.host, self.box.integration), (self.home, self.cfg))

    def admin(self, op, *args):
        return manage.main([op, "--host", *args])

    def apply(self, uninstall=False):
        plan = self.admin("Plan", *(["--uninstall"] if uninstall else []))
        self.assertTrue(plan.get("readOnly"), plan)
        result = self.admin("Uninstall" if uninstall else "Apply", "--plan-id", plan["planId"])
        self.assertEqual(result["status"], "Uninstalled" if uninstall else "Applied", result)
        return result

    def upgrade(self):
        for key, raw in inventory().items():
            if not key.startswith("gemini/"):
                if key == "antigravity/rules/agy-windows.md":
                    raw += b"\n"
                self.put(raw, "upgrade/" + key)
        return self.base / "upgrade"

    def crash(self, op):
        child = sp.run([*PY, "-c", CRASH, ROOT / "src", self.key, op],
                       cwd=self.base, capture_output=True, timeout=90)
        self.assertEqual(child.returncode, 78, child.stderr)
        self.assertEqual(self.box.pending.is_file(), op not in ("Archive", "Marker"))

    def test_owner_forward_inverse_crash(self):
        initial = self.apply()["release"]
        source = self.upgrade()
        self.crash("Forward")
        tx = self.box.load_tx(self.box.pending_id())
        stage = self.box.stage(tx, manage.OWNER, False)
        self.assertEqual(read_file(stage)[0], tx["owner"]["published"])
        fake = self.put("extra", self.box.stage(tx, manage.OWNER, True))
        self.assertEqual(self.admin("Recover")["status"], "CORRUPT")
        fake.unlink()
        original = stage.rename(self.base / "genuine")
        stage.write_bytes(original.read_bytes())
        self.assertEqual(self.admin("Recover")["status"], "CONFLICT")
        stage.unlink()
        original.rename(stage)
        self.assertEqual(self.admin("Recover")["status"], "Recovered")
        self.assertEqual(self.box.verify()["release"], initial)
        self.assertEqual(self.admin("Recover")["status"], "NoChange")
        self.box.commit(self.box.prepare(source=source)[0]["planId"], source=source)
        self.crash("Inverse")
        tx = self.box.load_tx(self.box.pending_id())
        self.assertEqual(read_file(self.box.stage(tx, manage.OWNER, True))[0], tx["owner"]["restored"])
        self.assertEqual(self.admin("Recover")["status"], "Recovered")
        self.assertEqual(self.box.verify()["release"], initial)
        self.assertEqual(self.admin("Recover")["status"], "NoChange")

    def test_archive_and_marker_crash(self):
        self.upgrade()
        for op, state in (("Archive", "EMPTY"), ("Marker", "EMPTY"), ("Archive", "ACTIVE")):
            if state == "ACTIVE":
                self.apply()
            self.crash(op)
            self.assertEqual(self.admin("Verify")["state"], "CORRUPT")
            result = self.admin("Recover")
            self.assertEqual((result["status"], result["state"]), ("Recovered", state))
            self.assertTrue(self.box.load_tx(result["transaction"])["closed"])
            self.assertEqual(self.admin("Recover")["status"], "NoChange")
            self.assertIn("planId", self.admin("Plan"))

    def test_predecessor_directory_preflight(self):
        self.apply()
        self.crash("Rule")
        rules = self.box.target(RULE).parent
        saved = rules.rename(self.base / "saved")
        rules.mkdir()
        def snapshot():
            return {p: (p.stat().st_ino, p.stat().st_mtime_ns) for p in self.base.rglob("*")}
        before = snapshot()
        with (patch.object(manage, "save", side_effect=AssertionError),
              patch.object(manage, "atomic", side_effect=AssertionError),
              patch.object(Path, "unlink", side_effect=AssertionError)):
            self.assertEqual(self.admin("Recover")["status"], "CONFLICT")
        self.assertEqual(snapshot(), before)
        rules.rmdir()
        saved.rename(rules)
        self.assertEqual(self.admin("Recover")["status"], "Recovered")

    def installed(self, release):
        folder = self.home / "releases" / release
        entry = folder / "agywin.py"
        skill = self.box.target(SKILL + "/SKILL.md").read_text("utf8")
        self.assertIn(str(entry), skill)
        self.assertIn(sys.executable, skill)
        self.assertNotIn("@AGYWIN_ENTRY@", skill)
        self.assertNotIn("@PYTHON_EXE@", skill)
        self.assertIn("'--workspace'", skill)
        self.app = [*PY, str(entry)]
        before = {p: read_file(p)[0] for p in folder.rglob("*") if p.is_file()}
        # 直接执行已渲染的 Skill 示例，验证 PowerShell 分传、当前目录和单次构建。
        build = self.put(
            "from pathlib import Path\nPath('once').open('x').close()\nprint('ok')\n",
            "示例项目/build.py",
        )
        snippet = skill.split("```powershell\n", 1)[1].split("```", 1)[0]
        sample = sp.run(
            [TOOLS["pwsh"], "-NoProfile", "-NonInteractive", "-Command", snippet + "\nexit $rc"],
            cwd=build.parent, capture_output=True, timeout=30,
        )
        self.assertEqual(sample.returncode, 0, sample.stderr)
        self.assertTrue((build.parent / "once").is_file())
        first = json.loads(sample.stdout)
        self.assertEqual(first["exitCode"], sample.returncode)
        self.assertRegex(first["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(first["capture"], "complete")
        show = ("--workspace", build.parent, "show", first["id"])
        report = json.loads(self.invoke(*show, "--diagnostics").stdout)
        self.assertEqual(report["id"], first["id"])
        self.assertEqual(self.invoke(*show, "--safe").stdout.strip(), b"ok")
        ids = {}
        for name in ("项目 A", "项目 B"):
            root = self.put(name, name + "/输入[1].txt").parent
            self.put("无效策略", root / "config/tool-policy.json")
            args = ("--workspace", root)
            info = json.loads(self.invoke(*args, "inspect", "--", "输入[1].txt").stdout)
            self.assertEqual(info["bytes"], len(name.encode()))
            self.assertEqual(self.invoke(*args, "read", "--raw", "输入[1].txt").stdout, name.encode())
            result = json.loads(self.invoke(
                *args, "run", "--mode", "diagnostic", "--", *PY, "-c",
                "import os;print(os.path.basename(os.getcwd()),end='')"
            ).stdout)
            self.assertEqual(result["capture"], "complete")
            rid = ids[root] = result["id"]
            log = self.home / "runs" / rid / "stdout.bin"
            self.assertEqual(log.read_bytes(), name.encode())
            self.assertEqual(self.invoke(*args, "show", rid, "--raw").stdout, name.encode())
            self.assertFalse((root / ".work").exists())
            self.assertFalse((root / "runs").exists())
        for root, rid in ids.items():
            args = ("--workspace", root)
            other = next(item for item in ids.values() if item != rid)
            self.invoke(*args, "show", other, "--meta", rc=125)
            self.assertEqual(json.loads(self.invoke(*args, "show", "latest", "--meta").stdout)["id"], rid)
            self.invoke(*args, "read", "../input", rc=125)
            self.invoke(*args, "read", self.home / "active.json", rc=125)
            report = json.loads(self.invoke(*args, "doctor").stdout)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["integrity"]["installedSha256"], release)
            self.assertEqual(report["integrity"]["stateRoot"], str(self.home))
        self.assertEqual(before, {p: read_file(p)[0] for p in folder.rglob("*") if p.is_file()})
        self.assertFalse((folder / ".work").exists())
        self.assertFalse((folder / ".sandbox").exists())
        self.assertEqual(self.admin("Verify")["status"], "PASS")
        return ids

    def test_full_lifecycle(self):
        paths = [self.put("外部配置", self.cfg / name) for name in (
            "config.json", "hooks.json", "mcp_config.json", "rules/other.md",
            "skills/other/SKILL.md", "plugins/other/config.json",
        )]

        def snapshot():
            return {p: (read_file(p), p.stat().st_mtime_ns) for p in paths}

        before = snapshot()
        plan = self.admin("Plan")
        self.assertEqual(plan, manage.main(["Plan", "--host-plan"]))
        self.assertEqual(plan["state"], "EMPTY")
        self.assertFalse(self.home.exists())
        self.assertEqual(self.admin("Doctor", "--quick")["status"], "PASS")
        self.assertFalse(self.home.exists())
        tx = self.apply()
        self.assertEqual(snapshot(), before)
        ids = self.installed(tx["release"])
        self.assertEqual(self.admin("Apply", "--plan-id", self.admin("Plan")["planId"])["status"], "NoChange")
        source = self.upgrade()
        updated = self.box.commit(self.box.prepare(source=source)[0]["planId"], source=source)
        self.assertNotEqual(tx["release"], updated["release"])
        self.assertEqual(self.admin("Doctor")["integrity"]["installedSha256"], updated["release"])
        self.assertIn(updated["release"], self.box.target(SKILL + "/SKILL.md").read_text("utf8"))
        old_app = self.app
        self.app = [*PY, self.home / "releases" / updated["release"] / "agywin.py"]
        for root, rid in ids.items():
            self.assertEqual(self.invoke("--workspace", root, "show", rid, "--raw").stdout, root.name.encode())
        self.app = old_app
        self.assertEqual(snapshot(), before)
        self.assertEqual(self.admin("Rollback", "--transaction", updated["transaction"])["status"], "RolledBack")
        self.assertEqual(manage.Host().verify()["release"], tx["release"])
        self.assertEqual(snapshot(), before)
        for op, phase in (("Apply", "APPLYING"), ("Uninstall", "UNINSTALLING")):
            self.crash(op)
            self.assertEqual(self.admin("Verify")["state"], phase)
            self.assertEqual(self.admin("Recover")["status"], "Recovered")
            self.assertEqual(manage.Host().verify()["release"], tx["release"])
            self.assertEqual(self.admin("Recover")["status"], "NoChange")
            self.assertEqual(snapshot(), before)
        for root, rid in ids.items():
            self.assertEqual(self.invoke("--workspace", root, "show", rid, "--raw").stdout, root.name.encode())
        self.apply(True)
        self.assertEqual(snapshot(), before)
        self.assertEqual(self.admin("Verify")["state"], "EMPTY")
        self.assertTrue((self.home / "runs").is_dir())
        self.assertFalse((self.home / "releases").exists())
        self.assertFalse(self.box.target(RULE).exists())
        self.assertFalse(self.box.target(SKILL + "/SKILL.md").parent.exists())
        self.assertFalse(self.box.active.exists())
        self.assertFalse(self.box.pending.exists())

    def test_scope_and_reparse(self):
        tx = self.apply()
        self.app = [*PY, self.home / "releases" / tx["release"] / "agywin.py"]
        link = self.home / "runs"
        external = self.put(b"keep", "outside/foreign").parent
        sp.run([TOOLS["cmd"], "/d", "/c", "mklink", "/J", link, external],
               capture_output=True, check=True)
        try:
            self.invoke("--workspace", external, "run", "--", *PY, "-c", "pass", rc=125)
            self.invoke("--workspace", external, "show", "latest", "--meta", rc=125)
            self.assertEqual(list(external.iterdir()), [external / "foreign"])
        finally:
            link.rmdir()
        self.assertEqual(self.admin("Rollback")["state"], "EMPTY")
        self.assertFalse(self.cfg.parent.exists())
        self.assertTrue(self.cfg.parents[1].exists())

    def test_fail_closed(self):
        plan = self.admin("Plan")
        self.assertEqual(self.admin("Apply", "--plan-id", "stale")["status"], "FAIL")
        self.assertFalse(self.home.exists())
        for key in ("gemini/config/rules/other.md", "gemini/config/config.json",
                    "gemini/config/skills/other/a", "gemini/config/skills/agy-windows/../../x"):
            self.assertRaises(ValueError, self.box.target, key)
        for key in ("gemini/config/plugins", "gemini/config/skills/other", "runs",
                    "releases/../outside", "control", "gemini/config/skills/agy-windows/../other"):
            self.assertRaises(ValueError, self.box.directory, key)
        for argv in (["Plan", "--host", "--area", self.key], ["Recover", "--host-plan"],
                     ["Apply", "--host"], ["Rollback", "--host", "--quick"]):
            self.assertRaises(ValueError, manage.main, argv)
        other = self.put("mine", self.cfg / "rules/agy-windows.md")
        self.assertNotEqual(self.admin("Apply", "--plan-id", plan["planId"])["status"], "Applied")
        self.assertEqual(other.read_text(), "mine")
        self.assertFalse(self.home.exists())

    def test_no_shared_enumeration(self):
        import stage4_host

        self.cfg.mkdir(parents=True)
        parents = {self.cfg, self.cfg / "rules", self.cfg / "skills", self.cfg.parent}
        original = Path.iterdir

        def guarded(path):
            self.assertNotIn(path, parents)
            return original(path)

        with (patch.object(Path, "iterdir", guarded),
              patch.object(stage4_host, "host_roots", return_value=(self.home, self.cfg)),
              patch("agywin.doctor.clean", side_effect=AssertionError),
              patch("agywin.doctor.agy_surface", side_effect=AssertionError),
              patch("winreg.OpenKey", side_effect=AssertionError)):
            self.apply()
            self.assertIn("config/rules/agy-windows.md", stage4_host.snapshot())
            self.assertTrue(self.admin("RunsPlan", "--expired")["readOnly"])
            for opts in ([], ["--quick"]):
                self.assertEqual(self.admin("Doctor", *opts)["status"], "PASS")
            self.put("new", self.cfg / "rules/new.md")
            self.put("new", self.cfg / "skills/new/SKILL.md")
            self.apply(True)
        self.assertEqual((self.cfg / "rules/new.md").read_text(), "new")
        self.assertEqual((self.cfg / "skills/new/SKILL.md").read_text(), "new")

    def test_host_switches(self):
        # 副本仅将 argv 转成 JSON。即使转发有误，也没有可写宿主的 Python 入口。
        self.put("import json,sys\nprint(json.dumps(sys.argv[1:]))\n", "management/admin.py")
        self.put((ROOT / "management/_common.ps1").read_bytes(), "management/_common.ps1")
        for op, args, expected in (
            ("Plan", ["-HostPlan"], ["Plan", "--host"]),
            ("Plan", ["-HostTarget", "-Uninstall"], ["Plan", "--host", "--uninstall"]),
            ("Apply", ["-HostTarget", "-PlanId", "abc"], ["Apply", "--host", "--plan-id", "abc"]),
            ("Verify", ["-HostTarget"], ["Verify", "--host"]),
            ("Doctor", ["-HostTarget", "-Quick"], ["Doctor", "--host", "--quick"]),
            ("Rollback", ["-HostTarget", "-TransactionId", "abc"], ["Rollback", "--host", "--transaction", "abc"]),
            ("Rollback", ["-HostTarget", "-Recover"], ["Recover", "--host"]),
            ("Uninstall", ["-HostTarget", "-PlanId", "abc"], ["Uninstall", "--host", "--plan-id", "abc"]),
        ):
            script = self.put((ROOT / f"management/{op}.ps1").read_bytes(), f"management/{op}.ps1")
            result = sp.run([TOOLS["pwsh"], "-NoLogo", "-NoProfile", "-NonInteractive",
                             "-File", script, *args, "-PythonExe", sys.executable],
                            cwd=self.base, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), expected)
