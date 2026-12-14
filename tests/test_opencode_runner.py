"""OpenCode assignment, JSONL boundaries, independent reviews and goal budgets."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import test_workflow as fixtures
from agent_workflow import cli, connections, goals, observability, opencode_runner, profiles, usage
from agent_workflow.check_advisor import evaluate, recommend
from agent_workflow.core import WorkflowError, snapshot
from agent_workflow.runner import RESULT_SCHEMA, command_for, execute, record_review


# Actual CLI versions are exercised separately in opencode_runner_integration.py.
FAKE = r"""
import json, os, sys
from pathlib import Path
if sys.argv[1:] == ["--version"]:
    print(os.environ.get("OC_VERSION", "opencode v2.2.7"))
    sys.exit()
assert sys.argv[1:4] == ["run", "--format", "json"]
assert not {"--auto", "--continue", "--session", "--attach", "--share"}.intersection(sys.argv)
root = Path(os.environ["OC_FIXTURE"])
prompt = sys.stdin.read()
schema = json.loads(prompt.rsplit("The JSON Schema is:\n", 1)[1])
cfg = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
assert cfg["share"] == "disabled" and os.environ["OPENCODE_DISABLE_PROJECT_CONFIG"] == "true"
permissions = cfg["agent"][sys.argv[sys.argv.index("--agent")+1]]["permission"]
assert permissions["*"] == "deny" and permissions["external_directory"] == "deny"
requests = root / "calls"
i = len(requests.read_text().splitlines()) if requests.exists() else 0
with requests.open("a") as f:
    print(json.dumps({"args": sys.argv[1:], "permissions": permissions, "schema": schema,
                      "cwd": str(Path.cwd()), "model": cfg["model"]}), file=f)
entry = json.loads((root / "answers").read_text())[i]
if "error" in entry:
    print(json.dumps({"type": "error", "error": entry}))
    sys.exit(0)
if "change" in entry:
    assert permissions["edit"]["*"] == "allow"
    Path("app.py").write_text(entry.pop("change"))
for kind, part in [("step_start", {}), ("text", {"text": json.dumps(entry)}),
                   ("step_finish", {"reason": "stop", "tokens": {"input": 5, "output": 3,
                    "reasoning": 1, "cache": {"read": 2, "write": 1}}, "cost": .02})]:
    print(json.dumps({"type": kind, "sessionID": os.getenv("OC_SESSION", "ses_" + str(i)), "part": part}))
