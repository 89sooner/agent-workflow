"""Runner precedence, prior-version profiles and frozen execution contracts."""
from contextlib import closing
import os
import unittest
from unittest.mock import patch

import test_workflow as fixtures
from agent_workflow import cli, connections, profiles, recommendation_records, runner_defaults
from agent_workflow.check_advisor import recommend
from agent_workflow.core import Store, WorkflowError, encode
from agent_workflow.workspaces import create_from_profile


class RunnerDefaultsTests(unittest.TestCase):
    setUp = fixtures.WorkflowTests.setUp
    tearDown = fixtures.WorkflowTests.tearDown

    def call(self, *args):
        return cli.dispatch(cli.parser().parse_args(["--home", str(self.store.home), *args]))

    def save(self, name, **overrides):
        return profiles.save(self.store, name, {
            "project": str(self.project), "checks": [["git", "diff", "--check"]],
            "workspace": {"isolate": False}, **overrides})

    def legacy(self, name, **overrides):
        record = self.save(name, **overrides)
        del record["runner_overrides"]
        with self.store.db:
            self.store.db.execute("UPDATE profiles SET data=? WHERE name=?", (encode(record), name))
        return record

    def task(self, ident, *args):
        return self.call("create", ident, "--goal", "test", "--criterion", "checked", *args)

    def pair(self, task, owner="opencode", reviewer="opencode-session"):
        self.assertEqual((task["owner"], task["reviewer"]), (owner, reviewer))

    def test_empty_home_read_only_then_set_persist_reset_and_task_snapshot(self):
        other = self.root / "empty"
        with patch.dict(os.environ, AGENT_WORKFLOW_HOME=str(other)):
            result = cli.dispatch(cli.parser().parse_args(["runner", "show"]))
            self.assertFalse(result["configured"])
            self.assertFalse(other.exists())
        project = ["--project", str(self.project)]
        self.pair(self.task("OLD", *project), "claude", "codex")
        self.call("runner", "set", "opencode", "--model", "office/code")
        self.pair(self.call("runner", "show"))
        task = self.task("NEW", *project)
        self.pair(task)
        self.assertEqual(task["execution"]["models"], {"implement": "office/code", "review": "office/code"})
        self.pair(self.task("ONCE", *project, "--owner", "claude", "--reviewer", "none"), "claude", "none")
        self.pair(self.call("run", "OLD", "--dry-run"), "claude", "codex")
        self.pair(self.call("runner", "reset"), "claude", "codex")
        self.pair(self.task("NEXT", *project), "claude", "codex")
        self.pair(self.call("run", "NEW", "--dry-run"))
        self.assertEqual(self.store.get("NEW")["execution"], task["execution"])

    def test_profiles_resolve_individual_fields_before_and_after_global_change(self):
        original = self.save("auto", check_groups={"unit": [["make", "test"]]}, execution={"timeout": 38})
        fixed = self.save("fixed", owner="claude", reviewer="codex")
        self.save("partial", reviewer="none", execution={"models": {"implement": "org/special"}})
        self.save("owner-only", owner="claude")
        result = self.call("runner", "set", "opencode", "--model", "org/default")
        self.assertEqual(result["updated_profiles"], ["auto", "partial"])
        self.assertEqual(profiles.get(self.store, "fixed"), fixed)
        record = profiles.get(self.store, "auto")
        self.pair(record["config"])
        self.assertEqual(record["config"]["execution"]["timeout"], 38)
        self.assertEqual(record["config"]["check_groups"], original["config"]["check_groups"])
        self.assertNotEqual(record["digest"], original["digest"])
        self.assertEqual(record["digest"], profiles.config_digest(record["config"]))
        self.pair(self.task("OWNER", "--profile", "owner-only"), "claude", "codex")
        partial = self.task("PART", "--profile", "partial")
        self.pair(partial, "opencode", "none")
        self.assertEqual(partial["execution"]["models"], {"implement": "org/special"})
        after = self.save("after", execution={"models": {"review": "org/audit"}})
        self.pair(after["config"])
        self.assertEqual(after["config"]["execution"]["models"], {"implement": "org/default", "review": "org/audit"})
        self.call("runner", "set", "opencode", "--model", "org/new")
        self.assertEqual(self.task("NEW", "--profile", "after")["execution"]["models"],
                         {"implement": "org/new", "review": "org/audit"})
        self.call("runner", "reset")
        self.assertEqual(profiles.get(self.store, "auto")["digest"], original["digest"])

    def test_task_overrides_and_reassignment_do_not_cross_model_routes(self):
        self.call("runner", "set", "opencode", "--model", "org/main")
        self.save("auto")
        task = self.task("ONE", "--profile", "auto", "--owner", "codex")
        self.pair(task, "codex", "codex-session")
        self.assertEqual(task["execution"]["models"], {})
        self.pair(task["project_config"])
        self.save("fixed", owner="claude", reviewer="codex", execution={
            "models": {"implement": "claude-model"}, "fallback_models": {"implement": ["backup"]}})
        mixed = self.task("TWO", "--profile", "fixed", "--owner", "opencode")
        self.pair(mixed, "opencode", "codex")
        self.assertEqual(mixed["execution"]["models"], {"implement": "org/main"})
        self.assertEqual(mixed["execution"]["fallback_models"], {})
        self.call("assign", "TWO", "--owner", "claude", "--reviewer", "opencode")
        self.assertEqual(self.store.get("TWO")["execution"]["models"], {"review": "org/main"})

    def test_legacy_bulk_is_opt_in_and_never_rewrites_explicit_or_custom_profiles(self):
        old = self.legacy("old")
        self.legacy("old2")
        keep = [self.legacy("custom", owner="codex", reviewer="claude"),
                self.legacy("model", execution={"models": {"implement": "pinned"}}),
                self.legacy("fallback", execution={"fallback_models": {"review": ["pinned"]}}),
                self.save("manual", owner="claude", reviewer="codex")]
        self.assertEqual(self.call("runner", "set", "opencode")["legacy_candidates"], ["old", "old2"])
        self.assertEqual(profiles.get(self.store, "old"), old)
        with self.assertRaises(WorkflowError):
            runner_defaults.update(self.store, "opencode", adopt_legacy=["old"])
        result = self.call("runner", "set", "opencode", "--adopt-legacy-defaults")
        self.assertEqual(result["legacy_candidates"], [])
        self.assertEqual(result["updated_profiles"], ["old", "old2"])
        self.pair(self.task("NEW", "--profile", "old"))
        self.assertEqual(self.call("runner", "set", "opencode")["updated_profiles"], [])
        for pinned in keep:
            self.assertEqual(profiles.get(self.store, pinned["name"]), pinned)
        self.call("runner", "reset")
        self.pair(profiles.get(self.store, "old")["config"], "claude", "codex")

    def test_conflict_or_invalid_model_rolls_back_the_entire_change(self):
        initial = self.save("a-inherit")
        self.save("z-conflict", reviewer="opencode")
        with self.assertRaisesRegex(WorkflowError, "z-conflict"):
            self.call("runner", "set", "opencode")
        self.assertEqual(profiles.get(self.store, "a-inherit"), initial)
        for invalid in ("missing-provider", "corp/", "bad name", "provider//model"):
            with self.assertRaises(WorkflowError):
                self.call("runner", "set", "opencode", "--model", invalid)
        self.assertFalse(self.call("runner", "show")["configured"])

    def test_bulk_exception_must_name_a_real_legacy_profile(self):
        pinned = self.legacy("keep")
        self.legacy("adopt")
        with self.assertRaises(WorkflowError):
            self.call("runner", "set", "opencode", "--adopt-legacy-defaults", "--keep-profile", "typo")
        result = self.call("runner", "set", "opencode", "--adopt-legacy-defaults", "--keep-profile", "keep")
        self.assertEqual(result["updated_profiles"], ["adopt"])
        self.assertEqual(result["legacy_candidates"], ["keep"])
        self.assertEqual(profiles.get(self.store, "keep"), pinned)
        self.pair(self.task("NEW", "--profile", "adopt"))

    def test_registered_start_uses_target_ledger_and_direct_create_honors_connected_runner(self):
        other = self.root / "office-observer"
        with closing(Store(other)) as store:
            runner_defaults.update(store, "codex")
        self.call("runner", "set", "opencode")
        def connect(home, profile=None):
            connections.connect(home, self.project, ledgers=[self.store.home], profile=profile, criteria=["check"],
                                include_processes=False, include_temporary=False, include_default=False)
        connect(other)
        self.pair(connections.start_registered(other, "plain", self.project)["task"])
        self.save("special", owner="codex", reviewer="claude", setup=[["false"]])
        connect(self.store.home, "special")
        self.pair(self.call("start", "profile", "--project", str(self.project))["task"], "codex", "claude")
        direct = self.task("PLAIN", "--project", str(self.project))
        self.pair(direct, "codex", "claude")
        self.assertNotIn("project_config", direct)
        self.assertEqual(direct["checks"], [])
        self.pair(self.task("ONCE", "--project", str(self.project), "--owner", "opencode",
                             "--reviewer", "opencode-session"))
        self.pair(runner_defaults.show(other), "codex", "codex-session")

    def test_advisor_receipts_bind_to_effective_profile_and_goal_uses_default(self):
        self.save("app", check_groups={"unit": [["make", "test"]]}, allowed_paths=["app.py"],
                  goal_mode={"version": 1, "scope": "test", "instructions": [".gitignore"], "input_extensions": []})
        with patch("agent_workflow.check_advisor_models.ask", return_value={"groups": ["unit"], "reason": "test"}):
            report = recommend(self.store.home, "app", ["check"], reviewer="none", record_result=True)
        self.assertTrue(recommendation_records.recent(self.store, "app")["recommendations"])
        self.call("runner", "set", "opencode", "--model", "org/main")
        self.assertEqual(recommendation_records.recent(self.store, "app")["recommendations"], [])
        self.assertEqual(recommend(self.store.home, "app", ["check"], preview=True)["providers"], ["opencode"])
        with patch("agent_workflow.check_advisor_models.ask", return_value={"groups": [], "reason": "ok"}) as ask:
            recommend(self.store.home, "app", ["check"])
            self.assertEqual(ask.call_args.kwargs["model"], "org/main")
        with self.assertRaisesRegex(WorkflowError, "프로필"):
            create_from_profile(self.store, "OLD", "app", "test", ["check"], recommendation_id=report["recommendation_id"])
        self.call("goal", "create", "GOAL", "--profile", "app", "--goal", "one")
        self.pair(self.store.get("GOAL"))


if __name__ == "__main__":
    unittest.main()
