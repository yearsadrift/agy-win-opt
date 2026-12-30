"""离线语料以第一条可信诊断为标签，包装错误另核对首因。"""

from agywin.diagnostics import Preview
from fixture import ROOTS
from support import Case, PY

POSITIVE = [
    ('Traceback (most recent call last):\n  File "main.py", line 8\nValueError: bad', "python", "ValueError"),
    ("___ test_math ___\nE       assert 2 == 3", "pytest", "AssertionError"),
    ("FAILED tests/test_x.py::test_login - AssertionError", "pytest", "FAILED"),
    ("app.py:7: error: incompatible types [assignment]", "mypy", "assignment"),
    ("a.py:12:1: F401 unused import", "ruff", "F401"),
    ("E501 Line too long\n --> a.py:8:9", "ruff", "E501"),
    (r"C:\web\main.ts(8,4): error TS2322: bad", "typescript", "TS2322"),
    ("Error: Cannot find module 'abc'", "node", "MODULE_NOT_FOUND"),
    ("TypeError: not a function\n    at fn (file.js:3:8)", "node", "TypeError"),
    ("npm ERR! code ERESOLVE", "npm", "ERESOLVE"),
    ("[plugin:vite:import-analysis] Failed to resolve import", "vite", None),
    ("ERROR in ./src/app.js\nModule not found: missing", "webpack", None),
    ("src/app.js\n  5:6  error  not declared  no-undef", "eslint", "no-undef"),
    ("error[E0382]: moved\n  --> src/main.rs:12:5", "rust", "E0382"),
    ("main.go:12:5: undefined: X", "go", None),
    ("panic: nil pointer", "go", None),
    ("main.cs(8,1): error CS1002: missing ; [a.csproj]", "dotnet", "CS1002"),
    ('build.proj(2,1): error MSB4018: The "Compile" task failed', "dotnet", "MSB4018"),
    ("a.targets(5,3): error NETSDK1045: unsupported", "dotnet", "NETSDK1045"),
    ("lib.cpp(42): fatal error C1083: missing header", "msvc", "C1083"),
    ("LINK : fatal error LNK1104: cannot open file", "msvc", "LNK1104"),
    ("CMake Error at CMakeLists.txt:7 (add_library):", "cmake", None),
    ("FAILED: app.obj\napp.cpp:1:2: error: bad type", "ninja", None),
    ("[ERROR] App.java:[17,3] cannot find symbol", "jvm", None),
    ("FAILURE: Build failed with an exception.", "jvm", None),
    ("Caused by: java.io.IOException: missing", "jvm", "java.io.IOException"),
    ("Write-Error: bad\nAt C:\\p.ps1:8 char:4\n+ CategoryInfo : InvalidArgument", "powershell", None),
    ("fatal: not a git repository", "git", None),
    ("git: 'foo' is not a git command.", "git", None),
    ("#8 ERROR: process did not complete successfully", "docker", None),
    ("ERROR: failed to solve: build stage", "docker", None),
    ("error: compilation stopped", "generic", None),
]

NEGATIVE = [
    "0 errors", "errors: 0", "NO ERROR", "Failed: 0", "0 failures", "0 个错误", "失败：0",
    "error rate = 3%", "This is an error message example", "progress: ok", "fatality", "token=0",
    "Build succeeded.\n0 Warning(s)\n0 Error(s)", "vite build: 0 errors", "webpack compiled successfully",
    "> Task :app:compileJava", "BUILD SUCCESSFUL", "[INFO] Compiling 20 files", "Suppressed CS1002",
    "app.ts(1,1): warning TS1234: unused", "main.cs(2,3): warning CS1234: x", "npm test: 0 errors",
    "git: version 2.5", "warning: unused variable", "10 passed, 0 failed", "cargo build --release",
    "npm WARN deprecated", "Traceback (most recent call last):", "PS C:\\code> echo error",
    "all checks passed", "no exception was raised", "foo.go: no changes",
]


def analyze(text, **kwargs):
    p = Preview("diagnostic", **kwargs)
    p.feed(text.encode())
    return p.result()


