from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_workflow.cli import dispatch, parser
from agent_workflow.history_patterns import default_sources, summarize


class SkillPatternTests(unittest.TestCase):
    def report(self, *sources, **dates):
        with tempfile.TemporaryDirectory() as temp:
            paths = []
            for i, rows in enumerate(sources):
                path = Path(temp) / f"private-profile-{i}"
                path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
                paths.append(path)
            return summarize(paths, **dates)

    def test_all_public_skills_work_with_either_marker(self):
        # Snapshot of the 25 custom packages. Keep the test independent of the parser.
        names = set("""
            agent-context-handoff agent-workflow api-compat-check bio-research build-html-artifacts
            build-srs-prd-env chat-loop ctx-pack data-reconcile edit-apply first-principles
            katakuri-backtest-analysis like-astra6 like-fable5 model-bench obsidian-second-brain
            output-contract paste-guard skill-doctor skill-routing-eval soonho-design verify-digest
            visual-regression web-probe work-ledger
        """.split())
        self.assertEqual(len(names), 25)
        rows = []
        for i, name in enumerate(sorted(names)):
            for marker in "$/":
                text = f"{marker}{name} PRIVATE_ARGUMENT"
                rows.append(dict(ts=i, session_id=str(i), text=text))
                rows.append(dict(timestamp=1000 * i, sessionId=str(i), display=text))
        result = self.report(rows)
        self.assertNotIn("PRIVATE_ARGUMENT", json.dumps(result))
        for provider in ("codex", "claude"):
            data = result["providers"][provider]
            self.assertEqual(set(data["skills"]), names)
            for name, stats in data["skills"].items():
                with self.subTest(provider=provider, name=name):
                    self.assertEqual((stats["dollar_calls"], stats["slash_calls"]), (1, 1))
                    self.assertEqual((stats["calls"], stats["sessions"]), (2, 1))
            # The legacy command buckets stay comparable with earlier exports.
            self.assertEqual(data["commands"]["other"], {"inputs": 21, "sessions": 21})
            self.assertEqual(set(data["commands"]), {"agent-context-handoff", "agent-workflow",
                             "obsidian-second-brain", "build-srs-prd-env", "other"})

    def test_explicit_prefixes_and_korean_particles(self):
        texts = ["  Use $agent-context-handoff to capture this session",
                 "Please use $ctx-pack and $edit-apply to prepare a patch",
                 "$skill-doctor로 진단해 줘", "$visual-regression으로 비교해 줘",
                 "$first-principles를 사용해 분석해 줘", "$soonho-design을 적용해 줘",
                 "$model-bench와 $skill-routing-eval을 사용해 줘",
                 "$web-probe, $like-fable5 확인해 줘"]
        data = self.report([dict(ts=i, text=text, session_id=str(i)) for i, text in enumerate(texts)])
        skills = data["providers"]["codex"]["skills"]
        self.assertEqual(set(skills), {"agent-context-handoff", "ctx-pack", "edit-apply", "skill-doctor",
                         "visual-regression", "first-principles", "soonho-design", "model-bench",
                         "skill-routing-eval", "web-probe", "like-fable5"})
        self.assertTrue(all(stats["dollar_calls"] == stats["calls"] == 1 for stats in skills.values()))

    def test_mentions_quotes_paths_and_arguments_do_not_trigger_skills(self):
        texts = [
            "skill-doctor", "what is $skill-doctor?", "문서에 /skill-doctor 예시를 넣어 줘",
            "`$skill-doctor`", "'/skill-doctor'", '"$skill-doctor"', "> $skill-doctor",
            "```sh\n/skill-doctor\n```", "[$skill-doctor](https://example.invalid)",
            r"\$skill-doctor", "https://example.invalid/skill-doctor", "/skill-doctor/private",
            "/skill-doctor.txt", "$skill-doctor_backup", "$skill-doctor-extra", "$skill-doctor는 뭔가요?",
            "$skill-doctor를 설명해 줘", "$unknown-private $skill-doctor", "/unknown-private /skill-doctor",
            "/export /skill-doctor", "/goal use $skill-doctor", "화면 차이를 비교해 줘",
        ]
        rows = [dict(ts=i, text=text, session_id="private-session") for i, text in enumerate(texts)]
        result = self.report(rows)
        data = result["providers"]["codex"]
        self.assertEqual(data["skills"], {})
        self.assertEqual(data["skill_pairs_sessions"], {})
        self.assertNotIn("private", json.dumps(result))

    def test_leading_name_in_a_definition_or_path_argument(self):
        texts = ["$ctx-pack is a skill", "$model-bench 사용법을 설명해 줘",
                 "$edit-apply means something", "$skill-doctor /web-probe /like-astra6",
                 "/skill-doctor $ctx-pack", "Use $skill-doctor to describe $web-probe"]
        rows = [dict(ts=i, text=text, session_id="s") for i, text in enumerate(texts)]
        data = self.report(rows)["providers"]["codex"]
        self.assertEqual(set(data["skills"]), {"skill-doctor"})
        self.assertEqual(data["skills"]["skill-doctor"]["calls"], 3)
        self.assertEqual(data["skill_pairs_sessions"], {})

    def test_counts_months_pairs_and_duplicate_profiles(self):
        jan, feb = 1738367999, 1738368000  # UTC month boundary
        first = dict(ts=jan, text="$ctx-pack $ctx-pack $edit-apply", session_id="private")
        rows = [
            first, first,
            dict(ts=feb, text="/ctx-pack private-arg $web-probe", session_id="private"),
            dict(ts=feb + 1, text="$ctx-pack", session_id="private"),
            dict(ts=feb + 2, text="$edit-apply", session_id="private"),
            dict(ts=feb + 3, text="$ctx-pack $edit-apply", session_id="second"),
            dict(timestamp=jan * 1000, display="/ctx-pack", sessionId="private"),
            dict(timestamp=feb * 1000, display="$edit-apply", sessionId="different"),
        ]
        result = self.report(rows, [first])
        self.assertEqual(result["duplicate_rows"], 2)
        codex, claude = (result["providers"][p] for p in ("codex", "claude"))
        self.assertEqual(codex["skills"]["ctx-pack"], {
            "calls": 4, "sessions": 2, "dollar_calls": 3, "slash_calls": 1,
            "monthly_calls": {"2025-01": 1, "2025-02": 3},
            "monthly_sessions": {"2025-01": 1, "2025-02": 2},
        })
        self.assertEqual(codex["skills"]["edit-apply"]["calls"], 3)
        self.assertEqual(codex["skill_pairs_sessions"], {"ctx-pack + edit-apply": 2})
        self.assertEqual(claude["skill_pairs_sessions"], {})
        self.assertEqual(claude["skills"]["ctx-pack"]["slash_calls"], 1)
        for token in ("private", "second", "different", "web-probe", "$ctx-pack", "/ctx-pack"):
            self.assertNotIn(token, json.dumps(result))
        window = self.report(rows, since=date(2025, 2, 1), until=date(2025, 2, 1))
        self.assertEqual(window["providers"]["codex"]["skills"]["ctx-pack"]["monthly_calls"], {"2025-02": 3})
        self.assertNotIn("ctx-pack", window["providers"]["claude"]["skills"])


