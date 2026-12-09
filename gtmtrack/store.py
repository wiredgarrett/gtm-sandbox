"""SQLite store for the GTM tracker.

Everything the dashboard shows is derived from these tables, so nothing can be
"claimed" without an event behind it. The schema is created on first use and kept
forward by `gtm sync`; there are no migration files to remember.
"""
from __future__ import annotations

import datetime as _dt
import sqlite3
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- One row per completed task. Re-completing is allowed and kept (retries are visible).
CREATE TABLE IF NOT EXISTS tasks_done (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    task_key   TEXT NOT NULL,
    done_at    TEXT NOT NULL,          -- ISO date, local
    minutes    INTEGER NOT NULL DEFAULT 0,
    note       TEXT NOT NULL DEFAULT '',
    UNIQUE(task_key, done_at)
);

-- One row per logged work session. A session may cover several tasks.
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    day        TEXT NOT NULL,          -- ISO date, local
    minutes    INTEGER NOT NULL DEFAULT 0,
    week       INTEGER,
    phase      INTEGER,
    summary    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS session_tasks (
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    task_key   TEXT NOT NULL,
    minutes    INTEGER NOT NULL DEFAULT 0
);

-- Gate attempts. `passed` rows are progress; failed rows are the learning record.
CREATE TABLE IF NOT EXISTS gate_attempts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    gate_key   TEXT NOT NULL,
    attempted_at TEXT NOT NULL,        -- ISO date
    passed     INTEGER NOT NULL,       -- 0 or 1
    score      REAL,                   -- optional eval score, e.g. brief agent pass rate
    threshold  REAL,
    evidence   TEXT NOT NULL DEFAULT '',
    note       TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    day        TEXT NOT NULL,
    body       TEXT NOT NULL,
    tag        TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- Outreach/application messages: one a week from the code gate onward.
