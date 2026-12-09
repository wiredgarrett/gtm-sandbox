"""Interactive GTM dashboard server.

Serves the SPA at / and provides a JSON API for checking off tasks,
logging sessions, and fetching current state. All mutations go through
the gtmtrack store so they persist and stay in sync with Obsidian.

Also exposes /api/context — a compact text blob designed to be pasted
into an LLM system prompt or knowledge base so you can chat about your
progress naturally.
"""
import datetime
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, jsonify, request, send_from_directory
from gtmtrack import roadmap as R
from gtmtrack.store import Store
from gtmtrack.game import compute, level_bar, BADGE_NAMES
from gtmtrack.render import _scope

app = Flask(__name__, static_folder=".")

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tracker.db")


def get_store():
    return Store(DB_PATH)


@app.route("/")
def index():
    return send_from_directory(".", "index.html")


@app.route("/api/state")
def api_state():
    """Return full dashboard state as JSON."""
    store = get_store()
    p = compute(store)
    completed = store.completed_tasks()
    passed = store.passed_gates()
    into, need = level_bar(p)
    scope_done, scope_total = _scope(p)

    phases = []
    for phase in R.PHASES:
        tasks = sorted(R.tasks_for_phase(phase.number), key=lambda x: (x.week, x.key))
        gate = phase.gates[0] if phase.gates else None
        
        task_list = []
        for t in tasks:
            rows = completed.get(t.key, [])
            task_list.append({
                "key": t.key,
                "title": t.title,
                "week": t.week,
                "xp": t.xp,
                "evidence": t.evidence or "",
                "done": bool(rows),
                "done_at": rows[-1]["done_at"] if rows else None,
            })
        
        gate_info = None
        if gate:
            missing = [k for k in gate.tasks if k not in completed]
            gate_info = {
                "key": gate.key,
                "title": gate.title,
                "passed": gate.key in passed,
                "blocked_by": missing,
            }
        
        phases.append({
            "number": phase.number,
            "title": phase.title,
            "summary": phase.summary,
            "weeks": list(phase.weeks),
            "tasks": task_list,
            "gate": gate_info,
        })

    badges = [{"key": b.key, "name": BADGE_NAMES.get(b.key, b.key), 
               "why": b.detail or "", "earned": b.earned} for b in p.badges]

    return jsonify({
        "rank": p.rank,
        "level": p.level,
        "xp": p.xp,
        "xp_into": into,
        "xp_need": need,
        "gates_passed": len(p.gates_passed),
        "gates_total": 6,
        "tasks_done": scope_done,
        "tasks_total": scope_total,
        "week": p.week,
        "streak_current": p.streak_current,
        "streak_best": p.streak_best,
        "on_track": p.on_track,
        "days_behind": p.days_behind,
        "phases": phases,
        "badges": badges,
    })


@app.route("/api/context")
def api_context():
    """Return a compact text summary for LLM consumption.
    
    Designed to be used as:
      - A knowledge base document in Open WebUI
      - Pasted into a system prompt
      - Fetched by an automation/tool
    
    Usage: curl http://192.168.1.170:8080/api/context
    """
    store = get_store()
    p = compute(store)
    completed = store.completed_tasks()
    passed = store.passed_gates()
    into, need = level_bar(p)
    scope_done, scope_total = _scope(p)

    lines = [
        "# GTM AI Builder Roadmap — Current Status",
        "",
        f"Rank: {p.rank} (level {p.level}) | XP: {p.xp} ({into}/{need} to next)",
        f"Gates passed: {len(p.gates_passed)}/6 | Tasks done: {scope_done}/{scope_total}",
        f"Week: {p.week}/24 | Streak: {p.streak_current}d (best {p.streak_best})",
        f"Pacing: {'on track' if p.on_track else str(p.days_behind) + ' days behind'}",
        "",
    ]

    # Next up tasks
    current_phase_num = min(p.level, len(R.PHASES))
    next_tasks = [t for t in R.ALL_TASKS.values() 
                  if t.phase == current_phase_num and t.key not in completed]
    if next_tasks:
        lines.append("## Do These Next")
        for i, t in enumerate(sorted(next_tasks, key=lambda x: (x.week, x.key)), 1):
            ev = f" — {t.evidence}" if t.evidence else ""
            lines.append(f"{i}. [ ] {t.title} (w{t.week}, {t.xp}xp){ev}")
        lines.append("")

    # All phases with status
    lines.append("## Full Roadmap")
    for phase in R.PHASES:
        tasks = sorted(R.tasks_for_phase(phase.number), key=lambda x: (x.week, x.key))
        done_count = sum(1 for t in tasks if t.key in completed)
        gate = phase.gates[0] if phase.gates else None
        
        status = "✅" if gate and gate.key in passed else ("🔵" if done_count > 0 else "⬜")
        lines.append(f"\n### {status} Phase {phase.number}: {phase.title} ({done_count}/{len(tasks)})")
        lines.append(f"Weeks {phase.weeks[0]}–{phase.weeks[1]} · {phase.summary}")
        
        if gate:
            if gate.key in passed:
                lines.append(f"Gate: PASSED — {gate.title}")
            else:
                missing = [k for k in gate.tasks if k not in completed]
                lines.append(f"Gate: {gate.title} | Blocked by: {', '.join(missing) or 'ready'}")
        
        for t in tasks:
            mark = "x" if t.key in completed else " "
            ev = f" — {t.evidence}" if t.evidence else ""
            lines.append(f"- [{mark}] `{t.key}` (w{t.week}, {t.xp}xp) {t.title}{ev}")

    # Recent sessions
    sess_rows = list(store.conn.execute("SELECT day, minutes, summary FROM sessions ORDER BY day DESC LIMIT 5"))
    if sess_rows:
        lines.append("\n## Recent Sessions")
        for row in sess_rows:
            lines.append(f"- {row['day']}: {row['minutes']}min — {row['summary'] or '—'}")

    return app.response_class("\n".join(lines), mimetype="text/plain")



