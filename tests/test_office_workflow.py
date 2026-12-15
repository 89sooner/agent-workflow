"""Offline end-to-end routing and reporting with real Git, no live model credentials."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import test_opencode_runner as fixture
from agent_workflow import cli, profiles
from agent_workflow.check_advisor import recommend
from agent_workflow.check_measurement import measure as measure_checks
from agent_workflow.core import WorkflowError, git, snapshot
from agent_workflow.review_measurement import measure as measure_review
from agent_workflow.runner import brief, execute, record_review

PRIMARY = "office/primary"
BACKUP = "office/alternate"


class OfficeTests(unittest.TestCase):
    setUp = fixture.OpenCodeRunnerTests.setUp
    tearDown = fixture.OpenCodeRunnerTests.tearDown
    call = fixture.OpenCodeRunnerTests.call
    answers = fixture.OpenCodeRunnerTests.answers
    calls = fixture.OpenCodeRunnerTests.calls
    result = staticmethod(fixture.OpenCodeRunnerTests.result)

    def office(self, *args):
        return self.call("runner", "set", "opencode", "--model", PRIMARY, "--fallback-model", BACKUP, *args)

    def test_roles_project_exceptions_and_frozen_tasks(self):
        auto = {"project": str(self.project), "checks": [["true"]]}
        profiles.save(self.store, "auto", auto)
        profiles.save(self.store, "custom", {**auto, "execution": {
            "models": {"review": "office/special"}, "fallback_models": {"review": []}}})
        self.office("--review-model", "office/audit")
        auto_config = profiles.get(self.store, "auto")["config"]["execution"]
        self.assertEqual(auto_config["models"], {"implement": PRIMARY, "review": "office/audit"})
        self.assertEqual(auto_config["fallback_models"], {"implement": [BACKUP], "review": [BACKUP]})
        custom = profiles.get(self.store, "custom")["config"]["execution"]
        self.assertEqual(custom["models"]["review"], "office/special")
        self.assertEqual(custom["fallback_models"]["review"], [])
        self.call("create", "FIRST", *self.options)
        self.call("runner", "reset")
        self.assertEqual(profiles.get(self.store, "auto")["config"]["execution"]["fallback_models"], {})
        self.assertEqual(self.call("run", "FIRST", "--dry-run")["next_models"]["review"], "office/audit")
        self.assertEqual(self.store.get("FIRST")["execution"]["fallback_models"]["implement"], [BACKUP])

    def test_policy_blocks_existing_and_new_unapproved_tasks_before_model_call(self):
        self.call("create", "OLD", *self.options)
        self.office("--restrict")
        self.assertEqual(self.call("runner", "show")["allowed_models"], [PRIMARY, BACKUP])
        for args in (("run", "OLD"), ("runner", "reset"), ("runner", "set", "claude"),
                     ("create", "OTHER", *self.options, "--reviewer", "codex"),
                     ("create", "NO", *self.options, "--reviewer", "none"),
                     ("assign", "OLD", "--owner", "claude", "--reviewer", "codex")):
            with self.assertRaises(WorkflowError):
                self.call(*args)
        self.assertFalse((self.root / "calls").exists())
        self.call("runner", "unrestrict")
        self.assertEqual(self.call("runner", "show")["allowed_models"], [])
        self.assertEqual(self.call("runner", "reset")["owner"], "claude")

    def test_human_report_separates_local_success_and_deployment_health(self):
        self.office()
        self.call("create", "SHIP", *self.options)
        self.answers({**self.result("ready"), "change": "VALUE = 2\n"}, self.result())
        task = execute(self.store, "SHIP", timeout=10)
        task["release"] = {"config": {"deploy": ["deploy"], "health": ["check"]}, "merge_commit": "example",
                           "stage": "deploying", "deployment_state": "applied", "health_result": {"exit_code": 1}}
        self.store.save(task, "example")
        report = self.call("report", "SHIP", "--json")
        self.assertIn("배포 후 상태 검사", report["headline"])
        self.assertIn("병합을 확인했어요", report["details"][2])
        self.assertIn("배포를 적용했어요", report["details"][2])

    def test_tty_shows_the_human_summary_while_automation_keeps_json(self):
        self.office()
        self.call("create", "TTY", *self.options)
        self.call("check", "TTY")
        arguments = ["--home", str(self.store.home), "check", "TTY"]
        args = cli.parser().parse_args(arguments)
        with patch.object(sys.stdout, "isatty", return_value=True):
            summary = cli._terminal_report(args)
            self.assertIn("검사 명령 1개를 통과했어요", summary)
            self.assertIn("검토자가", summary)
            self.assertIsNone(cli._terminal_report(cli.parser().parse_args(["--json", *arguments])))
        with patch.object(sys.stdout, "isatty", return_value=False):
            self.assertIsNone(cli._terminal_report(args))

    def test_failed_check_points_to_log_without_printing_arguments(self):
        self.office()
        self.call("create", "FAIL", *self.options, "--check", "false private-argument")
        with self.assertRaises(WorkflowError):
            self.call("check", "FAIL")
        text = self.call("report", "FAIL")
        self.assertIn("2번째 검사 로그", text)
        self.assertNotIn("private-argument", text)
        self.assertNotIn("마쳤어요", text)

    def test_goal_uses_bounded_fallback_and_preserves_independent_review(self):
        self.office("--restrict")
        profiles.save(self.store, "goal", {
            "project": str(self.project), "allowed_paths": ["app.py"],
            "checks": [[sys.executable, "-B", "-c", "import app; assert app.VALUE == 2"]],
            "goal_mode": {"version": 1, "scope": "Change VALUE", "instructions": [".gitignore"], "input_extensions": []}})
        self.answers({"error": "503 server_error"},
                     {"criterion": 1, "outcome": "ready", "summary": "updated", "next_action": "test",
                      "change": "VALUE = 2\n"},
                     {**self.result(), "coverage": [{"criterion": 1, "accepted": True, "evidence": "app.py:1"}]})
        self.call("goal", "create", "GO", "--profile", "goal", "--goal", "fix", "--criterion", "VALUE is two")
        with patch("agent_workflow.runner.time.sleep"):
            self.assertEqual(self.call("goal", "run", "GO")["status"], "completed")
        self.assertEqual([item["args"][-1] for item in self.calls()], [PRIMARY, BACKUP, PRIMARY])
        self.assertEqual(self.store.get("GO")["review"]["changes"]["files"], 1)
        self.assertIn("대체 모델", self.call("report", "GO"))

    def test_resumed_route_matches_dry_run_and_fresh_report(self):
        self.office()
        self.call("create", "OC", *self.options)
        self.answers({"error": "503 server_error"}, {"error": "503 server_error"},
                     {**self.result("ready"), "change": "VALUE = 2\n"}, self.result())
        with patch("agent_workflow.runner.time.sleep"), self.assertRaises(WorkflowError):
            execute(self.store, "OC", timeout=5)
        self.assertIn("모델에 연결", self.call("report", "OC"))
        self.assertEqual(self.call("run", "OC", "--dry-run")["next_models"]["implement"], BACKUP)
        execute(self.store, "OC", timeout=5)
        self.assertEqual([c["args"][-1] for c in self.calls()], [PRIMARY, BACKUP, BACKUP, PRIMARY])
        report = self.call("report", "OC", "--json")
        self.assertIn("마쳤어요", report["headline"])
        self.assertIn("미확인", self.call("report", "OC"))
        self.assertNotIn("모델에 연결", report["next"])
        self.assertEqual(report["next_models"], {})
        (self.project / "app.py").write_text("VALUE = 3\n")
        self.assertNotIn("마쳤어요", self.call("report", "OC"))
        self.assertNotIn("통과했어요", self.call("report", "OC"))

    def test_advice_and_experiments_honor_restrictions_and_model_ids(self):
        self.office("--restrict")
        profiles.save(self.store, "office", {"project": str(self.project), "checks": [["true"]],
                                            "check_groups": {"unit": [["git", "diff", "--check"]]}})
        base = git(self.project, "rev-parse", "HEAD")
        (self.project / "app.py").write_text("VALUE = 2\n")
        git(self.project, "add", "app.py")
        git(self.project, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "change")
        head = git(self.project, "rev-parse", "HEAD")
        pair = (self.store.home, "office", base, head, ["check"])
        options = dict(reviewer="opencode", expected_defect=None, implementation_report="changed")
        with self.assertRaises(WorkflowError):
            recommend(self.store.home, "office", ["check"], reviewer="claude")
        with self.assertRaises(WorkflowError):
            measure_review(*pair, **options, model="other/unknown")
        with self.assertRaises(WorkflowError):
            measure_checks(*pair)
        self.assertFalse((self.root / "calls").exists())
        self.answers(self.result(), self.result(), {"groups": ["unit"], "reason": "yes"},
                     {"groups": ["unit"], "reason": "yes"})
        self.assertEqual(measure_review(*pair, **options)["requested_model"], PRIMARY)
        report = measure_checks(*pair, provider="opencode", reviewer="opencode", primary_model=PRIMARY,
                                review_model=BACKUP)
        self.assertEqual(report["model_calls"]["review"]["requested_model"], BACKUP)
        self.assertEqual([c["args"][-1] for c in self.calls()], [PRIMARY, PRIMARY, PRIMARY, BACKUP])

    def test_doctor_no_implicit_probe_or_script_execution(self):
        self.office("--restrict")
        self.call("create", "OC", *self.options)
        check = self.call("doctor", "--task", "OC")
        self.assertTrue(check["local_checks_passed"])
        self.assertFalse(check["probes"])
        self.assertFalse((self.root / "calls").exists())
        self.answers(*[{"groups": ["unit"], "reason": "synthetic"}] * 2)
        check = self.call("doctor", "--task", "OC", "--probe")
        self.assertTrue(check["local_checks_passed"])
        self.assertEqual([item["requested_model"] for item in check["probes"]], [PRIMARY, BACKUP])
        self.assertTrue(all("read" not in c["permissions"] for c in self.calls()))

    def test_suggest_never_registers_or_runs_a_manifest(self):
        (self.project / "package.json").write_text('{"scripts":{"test":"touch BAD"}}')
        (self.project / "go.mod").touch()
        before = self.call("profile", "list")
        draft = self.call("profile", "suggest", str(self.project))
        self.assertEqual(draft["checks"], [["npm", "run", "test"], ["go", "test", "./..."]])
        self.assertNotIn("owner", draft)
        self.assertFalse((self.project / "BAD").exists())
        self.assertEqual(before, self.call("profile", "list"))

    def test_claude_session_verifies_the_returned_id(self):
        binary = self.root / "claude"
        binary.write_text(f"""#!{sys.executable}