CREATE TABLE IF NOT EXISTS outreach (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    day        TEXT NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'application',  -- application | outreach
    target     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- Eval runs for AI builds; feeds the boss-fight HP bar.
CREATE TABLE IF NOT EXISTS evals (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    build      TEXT NOT NULL,          -- task key or free text, e.g. w17-brief
    day        TEXT NOT NULL,
    score      REAL NOT NULL,
    cases      INTEGER NOT NULL DEFAULT 0,
    passed     INTEGER NOT NULL DEFAULT 0,
    threshold  REAL NOT NULL DEFAULT 90.0,
    note       TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS badges (
    badge_key  TEXT PRIMARY KEY,
    earned_at  TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_sessions_day ON sessions(day);
CREATE INDEX IF NOT EXISTS idx_tasks_done_key ON tasks_done(task_key);
CREATE INDEX IF NOT EXISTS idx_gate_attempts_key ON gate_attempts(gate_key);
"""


def today() -> _dt.date:
    return _dt.date.today()


def iso(day: _dt.date | None = None) -> str:
    return (day or today()).isoformat()


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        if self.get_meta("schema_version") is None:
            self.set_meta("schema_version", str(SCHEMA_VERSION))
        if self.get_meta("start_date") is None:
            self.set_meta("start_date", iso())
        self.conn.commit()

    # -- meta ---------------------------------------------------------------
    def get_meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.conn.commit()

    # -- sessions -----------------------------------------------------------
    def add_session(self, day: str, minutes: int, summary: str, week: int | None, phase: int | None,
                    task_keys: tuple[str, ...] = (), task_minutes: dict[str, int] | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO sessions(day, minutes, week, phase, summary, created_at) VALUES(?,?,?,?,?,?)",
            (day, minutes, week, phase, summary, _dt.datetime.now().isoformat(timespec="seconds")),
        )
        session_id = int(cur.lastrowid)
        task_minutes = task_minutes or {}
        for key in task_keys:
            self.conn.execute(
                "INSERT INTO session_tasks(session_id, task_key, minutes) VALUES(?,?,?)",
                (session_id, key, task_minutes.get(key, 0)),
            )
        self.conn.commit()
        return session_id

    def sessions(self, limit: int = 20) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM sessions ORDER BY day DESC, id DESC LIMIT ?", (limit,)).fetchall()

    # -- tasks --------------------------------------------------------------
    def complete_task(self, task_key: str, day: str, minutes: int = 0, note: str = "") -> bool:
        """Insert a completion. Returns False if it was already logged for that day."""
        try:
            self.conn.execute(
                "INSERT INTO tasks_done(task_key, done_at, minutes, note) VALUES(?,?,?,?)",
                (task_key, day, minutes, note),
            )
            self.conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def uncomplete_task(self, task_key: str, day: str | None = None) -> int:
        if day:
            cur = self.conn.execute("DELETE FROM tasks_done WHERE task_key = ? AND done_at = ?", (task_key, day))
        else:
            cur = self.conn.execute("DELETE FROM tasks_done WHERE task_key = ?", (task_key,))
        self.conn.commit()
        return cur.rowcount

    def completed_tasks(self) -> dict[str, list[sqlite3.Row]]:
        out: dict[str, list[sqlite3.Row]] = {}
        for row in self.conn.execute("SELECT * FROM tasks_done ORDER BY done_at"):
            out.setdefault(row["task_key"], []).append(row)
        return out

    # -- gates --------------------------------------------------------------
    def add_gate_attempt(self, gate_key: str, passed: bool, day: str | None = None, score: float | None = None,
                         threshold: float | None = None, evidence: str = "", note: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO gate_attempts(gate_key, attempted_at, passed, score, threshold, evidence, note) "
            "VALUES(?,?,?,?,?,?,?)",
            (gate_key, day or iso(), 1 if passed else 0, score, threshold, evidence, note),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def gate_attempts(self, gate_key: str | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM gate_attempts"
        args: tuple = ()
        if gate_key:
            sql += " WHERE gate_key = ?"
            args = (gate_key,)
        return self.conn.execute(sql + " ORDER BY attempted_at, id", args).fetchall()

    def passed_gates(self) -> dict[str, sqlite3.Row]:
        """First passing attempt per gate."""
        out: dict[str, sqlite3.Row] = {}
        for row in self.conn.execute(
            "SELECT * FROM gate_attempts WHERE passed = 1 ORDER BY attempted_at, id"
        ):
            out.setdefault(row["gate_key"], row)
        return out

    # -- notes / outreach / evals ------------------------------------------
    def add_note(self, body: str, day: str | None = None, tag: str = "") -> int:
        cur = self.conn.execute(
            "INSERT INTO notes(day, body, tag, created_at) VALUES(?,?,?,?)",
            (day or iso(), body, tag, _dt.datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def notes(self, limit: int = 30) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM notes ORDER BY day DESC, id DESC LIMIT ?", (limit,)).fetchall()

    def add_outreach(self, kind: str, target: str, day: str | None = None) -> int:
        cur = self.conn.execute(
            "INSERT INTO outreach(day, kind, target, created_at) VALUES(?,?,?,?)",
            (day or iso(), kind, target, _dt.datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def outreach(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM outreach ORDER BY day").fetchall()

    def add_eval(self, build: str, score: float, cases: int = 0, threshold: float = 90.0,
                 note: str = "", day: str | None = None) -> int:
        passed = 1 if score >= threshold else 0
        cur = self.conn.execute(
            "INSERT INTO evals(build, day, score, cases, passed, threshold, note) VALUES(?,?,?,?,?,?,?)",
            (build, day or iso(), score, cases, passed, threshold, note),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def evals(self, build: str | None = None) -> list[sqlite3.Row]:
        if build:
            return self.conn.execute("SELECT * FROM evals WHERE build = ? ORDER BY day, id", (build,)).fetchall()
        return self.conn.execute("SELECT * FROM evals ORDER BY day, id").fetchall()

    # -- badges -------------------------------------------------------------
    def set_badge(self, badge_key: str, detail: str, day: str | None = None) -> bool:
        """Record a badge. Returns False if it was already earned."""
        try:
            self.conn.execute(
                "INSERT INTO badges(badge_key, earned_at, detail) VALUES(?,?,?)",
                (badge_key, day or iso(), detail),
            )
            self.conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def badges(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM badges ORDER BY earned_at").fetchall()
