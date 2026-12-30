"""只在测试私有双根上注入真正的硬退出。"""

import os
from pathlib import Path
import subprocess as sp
from unittest.mock import patch

from agywin import bindings, manage
from agywin.common import ROOT, data, project_path
from support import Case, PY
from test_bindings import minimal


CRASH = """
import os,sys
sys.path.insert(0,sys.argv[1])
from agywin import bindings,manage as m
base=m.area(sys.argv[2])
m.host_roots=lambda:(base/'AgyWin',base/'profile/.gemini/config')
box=m.Host()
op,point=sys.argv[3:]
write=m.atomic
def stop(path,*args,**kwargs):
    write(path,*args,**kwargs)
    if path.name==point or (point=='binding' and path.parent==box.host/'bindings'):
        os._exit(71)
m.atomic=stop
remove=box.clean_dirs
def clean(info):
    remove(info)
    if point=='cleanup':
        os._exit(71)
box.clean_dirs=clean
if op=='Rollback':
    box.rollback()
else:
    uninstall=op=='Uninstall'
    options=dict.fromkeys(bindings.TOOLS.keys()-bindings.CORE)
    plan=box.prepare(uninstall,base/'source',explicit=options)[0]
    box.commit(plan['planId'],uninstall,base/'source',explicit=options)
"""


class WaveRecovery(Case):
    def setUp(self):
        super().setUp()
        self.home = self.base / "AgyWin"
        self.cfg = self.base / "profile/.gemini/config"
        self.cfg.parents[1].mkdir()
        self.enterContext(patch.object(manage, "host_roots", return_value=(self.home, self.cfg)))
        self.box = manage.Host()
        self.src = self.base / "source"
        self.put("print(1)", "source/agywin.py")
        self.put("x=1", "source/src/agywin/a.py")
        self.put((ROOT / "src/agywin/d.ps1").read_bytes(), "source/src/agywin/d.ps1")
        self.put("{}", "source/config/defaults.json")
        self.put("rule", "source/antigravity/rules/agy-windows.md")
        self.put("'@PYTHON_EXE@' '@AGYWIN_ENTRY@'", "source/antigravity/skills/agy-windows/SKILL.md")

    def install(self):
        plan = self.box.prepare(source=self.src, explicit=minimal())[0]
        return self.box.commit(plan["planId"], source=self.src, explicit=minimal())

    def crash(self, op, point, phase, final):
        proc = sp.run([*PY, "-c", CRASH, ROOT / "src", self.key, op, point],
                      cwd=self.base, capture_output=True, timeout=45)
        self.assertEqual(proc.returncode, 71, proc.stderr)
        self.assertEqual(manage.Host().diagnose(), phase)
        result = manage.main(["Recover", "--host"])
        self.assertEqual((result["status"], result["state"]), ("Recovered", final), result)
        self.assertEqual(self.box.diagnose(), final)
        self.assertFalse(self.box.pending.exists())
        self.assertEqual((self.home / "d.ps1").exists(), final == "ACTIVE")
        self.assertEqual((self.home / "bindings").exists(), final == "ACTIVE")

    def test_forward(self):
        for point in ("binding", "d.ps1", "active.json", "ownership.json"):
            with self.subTest(point=point):
                self.crash("Apply", point, "APPLYING", "EMPTY")

    def test_inverse(self):
        for point in ("ownership.json", "active.json", "d.ps1", "binding", "cleanup"):
            with self.subTest(point=point):
                self.install()
                phase = "CLEANUP_PENDING" if point == "cleanup" else "ROLLING_BACK"
                self.crash("Rollback", point, phase, "EMPTY")

    def test_uninstall(self):
        self.install()
        for point in ("ownership.json", "active.json", "d.ps1", "binding"):
            with self.subTest(point=point):
                self.crash("Uninstall", point, "UNINSTALLING", "ACTIVE")
        self.crash("Uninstall", "cleanup", "CLEANUP_PENDING", "EMPTY")

    def test_order(self):
        trace = []
        write = manage.atomic
        def observe(path, *args, **kwargs):
            trace.append("owner" if path == self.box.active else "integration"
                         if path.is_relative_to(self.cfg) else path.relative_to(self.home).parts[0])
            write(path, *args, **kwargs)
        with patch.object(manage, "atomic", side_effect=observe):
            self.install()
            self.assertEqual(list(dict.fromkeys(trace)), ["releases", "bindings", "integration",
                                                         "d.ps1", "active.json", "owner"])
            forward = trace.copy()
            trace.clear()
            self.box.rollback()
            self.assertEqual(trace, forward[::-1])

    def test_sentinels(self):
        cfg = self.cfg
        keep = [self.put("foreign", cfg / key) for key in (
            "rules/foreign.md", "other.json", "skills/third/SKILL.md")]
        before = [(f.read_bytes(), f.stat().st_mtime_ns) for f in keep]
        original = os.scandir
        def guard(folder):
            self.assertNotIn(Path(folder), (cfg, cfg.parent, cfg / "rules", cfg / "skills"))
            return original(folder)
        options = self.put(data(minimal()), "explicit.json")
        args = ["--host", "--tools-json", str(options)]
        with (patch("os.scandir", side_effect=guard),
              patch("winreg.SetValueEx", side_effect=AssertionError),
              patch("winreg.CreateKey", side_effect=AssertionError),
              patch("os.putenv", side_effect=AssertionError),
              patch("os.unsetenv", side_effect=AssertionError),
              patch("subprocess.run", side_effect=AssertionError),
              patch.object(bindings, "python_registry", return_value=[])):
            self.assertTrue(manage.main(["Discover", *args])["readOnly"])
            for op in ("", "Rebind"):
                if op:
                    options.write_bytes(data(dict(minimal(), node=str(self.put("fixture", "n.exe")))))
                plan = manage.main([op + "Plan", *args])
                tx = manage.main([op + "Apply", *args, "--plan-id", plan["planId"]])
                self.assertEqual(tx["status"], "Applied", tx)
                self.assertEqual(manage.main(["Doctor", "--host"])["status"], "PASS")
            self.box.rollback()
            self.box.rollback()
        self.assertEqual(before, [(f.read_bytes(), f.stat().st_mtime_ns) for f in keep])

    def test_archives_are_not_inputs(self):
        sandbox = manage.Sandbox(self.key)
        archive = sandbox.archive("a"*32)
        self.assertRaises(ValueError, project_path, archive, ROOT)
