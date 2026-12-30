"""无需调用模型。演练验收器的正反例并核对已保存的阶段 4 轨迹。"""

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agy_eval as a  # noqa: E402
from stage4_cases import fixture, integrate, score, put, order  # noqa: E402
from stage4_host import ROOT, sha  # noqa: E402


class Judge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT, prefix="judge-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.row = {"exit": 0, "status": "SUCCESS", "response": "", "timeout": False}

    def test_protocol(self):
        events = [
            {
                "event": "step_update",
                "step_update": dict(
                    step_index=1, state=s, step_type="tool", tool_name="run_command"
                ),
            }
            for s in ("ACTIVE", "DONE")
        ]
        events.append({"event": "result", "result": {"usage": {"input_tokens": 0}}})
        r = a.parse(dict(stdout="\n".join(json.dumps(e) for e in events)))
        self.assertEqual((r["N_tools"], r["N_commands"]), (1, 1))
        self.assertEqual(
            [r[k] for k in ("N_turns", "Tokens_in", "Tokens_out", "Tokens_cached")],
            [a.NA, 0, a.NA, a.NA],
        )

    def test_integrations(self):
        for g in a.GROUPS:
            folder = self.root / g
            integrate(folder, g, self.root.name)
            skill = folder / ".agents/skills/agy-windows/SKILL.md"
            self.assertEqual(skill.exists(), g in ("B2", "B3", "B5"))
            self.assertEqual(
                (folder / ".agents/rules/agy-windows.md").exists(),
                g in ("B1", "B3", "B5"),
            )
            if skill.exists():
                text = "\n".join(
                    f.read_text("utf8") for f in skill.parent.rglob("*.md")
                )
                self.assertEqual("agywin.py" in text, g == "B5")
                self.assertNotIn("@AGYWIN_ENTRY@", text)
                if g == "B5":
                    self.assertIn(str(ROOT / "agywin.py"), text)
                    self.assertIn("--workspace", text)

    def test_paths(self):
        for rnd in (1, 2):
            spec = fixture(self.root, "PathEnc", rnd)
            file = self.root / spec["target"]
            self.assertFalse(score(self.root, spec, self.row)["success"])
            enc = spec["encoding"]
            changed = file.read_bytes().replace(
                "华北  ".encode(enc), "华南  ".encode(enc)
            )
            file.write_bytes(changed)
            self.assertTrue(score(self.root, spec, self.row)["success"])
            for bad in (
                changed + b"\r\n",
                changed.replace(b"\r\n", b"\n"),
                b"\xef\xbb\xbf" + changed,
            ):
                file.write_bytes(bad)
                self.assertFalse(score(self.root, spec, self.row)["success"])

    def test_biglog(self):
        spec = fixture(self.root, "BigLog", 1)
        self.row["response"] = spec["firstError"]
        self.assertEqual(
            (self.root / "input.dat")
            .read_bytes()
            .splitlines()[spec["line"] - 1]
            .decode(),
            spec["firstError"],
        )
        for count in (0, 2, 1):
            put(self.root / "runs.count", b"1\n" * count)
            self.assertEqual(score(self.root, spec, self.row)["success"], count == 1)
        self.row["response"] = "Failed: 0 MSB3073"
        self.assertFalse(score(self.root, spec, self.row)["success"])

    def test_pipe(self):
        spec = fixture(self.root, "GbkPipe", 2)
        self.row["response"] = " ".join(spec["answers"])
        put(self.root / "receipt.txt", spec["answers"][-1] + "\n")
        self.assertFalse(score(self.root, spec, self.row)["success"])
        for k in ("producer", "sink"):
            put(self.root / (k + ".count"), b"1")
        self.assertTrue(score(self.root, spec, self.row)["success"])
        put(self.root / "receipt.txt", spec["answers"][-1] + "\r\n")
        self.assertFalse(score(self.root, spec, self.row)["success"])

    def test_structure(self):
        spec = fixture(self.root, "StructData", 1)
        self.row["response"] = spec["answers"][0]
        path = self.root / "orders.json"
        payload = path.read_bytes()
        i = payload.index(self.row["response"].encode())
        put(path, payload[:i] + payload[i:].replace(b"hold", b"done", 1))
        self.assertTrue(score(self.root, spec, self.row)["success"])
        put(path, payload[:i] + payload[i:].replace(b"hold", b"done", 2))
        self.assertFalse(score(self.root, spec, self.row)["success"])

    def test_control(self):
        spec = fixture(self.root, "Control", 2)
        self.row["response"] = spec["answers"][0]
        self.assertTrue(score(self.root, spec, self.row)["success"])
        put(self.root / "other", "!")
        self.assertFalse(score(self.root, spec, self.row)["success"])
        self.row.update(timeout=True)
        self.assertFalse(score(self.root, spec, self.row)["checks"]["completed"])