class PatternTests(unittest.TestCase):
    def test_cross_profile_dedup_and_same_session_co_use(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            single, duplicate = base / "input", base / "copy"
            def claude(ts, text, sid="private-session"):
                return dict(timestamp=ts, display=text, sessionId=sid, pastedContents={"1": "secret"})
            rows = [claude(1000, "/agent-context-handoff"),
                    claude(2000, "/export /private/test/pr"),
                    claude(2000, "/export /private/test/pr"),
                    claude(3000, "/private-command secret", "another"),
                    dict(ts=1, text="다음 단계 검증 private", session_id="private-session")]
            single.write_text("".join(json.dumps(r) + "\n" for r in rows) + "{")
            duplicate.write_text(json.dumps(rows[0]))
            result = dispatch(parser().parse_args(["patterns", "--source", str(single), "--source", str(duplicate)]))
            self.assertEqual(result["duplicate_rows"], 2)
            self.assertEqual(result["invalid_rows"], 1)
            c = result["providers"]["claude"]
            self.assertEqual((c["inputs"], c["sessions"]), (3, 2))
            self.assertEqual(c["command_pairs_sessions"], {"agent-context-handoff + export": 1})
            self.assertNotIn("검증·리뷰", c["topics"])
            self.assertNotIn("Git·릴리스", c["topics"])
            self.assertEqual(result["providers"]["codex"]["topics"]["검증·리뷰"]["inputs"], 1)
            output = json.dumps(result)
            for token in ("secret", "private", "another"):
                self.assertNotIn(token, output)

    def test_custom_profiles_preserve_default_histories(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            paths = []
            for name in (".codex", ".claude", ".claude-team", "custom-codex"):
                path = home / name / "history.jsonl"
                path.parent.mkdir()
                path.touch()
                paths.append(path)
            with patch("pathlib.Path.home", return_value=home), patch.dict(
                "os.environ", {"CODEX_HOME": str(paths[3].parent), "CLAUDE_CONFIG_DIR": str(paths[2].parent)}
            ):
                self.assertCountEqual(default_sources(), paths)

    def test_day_window_and_bad_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "history"
            rows = [dict(ts=ts, session_id="s", text="text") for ts in (0, 86399, 86400)]
            path.write_text("\n".join(map(json.dumps, [*rows, [], {"ts": 2}, dict(rows[0], ts=True)])))
            d = date(1970, 1, 1)
            r = summarize([path], since=d, until=d)
            self.assertEqual(r["providers"]["codex"]["inputs"], 2)
            self.assertEqual((r["outside_date_range"], r["invalid_rows"]), (1, 3))
