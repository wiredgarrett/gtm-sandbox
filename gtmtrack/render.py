"""Render the derived state as text or markdown. Nothing here is editable by hand."""
from __future__ import annotations

import datetime as _dt
import html
import sqlite3

from . import roadmap as R
from .game import BADGE_NAMES, Progress, level_bar


def _bar(filled: int, total: int, width: int = 24) -> str:
    if total <= 0:
        return ""
    n = max(0, min(width, round(filled / total * width)))
    return "[" + "#" * n + "-" * (width - n) + "]"


def _scope(p: Progress) -> tuple[int, int]:
    """Tasks that belong to phases you have reached or passed, not the whole roadmap."""
    reached = p.phase or 1
    total = sum(len(R.tasks_for_phase(n)) for n in range(1, reached + 1))
    done = sum(1 for k in p.tasks_done_keys if R.ALL_TASKS.get(k) and R.ALL_TASKS[k].phase <= reached)
    return done, total


def render_status(store, p: Progress) -> str:
    into, need = level_bar(p)
    lines = [
        f"GTM AI Builder Roadmap  -  week {p.week} of 24",
        "",
        f"  Rank      {p.rank}   (level {p.level})",
        f"  XP        {p.xp}" + (f"   {_bar(into, need)} {into}/{need} to next rank" if need else "   (max rank)"),
        f"  Gates     {len(p.gates_passed)}/6 passed",
        f"  Tasks     {_scope(p)[0]}/{_scope(p)[1]} done in phases reached",
        f"  Minutes   {p.minutes_total} logged",
        f"  Streak    {p.streak_current} day(s), best {p.streak_best}",
    ]
    if p.on_track:
        lines.append("  Pacing    on track")
    else:
        lines.append(f"  Pacing    about {p.days_behind} days of gate time behind. Slipping a week is fine; skipping a gate isn't.")

    earned = [b for b in p.badges if b.earned]
    lines += ["", f"  Badges    {len(earned)}/{len(p.badges)}" + ("  " + ", ".join(BADGE_NAMES.get(b.key, b.key) for b in earned) if earned else "")]

    recent = store.sessions(limit=5)
    if recent:
        lines += ["", "  Recent sessions:"]
        for row in recent:
            wk = f" w{row['week']}" if row["week"] else ""
            lines.append(f"    {row['day']}  {row['minutes']:>3}m{wk}  {row['summary']}")

    notes = store.notes(limit=3)
    if notes:
        lines += ["", "  Recent notes:"]
        for row in notes:
            tag = f" [{row['tag']}]" if row["tag"] else ""
            body = row["body"] if len(row["body"]) <= 90 else row["body"][:87] + "..."
            lines.append(f"    {row['day']}{tag}  {body}")

    return "\n".join(lines)