@app.route("/api/chat-context")
def api_chat_context():
    """Serve the full chat context document with live status injected.
    
    This is designed to be used as a knowledge base document or system prompt
    in Open WebUI (or any LLM interface). It includes:
      - Instructions for how the AI should help Garrett
      - Live current status (rank, XP, next tasks)  
      - Complete roadmap with all phases and gates
      - API endpoints for tool use
    
    Usage: curl http://192.168.1.170:8080/api/chat-context
    """
    store = get_store()
    p = compute(store)
    completed = store.completed_tasks()
    passed = store.passed_gates()
    into, need = level_bar(p)
    scope_done, scope_total = _scope(p)

    # Build status block
    status_lines = [
        f"Rank: {p.rank} (level {p.level})",
        f"XP: {p.xp} ({into}/{need} to next rank)",
        f"Gates passed: {len(p.gates_passed)}/6",
        f"Tasks done: {scope_done}/{scope_total} in phases reached",
        f"Week: {p.week}/24 | Streak: {p.streak_current}d (best {p.streak_best})",
        f"Pacing: {'on track' if p.on_track else str(p.days_behind) + ' days behind'}",
    ]
    status_block = "\n".join(status_lines)

    # Build next tasks block
    current_phase_num = min(p.level, len(R.PHASES))
    next_tasks_list = [t for t in R.ALL_TASKS.values() 
                       if t.phase == current_phase_num and t.key not in completed]
    sorted_next = sorted(next_tasks_list, key=lambda x: (x.week, x.key))[:8]
    
    if sorted_next:
        next_lines = []
        for i, t in enumerate(sorted_next, 1):
            ev = f" — *{t.evidence}*" if t.evidence else ""
            next_lines.append(f"{i}. **{t.title}** (w{t.week}, {t.xp}xp){ev}")
        next_tasks = "\n".join(next_lines)
    else:
        next_tasks = "All tasks in current phase are complete! Move to the next gate."

    # Read template and inject
    template_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat-context.md")
    with open(template_path, 'r') as f:
        template = f.read()
    
    result = template.replace("{{STATUS_BLOCK}}", status_block)
    result = result.replace("{{NEXT_TASKS}}", next_tasks)
    
    return app.response_class(result, mimetype="text/markdown")


@app.route("/api/done", methods=["POST"])
def api_done():
    """Mark a task as done."""
    data = request.get_json(force=True)
    key = data.get("key")
    if not key:
        return jsonify({"error": "missing 'key'"}), 400
    
    task = R.ALL_TASKS.get(key)
    if not task:
        return jsonify({"error": f"unknown task '{key}'"}), 404
    
    today = datetime.date.today().isoformat()
    store = get_store()
    try:
        result = store.complete_task(key, today)
        if not result:
            return jsonify({"ok": False, "msg": "already completed today"}), 200
        return jsonify({"ok": True, "key": key})
    except Exception as e:
        return jsonify({"error": str(e)}), 409


@app.route("/api/undo", methods=["POST"])
def api_undo():
    """Undo a completed task."""
    data = request.get_json(force=True)
    key = data.get("key")
    if not key:
        return jsonify({"error": "missing 'key'"}), 400
    
    store = get_store()
    try:
        removed = store.uncomplete_task(key)
        return jsonify({"ok": True, "key": key, "removed": removed})
    except Exception as e:
        return jsonify({"error": str(e)}), 409


@app.route("/api/log", methods=["POST"])
def api_log():
    """Log a work session."""
    data = request.get_json(force=True)
    minutes = data.get("minutes")
    summary = data.get("summary", "")
    
    if not minutes or not isinstance(minutes, int) or minutes < 1:
        return jsonify({"error": "minutes must be a positive integer"}), 400
    
    today = datetime.date.today().isoformat()
    store = get_store()
    try:
        sid = store.add_session(today, minutes, summary, None, None)
        return jsonify({"ok": True, "session_id": sid})
    except Exception as e:
        return jsonify({"error": str(e)}), 409


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=False)
