"""`gtm` - log work, check gates, see where you are.

Logging is meant to take five seconds at the end of a session:

    gtm done w15-router            # mark a task complete (60 min by default)
    gtm done w12-queries -m 90     # with minutes
    gtm log -m 45 "SOQL joins" w7-auth w8-synthetic   # a session covering tasks
    gtm gate gate-code --fail "joins still shaky"      # record a failed attempt
    gtm gate gate-code --pass --score 92               # pass it, with an eval score
    gtm note "Bulk API batch too large, retrying at 200" --tag blocker
    gtm applied stripe             # one application or outreach message
    gtm eval w17-brief --score 84 --cases 25           # boss-fight HP

Everything else (XP, rank, streaks, badges) is derived. There is no command to add XP.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import sys

from . import roadmap as R
from .game import BADGE_NAMES, compute, level_bar, xp_to_next_level
from .render import render_dashboard, render_status
from .store import Store, iso

DEFAULT_DB = "~/workspace/gtm-sandbox/tracker.db"


def _resolve_task(token: str) -> str:
    """Accept an exact key, a unique prefix, or a week number like w12."""
    if token in R.ALL_TASKS:
        return token
    matches = [k for k in R.ALL_TASKS if k.startswith(token)]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        # allow "12" as shorthand for the week-12 task
        weeky = [k for k, t in R.ALL_TASKS.items() if t.week and f"w{t.week}" == token.lower()]
        if len(weeky) == 1:
            return weeky[0]
        raise SystemExit(f"unknown task {token!r}. Try `gtm tasks`.")
    raise SystemExit("ambiguous " + token + ": " + ", ".join(sorted(matches)))


def _day(args) -> str:
    if getattr(args, "day", None):
        return _dt.date.fromisoformat(args.day).isoformat()
    return iso()


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="gtm", description="Track the GTM AI Builder roadmap.")
    ap.add_argument("--db", default=DEFAULT_DB, help=f"sqlite path (default {DEFAULT_DB})")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_day(sp):
        sp.add_argument("--day", help="ISO date, defaults to today")

    sp = sub.add_parser("status", aliases=["st"], help="where you are right now")
    sp.add_argument("--json", action="store_true")

    sp = sub.add_parser("next", help="what to do next, and what blocks the current gate")
    sp = sub.add_parser("tasks", help="list tasks with status")
    sp.add_argument("--phase", type=int)
    sp.add_argument("--open", action="store_true", help="only incomplete")

    sp = sub.add_parser("done", help="mark a task complete")
    sp.add_argument("task")
    sp.add_argument("-m", "--minutes", type=int, default=0)
    sp.add_argument("-n", "--note", default="")
    add_day(sp)

    sp = sub.add_parser("undo", help="remove today's completion for a task")
    sp.add_argument("task")
    add_day(sp)

    sp = sub.add_parser("log", help="log a work session, optionally against tasks")
    sp.add_argument("-m", "--minutes", type=int, required=True)
    sp.add_argument("summary", nargs="?", default="")
    sp.add_argument("tasks", nargs="*", help="task keys worked on in this session")
    add_day(sp)

    sp = sub.add_parser("gate", help="record a gate attempt")
    sp.add_argument("gate")
    grp = sp.add_mutually_exclusive_group(required=True)
    grp.add_argument("--pass", dest="passed", action="store_true")
    grp.add_argument("--fail", dest="failed", action="store_true")
    sp.add_argument("--score", type=float)
    sp.add_argument("--threshold", type=float, default=90.0)
    sp.add_argument("-e", "--evidence", default="", help="link or path proving it")
    sp.add_argument("-n", "--note", default="")
    add_day(sp)

    sp = sub.add_parser("gates", help="gate status and attempt history")

    sp = sub.add_parser("note", help="log a note (blockers count)")
    sp.add_argument("body", nargs="+")
    sp.add_argument("--tag", default="")
    add_day(sp)

    sp = sub.add_parser("applied", aliases=["outreach"], help="log an application or outreach message")
    sp.add_argument("target", nargs="?", default="")
    sp.add_argument("--kind", default="application", choices=("application", "outreach"))
    add_day(sp)

    sp = sub.add_parser("eval", help="record an eval run for a build")
    sp.add_argument("build")
    sp.add_argument("--score", type=float, required=True)
    sp.add_argument("--cases", type=int, default=0)
    sp.add_argument("--threshold", type=float, default=90.0)
    sp.add_argument("-n", "--note", default="")
    add_day(sp)

    sp = sub.add_parser("badges", help="badge list with how to earn each one")

    sp = sub.add_parser("sync", help="reconcile the task list after editing roadmap.py, then write Obsidian notes")
    sp.add_argument("--vault", default="", help="Obsidian vault folder for generated notes")
    sp.add_argument("-q", "--quiet", action="store_true", help="summarise instead of listing every file")

    sp = sub.add_parser("dashboard", help="write the dashboard markdown/HTML")
    sp.add_argument("--out", required=True)
    sp.add_argument("--html", action="store_true")

    return ap


def cmd_status(store: Store, args) -> int:
    p = compute(store)
    if getattr(args, "json", False):
        import json
        print(json.dumps({
            "xp": p.xp, "level": p.level, "rank": p.rank,
            "gates_passed": list(p.gates_passed),
            "streak_current": p.streak_current, "streak_best": p.streak_best,
            "minutes_total": p.minutes_total, "week": p.week, "on_track": p.on_track,
            "tasks_done": p.tasks_done, "tasks_total": p.tasks_total,
        }, indent=2))
        return 0
    print(render_status(store, p))
    return 0


def cmd_next(store: Store, args) -> int:
    p = compute(store)
    completed = store.completed_tasks()
    passed = set(p.gates_passed)

    # current phase = first phase whose gate is not yet passed
    current = None
    for phase in R.PHASES:
        if any(g.key not in passed for g in phase.gates):
            current = phase
            break
    if current is None:
        print("All gates passed. The roadmap is done; the portfolio is the work now.")
        return 0

    gate = next(g for g in current.gates if g.key not in passed)
    print(f"Phase {current.number}: {current.title}  (weeks {current.weeks[0]}-{current.weeks[1]})")
    print(f"  {current.summary}\n")
    print("Open tasks:")
    open_tasks = [t for t in R.tasks_for_phase(current.number) if t.key not in completed]
    if not open_tasks:
        print("  none - go take the gate")
    for t in open_tasks:
        marker = "!" if t.key in gate.tasks else " "
        week = f"w{t.week}" if t.week else "any"
        print(f"  [{marker}] {t.key:<18} {week:<5} {t.title}")
    if gate.tasks:
        missing = [k for k in gate.tasks if k not in completed]
        if missing:
            print(f"\nGate {gate.key} is blocked by: " + ", ".join(missing))
    else:
        print(f"\nGate ready: {gate.title}")
    if p.days_behind:
        print(f"\nBehind by about {p.days_behind} days of gate time. Slipping a week is fine; skipping a gate isn't.")
    return 0


def cmd_tasks(store: Store, args) -> int:
    completed = store.completed_tasks()
    phase_filter = getattr(args, "phase", None)
    only_open = getattr(args, "open", False)
    for phase in R.PHASES:
        if phase_filter and phase.number != phase_filter:
            continue
        rows = [t for t in R.tasks_for_phase(phase.number) if not (only_open and t.key in completed)]
        if not rows:
            continue
        print(f"\nPhase {phase.number}: {phase.title}")
        for t in rows:
            mark = "x" if t.key in completed else " "
            week = f"w{t.week}" if t.week else "  -"
            extra = f" (x{len(completed[t.key])})" if len(completed.get(t.key, [])) > 1 else ""
            print(f"  [{mark}] {week:<5} {t.key:<18} {t.xp:>3}xp  {t.title}{extra}")
    return 0


def cmd_done(store: Store, args) -> int:
    key = _resolve_task(args.task)
    day = _day(args)
    if not store.complete_task(key, day, args.minutes, args.note):
        print(f"{key} already logged for {day}. Use `gtm undo` first if you meant to change it.")
        return 1
    task = R.ALL_TASKS[key]
    print(f"done: {key} ({task.xp}xp) on {day}" + (f", {args.minutes} min" if args.minutes else ""))
    _maybe_gate_hint(store, key)
    return 0


def _maybe_gate_hint(store: Store, task_key: str) -> None:
    completed = store.completed_tasks()
    for gate in R.GATE_BY_KEY.values():
        if task_key not in gate.tasks:
            continue
        missing = [k for k in gate.tasks if k not in completed]
        if not missing and gate.key not in store.passed_gates():
            print(f"  -> gate {gate.key} is unblocked: {gate.title}")
            print(f"     record it with: gtm gate {gate.key} --pass -e <link>")


def cmd_undo(store: Store, args) -> int:
    key = _resolve_task(args.task)
    n = store.uncomplete_task(key, _day(args))
    print(f"removed {n} completion(s) for {key}")
    return 0 if n else 1


def cmd_log(store: Store, args) -> int:
    day = _day(args)
    keys = tuple(_resolve_task(t) for t in args.tasks)
    per = {}
    if keys and args.minutes:
        share = max(0, args.minutes // len(keys))
        per = {k: share for k in keys}

    week = _week_for_day(store, day)
    # Prefer the phase implied by the tasks you actually worked on; fall back to the calendar.
    phases = {R.ALL_TASKS[k].phase for k in keys if R.ALL_TASKS.get(k)}
    phase = max(phases) if phases else (R.phase_for_week(week).number if R.phase_for_week(week) else None)

    sid = store.add_session(day, args.minutes, args.summary, week if week > 0 else None, phase, keys, per)
    print(f"session #{sid}: {args.minutes} min on {day}" + (f" - {args.summary}" if args.summary else ""))
    if week <= 0:
        print("  note: this date is before the roadmap start. Set it with: gtm --db ... (start_date meta)")
        store.set_meta("start_date", day)
        print(f"  start_date moved to {day} so week numbering lines up.")
    return 0


def _week_for_day(store: Store, day: str) -> int:
    """Roadmap week for a date. Negative before the start date means 'before week 1'."""
    start = _dt.date.fromisoformat(store.get_meta("start_date"))
    return (_dt.date.fromisoformat(day) - start).days // 7 + 1


def cmd_gate(store: Store, args) -> int:
    key = args.gate
    gate = R.GATE_BY_KEY.get(key)
    if not gate:
        raise SystemExit("unknown gate " + key + ". Try `gtm gates`.")
    completed = store.completed_tasks()
    missing = [k for k in gate.tasks if k not in completed]
    if args.passed and missing:
        print(f"refusing to record a pass: {', '.join(missing)} still open.")
        print("The roadmap's rule is that skipping a gate isn't allowed. Log them first, or --fail it.")
        return 1
    store.add_gate_attempt(key, args.passed, _day(args), args.score, args.threshold, args.evidence, args.note)
    if args.passed:
        print(f"gate {key} PASSED on {_day(args)} (+{gate.xp_first_try if not _had_failure(store,key,_day(args)) else gate.xp_retry}xp)")
        nxt = [ph for ph in R.PHASES if ph.number == gate.phase + 1]
        if nxt:
            print(f"  promoted to {nxt[0].title}. Next: gtm next")
    else:
        print(f"gate {key} recorded as failed on {_day(args)}. That's the learning record, not a loss.")
    return 0


def _had_failure(store: Store, gate_key: str, day: str) -> bool:
    return any(a["gate_key"] == gate_key and not a["passed"] for a in store.gate_attempts(gate_key))


def cmd_gates(store: Store, args) -> int:
    passed = store.passed_gates()
    for phase in R.PHASES:
        print(f"\nPhase {phase.number}: {phase.title}")
        for gate in phase.gates:
            attempts = store.gate_attempts(gate.key)
            if gate.key in passed:
                row = passed[gate.key]
                state = f"PASSED {row['attempted_at']}" + (f" ({len(attempts)-1} prior attempt(s))" if len(attempts) > 1 else "")
            elif attempts:
                state = f"failed last on {attempts[-1]['attempted_at']}"
            else:
                state = "not attempted"
            print(f"  [{'x' if gate.key in passed else ' '}] {gate.key:<14} {state}")
            print(f"      {gate.title}")
    return 0


def cmd_note(store: Store, args) -> int:
    store.add_note(" ".join(args.body), _day(args), args.tag)
    print("noted.")
    return 0


def cmd_applied(store: Store, args) -> int:
    store.add_outreach(args.kind, args.target, _day(args))
    n = len(store.outreach())
    print(f"logged {args.kind} #{n}" + (f": {args.target}" if args.target else "") + f" (+{R.OUTREACH_XP}xp this week)")
    return 0


def cmd_eval(store: Store, args) -> int:
    store.add_eval(args.build, args.score, args.cases, args.threshold, args.note, _day(args))
    state = "PASS" if args.score >= args.threshold else "below threshold"
    print(f"eval {args.build}: {args.score}% ({state}, threshold {args.threshold}%) (+40xp for this build)")
    return 0


def cmd_badges(store: Store, args) -> int:
    p = compute(store)
    from .game import BADGE_WHY
    for b in p.badges:
        mark = "x" if b.earned else " "
        print(f"  [{mark}] {BADGE_NAMES.get(b.key, b.key):<16} {BADGE_WHY.get(b.key,'')}")
        if b.earned and b.detail:
            print(f"       earned {b.detail}")
    return 0


def cmd_sync(store: Store, args) -> int:
    from .obsidian import write_notes
    p = compute(store)
    quiet = getattr(args, "quiet", False)
    print(f"synced: {p.tasks_done} tasks done, {len(p.gates_passed)} gates passed, {p.xp}xp")
    if args.vault:
        paths = write_notes(store, args.vault)
        if quiet:
            print(f"  wrote {len(paths)} notes into {args.vault}/GTM Roadmap")
        else:
            for path in paths:
                print("  wrote", path)
    else:
        print("  pass --vault <folder> to also write Obsidian notes")
    return 0


def cmd_dashboard(store: Store, args) -> int:
    from .render import render_html
    p = compute(store)
    text = render_html(store, p) if args.html else render_dashboard(store, p)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(text)
    print("wrote", args.out)
    return 0


HANDLERS = {
    "status": cmd_status, "st": cmd_status,
    "next": cmd_next,
    "tasks": cmd_tasks,
    "done": cmd_done,
    "undo": cmd_undo,
    "log": cmd_log,
    "gate": cmd_gate,
    "gates": cmd_gates,
    "note": cmd_note,
    "applied": cmd_applied, "outreach": cmd_applied,
    "eval": cmd_eval,
    "badges": cmd_badges,
    "sync": cmd_sync,
    "dashboard": cmd_dashboard,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = Store(args.db)
    return HANDLERS[args.cmd](store, args)


if __name__ == "__main__":
    sys.exit(main())