def render_dashboard(store, p: Progress) -> str:
    """Markdown dashboard for the vault or the repo README."""
    completed = store.completed_tasks()
    passed = store.passed_gates()
    into, need = level_bar(p)
    out = [
        "# GTM AI Builder Roadmap - Progress",
        "",
        f"_Generated { _dt.date.today().isoformat() } by `gtm dashboard`. Do not edit by hand; log with the CLI._",
        "",
        "## Where I am",
        "",
        "| | |",
        "|---|---|",
        f"| Rank | **{p.rank}** (level {p.level}) |",
        f"| XP | {p.xp} ({into}/{need} to next) |",
        f"| Gates passed | {len(p.gates_passed)} of 6 |",
        f"| Tasks done | {_scope(p)[0]} of {_scope(p)[1]} in phases reached ({p.tasks_done} overall) |",
        f"| Minutes logged | {p.minutes_total} |",
        f"| Streak | {p.streak_current} days (best {p.streak_best}) |",
        f"| Roadmap week | {p.week} of 24 |",
        f"| Pacing | {'on track' if p.on_track else str(p.days_behind) + ' days of gate time behind'} |",
        "",
        "## Skill tree",
        "",
    ]

    for phase in R.PHASES:
        gate = phase.gates[0]
        is_passed = gate.key in passed
        lock = "OPEN" if is_passed else ("IN PROGRESS" if any(t.key in completed for t in R.tasks_for_phase(phase.number)) else "LOCKED")
        icon = {"OPEN": "![x]", "IN PROGRESS": "[~]", "LOCKED": "[ ]"}[lock]
        out.append(f"### {icon} Phase {phase.number}: {phase.title}  -  weeks {phase.weeks[0]}-{phase.weeks[1]}")
        out.append("")
        out.append(phase.summary)
        out.append("")
        tasks = R.tasks_for_phase(phase.number)
        done = sum(1 for t in tasks if t.key in completed)
        out.append(f"Tasks {done}/{len(tasks)}  {_bar(done, len(tasks), 20)}")
        out.append("")
        out.append("| | Task | Week | XP |")
        out.append("|---|---|---|---|")
        for t in tasks:
            mark = "x" if t.key in completed else " "
            week = f"w{t.week}" if t.week else "-"
            out.append(f"| {mark} | `{t.key}` {t.title} | {week} | {t.xp} |")
        out.append("")
        attempts = store.gate_attempts(gate.key)
        if is_passed:
            row = passed[gate.key]
            gate_line = f"**Gate passed** {row['attempted_at']}" + (f" after {len(attempts)-1} failed attempt(s)" if len(attempts) > 1 else "")
        elif attempts:
            gate_line = f"Gate not passed. Last attempt {attempts[-1]['attempted_at']} failed."
        else:
            missing = [k for k in gate.tasks if k not in completed]
            gate_line = "Gate not attempted." + (f" Blocked by: {', '.join(f'`{m}`' for m in missing)}" if missing else " Ready to take.")
        out.append(f"> {gate_line}")
        out.append(f">")
        out.append(f"> {gate.title}")
        out.append("")

    out += ["## Badges", "", "| | Badge | How you earn it |", "|---|---|---|"]
    from .game import BADGE_WHY
    for b in p.badges:
        mark = "x" if b.earned else " "
        when = f" ({b.detail})" if b.earned and b.detail else ""
        out.append(f"| {mark} | **{BADGE_NAMES.get(b.key, b.key)}** | {BADGE_WHY.get(b.key,'')}{when} |")
    out += ["", "## Sessions", "", "| Date | Min | Week | What I did |", "|---|---|---|---|"]
    for row in store.conn.execute("SELECT * FROM sessions ORDER BY day DESC LIMIT 40"):
        wk = f"w{row['week']}" if row["week"] else ""
        out.append(f"| {row['day']} | {row['minutes']} | {wk} | {row['summary'].replace('|','/')} |")

    evals = store.evals()
    if evals:
        out += ["", "## Eval runs", "", "| Date | Build | Score | Threshold | Result |", "|---|---|---|---|---|"]
        for row in evals:
            result = "pass" if row["passed"] else "fail"
            out.append(f"| {row['day']} | `{row['build']}` | {row['score']}% | {row['threshold']}% | {result} |")

    outreach = store.outreach()
    if outreach:
        out += ["", f"## Applications and outreach ({len(outreach)} logged)", ""]
        for row in outreach:
            out.append(f"- {row['day']} - {row['kind']}" + (f": {row['target']}" if row["target"] else ""))

    return "\n".join(out) + "\n"


