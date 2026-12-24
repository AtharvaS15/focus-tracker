"""Durable local history in one SQLite file. Used from the UI thread only."""
from __future__ import annotations

import csv
import json
import os
import sqlite3
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

from .accounting import summarize
from .model import LABELS, US, Interval, Session, fmt_pct

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, goal TEXT NOT NULL, mode TEXT NOT NULL, target INTEGER NOT NULL,
  started_at INTEGER NOT NULL, elapsed INTEGER NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events(
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  start INTEGER NOT NULL, end INTEGER, label TEXT NOT NULL, source TEXT NOT NULL,
  causes TEXT NOT NULL, note TEXT NOT NULL, evidence TEXT NOT NULL, detected TEXT);
CREATE INDEX IF NOT EXISTS events_session ON events(session_id, start);
"""


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.db = sqlite3.connect(self.path, isolation_level=None, timeout=1)
        os.chmod(self.path, 0o600)
        for pragma in ("foreign_keys=ON", "secure_delete=ON", "synchronous=FULL"):
            self.db.execute(f"PRAGMA {pragma}")
        self.db.executescript(SCHEMA)
        self.db.execute("PRAGMA user_version=1")

    def close(self) -> None:
        self.db.close()

    def save(self, s: Session, events: list[Interval] | None = None) -> None:
        """Write the session and, if given, its complete set of events atomically."""
        with _transaction(self.db):
            self.db.execute(
                "INSERT INTO sessions VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "goal=excluded.goal, mode=excluded.mode, target=excluded.target, "
                "started_at=excluded.started_at, elapsed=excluded.elapsed, status=excluded.status",
                (s.id, s.goal, s.mode, s.target, s.started_at, s.elapsed, s.status))
            if events is not None:
                self.db.execute("DELETE FROM events WHERE session_id=?", (s.id,))
                self.db.executemany(
                    "INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?)",
                    [(e.id, s.id, e.start, e.end, e.label, e.source, json.dumps(e.causes), e.note,
                      json.dumps(e.evidence), json.dumps(e.detected)) for e in events])
        if s.status != "active":
            self._rescue_path(s.id).unlink(missing_ok=True)

    def sessions(self, where: str = "", args: tuple = ()) -> list[Session]:
        rows = self.db.execute(
            "SELECT goal,mode,target,started_at,elapsed,status,id FROM sessions "
            f"{where} ORDER BY started_at DESC", args)
        return [Session(*row) for row in rows]

    def finished(self) -> list[Session]:
        return self.sessions("WHERE status!='active'")

    def events(self, session_id: str) -> list[Interval]:
        rows = self.db.execute(
            "SELECT start,end,label,source,causes,note,evidence,detected,id FROM events "
            "WHERE session_id=? ORDER BY start", (session_id,))
        return [Interval(a, b, label, src, json.loads(c), note, json.loads(ev), json.loads(d), i)
                for a, b, label, src, c, note, ev, d, i in rows]

    def summary(self, s: Session):
        return summarize(s.elapsed, self.events(s.id))

    def recent(self, days: int = 7, today: datetime | None = None) -> list[Session]:
        """Finished sessions that started in the last `days` local calendar days."""
        day = (today or datetime.now()).replace(hour=0, minute=0, second=0, microsecond=0)
        first, last = day - timedelta(days=days - 1), day + timedelta(days=1)
        return self.sessions("WHERE status!='active' AND started_at>=? AND started_at<?",
                             (int(first.timestamp() * US), int(last.timestamp() * US)))

    def occupied(self, start: int, end: int, except_id: str) -> bool:
        """Does another session cover any moment in [start, end), in unix microseconds?"""
        return self.db.execute(
            "SELECT 1 FROM sessions WHERE id!=? AND elapsed>0 AND started_at<? AND started_at+elapsed>? LIMIT 1",
            (except_id, end, start)).fetchone() is not None

    # A finished session that the database refused is kept in a small file beside it,
    # so that quitting does not lose it. The next start moves it into the database.
    def _rescue_path(self, session_id: str) -> Path:
        return self.path.parent / f"unsaved-{session_id}.json"

    def rescue(self, s: Session, events: list[Interval]) -> bool:
        path = self._rescue_path(s.id)
        try:
            with open(path, "w", opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
                json.dump({"session": asdict(s), "events": [asdict(e) for e in events]}, handle)
                handle.flush()
                os.fsync(handle.fileno())
            return True
        except OSError:
            path.unlink(missing_ok=True)      # half a file is worse than the last checkpoint
            return False

    def _restore_rescued(self) -> None:
        for path in self.path.parent.glob("unsaved-*.json"):
            try:
                data = json.loads(path.read_text())
                s, events = Session(**data["session"]), [Interval(**e) for e in data["events"]]
            except (OSError, ValueError, KeyError, TypeError):
                continue                      # unreadable: leave the file for inspection
            try:
                self.save(s, events)          # also removes the file
            except sqlite3.Error:
                continue                      # still refused: try again at the next start

    def recover(self) -> list[Session]:
        """Close sessions that were still running when the app died, at the last
        saved instant. Later time is unknown, so it is not counted."""
        self._restore_rescued()
        found = self.sessions("WHERE status='active'")
        for s in found:
            events = []
            for e in self.events(s.id):
                e.end = s.elapsed if e.end is None else min(e.end, s.elapsed)
                if e.end > e.start:
                    e.detected = e.detected or [e.start, e.end]
                    events.append(e)
            s.status = "recovered"
            self.save(s, events)
        return found

    def delete(self, session_id: str) -> None:
        self.db.execute("DELETE FROM sessions WHERE id=?", (session_id,))
        self.db.execute("VACUUM")

    def delete_all(self) -> None:
        self.db.execute("DELETE FROM sessions")
        self.db.execute("VACUUM")
        for path in self.path.parent.glob("unsaved-*.json"):
            path.unlink(missing_ok=True)

    def export_csv(self, path: Path | str, include_text: bool) -> int:
        """One 'session' row per session followed by one 'event' row per interval.
        Goals and notes are written only when include_text is true."""
        def when(s, us):
            return datetime.fromtimestamp((s.started_at + us) / US).isoformat(sep=" ", timespec="seconds")

        def text(value):
            if not include_text or not value:
                return ""
            return "'" + value if value[0] in "=+-@\t\r" else value   # not a formula

        sessions = self.finished()
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            out = csv.writer(handle)
            out.writerow(["row", "session_id", "mode", "status", "goal", "start", "end",
                          "duration_s", "focused_s", "focused_pct", "provisional", "label",
                          "source", "causes", "note", "adjusted_pct"])
            for s in reversed(sessions):
                events = self.events(s.id)
                m = summarize(s.elapsed, events)
                out.writerow(["session", s.id, s.mode, s.status, text(s.goal), when(s, 0),
                              when(s, s.elapsed), round(s.elapsed / US, 3), round(m.focused / US, 3),
                              "" if m.percent is None else fmt_pct(m.percent)[:-1],
                              "yes" if m.provisional else "no", "", "", "", "",
                              "" if m.adjusted is None else fmt_pct(m.adjusted)[:-1]])
                for e in events:
                    out.writerow(["event", s.id, s.mode, "", "", when(s, e.start), when(s, e.end),
                                  round((e.end - e.start) / US, 3), "", "", "", LABELS[e.label],
                                  e.source, " + ".join(e.causes), text(e.note), ""])
        return len(sessions)


class _transaction:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_):
        try:
            if not kind:
                self.db.execute("COMMIT")
        finally:
            # Also after a failed COMMIT, which would otherwise block every later save.
            # SQLite has already rolled back by itself after some errors.
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
