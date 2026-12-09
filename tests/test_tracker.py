"""Tests for the tracker. Run: python3 -m unittest discover -s tests -t ."""
from __future__ import annotations

import datetime as _dt
import tempfile
import unittest
from pathlib import Path

from gtmtrack import game, roadmap as R
from gtmtrack.cli import main
from gtmtrack.store import Store


class TempStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "tracker.db")
        self.store = Store(self.db)
        self.store.set_meta("start_date", "2026-11-30")

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args):
        return main(["--db", self.db, *args])


class TestRoadmapData(unittest.TestCase):
    def test_every_gate_task_exists(self):
        for gate in R.GATE_BY_KEY.values():
            for key in gate.tasks:
                self.assertIn(key, R.ALL_TASKS, f"{gate.key} references unknown task {key}")

    def test_phase_weeks_do_not_overlap(self):
        seen = set()
        for phase in R.PHASES:
            for week in range(phase.weeks[0], phase.weeks[1] + 1):
                self.assertNotIn(week, seen, f"week {week} appears in two phases")
                seen.add(week)

    def test_weeks_cover_1_to_24(self):
        covered = {w for p in R.PHASES for w in range(p.weeks[0], p.weeks[1] + 1)}
        self.assertEqual(covered, set(range(1, 25)))

    def test_task_keys_are_unique(self):
        keys = [t.key for t in (*R.TASKS, *R.EXTRA_TASKS)]
        self.assertEqual(len(keys), len(set(keys)))

    def test_xp_is_positive(self):
        for t in R.ALL_TASKS.values():
            self.assertGreater(t.xp, 0)


class TestStore(TempStore):
    def test_duplicate_completion_same_day_is_rejected(self):
        self.assertTrue(self.store.complete_task("org", "2026-12-01"))
        self.assertFalse(self.store.complete_task("org", "2026-12-01"))

    def test_completion_on_different_days_is_kept(self):
        self.store.complete_task("w17-brief", "2026-04-01")
        self.store.complete_task("w17-brief", "2026-04-02")
        self.assertEqual(len(self.store.completed_tasks()["w17-brief"]), 2)

    def test_passed_gates_returns_first_pass_only(self):
        self.store.add_gate_attempt("gate-setup", False, "2026-12-01")
        self.store.add_gate_attempt("gate-setup", True, "2026-12-02")
        self.store.add_gate_attempt("gate-setup", True, "2026-12-03")
        passed = self.store.passed_gates()
        self.assertEqual(passed["gate-setup"]["attempted_at"], "2026-12-02")

    def test_eval_pass_uses_threshold(self):
        self.store.add_eval("w17-brief", 92, 25, 90.0)
        self.store.add_eval("w17-brief", 84, 25, 90.0)
        rows = self.store.evals("w17-brief")
        self.assertEqual([r["passed"] for r in rows], [1, 0])

    def test_badge_cannot_be_earned_twice(self):
        self.assertTrue(self.store.set_badge("first-commit", "x"))
        self.assertFalse(self.store.set_badge("first-commit", "y"))