def render_html(store, p: Progress) -> str:
    """A single self-contained HTML file. No build step, no CDN."""
    completed = store.completed_tasks()
    passed = store.passed_gates()
    into, need = level_bar(p)
    pct = int(into / need * 100) if need else 100

    cards = []
    for phase in R.PHASES:
        gate = phase.gates[0]
        tasks = R.tasks_for_phase(phase.number)
        done = sum(1 for t in tasks if t.key in completed)
        state = "passed" if gate.key in passed else ("active" if done else "locked")
        cards.append(f"""
      <div class="card {state}">
        <div class="phase-num">Phase {phase.number}</div>
        <h3>{html.escape(phase.title)}</h3>
        <div class="weeks">Weeks {phase.weeks[0]}-{phase.weeks[1]}</div>
        <p>{html.escape(phase.summary)}</p>
        <div class="bar"><span style="width:{int(done/len(tasks)*100) if tasks else 0}%"></span></div>
        <div class="meta">{done}/{len(tasks)} tasks &middot; gate {state}</div>
      </div>""")

    badge_html = "".join(
        f'<div class="badge {"earned" if b.earned else ""}"><strong>{html.escape(BADGE_NAMES.get(b.key,b.key))}</strong>'
        f'<span>{html.escape(b.detail) if b.earned and b.detail else html.escape(_short_why(b.key))}</span></div>'
        for b in p.badges)

    rows = "".join(
        f"<tr><td>{r['day']}</td><td>{r['minutes']}</td><td>w{r['week'] or '-'}</td>"
        f"<td>{html.escape(r['summary'])}</td></tr>"
        for r in store.conn.execute("SELECT * FROM sessions ORDER BY day DESC LIMIT 25"))

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>GTM AI Builder Roadmap</title>
<style>
:root{{--bg:#0f1115;--fg:#e6e6e6;--dim:#9aa4b2;--line:#242a33;--ok:#3fb950;--warn:#d29922;--accent:#58a6ff}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
.wrap{{max-width:960px;margin:0 auto;padding:32px 20px 64px}}
h1{{font-size:22px;margin:0 0 4px}}
.sub{{color:var(--dim);margin-bottom:28px}}
.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:28px}}
.stat{{background:#151a21;border:1px solid var(--line);border-radius:10px;padding:14px}}
.stat .k{{color:var(--dim);font-size:12px;text-transform:uppercase;letter-spacing:.06em}}
.stat .v{{font-size:22px;font-weight:600;margin-top:4px}}
.xpbar{{height:8px;background:#20262f;border-radius:99px;overflow:hidden;margin-top:10px}}
.xpbar span{{display:block;height:100%;background:var(--accent)}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;margin-bottom:32px}}
.card{{background:#151a21;border:1px solid var(--line);border-radius:12px;padding:16px}}
.card.passed{{border-color:var(--ok)}}
.card.active{{border-color:var(--accent)}}
.card.locked{{opacity:.55}}
.phase-num{{color:var(--dim);font-size:12px;letter-spacing:.06em;text-transform:uppercase}}
.card h3{{margin:4px 0 2px;font-size:17px}}
.weeks{{color:var(--dim);font-size:13px;margin-bottom:8px}}
.card p{{color:var(--dim);font-size:13px;margin:0 0 12px}}
.bar{{height:6px;background:#20262f;border-radius:99px;overflow:hidden}}
.bar span{{display:block;height:100%;background:var(--ok)}}
.meta{{color:var(--dim);font-size:12px;margin-top:8px}}
h2{{font-size:15px;text-transform:uppercase;letter-spacing:.06em;color:var(--dim);margin:32px 0 12px}}
.badges{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px}}
.badge{{background:#151a21;border:1px solid var(--line);border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:4px}}
.badge.earned{{border-color:var(--warn)}}
.badge span{{color:var(--dim);font-size:12px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line)}}
th{{color:var(--dim);font-weight:500;text-transform:uppercase;font-size:11px;letter-spacing:.06em}}
footer{{color:var(--dim);font-size:12px;margin-top:40px}}
</style></head><body><div class="wrap">
<h1>GTM AI Builder Roadmap</h1>
<div class="sub">Week {p.week} of 24 &middot; generated {_dt.datetime.now().strftime('%Y-%m-%d %H:%M')}</div>

<div class="stats">
  <div class="stat"><div class="k">Rank</div><div class="v">{html.escape(p.rank)}</div>
    <div class="xpbar"><span style="width:{pct}%"></span></div></div>
  <div class="stat"><div class="k">XP</div><div class="v">{p.xp}</div><div class="meta">{into}/{need} to next rank</div></div>
  <div class="stat"><div class="k">Gates</div><div class="v">{len(p.gates_passed)}/6</div></div>
  <div class="stat"><div class="k">Tasks</div><div class="v">{p.tasks_done}/{p.tasks_total}</div></div>
  <div class="stat"><div class="k">Minutes</div><div class="v">{p.minutes_total}</div></div>
  <div class="stat"><div class="k">Streak</div><div class="v">{p.streak_current}d</div><div class="meta">best {p.streak_best}</div></div>
</div>

<h2>Skill tree</h2>
<div class="grid">{''.join(cards)}</div>

<h2>Badges</h2>
<div class="badges">{badge_html}</div>

<h2>Recent sessions</h2>
<table><thead><tr><th>Date</th><th>Min</th><th>Week</th><th>What I did</th></tr></thead><tbody>{rows or '<tr><td colspan=4>No sessions logged yet.</td></tr>'}</tbody></table>

<footer>Generated by <code>gtm dashboard --html</code>. Log work with the CLI; this file is derived and never hand-edited.</footer>
</div></body></html>
"""


def _short_why(key: str) -> str:
    from .game import BADGE_WHY
    return BADGE_WHY.get(key, "")
