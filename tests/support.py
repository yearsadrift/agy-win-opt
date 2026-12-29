import json
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest

from agywin.common import ROOT, area, checked

PY = [sys.executable, "-I", "-B", "-S", "-X", "utf8"]
FIX = [*PY, str(ROOT / "benchmarks/fixture.py")]


class Case(unittest.TestCase):
    def setUp(self):
        parent = checked(ROOT / ".sandbox")
        parent.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=parent, prefix="case-")
        self.base = Path(self.temp.name)
        self.key = self.base.name
        self.assertEqual(area(self.key), self.base)
        self.addCleanup(self.temp.cleanup)
        self.app = PY + [str(ROOT / "agywin.py"), "--area", self.key]

    def put(self, content, name="sample.dat"):
        p = checked(self.base / name, self.base)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode())
        return p

    def invoke(self, *args, rc=0, flags=sp.CREATE_NO_WINDOW):
        p = sp.run(
            [*self.app, *map(str, args)],
            cwd=self.base,
            capture_output=True,
            stdin=sp.DEVNULL,
            creationflags=flags,
            timeout=35,
        )
        self.assertEqual(p.returncode, rc, repr((p.stdout[:500], p.stderr[:500])))
        return p

    def diag(self, *args, rc=0, opts=()):
        p = self.invoke(
            "run", "--mode", "diagnostic", *opts, "--cwd", self.base, "--", *args, rc=rc
        )
        self.assertFalse(p.stderr, p.stderr[:300])
        return json.loads(p.stdout)