class TestGame(TempStore):
    def test_empty_state_is_level_one(self):
        p = game.compute(self.store, today=_dt.date(2026, 11, 30))
        self.assertEqual(p.level, 1)
        self.assertEqual(p.xp, 0)
        self.assertEqual(p.rank, "Initiate")

    def test_passing_a_gate_promotes_and_awards_first_try_xp(self):
        keys = ("org", "trailhead", "tools", "repo", "local-model", "vault")
        for key in keys:
            self.store.complete_task(key, "2026-11-30")
        self.store.add_gate_attempt("gate-setup", True, "2026-11-30")
        p = game.compute(self.store, today=_dt.date(2026, 11, 30))
        self.assertEqual(p.level, 2)
        self.assertEqual(p.rank, "Admin")
        gate_xp = R.GATE_BY_KEY["gate-setup"].xp_first_try
        task_xp = sum(R.ALL_TASKS[k].xp for k in keys)
        badge_xp = game.BADGE_XP if any(b.earned for b in p.badges) else 0
        self.assertEqual(p.xp, gate_xp + task_xp + badge_xp)

    def test_gate_passed_after_failure_awards_less(self):
        keys = ("org", "trailhead", "tools", "repo", "local-model", "vault")
        for key in keys:
            self.store.complete_task(key, "2026-11-30")
        self.store.add_gate_attempt("gate-setup", False, "2026-11-30")
        self.store.add_gate_attempt("gate-setup", True, "2026-12-01")
        p = game.compute(self.store, today=_dt.date(2026, 12, 1))
        expected = sum(R.ALL_TASKS[k].xp for k in keys)
        badge_xp = game.BADGE_XP if any(b.earned for b in p.badges) else 0
        self.assertEqual(p.xp, expected + R.GATE_BY_KEY["gate-setup"].xp_retry + badge_xp)

    def test_first_try_beats_retry(self):
        """The whole point of the discount: passing cleanly is worth more."""
        keys = ("org", "trailhead", "tools", "repo", "local-model", "vault")
        clean = Store(str(Path(self.tmp.name) / "clean.db"))
        clean.set_meta("start_date", "2026-11-30")
        for key in keys:
            clean.complete_task(key, "2026-11-30")
        clean.add_gate_attempt("gate-setup", True, "2026-11-30")

        retried = Store(str(Path(self.tmp.name) / "retry.db"))
        retried.set_meta("start_date", "2026-11-30")
        for key in keys:
            retried.complete_task(key, "2026-11-30")
        retried.add_gate_attempt("gate-setup", False, "2026-11-30")
        retried.add_gate_attempt("gate-setup", True, "2026-12-01")

        a = game.compute(clean, today=_dt.date(2026, 11, 30)).xp
        b = game.compute(retried, today=_dt.date(2026, 12, 1)).xp
        self.assertGreater(a, b)

    def test_session_xp_is_capped_per_day(self):
        self.store.add_session("2026-11-30", 600, "long night", 1, 1)
        p = game.compute(self.store, today=_dt.date(2026, 11, 30))
        self.assertLessEqual(p.xp, game.SESSION_XP_DAILY_CAP)

    def test_streak_counts_consecutive_days(self):
        for i in range(5):
            day = (_dt.date(2026, 11, 30) + _dt.timedelta(days=i)).isoformat()
            self.store.add_session(day, 60, "work", 1, 1)
        p = game.compute(self.store, today=_dt.date(2026, 12, 4))
        self.assertEqual(p.streak_current, 5)
        self.assertEqual(p.streak_best, 5)

    def test_streak_breaks_after_a_gap(self):
        self.store.add_session("2026-11-30", 60, "work", 1, 1)
        self.store.add_session("2026-12-05", 60, "work", 2, 2)
        p = game.compute(self.store, today=_dt.date(2026, 12, 5))
        self.assertEqual(p.streak_current, 1)
        self.assertEqual(p.streak_best, 1)

    def test_streak_survives_one_missed_day(self):
        self.store.add_session("2026-11-30", 60, "work", 1, 1)
        p = game.compute(self.store, today=_dt.date(2026, 12, 1))
        self.assertEqual(p.streak_current, 1)

    def test_outreach_counts_once_per_week(self):
        for _ in range(4):
            self.store.add_outreach("application", "acme", "2026-12-07")
        p = game.compute(self.store, today=_dt.date(2026, 12, 7))
        self.assertEqual(p.xp, R.OUTREACH_XP)

    def test_badge_earned_when_tasks_done(self):
        for key in ("org", "repo"):
            self.store.complete_task(key, "2026-11-30")
        p = game.compute(self.store, today=_dt.date(2026, 11, 30))
        badges = {b.key: b.earned for b in p.badges}
        self.assertTrue(badges["first-commit"])
        self.assertFalse(badges["no-secrets"])

    def test_pacing_reports_behind_when_gates_missed(self):
        # week 10 with no gates passed: phases 1-3 should have been closed
        p = game.compute(self.store, today=_dt.date(2027, 2, 8))
        self.assertFalse(p.on_track)
        self.assertGreater(p.days_behind, 0)

    def test_no_xp_command_exists(self):
        """The scoreboard must not be directly writable."""
        from gtmtrack.cli import build_parser
        parser = build_parser()
        actions = [a for a in parser._actions if hasattr(a, "choices") and isinstance(a.choices, dict)]
        commands = set(actions[0].choices) if actions else set()
        for forbidden in ("xp", "add-xp", "award", "cheat"):
            self.assertNotIn(forbidden, commands)


class TestCli(TempStore):
    def test_done_then_status(self):
        self.assertEqual(self.cli("done", "org", "-m", "20"), 0)
        self.assertEqual(self.cli("status"), 0)

    def test_unknown_task_exits(self):
        with self.assertRaises(SystemExit):
            self.cli("done", "not-a-real-task")

    def test_ambiguous_prefix_exits(self):
        with self.assertRaises(SystemExit):
            self.cli("done", "w1")   # matches w11-sync? no: several w1* keys

    def test_gate_pass_blocked_by_open_tasks(self):
        self.assertEqual(self.cli("gate", "gate-setup", "--pass"), 1)

    def test_gate_fail_is_allowed_anytime(self):
        self.assertEqual(self.cli("gate", "gate-setup", "--fail", "-n", "sf not installed"), 0)
        self.assertEqual(len(self.store.gate_attempts("gate-setup")), 1)

    def test_undo_removes_completion(self):
        self.cli("done", "org")
        self.assertEqual(self.cli("undo", "org"), 0)
        self.assertNotIn("org", self.store.completed_tasks())

    def test_eval_records_score(self):
        self.assertEqual(self.cli("eval", "w17-brief", "--score", "92", "--cases", "25"), 0)
        rows = self.store.evals("w17-brief")
        self.assertEqual(rows[0]["passed"], 1)

    def test_dashboard_writes_file(self):
        out = Path(self.tmp.name) / "dash.md"
        self.assertEqual(self.cli("dashboard", "--out", str(out)), 0)
        text = out.read_text()
        self.assertIn("GTM AI Builder Roadmap - Progress", text)
        self.assertIn("Skill tree", text)

    def test_dashboard_html_is_self_contained(self):
        out = Path(self.tmp.name) / "dash.html"
        self.assertEqual(self.cli("dashboard", "--out", str(out), "--html"), 0)
        text = out.read_text()
        self.assertNotIn("http://", text)
        self.assertNotIn("https://cdn", text)

    def test_sync_writes_vault_notes(self):
        vault = Path(self.tmp.name) / "vault"
        self.cli("done", "org")
        self.assertEqual(self.cli("sync", "--vault", str(vault), "--quiet"), 0)
        self.assertTrue((vault / "GTM Roadmap" / "Dashboard.md").exists())
        self.assertTrue((vault / "GTM Roadmap" / "Tasks" / "org.md").exists())

    def test_vault_note_frontmatter_is_parseable(self):
        vault = Path(self.tmp.name) / "vault"
        self.cli("done", "org")
        self.cli("sync", "--vault", str(vault), "--quiet")
        text = (vault / "GTM Roadmap" / "Tasks" / "org.md").read_text()
        self.assertTrue(text.startswith("---\n"))
        self.assertIn("done: true", text)


if __name__ == "__main__":
    unittest.main()
