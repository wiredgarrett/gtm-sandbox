"""XP, ranks, streaks and badges.

Design rule: every point comes from a row in the database. There is no way to award XP
directly, so the scoreboard cannot drift away from what you actually did.

Two knobs are deliberately conservative:
  * session XP is per logged minute, capped per day, so logging eight hours in one night
    does not beat six days of honest work;
  * gate XP drops when a gate takes more than one attempt, because the roadmap's rule is
    that slipping a week is fine and skipping a gate is not.
"""
from __future__ import annotations

import datetime as _dt
import sqlite3
from dataclasses import dataclass, field

from . import roadmap as R

DEFAULT_START_DATE = "2026-11-30"   # roadmap is dated Nov 28, 2026; week 1 starts the next Monday

# --- tuning -----------------------------------------------------------------
XP_PER_SESSION_MINUTE = 0.25      # 60 minutes -> 15 XP
SESSION_XP_DAILY_CAP = 40         # no farming a single long night
OUTREACH_WEEKLY_CAP = 1           # one application/outreach counts per week
EVAL_XP = 40                      # recording an eval run for a build
BADGE_XP = 25

# Rank titles are the phase names: passing a gate promotes you.
RANKS: tuple[tuple[int, str], ...] = (
    (0, "Unranked"),
    (1, "Initiate"),
    (2, "Admin"),
    (3, "Integrator"),
    (4, "Analyst"),
    (5, "AI Builder"),
    (6, "Operator"),
)


@dataclass
class Badge:
    key: str
    name: str
    why: str
    earned: bool = False
    detail: str = ""


@dataclass
class Progress:
    xp: int = 0
    level: int = 1
    rank: str = RANKS[0][1]
    gates_passed: tuple[str, ...] = ()
    streak_current: int = 0
    streak_best: int = 0
    last_session_day: str | None = None
    minutes_total: int = 0
    tasks_done: int = 0
    tasks_total: int = 0
    tasks_done_keys: list[str] = field(default_factory=list)
    badges: list[Badge] = field(default_factory=list)
    week: int | None = None
    phase: int | None = None
    on_track: bool = True
    days_behind: int = 0


def _week_of(day: str, start_date: str) -> int:
    d = _dt.date.fromisoformat(day)
    s = _dt.date.fromisoformat(start_date)
    return (d - s).days // 7 + 1


