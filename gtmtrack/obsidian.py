"""Write Obsidian notes from the tracker database.

Produces ONE file per sync: a self-contained roadmap page with all phases, tasks,
progress and next steps. No Dataview, no subdirectories, no plugins needed.
Re-run `gtm sync --vault <folder>` whenever you want it fresh.
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

from . import roadmap as R
from .game import BADGE_NAMES, compute, level_bar
from .render import _scope

FOLDER = "GTM Roadmap"


def write_notes(store, vault: str | Path) -> list[Path]:
    """Write a single consolidated Obsidian note. Returns [path]."""
    vault = Path(vault).expanduser()
    root = vault / FOLDER
    root.mkdir(parents=True, exist_ok=True)

    p = compute(store)
    completed = store.completed_tasks()
    passed = store.passed_gates()
    into, need = level_bar(p)

    lines: list[str] = []

    # --- frontmatter -------------------------------------------------------
    lines += [
        "---",
        f"gtm_rank: \"{p.rank}\"",
        f"gtm_level: {p.level}",
        f"gtm_xp: {p.xp}",
        f"gtm_gates_passed: {len(p.gates_passed)}",
        f"gtm_week: {p.week}",
        f"generated: {_dt.datetime.now().isoformat(timespec='seconds')}",
        "---",
        "",
    ]

    # --- header ------------------------------------------------------------
    lines += [
        "# GTM AI Builder Roadmap",
        "",
        "> **Do not edit by hand.** Log work with `gtm done`, `gtm log`, then re-sync.",
        "",
    ]

    # --- status bar --------------------------------------------------------
    scope_done, scope_total = _scope(p)
    lines += [
        "## Status",
        "",
        f"| | |",
        f"|---|---|",
        f"| **Rank** | {p.rank} (level {p.level}) |",
        f"| **XP** | {p.xp} ({into}/{need} to next rank) |",
        f"| **Gates** | {len(p.gates_passed)} of 6 passed |",
        f"| **Tasks** | {scope_done}/{scope_total} in phases reached |",
        f"| **Week** | {p.week} of 24 |",
        f"| **Streak** | {p.streak_current} days (best {p.streak_best}) |",
        f"| **Pacing** | {'on track' if p.on_track else str(p.days_behind) + ' days behind'} |",
        "",
    ]

    # --- next up callout ---------------------------------------------------
    current_phase_num = min(p.level, len(R.PHASES))
    current_tasks = [t for t in R.ALL_TASKS.values() if t.phase == current_phase_num and t.key not in completed]
    if current_tasks:
        lines += [
            "## 🎯 Do These Next",
            "",
        ]
        for i, t in enumerate(sorted(current_tasks, key=lambda x: (x.week, x.key)), 1):
            ev = f" — *{t.evidence}*" if t.evidence else ""
            lines.append(f"{i}. **{t.title}** (w{t.week}, {t.xp}xp){ev}")
        lines.append("")

    # --- all phases --------------------------------------------------------
    lines += ["## Full Roadmap", ""]

    for phase in R.PHASES:
        gate = phase.gates[0] if phase.gates else None
        tasks = sorted(R.tasks_for_phase(phase.number), key=lambda x: (x.week, x.key))
        done_count = sum(1 for t in tasks if t.key in completed)
        total = len(tasks)

        # Phase heading with progress
        status_icon = "✅" if gate and gate.key in passed else ("🔵" if done_count > 0 else "⬜")
        lines += [
            f"### {status_icon} Phase {phase.number}: {phase.title}",
            "",
            f"*Weeks {phase.weeks[0]}–{phase.weeks[1]} · {done_count}/{total} tasks*",
            "",
            phase.summary,
            "",
        ]

        # Gate info
        if gate:
            if gate.key in passed:
                row = passed[gate.key]
                lines.append(f"> **Gate PASSED** ({row['attempted_at']})")
            else:
                missing = [k for k in gate.tasks if k not in completed]
                block_str = ", ".join(f"`{m}`" for m in missing) if missing else "ready to take"
                lines.append(f"> **Gate:** {gate.title}")
                lines.append(f"> Blocked by: {block_str}" if missing else "> Ready to attempt.")
            lines.append("")

        # Task checklist
        for t in tasks:
            mark = "x" if t.key in completed else " "
            ev = f" — *{t.evidence}*" if t.evidence else ""
            lines.append(f"- [{mark}] **`{t.key}`** (w{t.week}, {t.xp}xp) {t.title}{ev}")

        lines.append("")

    # --- badges ------------------------------------------------------------
    earned_count = sum(1 for b in p.badges if b.earned)
    lines += [
        "## Badges",
        "",
        f"*{earned_count}/10 earned*",
        "",
    ]
    for b in p.badges:
        mark = "x" if b.earned else " "
        why = b.detail or _why(b.key)
        lines.append(f"- [{mark}] **{BADGE_NAMES.get(b.key, b.key)}** — {why}")
    lines.append("")

    # --- recent sessions ---------------------------------------------------
    sess_rows = list(store.conn.execute("SELECT day, minutes, summary FROM sessions ORDER BY day DESC LIMIT 10"))
    if sess_rows:
        lines += ["## Recent Sessions", "", "| Date | Min | Summary |", "|---|---|---|"]
        for row in sess_rows:
            lines.append(f"| {row['day']} | {row['minutes']} | {row['summary'] or '—'} |")
        lines.append("")

    # --- write single file -------------------------------------------------
    out_path = root / "Roadmap.md"
    _write(out_path, "\n".join(lines) + "\n")

    # Clean up old multi-file structure if it exists
    for subdir in ("Phases", "Tasks", "Sessions", "Notes"):
        d = root / subdir
        if d.exists():
            import shutil
            shutil.rmtree(d)
    for old_file in ("Dashboard.md", "Badges.md"):
        f = root / old_file
        if f.exists():
            f.unlink()

    return [out_path]


def _why(key: str) -> str:
    from .game import BADGE_WHY
    return BADGE_WHY.get(key, "")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
