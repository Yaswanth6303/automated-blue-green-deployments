"""Keep what happened in a small SQLite file, so it survives restarts.

Four tables: `events` (the timeline), `runs` (one row per playbook run), `run_lines` (the steps
and raw output of each run) and `sessions` (which browsers have opened the dashboard).

Open the store and use it from one thread only: the server's event loop.
"""

import fcntl
import json
import sqlite3
import time
from pathlib import Path
from typing import IO

from app.models import HistoryEvent, HistoryPage, RunDetail, RunRecord, RunStep, RunView

MAX_EVENTS = 10_000
MAX_RUNS = 200
PRUNE_EVERY = 500  # events
SESSION_GAP_S = 30 * 60  # away for longer than this = the dashboard was opened again
SESSION_KEEP_S = 7 * 24 * 3600
INTERRUPTED = "server stopped during this run"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    level TEXT NOT NULL,
    category TEXT NOT NULL,
    message TEXT NOT NULL,
    data TEXT NOT NULL,
    run_id TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    scenario_id TEXT NOT NULL,
    title TEXT NOT NULL,
    started_at REAL NOT NULL,
    finished_at REAL,
    ok INTEGER,
    reason TEXT,
    live_before TEXT,
    live_after TEXT
);
CREATE TABLE IF NOT EXISTS run_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS run_lines_by_run ON run_lines (run_id, id);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    last_seen REAL NOT NULL
);
"""


class HistoryStore:
    def __init__(self, path: Path | str, max_events: int = MAX_EVENTS, max_runs: int = MAX_RUNS):
        self.path = path
        self.max_events = max_events
        self.max_runs = max_runs
        self._db: sqlite3.Connection | None = None
        self._lock: IO | None = None

    @property
    def is_open(self) -> bool:
        return self._db is not None

    def open(self) -> list[RunRecord]:
        """Open the file and return the runs that the last shutdown cut off.

        Raises OSError or sqlite3.Error if the file can't be used.
        """
        try:
            return self._open()
        except (OSError, sqlite3.Error):
            self.close()
            raise

    def _open(self) -> list[RunRecord]:
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        # Only one server at a time: a second one would take the first one's run for a cut-off one.
        self._lock = open(f"{self.path}.lock", "w")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise OSError("another server is already using it") from exc
        # Autocommit: each write is saved at once. Never wait long for a lock: that would stall the server.
        db = sqlite3.connect(self.path, isolation_level=None, timeout=0.1)
        self._db = db
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("PRAGMA synchronous = NORMAL")
        db.executescript(_SCHEMA)
        cut_off = [row["id"] for row in db.execute("SELECT id FROM runs WHERE finished_at IS NULL")]
        db.execute(
            "UPDATE runs SET ok = 0, reason = ?, finished_at = started_at + COALESCE("
            "(SELECT MAX(ts) FROM run_lines WHERE run_id = runs.id) - started_at, 0) "
            "WHERE finished_at IS NULL",
            (INTERRUPTED,),
        )
        db.execute("DELETE FROM sessions WHERE last_seen < ?", (time.time() - SESSION_KEEP_S,))
        self.prune()
        return [detail.run for run_id in cut_off if (detail := self.run(run_id))]

    def close(self) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None
        if self._lock is not None:
            self._lock.close()  # also releases the lock
            self._lock = None

    def _execute(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        if self._db is None:
            raise sqlite3.ProgrammingError("history store is not open")
        return self._db.execute(sql, args)

    # --- events --------------------------------------------------------------

    def add_event(self, ts: float, level: str, category: str, message: str,
                  data: dict | None = None, run_id: str | None = None) -> HistoryEvent:
        data = data or {}
        cursor = self._execute(
            "INSERT INTO events (ts, level, category, message, data, run_id) VALUES (?, ?, ?, ?, ?, ?)",
            (ts, level, category, message, json.dumps(data), run_id),
        )
        event_id = cursor.lastrowid
        if event_id % PRUNE_EVERY == 0:
            self.prune()
        return HistoryEvent(id=event_id, ts=ts, level=level, category=category,
                            message=message, data=data, run_id=run_id)

    def events(self, category: str | None = None, problems: bool = False,
               before: int | None = None, limit: int = 100) -> HistoryPage:
        """One page of events, newest first. `before` is the id of the oldest event already shown."""
        where, args = [], []
        if category:
            where.append("category = ?")
            args.append(category)
        if problems:
            where.append("level IN ('warning', 'error')")
        if before is not None:
            where.append("id < ?")
            args.append(before)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        rows = self._execute(
            f"SELECT * FROM events {clause} ORDER BY id DESC LIMIT ?", (*args, limit + 1)
        ).fetchall()
        events = [HistoryEvent(**{**dict(row), "data": json.loads(row["data"])}) for row in rows[:limit]]
        return HistoryPage(events=events, has_more=len(rows) > limit)

    def prune(self) -> None:
        self._execute(
            "DELETE FROM events WHERE id <= (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (self.max_events,),
        )
        self._execute(
            "DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY started_at DESC LIMIT ?)",
            (self.max_runs,),
        )
        self._execute("DELETE FROM run_lines WHERE run_id NOT IN (SELECT id FROM runs)")

    # --- runs ----------------------------------------------------------------

    def start_run(self, run: RunView, live_before: str | None) -> None:
        self._execute(
            "INSERT OR REPLACE INTO runs (id, scenario_id, title, started_at, live_before) VALUES (?, ?, ?, ?, ?)",
            (run.id, run.scenario_id, run.title, run.started_at, live_before),
        )

    def add_run_line(self, run_id: str, ts: float, kind: str, text: str) -> None:
        self._execute("INSERT INTO run_lines (run_id, ts, kind, text) VALUES (?, ?, ?, ?)", (run_id, ts, kind, text))

    def finish_run(self, run: RunView, live_after: str | None) -> None:
        self._execute(
            "UPDATE runs SET finished_at = ?, ok = ?, reason = ?, live_after = ? WHERE id = ?",
            (run.finished_at, run.ok, run.reason, live_after, run.id),
        )

    def set_live_after(self, run_id: str, live_after: str | None) -> None:
        self._execute("UPDATE runs SET live_after = ? WHERE id = ?", (live_after, run_id))

    def run(self, run_id: str) -> RunDetail | None:
        row = self._execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        lines = self._execute("SELECT ts, kind, text FROM run_lines WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
        return RunDetail(
            run=RunRecord(**dict(row)),
            steps=[RunStep(**dict(line)) for line in lines if line["kind"] != "log"],
            log=[line["text"] for line in lines if line["kind"] == "log"],
        )

    # --- dashboard sessions --------------------------------------------------

    def touch_session(self, session_id: str, now: float) -> bool:
        """Remember that this browser is here. True if that counts as opening the dashboard."""
        row = self._execute("SELECT last_seen FROM sessions WHERE id = ?", (session_id,)).fetchone()
        self._execute("INSERT OR REPLACE INTO sessions (id, last_seen) VALUES (?, ?)", (session_id, now))
        return row is None or now - row["last_seen"] > SESSION_GAP_S