def compute(store, start_date: str | None = None, today: _dt.date | None = None) -> Progress:
    """Derive the whole scoreboard from the database.

    `today` is injectable so tests can simulate any date without touching the clock."""
    today = today or _dt.date.today()
    start_date = start_date or store.get_meta("start_date") or DEFAULT_START_DATE
    p = Progress()

    completed = store.completed_tasks()
    passed = store.passed_gates()
    attempts = store.gate_attempts()

    # --- tasks -------------------------------------------------------------
    task_xp = 0
    for key, rows in completed.items():
        task = R.ALL_TASKS.get(key)
        if not task:
            continue
        p.tasks_done += 1
        p.tasks_done_keys.append(key)
        task_xp += task.xp + (len(rows) - 1) * max(5, task.xp // 3)  # repeat credit, discounted

    # --- sessions ----------------------------------------------------------
    day_minutes: dict[str, int] = {}
    minutes_total = 0
    for row in store.conn.execute("SELECT day, SUM(minutes) AS m FROM sessions GROUP BY day"):
        day_minutes[row["day"]] = int(row["m"] or 0)
        minutes_total += int(row["m"] or 0)
    session_xp = 0
    for day, mins in sorted(day_minutes.items()):
        session_xp += min(int(mins * XP_PER_SESSION_MINUTE), SESSION_XP_DAILY_CAP)
    p.minutes_total = minutes_total

    # --- gates -------------------------------------------------------------
    gate_xp = 0
    first_pass_day: dict[str, str] = {}
    for key, row in passed.items():
        gate = R.GATE_BY_KEY.get(key)
        if not gate:
            continue
        prior_failures = sum(
            1 for a in attempts if a["gate_key"] == key and not a["passed"] and a["attempted_at"] < row["attempted_at"]
        )
        gate_xp += gate.xp_first_try if prior_failures == 0 else gate.xp_retry
        first_pass_day[key] = row["attempted_at"]
    p.gates_passed = tuple(g for g in R.GATE_BY_KEY if g in passed)

    # --- outreach ----------------------------------------------------------
    outreach_xp = 0
    seen_weeks: set[int] = set()
    for row in store.outreach():
        wk = _week_of(row["day"], start_date)
        if wk in seen_weeks:
            continue
        seen_weeks.add(wk)
        if wk >= R.OUTREACH_START_WEEK or len(seen_weeks) <= 2:
            outreach_xp += R.OUTREACH_XP

    # --- evals -------------------------------------------------------------
    eval_rows = store.evals()
    eval_builds = {r["build"] for r in eval_rows}
    eval_xp = EVAL_XP * len(eval_builds)

    p.xp = task_xp + session_xp + gate_xp + outreach_xp + eval_xp

    # --- level and rank ----------------------------------------------------
    # Level is derived from XP thresholds, not raw gate count, so rank always
    # reflects accumulated progress and the level bar never shows a negative gap.
    p.level = _level_from_xp(p.xp)
    p.rank = RANKS[min(p.level, len(RANKS) - 1)][1]

    # --- streaks -----------------------------------------------------------
    # A working day is any day with a logged session or a completed task. The current
    # streak counts back from today and tolerates yesterday: if you last worked yesterday
    # the run is still alive, it just has not been extended yet. Two days ago and it breaks.
    work_days = set(day_minutes) | {r["done_at"] for rows in completed.values() for r in rows}
    if work_days:
        parsed = sorted(_dt.date.fromisoformat(d) for d in work_days)
        p.last_session_day = parsed[-1].isoformat()

        best = run = 1
        for prev, nxt in zip(parsed, parsed[1:]):
            run = run + 1 if (nxt - prev).days == 1 else 1
            best = max(best, run)
        p.streak_best = best

        # Compare dates, not ISO strings: the set holds date objects.
        iso_days = {d.isoformat() for d in parsed}
        last = parsed[-1]
        if (today - last).days <= 1:
            cur, probe = 1, last
            while (probe - _dt.timedelta(days=1)).isoformat() in iso_days:
                cur += 1
                probe -= _dt.timedelta(days=1)
            p.streak_current = cur

    # --- badges ------------------------------------------------------------
    p.badges = _badges(store, completed, passed, first_pass_day, eval_rows, day_minutes)
    for b in p.badges:
        if b.earned:
            p.xp += BADGE_XP

    # --- pacing ------------------------------------------------------------
    start = _dt.date.fromisoformat(start_date)
    elapsed_week = (today - start).days // 7 + 1
    p.week = max(1, min(elapsed_week, 24))
    phase = R.phase_for_week(p.week)
    p.phase = phase.number if phase else None
    expected_gates = sum(len(ph.gates) for ph in R.PHASES if ph.weeks[1] < elapsed_week)
    p.days_behind = max(0, (expected_gates - len(p.gates_passed)) * 7)
    p.on_track = p.days_behind == 0

    return p


def _badges(store, completed, passed, first_pass_day, eval_rows, day_minutes) -> list[Badge]:
    stored = {r["badge_key"]: r for r in store.badges()}
    gates_passed = set(passed)
    tasks_done = set(completed)

    def earned(key: str, ok: bool, detail: str = "") -> Badge:
        row = stored.get(key)
        return Badge(key, BADGE_NAMES.get(key, key), BADGE_WHY.get(key, ""), bool(row or ok),
                     (row["detail"] if row else detail))

    out = [
        earned("first-commit", "org" in tasks_done and "repo" in tasks_done, "Org live and first commit pushed"),
        earned("no-secrets", "w9-crud" in tasks_done, "Week 9 gate requires no secrets in code"),
        earned("ground-truth", "w12-queries" in tasks_done, "SQL matched Salesforce reports record for record"),
        earned("injection-proof", "w19-guardrails" in tasks_done, "Planted prompt injection ignored"),
        earned("ship-it", all(k in tasks_done for k in ("w15-router", "w16-callcrm", "w17-brief")),
               "All three AI builds run end to end on sandbox data"),
        earned("test-set-first", any(r["build"] == "w17-brief" for r in eval_rows),
               "Graded test set written before tuning the brief agent"),
        earned("streak-14", _has_14_streak(store), "Fourteen days in a row with logged work"),
        earned("show-your-work", len(store.notes()) >= 10, "Ten logged notes: blockers included"),
        earned("out-the-door", len(store.outreach()) >= 5, "Five applications or outreach messages sent"),
        earned("two-live", all(g in gates_passed for g in ("gate-ai", "gate-operate")),
               "Two builds live with a case study, video and one number"),
    ]
    return out


def _has_14_streak(store) -> bool:
    days = {r["day"] for r in store.conn.execute("SELECT DISTINCT day FROM sessions")}
    days |= {r["done_at"] for rows in store.completed_tasks().values() for r in rows}
    if not days:
        return False
    ordered = sorted(_dt.date.fromisoformat(d) for d in days)
    run = best = 1
    for prev, nxt in zip(ordered, ordered[1:]):
        run = run + 1 if (nxt - prev).days == 1 else 1
        best = max(best, run)
    return best >= 14


BADGE_NAMES = {
    "first-commit": "First Commit",
    "no-secrets": "No Secrets",
    "ground-truth": "Ground Truth",
    "injection-proof": "Injection Proof",
    "ship-it": "Ship It",
    "test-set-first": "Test Set First",
    "streak-14": "Streak 14",
    "show-your-work": "Show Your Work",
    "out-the-door": "Out The Door",
    "two-live": "Two Live",
}

BADGE_WHY = {
    "first-commit": "Org live and a commit pushed: the week 1 gate.",
    "no-secrets": "Reads and writes from Python with no secrets in the code.",
    "ground-truth": "Your SQL matches the Salesforce reports record for record.",
    "injection-proof": "Prove the agent ignores planted prompt-injection text.",
    "ship-it": "Lead router, call-to-CRM and brief agent all run end to end.",
    "test-set-first": "The graded test set existed before you tuned the prompt.",
    "streak-14": "Fourteen days in a row with logged work.",
    "show-your-work": "Blockers written down, not just wins.",
    "out-the-door": "Five applications or outreach messages actually sent.",
    "two-live": "Two builds live on your site with a case study, video and one number.",
}


def _level_from_xp(xp: int) -> int:
    """Return the highest level whose threshold is <= xp."""
    lvl = 1
    for i in range(2, len(RANK_THRESHOLDS)):
        if xp >= RANK_THRESHOLDS[i]:
            lvl = i
        else:
            break
    return lvl


# Cumulative XP needed to reach each rank, indexed by level (indices 0-1 unused).
# Set at ~90% of minimum task+gate XP per phase so completing a phase always promotes.
# Tied to RANKS so the two cannot drift apart. Each gate is worth roughly 400-600 XP once
# its phase tasks are done, so the curve sits just under that: a rank should land when the
# gate lands, not after extra grinding.
RANK_THRESHOLDS: tuple[int, ...] = (0, 0, 162, 355, 549, 742, 1080)


def _threshold(level: int) -> int:
    """Cumulative XP needed to reach `level`. Levels past the last rank reuse its value."""
    if level <= 1:
        return 0
    return RANK_THRESHOLDS[min(level, len(RANK_THRESHOLDS) - 1)]


def xp_to_next_level(p: Progress) -> int | None:
    """XP still needed for the next rank, or None at max rank."""
    if p.level >= len(RANKS) - 1:
        return None
    return max(0, _threshold(p.level + 1) - p.xp)



def level_bar(p: Progress) -> tuple[int, int]:
    """(xp_into_current_rank, xp_needed_for_next_rank) for a progress bar."""
    if p.level >= len(RANKS) - 1:
        return 0, 0
    floor = _threshold(p.level)
    ceiling = _threshold(p.level + 1)
    need = max(1, ceiling - floor)
    into = max(0, min(p.xp - floor, need))
    return into, need
