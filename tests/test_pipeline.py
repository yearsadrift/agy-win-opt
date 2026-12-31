import json
import shutil
import subprocess as sp

from agywin import bindings, manage
from agywin.common import ROOT, data
from agywin.native import classification, semantic
from support import Case, PY


class Pipeline(Case):
    def test_inline(self):
        for n in (1, 4, 16):
            stage = [*PY, "-c", "import sys;print(sys.stdin.read().strip()+'x')"]
            cmd = self.invoke("run", "--no-store", "--pipeline-json", json.dumps([stage]*n))
            self.assertEqual(cmd.stdout.strip(), b"x"*n)

    def test_structure(self):
        for payload in ([], ["git"], [["git", 4]], [[True]], [[""]], [["x", "ab\0cd"]],
                        [None], [[], ["foo"]], {}, [["tool"]]*17):
            self.invoke("run", "--pipeline-json", json.dumps(payload), rc=125)
        self.assertFalse((self.base / "runs").exists())
        argv = [*PY, "-c", "import sys;print(sys.argv[1])", r"C:\0ok"]
        self.assertEqual(self.invoke("run", "--pipeline-json", json.dumps([argv])).stdout.strip(), rb"C:\0ok")

    def test_conflict(self):
        manifest = self.put("[]")
        for args in (["--pipeline", manifest], ["--", "python"]):
            self.invoke("run", "--pipeline-json", '[["python"]]', *args, rc=125)
        self.assertFalse((self.base / "runs").exists())

    def test_size(self):
        extra = json.dumps([["python", "中"*6000]], ensure_ascii=False)
        self.invoke("run", "--pipeline-json", extra, rc=125)
        f = self.put(" "*262144 + '[["python"]]')
        self.invoke("run", "--pipeline", f, rc=125)
        self.assertFalse((self.base / "runs").exists())

    def test_no_partial_start(self):
        stages = [[*PY, "-c", "open('bad','w').close()"], ["not-trusted"]]
        out = self.invoke("run", "--cwd", self.base, "--mode", "diagnostic",
                          "--pipeline-json", json.dumps(stages), rc=125)
        self.assertFalse(any(row["created"] for row in json.loads(out.stdout)["stages"]))
        self.assertFalse((self.base / "bad").exists())

    def test_16_stderr(self):
        stage = [*PY, "-c", "import os\nfor n in range(50):os.write(2,('error: '+str(n)+'😀'*300+'\\n').encode())"]
        r = self.invoke("run", "--mode", "diagnostic", "--pipeline-json", json.dumps([stage]*16))
        self.assertLessEqual(len(r.stdout), 16384)
        run = json.loads(r.stdout)
        self.assertEqual(len(run["views"]), 17)
        self.assertTrue(run["displayTruncated"])
        meta = json.loads(self.invoke("show", run["id"], "--meta").stdout)
        for key in set(meta["streams"])-{"stdout"}:
            entry = meta["streams"][key]
            self.assertEqual(entry["firstDiagnostic"]["stream"], key)
            self.assertLessEqual(len(entry["diagnostics"]), 16)
        self.assertLessEqual(len(self.invoke("show", run["id"], "--diagnostics").stdout), 16384)

    def test_one_budget(self):
        r = self.invoke("run", "--mode", "diagnostic", "--", *PY, "-c",
                        "for n in range(500):print('error: '+str(n)+'中'*600)")
        self.assertLessEqual(len(r.stdout), 8192)
        self.assertIsNotNone(json.loads(r.stdout)["views"]["stdout"]["firstDiagnostic"])

    def test_git_values(self):
        for value in ("-S", "-G", "--output", "--src-prefix", "--dst-prefix", "-I"):
            self.assertEqual(semantic(["git", "diff", value, "--quiet"], 1), "error")
        for option in ("-M", "-B", "--relative"):
            self.assertEqual(semantic(["git", "diff", option, "--exit-code"], 1), "different")
        self.assertEqual(semantic(["git", "-c", "diff", "status", "--", "--no-index"], 1), "error")
        self.assertEqual(semantic(["git", "--config-env", "name=diff", "diff", "--quiet"], 1), "different")

    def test_semantics(self):
        for tool, label, fail in (("rg", "no_match", False), ("ruff", "lint_violations", True),
                                  ("eslint", "lint_violations", True), ("mypy", "type_errors", True)):
            self.assertEqual(classification([tool], 1), (label, label, fail))
        for code in range(8):
            self.assertFalse(classification(["robocopy"], code)[2])
        d = self.diag(*PY, "-c", "raise SystemExit(22)", rc=22)
        s = d["stages"][0]
        self.assertEqual((s["exitCode"], s["semantic"], s["semanticClass"], s["isFailure"]),
                         (22, "error", "unknown", True))

    def test_options(self):
        for word in ("pytest", "ruff", "mypy"):
            self.assertEqual(semantic(["python", "-W", "-m", word], 1), "error")
            self.assertEqual(semantic(["python", "--", "-m", word], 1), "error")
        self.assertEqual(semantic(["python", "-X", "dev", "-m", "pytest", "-k", "ruff"], 5), "no_tests")
        self.assertEqual(semantic(["python", "-m", "mypy", "--config-file", "pytest"], 1), "type_errors")
        self.assertEqual(semantic(["ruff", "--config", "format", "check"], 1), "lint_violations")
        self.assertEqual(semantic(["ruff", "format", "--stdin-filename", "--check"], 1), "error")
        self.assertEqual(semantic(["ruff", "format", "--", "--check"], 1), "error")

    def test_adapter(self):
        # 只复制已找到的 Node 到隔离布局。无 Node 时用解释器夹具验证同样的直接 argv 契约。
        node = shutil.which("node.exe")
        entry = self.base / "tools/node.exe"
        entry.parent.mkdir()
        if node:
            shutil.copyfile(node, entry)
            code = "console.log(JSON.stringify(process.argv.slice(2)))"
        else:
            from test_bindings import python_copy
            entry = python_copy(self.base / "python")
            code = "import json,sys; print(json.dumps(sys.argv[1:]))"
        package = entry.parent / "node_modules/npm"
        script = self.put(code, package / "bin/npm-cli.js")
        self.put(data({"name":"npm","bin":{"npm":"bin/npm-cli.js"}}), package / "package.json")
        explicit = dict.fromkeys(bindings.TOOLS.keys() - bindings.CORE)
        explicit["node"] = str(entry)
        box = manage.Sandbox(self.key)
        plan = box.prepare(explicit=explicit)[0]
        box.commit(plan["planId"], explicit=explicit)
        self.app = [*PY, box.host / "releases" / plan["release"] / "agywin.py"]
        values = ["a & b", 'c"d', "two words"]
        out = self.invoke("run", "--mode", "diagnostic", "--", "npm", *values)
        r = json.loads(out.stdout)
        self.assertEqual(json.loads(r["views"]["stdout"]["preview"]), values)
        self.assertEqual(r["stages"][0]["contract"], "node_cli")
        script.write_bytes(b"drift")
        self.assertIn(b"TOOL_DRIFT", self.invoke("run", "--", "npm", rc=125).stderr)

    def test_unverified_adapter(self):
        package = "tools/node_modules/npm/"
        self.put("bait", package+"cli.js")
        for name, path in (("npm", "../cli.js"), ("other", "cli.js"), ("npm", "cli.cmd")):
            self.put(data({"name":name, "bin":{"npm":path}}), package+"package.json")
            self.assertFalse(bindings.adapters({"resolvedPath":str(self.base/"tools/node.exe")}))
        script = self.put("@echo unsafe", "npm.cmd")
        self.invoke("run", "--", script, "a&b", rc=125)

    def test_lazy(self):
        src = r"""
import sys
sys.path.insert(0,sys.argv[1])
from agywin.cli import main
try:
    main(sys.argv[3:])
except SystemExit as e:
    assert not e.code
for name in sys.argv[2].split(','):
    assert 'agywin.'+name not in sys.modules, name
for name in ("paths", "changes", "patch", "git_status"):
    assert 'agywin.'+name not in sys.modules, name
"""
        file = self.put("ok")
        run = self.diag(*PY, "-c", "print(1)")
        for args, unused in ((["--help"], "common,runner,store,diagnostics,encoding,native"),
                             (["run", "--no-store", "--", *PY, "-c", "pass"], "diagnostics,parsers,store"),
                             (["inspect", file], "runner,native,diagnostics,store"),
                             (["read", file], "runner,native,diagnostics,store"),
                             (["show", run["id"], "--meta"], "runner,native,diagnostics")):
            sp.run([*PY, "-c", src, ROOT/"src", unused, "--area", self.key, *args],
                   cwd=self.base, stdout=sp.DEVNULL, check=True, timeout=15)

    def test_lazy_family(self):
        src = r"""
import sys
sys.path.insert(0,sys.argv[1])
from agywin.diagnostics import Preview
p=Preview("diagnostic")
p.feed(b"main.go:2:3: undefined: f\n")
assert p.result()["firstDiagnostic"]["family"]=="go"
assert not any("agywin.parsers."+name in sys.modules for name in ("python","javascript","jvm","dotnet"))
"""
        sp.run([*PY, "-c", src, ROOT/"src"], cwd=self.base, check=True, timeout=15)
