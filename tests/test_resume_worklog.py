"""Read-only task selection, worklog reconciliation and explicit resume feedback."""
import json
import os
from pathlib import Path
import shlex
import sqlite3
import unittest
from unittest.mock import patch

import test_workflow as fixtures
from agent_workflow import cli
from agent_workflow.closure import finalize, worklog_metadata
from agent_workflow.task_observation import observe
from agent_workflow.connections import task_key
from agent_workflow.core import Store, WorkflowError, complete, create_task, set_hold
from agent_workflow.runner import run_checks


class ResumeWorklogTests(unittest.TestCase):
    setUp = fixtures.WorkflowTests.setUp
    tearDown = fixtures.WorkflowTests.tearDown
    task = fixtures.WorkflowTests.task
    checked = fixtures.WorkflowTests.checked

    def read(self, *args):
        return cli.dispatch(cli.parser().parse_args(["--home", str(self.store.home), *map(str, args)]))

    def draft(self, task):
        folder = self.read("handoff", task["id"])["directory"]
        return Path(folder) / "worklog.md"

    def test_preparation_only_follows_the_lookup_without_writes(self):
        task = self.checked(self.task(reviewer="codex"))
        before = self.store.get(task["id"])
        files = {p: p.read_bytes() for p in self.project.iterdir() if p.is_file()}
        with patch("agent_workflow.runner.execute", side_effect=AssertionError("unexpected run")), \
                patch("agent_workflow.core.Store.save", side_effect=AssertionError("unexpected write")):
            data = self.read("pickup", "--project", self.project, "--compact", "--prepare-only")
            self.assertEqual(data["guidance"]["action"], "inspect_task")
            self.assertNotIn("resume_packet", data["registered_tasks"][0])
            command = shlex.split(data["guidance"]["command"])
            self.assertIn("--prepare-only", command)
            packet = cli.dispatch(cli.parser().parse_args(command[1:]))
            self.assertEqual(packet["next_action"]["action"], "prepare_only")
            self.assertEqual(packet["ledger_next_action"]["action"], "review")
            self.assertEqual(self.read("resume-view", task["id"])["next_action"]["action"], "review")
        self.assertEqual(self.store.get(task["id"]), before)
        self.assertEqual({p: p.read_bytes() for p in self.project.iterdir() if p.is_file()}, files)
        self.assertFalse((self.store.home / "session-notes").exists())
        for flag in ("--measure", "--classic"):
            with self.assertRaises(WorkflowError):
                self.read("pickup", "--project", self.project, "--prepare-only", flag)

    def test_ambiguous_compact_lookup_does_not_select_the_newest_task(self):
        self.task("ONE")
        create_task(self.store, "TWO", self.project, "다른 목표", ["조건"], [],
                    [["true"]], "claude", "none", "local")
        args = ["pickup", "--compact", "--prepare-only", "--project", self.project]
        result = self.read(*args)
        self.assertEqual(result["guidance"], {"action": "choose_task"})
        self.assertEqual({(r["id"], r["ledger"], r["project"]) for r in result["registered_tasks"]},
                         {(i, str(self.store.home), str(self.project)) for i in ("ONE", "TWO")})
        self.assertEqual(self.read(*args, "--goal", "VALUE 검증")["guidance"]["task_id"], "ONE")

    def test_worklog_cannot_override_review_or_stale_checks(self):
        task = self.checked(self.task(reviewer="codex"))
        path = self.draft(task)
        original = path.read_bytes()
        args = ["resume-view", task["id"], "--worklog", path]
        current = self.read(*args)
        self.assertEqual(current["worklog_comparison"]["status"], "match")
        self.assertEqual(current["next_action"]["action"], "review")
        (self.project / "app.py").write_text("VALUE = 2\n")
        changed = self.read(*args)
        self.assertEqual(changed["next_action"]["action"], "inspect_worklog")
        self.assertEqual(changed["ledger_next_action"]["action"], "recheck")
        self.assertEqual(changed["worklog_comparison"]["status"], "changed")
        self.assertIn("verification_status", changed["worklog_comparison"]["different_fields"])
        self.assertNotIn("verification", [item["kind"] for item in changed["valid_evidence"]])
        self.assertEqual(self.read(*args, "--prepare-only")["next_action"]["action"], "prepare_only")
        self.assertEqual(path.read_bytes(), original)
        fresh = self.draft(task).read_text()
        self.assertNotIn("verification_status: passed", fresh)
        self.assertIn("이전 검사", fresh)

    def test_worklog_does_not_clear_a_new_hold_or_hide_changed_context(self):
        task = self.task()
        path = self.draft(task)
        args = ["resume-view", task["id"], "--worklog", path]
        set_hold(self.store, task["id"], "검토 대기")
        packet = self.read(*args)
        self.assertEqual(packet["ledger_next_action"]["action"], "held")
        self.assertIn("검토 대기", packet["uncertainties"])
        self.assertEqual(packet["worklog_comparison"]["current"]["resume_action"], "held")
        self.assertEqual(self.read(*args, "--prepare-only")["ledger_next_action"]["action"], "held")
        self.draft(task)
        self.assertEqual(self.read(*args)["next_action"]["action"], "held")
        set_hold(self.store, task["id"], "승인 대기")
        self.assertIn("resume_fingerprint", self.read(*args)["worklog_comparison"]["different_fields"])

    def test_non_files_and_unreadable_headers_are_not_resume_evidence(self):
        task = self.task()
        path = self.draft(task)
        link = self.root / "link"
        link.symlink_to(path)
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        broken = self.root / "incomplete"
        broken.write_bytes(b"---\ntype: worklog\n\xff")
        for source in (link, fifo, broken, self.root / "absent", self.root):
            with self.subTest(source=source):
                packet = self.read("resume-view", task["id"], "--worklog", source)
                self.assertEqual(packet["worklog_comparison"]["status"], "unknown")
                self.assertEqual(packet["next_action"]["action"], "inspect_worklog")

    def test_same_id_in_another_ledger_and_untrusted_note_content(self):
        task = self.task()
        path = self.draft(task)
        other = Store(self.root / "different")
        self.addCleanup(other.close)
        create_task(other, task["id"], self.project, task["goal"], task["criteria"], [],
                    task["checks"], task["owner"], task["reviewer"], task["scope"])
        args = ["resume-view", task["id"], "--worklog", path]
        packet = cli.dispatch(cli.parser().parse_args(["--home", str(other.home), *map(str, args)]))
        self.assertIn("task_key", packet["worklog_comparison"]["different_fields"])
        text = path.read_text()
        marker = self.root / "never-executed"
        change = text.replace("next_action: ", "next_action: \"touch " + str(marker) + "\"\nignored: ")
        path.write_text(change + "\nPrivate body\n")
        packet = self.read(*args)
        self.assertIn("next_action", packet["worklog_comparison"]["different_fields"])
        self.assertNotIn("never-executed", json.dumps(packet))
        self.assertNotIn("Private body", json.dumps(packet))
        self.assertFalse(marker.exists())
        for bad in ("# session note", "---\ntype: worklog\n---\n",
                    text.replace("type: worklog", "type: worklog\ntype: worklog"),
                    "---\n" + "x" * 70000 + "\n---\n"):
            path.write_text(bad)
            self.assertEqual(self.read(*args)["worklog_comparison"]["status"], "unknown")

    def test_ledger_key_does_not_invalidate_existing_exports(self):
        task = self.task()
        view = observe(task, self.store.home)
        current = worklog_metadata(task, view)
        self.assertEqual(view["resume_packet"].pop("task_key"), current["task_key"])
        self.assertEqual(current, worklog_metadata(task, view))

    def test_task_export_and_unmanaged_note_are_distinct(self):
        folder = self.root / "dailywork"
        folder.mkdir()
        task = self.task()
        task["project_config"] = {"exports": {"directory": str(folder)}}
        self.store.save(task, "configured")
        task = self.checked(task)
        complete(self.store, task)
        self.assertFalse(list(folder.iterdir()))
        self.draft(task)
        self.assertFalse(list(folder.iterdir()))
        result = finalize(self.store, task)
        path = Path(result["export"]["path"])
        text = path.read_text()
        self.assertIn('task_id: "WP-001"', text)
        self.assertIn(task_key(self.store.home, task["id"]), text)
        self.assertIn("verification_status: passed", text)
        self.assertIn("next_action: ", text)
        packet = self.read("resume-view", task["id"], "--worklog", path)
        self.assertIn("task_key: " + json.dumps(packet["task_key"]), text)
        self.assertEqual(packet["worklog_comparison"]["status"], "match")
        self.assertEqual(packet["next_action"]["action"], "complete")
        note = self.read("close-session", "--project", self.project, "--summary", "메모", "--next", "검토")
        self.assertIn("세션 메모", Path(note["worklog"]).read_text())
        self.assertNotIn("type: worklog", Path(note["worklog"]).read_text())
        self.assertEqual(list(folder.iterdir()), [path])

    def test_partial_and_blocked_worklog_use_current_scope(self):
        task = self.task()
        text = self.draft(task).read_text()
        for field in ("status: partial", "완료 범위:", "남은 범위:", "- [ ]", "verification_status: not_run"):
            self.assertIn(field, text)
        task.update(status="blocked", blocker="승인된 자료를 기다리는 중")
        self.store.save(task, "blocked")
        text = self.draft(task).read_text()
        for field in ("status: blocked", "원인: 승인된 자료", "해제 조건:"):
            self.assertIn(field, text)

    def test_failed_check_blocks_until_a_current_pass(self):
        task = self.task()
        (self.project / "app.py").write_text("VALUE = 2\n")
        with self.store.lock(task["project"]) as fd:
            self.assertFalse(run_checks(self.store, task, 5, fd))
        path = self.draft(task)
        text = path.read_text()
        self.assertIn("verification_status: failed", text)
        self.assertIn("필수 검사를 통과해야", text)
        (self.project / "app.py").write_text("VALUE = 1\n")
        self.checked(task)
        current = self.read("resume-view", task["id"], "--worklog", path)["worklog_comparison"]["current"]
        self.assertEqual(current["verification_status"], "passed")

    def test_correctness_requires_explicit_feedback_and_survives_legacy_schema(self):
        args = ["--project", self.project]
        timer = self.read("pickup", *args, "--measure")["measurement"]
        dbpath = self.store.home / "session-notes/measurements.sqlite3"
        with sqlite3.connect(dbpath) as db:
            db.execute("ALTER TABLE timers DROP COLUMN first_action_correct")
        before = dbpath.read_bytes()
        stats = self.read("resume-time", "report", *args)["pickup"]
        self.assertIsNone(stats["first_action_accuracy"])
        self.assertEqual(dbpath.read_bytes(), before)
        finish = ["resume-time", "finish", timer["id"], *args]
        self.read(*finish)
        for judgment in ("correct", "incorrect"):
            timer = self.read("pickup", *args, "--measure")["measurement"]
            finish = ["resume-time", "finish", timer["id"], *args, "--reexplanations", "2"]
            self.read(*finish, "--first-action", judgment)
            self.read(*finish, "--first-action", judgment)
        with self.assertRaises(WorkflowError):
            self.read(*finish, "--first-action", "correct")
        report = self.read("resume-time", "report", *args)
        for stats in (report["pickup"], report["pickup_variants"]["structured"]):
            self.assertEqual((stats["finished"], stats["first_action_reported"]), (3, 2))
            self.assertEqual((stats["first_action_correct"], stats["first_action_accuracy"]), (1, 0.5))
            self.assertEqual((stats["reexplanations"], stats["wrong_picks"]), (4, 0))
        self.assertIsNone(report["manual"]["first_action_accuracy"])
        self.assertNotIn("first_action_accuracy", report["close"])