class Diagnostics(Case):
    def test_positive(self):
        for raw, family, code in POSITIVE:
            with self.subTest(raw):
                event = analyze(raw)["firstDiagnostic"]
                self.assertIsNotNone(event)
                self.assertEqual((event["family"], event["code"]), (family, code))

    def test_negative(self):
        for raw in NEGATIVE:
            with self.subTest(raw):
                self.assertFalse(analyze(raw)["diagnostics"])

    def test_synthetic(self):
        for raw in ROOTS:
            with self.subTest(raw):
                self.assertIn("root-" + raw.split("root-")[-1], analyze(raw)["rootCause"]["message"])

    def test_python_chain(self):
        view = analyze('Traceback (most recent call last):\n  File "main.py", line 2\n'
                       '  File "lib.py", line 13\n  File "x/site-packages/foo.py", line 7\n'
                       'LookupError: missing\nDuring handling of the above exception, another exception occurred:\n'
                       'Traceback (most recent call last):\nRuntimeError: crash')
        self.assertTrue(view["firstError"].startswith("Traceback"))
        self.assertEqual(view["rootCause"]["code"], "LookupError")
        first = view["firstDiagnostic"]
        self.assertEqual((first["physicalLine"], first["file"], first["line"]), (5, "lib.py", 13))
        self.assertEqual(view["diagnostics"][-1]["code"], "RuntimeError")

    def test_pytest_block(self):
        d = analyze("____ test_first ____\nE   assert 3 == 4\nt.py:17: AssertionError\n"
                    "____ test_next ____\nE   assert 4 == 3\nFAILED t.py::test_first")
        self.assertEqual(d["rootCause"]["test"], "test_first")
        self.assertEqual(d["rootCause"]["line"], 17)

    def test_ruff_batch(self):
        d = analyze("done\n"*32 + "F401 unused\n" + "pass\n"*32)
        self.assertEqual(d["firstDiagnostic"]["code"], "F401")
        d = analyze("F401 import unused\n --> src/a.py:9:4")
        self.assertEqual(d["rootCause"]["column"], 4)

    def test_cargo(self):
        d = analyze("error[E0308]: mismatched types\n --> src/main.rs:4:7\n"
                    " = note: expected bool\n = help: try true\nerror: could not compile")
        event = d["rootCause"]
        self.assertEqual((event["code"], event["line"], event["column"]), ("E0308", 4, 7))
        self.assertEqual(len(event["context"]), 2)

    def test_ninja(self):
        d = analyze("FAILED: library.obj\ncl.exe /c x.cpp\nx.cpp(11): error C2672: overload\n"
                    "x.h(4): note: see reference to function template instantiation")
        self.assertEqual(d["firstDiagnostic"]["target"], "library.obj")
        self.assertEqual(d["rootCause"]["code"], "C2672")
        self.assertIn("instantiation", d["rootCause"]["context"][0])

    def test_msbuild(self):
        line = '  lib.cs(2,3): error CS1002: missing ; [x.csproj]\n'
        d = analyze(line + "Build FAILED.\n" + line)
        self.assertEqual(len(d["diagnostics"]), 1)
        e = d["rootCause"]
        self.assertEqual((e["file"], e["project"], e["line"], e["column"]), ("lib.cs", "x.csproj", 2, 3))
        self.assertEqual(line.encode()[e["byteStart"]:e["byteEnd"]], e["message"].encode())

    def test_jvm(self):
        d = analyze("[ERROR] Failed to execute goal\nCaused by: java.io.IOException: outer\n"
                    "Caused by: java.net.ConnectException: refused")
        self.assertEqual(d["firstDiagnostic"]["role"], "wrapper")
        self.assertEqual(d["rootCause"]["code"], "java.net.ConnectException")

    def test_ps_record(self):
        script = self.put("throw 'oops'\n", "fail.ps1")
        d = self.diag(script, rc=1)
        event = d["views"]["stderr"]["rootCause"]
        self.assertEqual(event["family"], "powershell")
        self.assertIn("CategoryInfo", str(event["context"]))
        self.assertEqual(event["line"], 1)

    def test_success(self):
        d = self.diag(*PY, "-c", "print('error: simulated')")
        self.assertEqual(d["status"], "completed")
        self.assertFalse(d["stages"][0]["isFailure"])
        self.assertIsNotNone(d["views"]["stdout"]["firstDiagnostic"])

    def test_progress_and_controls(self):
        text = "".join(f"{i}%\r" for i in range(10000)) + "error: root\rfinished\n"
        d = analyze(text)
        self.assertEqual(d["rootCause"]["frame"], 10001)
        self.assertEqual(d["physicalLines"], 1)
        self.assertLess(len(d["preview"]), 100)
        for suffix in ("\x1b", "\x1b[31", "\x1b]x"*10000):
            self.assertTrue(analyze("ok" + suffix)["terminalSequenceIncomplete"])

    def test_long_offsets(self):
        for pos in (3837, 4094, 65535, 200000):
            prefix = "开头" + "中" * pos + " "
            raw = "\ufeff" + prefix + "error: 失败" + "!"*8000 + "末尾"
            d = analyze(raw)
            event = d["firstDiagnostic"]
            self.assertEqual(event["charStart"], len(prefix))
            self.assertEqual(event["byteStart"], len(("\ufeff"+prefix).encode()))
            self.assertEqual(raw.encode()[event["byteStart"]:event["byteEnd"]].decode(), event["message"])
            for text in ("开头", "失败", "末尾"):
                self.assertIn(text, d["preview"])

    def test_budget(self):
        d = analyze("".join(f"error: bad {i}\n" for i in range(5000)))
        self.assertEqual(len(d["diagnostics"]), 16)
        self.assertTrue(d["diagnosticsTruncated"])
        self.assertTrue(d["uniqueLimitReached"])