import json, sys
assert '--no-session-persistence' in sys.argv
assert 'Read,Glob,Grep' == sys.argv[sys.argv.index('--tools')+1]
sys.stdin.read()
print(json.dumps({{"structured_output":{self.result()!r}, "session_id":sys.argv[sys.argv.index('--session-id')+1]}}))
""")
        binary.chmod(0o700)
        self.call("create", "CLAUDE", *self.options, "--owner", "claude", "--reviewer", "claude-session")
        self.call("check", "CLAUDE")
        task = execute(self.store, "CLAUDE", timeout=5)
        self.assertEqual(task["status"], "completed")
        self.assertTrue(task["native_review_receipt"]["native_session_id"])

    def test_review_patch_uses_dirty_baseline_and_both_index_layers(self):
        file = self.project / "app.py"
        file.write_text("my earlier work\n")
        task = self.call("create", "OC", *self.options)
        file.write_text("staged edit\n")
        git(self.project, "add", "app.py")
        file.write_text("working edit\n")
        (self.project / "new.txt").write_text("brand new file\n")
        (self.project / ".gitignore").unlink()
        text = brief(task, "review", state_home=self.store.home)
        for marker in ("-my earlier work", "+staged edit", "+working edit", "+brand new file", "-__pycache__/"):
            self.assertIn(marker, text)
        self.assertNotIn("my earlier work", json.dumps(self.store.get("OC")))

    def test_incomplete_patch_cannot_be_approved_even_on_manual_import(self):
        task = self.call("create", "OC", *self.options, "--reviewer", "claude")
        for name, data in ((".env", b"SUPPRESSED"), ("binary", b"\0abc"), ("source", b"password=hidden"),
                           ("oversize", b"a" * 600000), ("line", b"x" * 4097)):
            target = self.project / name
            target.write_bytes(data)
            try:
                with self.assertRaisesRegex(WorkflowError, "안전하게 전달"):
                    record_review(self.store, task, self.result(), snapshot(self.project)["fingerprint"], "claude")
                with self.assertRaisesRegex(WorkflowError, "안전하게 전달"):
                    brief(task, "review", state_home=self.store.home)
            finally:
                target.unlink()
        self.assertIsNone(self.store.get("OC")["review"])