"""


class OpenCodeRunnerTests(unittest.TestCase):
    tearDown = fixtures.WorkflowTests.tearDown
    result = staticmethod(fixtures.WorkflowTests.result)

    def setUp(self):
        fixtures.WorkflowTests.setUp(self)
        binary = self.root / "opencode"
        binary.write_text(f"#!{sys.executable}\n" + FAKE)
        binary.chmod(0o700)
        self.enterContext(patch.dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                                    OC_FIXTURE=str(self.root),
                                    OPENCODE_CONFIG_CONTENT='{"model":"org/main","provider":{"org":{"options":{"apiKey":"private-value"}}}}'))
        self.options = ["--project", str(self.project), "--goal", "fix value", "--criterion", "value one",
                        "--check", "git diff --check", "--owner", "opencode"]

    def call(self, *args):
        return cli.dispatch(cli.parser().parse_args(["--home", str(self.store.home), *args]))

    def answers(self, *items):
        (self.root / "answers").write_text(json.dumps(items))

    def calls(self):
        return [json.loads(line) for line in (self.root / "calls").read_text().splitlines()]

    def test_assignment_defaults_and_explicit_mixed_review(self):
        self.assertTrue(self.call("doctor")["agents"]["opencode"]["available"])
        task = self.call("create", "OC", *self.options)
        self.assertEqual(task["reviewer"], "opencode-session")
        self.assertEqual(self.call("run", "OC", "--dry-run")["owner"], "opencode")
        self.assertFalse((self.root / "calls").exists())
        with self.assertRaises(WorkflowError):
            self.call("assign", "OC", "--owner", "opencode", "--reviewer", "opencode")
        with self.assertRaises(WorkflowError):
            command_for("opencode-session", "implement", self.root)
        with self.assertRaisesRegex(WorkflowError, "실제 별도"):
            record_review(self.store, task, self.result(), snapshot(self.project)["fingerprint"], "opencode-session")
        self.call("assign", "OC", "--owner", "codex", "--reviewer", "opencode")
        self.call("check", "OC")
        self.answers(self.result())
        done = self.call("run", "OC")["task"]
        self.assertEqual(done["review"]["reviewer"], "opencode")
        self.assertNotIn("edit", self.calls()[0]["permissions"])
        connections.connect(self.store.home, self.project, ledgers=[self.store.home], include_processes=False,
                            include_default=False, include_temporary=False, registration_home=self.store.home)
        start = self.call("start", "new", "--project", str(self.project), "--criterion", "ok",
                          "--owner", "opencode", "--reviewer", "claude")
        self.assertEqual(start["task"]["owner"], "opencode")
        self.assertEqual(start["task"]["reviewer"], "claude")
        self.assertFalse(start["execution_started"])

    def test_v1_transient_error_fallback_and_worklog(self):
        self.call("create", "OC", *self.options, "--reviewer", "none")
        usage.configure(self.store, "OC", {"models": {"implement": "org/primary"},
                                           "fallback_models": {"implement": ["org/backup"]}})
        self.answers({"error": "503 server_error"}, self.result("ready"))
        with patch.dict(os.environ, OC_VERSION="1.3.17"), patch("agent_workflow.runner.time.sleep"):
            result = self.call("run", "OC")
        self.assertEqual(result["task"]["status"], "completed")
        self.assertIn("agent: opencode", Path(result["closure"]["worklog"]).read_text())
        self.assertEqual([c["args"][-1] for c in self.calls()], ["org/primary", "org/backup"])
        for c in self.calls():
            self.assertIn("--pure", c["args"])
            self.assertNotIn("--standalone", c["args"])
            self.assertEqual(c["schema"], RESULT_SCHEMA)
            self.assertEqual(c["cwd"], str(self.project))
        run = Path(result["task"]["last_run"]["directory"])
        self.assertNotIn("private-value", (run / "process.json").read_text())

    def test_zero_exit_error_and_invalid_schema_never_complete(self):
        self.answers({"error": "insufficient_quota"}, self.result("pass"))
        for name, kind in [("QUOTA", "quota"), ("INVALID", "invalid_response")]:
            self.call("create", name, *self.options)
            with self.assertRaises(WorkflowError):
                execute(self.store, name, timeout=5)
            task = self.store.get(name)
            self.assertEqual((task["status"], task["failure"]["kind"]), ("blocked", kind))
            self.assertIsNone(task["verification"])
            self.assertEqual(task["usage"]["agent_calls"], 1)

    def test_reused_session_cannot_review_its_own_work(self):
        self.call("create", "OC", *self.options)
        self.answers(self.result("ready"), self.result())
        with patch.dict(os.environ, OC_SESSION="ses_reused"), self.assertRaisesRegex(WorkflowError, "새 OpenCode"):
            execute(self.store, "OC", timeout=5)
        task = self.store.get("OC")
        self.assertEqual(task["status"], "blocked")
        self.assertIsNone(task["native_review_receipt"])
        self.assertIsNone(task["review"])

    def test_missing_cli_or_invalid_operator_settings_do_not_fall_back(self):
        self.call("create", "OC", *self.options)
        with patch("agent_workflow.runner.shutil.which", return_value=None), self.assertRaisesRegex(WorkflowError, "PATH"):
            execute(self.store, "OC", timeout=5)
        with patch.dict(os.environ, OPENCODE_CONFIG_CONTENT="invalid-private-value"), self.assertRaises(WorkflowError) as error:
            execute(self.store, "OC", timeout=5)
        self.assertNotIn("private-value", str(error.exception))
        self.assertFalse((self.root / "calls").exists())

    def test_goal_plan_edit_and_independent_coverage(self):
        profiles.save(self.store, "oc", {
            "project": str(self.project), "owner": "opencode", "allowed_paths": ["app.py"],
            "checks": [[sys.executable, "-c", "import app; assert app.VALUE == 2"]],
            "goal_mode": {"version": 1, "scope": "Change VALUE", "instructions": [".gitignore"],
                          "input_extensions": []}})
        self.answers({"criteria": ["VALUE is two"]},
                     {"criterion": 1, "outcome": "ready", "summary": "updated", "next_action": "test",
                      "change": "VALUE = 2\n"},
                     {**self.result(), "coverage": [{"criterion": 1, "accepted": True, "evidence": "app.py:1"}]})
        self.call("goal", "create", "OC", "--profile", "oc", "--goal", "value two")
        self.assertEqual(self.call("goal", "run", "OC")["status"], "completed")
        task = self.store.get("OC")
        self.assertEqual(task["native_review_receipt"]["native_session_id"], "ses_2")
        self.assertEqual(goals.token_usage(task), (36, 0))
        self.assertAlmostEqual(task["usage"]["reported_cost_usd"], .06)
        self.assertEqual(task["review"]["independent_run"], task["native_review_receipt"]["directory"])
        self.assertNotEqual(task["review"]["independent_run"], task["implementation_run_directory"])
        views = observability.view(self.store, "OC")
        self.assertEqual({a["native_session_id"] for a in views["actors"] if a["kind"] == "agent"},
                         {"ses_0", "ses_1", "ses_2"})
        calls = self.calls()
        self.assertEqual([c["schema"] for c in calls], [goals.PLAN_SCHEMA, goals.STEP_SCHEMA, goals.review_schema(RESULT_SCHEMA)])
        self.assertEqual(["edit" in c["permissions"] for c in calls], [False, True, False])
        self.assertTrue(all("--standalone" in c["args"] and c["model"] == "org/main" for c in calls))
        self.assertEqual((self.project / "app.py").read_text(), "VALUE = 1\n")

    def test_advisor_stays_in_opencode_and_disables_file_tools(self):
        profiles.save(self.store, "oc", {"project": str(self.project), "owner": "opencode",
                                        "check_groups": {"unit": [["git", "diff", "--check"]]}})
        (self.project / "app.py").write_text("VALUE = 2\n")
        (self.project / "docs").mkdir()
        (self.project / "docs/guide").write_text("new")
        self.answers({"groups": ["unit"], "reason": "source changed"})
        report = recommend(self.store.home, "oc", ["value two"])
        self.assertEqual(report["providers"], ["opencode"])
        self.assertEqual(report["suggested_groups"], ["unit"])
        path = self.root / "report.json"
        path.write_text(json.dumps(report))
        evaluate(path, ["unit"])
        call, = self.calls()
        self.assertNotIn("read", call["permissions"])
        self.assertNotIn("edit", call["permissions"])
        self.assertFalse(Path(call["cwd"]).exists())
        self.assertEqual(recommend(self.store.home, "oc", ["a"], reviewer="claude", preview=True)["providers"],
                         ["opencode", "claude"])

    def test_only_final_completed_text_is_a_result(self):
        path = self.root / "stdout.log"
        start = {"type": "step_start"}
        text = {"type": "text", "part": {"text": json.dumps(self.result())}}
        stop = {"type": "step_finish", "part": {"reason": "stop"}}
        tool = {"type": "tool_use", "part": {"state": {"output": json.dumps(self.result())}}}
        intermediate = [start, text, tool, {"type": "step_finish", "part": {"reason": "tool-calls"}}]
        for tail in ([start, text], [start, tool, stop], [start, text, stop, {"type": "error"}],
                     [start, text, {"type": "step_finish", "part": {"reason": "length"}}],
                     [start, text, text, stop], [start, {**text, "sessionID": "a"}, {**stop, "sessionID": "b"}]):
            path.write_text("\n".join(map(json.dumps, intermediate + tail)))
            with self.assertRaises(ValueError):
                opencode_runner.result(path)
        path.write_text("\n".join(map(json.dumps, intermediate + [start, text, stop])))
        self.assertEqual(opencode_runner.result(path), self.result())
        self.assertFalse(usage.observation("opencode-session", self.root)["known"])


if __name__ == "__main__":
    unittest.main()