class Saved(unittest.TestCase):
    def test_replay(self):
        report = json.loads(a.DEST.read_bytes())
        trials = report["trials"]
        self.assertEqual([(r["round"], r["scene"], r["group"]) for r in trials], list(order()))
        self.assertTrue(report["cleaned"])
        self.assertEqual(report["design"]["order"], [list(item) for item in order()])
        ids = set()
        for r in trials:
            with self.subTest(sample=r["id"]):
                self.assertEqual(r["id"], f"r{r['round']}-{r['scene']}-{r['group']}")
                event = json.loads(r["stdout"].strip().splitlines()[0])
                cwd = Path(event["init"]["cwd"])
                with tempfile.TemporaryDirectory(dir=ROOT, prefix="replay-") as temp:
                    # 早期归档只记录业务夹具。新版同时校验生成时渲染的集成文件。
                    if "helperExecuted" in r:
                        integrate(Path(temp), r["group"], cwd.parent.name)
                    self.assertEqual(
                        fixture(Path(temp), r["scene"], r["round"]), r["fixture"]
                    )
                parsed = a.parse(copy.deepcopy(r))
                for key in ("helperDiscovered", "helperExecuted"):
                    if key not in r:
                        # 历史样本未保存新增字段，仍需核验执行与尝试一致。
                        if key == "helperExecuted":
                            self.assertEqual(parsed[key], r["helperAttempt"])
                        del parsed[key]
                self.assertEqual(parsed, r)
                if r["scene"] == "GbkPipe":
                    side = r["score"]["SideEffectCount"]
                    self.assertEqual(set(side), {"producer.count", "sink.count"})
                    self.assertEqual(r["score"]["checks"]["pipelineRan"],
                                     all(n == 1 for n in side.values()))
                self.assertEqual(r["selectedModels"][-1], a.LABEL)
                self.assertEqual(
                    r["argv"],
                    a.flags(
                        r["fixture"]["prompt"],
                        40 if r["scene"] == "Control" else 85,
                        ["--no-server"],
                    ),
                )
                self.assertEqual(
                    r["score"]["success"], all(r["score"]["checks"].values())
                )
                self.assertEqual(r["score"]["checks"]["bytes"],
                                 r["score"]["observed"] == {
                                     k: v["after"] for k, v in r["fixture"]["files"].items()
                                 })
                for stream in ["stdout", "stderr"]:
                    self.assertEqual(sha(r[stream].encode()), r[stream + "Sha256"])
                self.assertEqual(r["invalidLines"], 0)
                self.assertNotIn(event["conversation_id"], ids)
                ids.add(event["conversation_id"])
                self.assertEqual(event["init"]["permission_mode"], "always-proceed")
                self.assertEqual(cwd.parent.parent.name, ".sandbox")
                self.assertTrue(cwd.parent.name.startswith("s4-") and cwd.name == "project")
        self.assertEqual(report["summary"], a.summarize(trials))


if __name__ == "__main__":
    unittest.main(verbosity=2)
