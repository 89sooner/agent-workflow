"""Check agent decisions against real Git worktrees, ledgers and saved policies."""
import json
import shlex
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_workflow as fixtures
from agent_workflow import cli, connections, profiles
from agent_workflow.core import Store, WorkflowError, create_task, set_hold
from agent_workflow.workspaces import create_from_profile


class AgentEntryTests(unittest.TestCase):
    setUp = fixtures.WorkflowTests.setUp
    tearDown = fixtures.WorkflowTests.tearDown
    task = fixtures.WorkflowTests.task

    def command(self, *args):
        return cli.dispatch(cli.parser().parse_args(["--home", str(self.store.home), *args]))

    def pickup(self, *args):
        return self.command("pickup", "--project", str(self.project), *args)

    def test_old_open_task_precedes_recent_completions_and_keeps_its_hold(self):
        self.task("OPEN")
        set_hold(self.store, "OPEN", "조정 중")
        for index in range(8):
            task = self.task("DONE-" + str(index))
            task["status"] = "completed"
            self.store.save(task, "fixture")
        result = self.pickup()
        self.assertEqual(result["registered_tasks"][0]["id"], "OPEN")
        self.assertTrue(result["more_registered_tasks"])
        self.assertEqual(result["guidance"]["action"], "inspect_task")
        self.assertEqual(result["guidance"]["next_action"]["action"], "held")
        self.assertEqual(result["guidance"]["command"],
                         shlex.join(["agent-workflow", "--home", str(self.store.home), "resume-view", "OPEN"]))
        classic = self.pickup("--classic")
        self.assertNotIn("guidance", classic)
        self.assertNotIn("OPEN", [row["id"] for row in classic["registered_tasks"]])

    def test_goal_filters_before_limit_and_never_picks_a_similar_title(self):
        goal = "조회 & '쓰기' 구분"
        task = create_task(self.store, "TARGET", self.project, goal, ["조건"], [], [], "codex", "none", "local")
        for index in range(7):
            self.task("OTHER-" + str(index))
        self.assertEqual(self.pickup()["guidance"]["action"], "choose_task")
        self.assertEqual(self.pickup("--goal", "조회")["guidance"]["action"], "no_match")
        result = self.pickup("--goal", goal)
        self.assertEqual(result["guidance"]["task_id"], task["id"])
        self.assertEqual(len(result["registered_tasks"]), 1)
        self.assertFalse(result["more_registered_tasks"])
        with self.assertRaises(WorkflowError):
            self.pickup("--goal", " ")

    def test_duplicate_id_and_missing_ledger_never_choose_by_recency(self):
        first = self.task("DUP")
        other = Store(self.root / "second ledger")
        create_task(other, first["id"], self.project, first["goal"], ["check"], [], [], "codex", "none", "local")
        other.close()
        connections.connect(self.store.home, self.project, [other.home], include_default=False,
                            include_processes=False, include_temporary=False)
        result = self.pickup("--goal", first["goal"])
        self.assertEqual(result["guidance"]["action"], "choose_task")
        self.assertNotIn("command", result["guidance"])
        self.assertEqual(len({t["dashboard_path"] for t in result["registered_tasks"]}), 2)
        db = other.home / "state.sqlite3"
        db.rename(db.with_suffix(".away"))
        result = self.pickup()
        self.assertEqual(result["guidance"]["action"], "check_ledgers")
        self.assertNotIn("command", result["guidance"])
        self.assertFalse(db.exists())

    def test_isolated_work_is_discoverable_but_never_attests_to_the_source(self):
        profiles.save(self.store, "app", {"project": str(self.project), "checks": [["python3", "app.py"]]})
        task = create_from_profile(self.store, "TREE", "app", "작업을 재개", ["검증"])
        result = self.pickup("--goal", task["goal"])
        self.assertEqual(self.pickup("--compact")["guidance"]["action"], "inspect_worktree")
        prepared = self.pickup("--prepare-only")
        self.assertEqual(prepared["guidance"]["command"], prepared["related_worktrees"][0]["resume"])
        self.assertEqual(self.command(*shlex.split(prepared["guidance"]["command"])[3:])["next_action"]["action"],
                         "prepare_only")
        self.assertEqual(result["registered_tasks"], [])
        self.assertEqual(result["guidance"]["action"], "inspect_worktree")
        row, = result["related_worktrees"]
        self.assertEqual(row["project"], task["project"])
        self.assertNotIn("resume_packet", row)
        self.assertEqual(result["profiles"][0]["name"], "app")
        self.assertEqual(result["guidance"]["command"], row["resume"])

    def test_compact_skips_code_scan_and_provides_only_read_commands(self):
        task = self.task()
        task["verification"] = {"passed": True}
        self.store.save(task, "old_evidence")
        with patch("agent_workflow.session_notes._evidence_snapshot", side_effect=AssertionError):
            compact = self.pickup("--compact")
        self.assertEqual(compact["guidance"]["action"], "inspect_task")
        row, = compact["registered_tasks"]
        self.assertNotIn("resume_packet", row)
        self.assertNotIn("evidence", row)
        self.assertEqual(self.command(*shlex.split(row["resume"])[3:])["next_action"]["action"], "recheck")
        for flag in ("--measure", "--classic"):
            with self.assertRaises(WorkflowError):
                self.pickup("--compact", flag)

    def test_queue_and_live_execution_are_never_an_implementation_prompt(self):
        from agent_workflow.daemon import enqueue
        from agent_workflow.observability import run_context
        from agent_workflow.overview import snapshot
        task = self.task()
        job = enqueue(self.store, task["id"])
        def check(expected):
            guidance = self.pickup("--compact")["guidance"]
            self.assertEqual(guidance["action"], "inspect_execution")
            self.assertEqual(guidance["execution"], expected)
            self.assertNotIn("next_action", guidance)
            ledgers = [{"id": "one", "home": self.store.home, "status": "available"}]
            self.assertEqual(snapshot(ledgers, {})["items"][0]["execution"], expected)
        check("queued")
        with self.store.db:
            self.store.db.execute("UPDATE jobs SET status='running' WHERE id=?", (job["id"],))
        check("unknown")
        with run_context(self.store, task, "pipeline"):
            check("running")

    def test_new_project_lookup_has_no_side_effects(self):
        missing = self.root / "missing"
        for args in (["list"], ["profile", "list"], ["pickup", "--compact", "--project", str(self.project)]):
            result = cli.dispatch(cli.parser().parse_args(["--home", str(missing), *args]))
            if args[0] == "pickup":
                self.assertEqual(result["guidance"], {"action": "no_match"})
            else:
                self.assertEqual(result, [])
        self.assertFalse(missing.exists())

    def test_cli_check_stdout_is_one_document_even_when_check_produces_new_files(self):
        task = self.task(checks=[[sys.executable, "-c", "from pathlib import Path; Path('out.txt').write_text('ok')"]])
        result = subprocess.run([sys.executable, "-m", "agent_workflow", "--home", str(self.store.home),
                                 "check", task["id"]], text=True, capture_output=True, timeout=30, check=True)
        self.assertTrue(json.loads(result.stdout)["task"]["verification"]["passed"])
        self.assertEqual(result.stderr.count("check 1/1: exit=0"), 2)
        self.assertIn("out.txt", result.stderr)

    def test_auto_id_creates_once_without_queue_or_model(self):
        task = self.command("create", "--project", str(self.project), "--goal", "정렬",
                            "--criterion", "결과 재현", "--owner", "codex", "--reviewer", "none")
        self.assertTrue(task["id"].startswith("AW-"))
        self.assertEqual(task["status"], "ready")
        self.assertIn("view=manage", task["dashboard_path"])
        self.assertNotIn("resume", self.store.get(task["id"]))
        self.assertIsNone(task["last_run"])
        self.assertEqual(self.pickup("--goal", "정렬")["guidance"]["task_id"], task["id"])
        self.assertIsNone(self.store.db.execute("SELECT 1 FROM sqlite_master WHERE name='jobs'").fetchone())
