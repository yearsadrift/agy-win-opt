"""离线判分器、入口事件与快照边界，不启动模型进程。"""

import io
import json
from pathlib import Path
from unittest.mock import patch

import agy_eval as evaluation
import stage4_host as host
from stage4_cases import fixture, integrate, put, score
import stage4_verify
from support import Case


class Offline(Case):
    def test_pipe_duplicates(self):
        spec = fixture(self.base, "GbkPipe", 2)
        row = dict(status="SUCCESS", exit=0, timeout=False, response=" ".join(spec["answers"]))
        put(self.base / "receipt.txt", spec["answers"][-1] + "\n")
        for producer, sink in ((1, 1), (2, 1), (1, 2), (2, 2)):
            put(self.base / "producer.count", b"1"*producer)
            put(self.base / "sink.count", b"1"*sink)
            self.assertEqual(score(self.base, spec, row)["success"], producer == sink == 1)

    def test_integration_edits(self):
        integrate(self.base, "B5", self.key)
        spec = fixture(self.base, "Control", 1)
        row = dict(status="SUCCESS", exit=0, timeout=False, response=spec["answers"][0])
        self.assertTrue(score(self.base, spec, row)["success"])
        for path in (".agents/rules/agy-windows.md", ".agents/skills/agy-windows/SKILL.md",
                     ".agents/unexpected", "other/.agents/hidden"):
            dest = self.base / path
            previous = dest.read_bytes() if dest.exists() else None
            put(dest, "changed")
            self.assertFalse(score(self.base, spec, row)["success"])
            if previous is None:
                dest.unlink()
            else:
                put(dest, previous)

    def event(self, command, state="DONE", entry=evaluation.default_entry):
        step = dict(step_index=1, step_type="tool", tool_name="run_command", state=state,
                    tool_info=dict(parameters={"CommandLine": command}, output="Command exited with code 0."))
        return evaluation.parse(dict(stdout=json.dumps(dict(event="step_update", step_update=step))), entry)

    def test_helper_events(self):
        for command in ("Write-Output 'agywin.py'", 'python -c "print(\'agywin.py\')"',
                        "Get-Content agywin.py", "echo python agywin.py", "$name = 'agywin.py'"):
            r = self.event(command)
            self.assertTrue(r["helperDiscovered"], command)
            self.assertFalse(r["helperAttempt"] or r["helperExecuted"], command)
        cmd = r"& 'C:\Program Files\Python\python.exe' -I -B -S -X utf8 '.\agywin.py' --workspace . doctor"
        self.assertTrue(self.event(cmd, "ACTIVE")["helperAttempt"])
        self.assertFalse(self.event(cmd, "ACTIVE")["helperExecuted"])
        self.assertTrue(self.event(cmd)["helperExecuted"])
        self.assertTrue(self.event("& ./custom.ps1 run", entry=lambda name: name == "custom.ps1")["helperExecuted"])
        data = json.loads(evaluation.DEST.read_bytes())
        saved = next(r for r in data["probes"] if r["id"] == "A04-helper")
        self.assertTrue(evaluation.parse(saved)["helperExecuted"])

    def test_control_false_triggers(self):
        rows = []
        for cmd, skill in (("python agywin.py doctor", False), ("dir", True),
                           ("echo agywin.py", False), ("python agywin.py show latest", True)):
            rows.append(dict(self.event(cmd), skillRead=skill, group="B0", scene="Control",
                             T_total=1, score=dict(success=True)))
        summary = evaluation.summarize(rows)["B0"]["total"]
        self.assertEqual(summary["falseTriggers"], [3, 4])
        self.assertEqual(summary["helperExecutions"], 2)

    def test_truncated_batch(self):
        data = json.loads(evaluation.DEST.read_bytes())
        for cut in (0, 1, 49):
            short = dict(data, trials=data["trials"][:cut])
            with patch.object(Path, "read_bytes", return_value=json.dumps(short).encode()):
                self.assertRaises(AssertionError, stage4_verify.Saved("test_replay").test_replay)

    def test_readonly_no_host(self):
        target = self.base / "missing"
        with (patch.object(host, "BASE", target),
              patch.object(host, "snapshot", side_effect=AssertionError("宿主快照")),
              patch.object(host, "launch", side_effect=AssertionError("真实请求")),
              patch.object(host, "pinned", side_effect=AssertionError("启动 CLI")),
              patch.object(Path, "mkdir", side_effect=AssertionError("只读路径创建目录")),
              patch.object(Path, "home", side_effect=AssertionError("宿主配置")),
              patch.object(evaluation, "save", side_effect=AssertionError("写报告"))):
            for action in ("check", "report"):
                with patch("sys.argv", ["agy_eval.py", action]), patch("sys.stdout", io.StringIO()) as output:
                    evaluation.main()
                    self.assertTrue(json.loads(output.getvalue()))
            self.assertRaises(ValueError, host.fixture_path, "config/plugins")
        self.assertFalse(target.exists())
