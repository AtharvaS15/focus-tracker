"""Moving personal data safely: import from another folder, back up, restore.

The source of an import is only ever read. Nothing is deleted here: what a restore
replaces is set aside in the same folder. Run through the app's own program:

  Focus Tracker --import-data FOLDER   add the history of an earlier installation
  Focus Tracker --backup FOLDER        write a dated copy into FOLDER
  Focus Tracker --restore FOLDER       go back to such a copy
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime
from pathlib import Path

DATABASE, SETTINGS, LOCK = "focus.sqlite3", "settings.json", "app.lock"
SCHEMA_VERSION = 1


class DataError(Exception):
    pass


def snapshot(folder: Path) -> sqlite3.Connection:
    """A consistent copy of a database in memory. The folder is not written to."""
    path = folder / DATABASE
    if not path.is_file():
        raise DataError(f"There is no Focus Tracker history in {folder}")
    copy = sqlite3.connect(":memory:", isolation_level=None)
    try:
        try:
            with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)) as db:
                db.backup(copy)
        except sqlite3.OperationalError:
            # An interrupted write waits to be undone, which reading alone may not do.
            with tempfile.TemporaryDirectory(prefix="focus-tracker-") as scratch:
                for tail in ("", "-journal", "-wal"):
                    if (folder / (DATABASE + tail)).is_file():
                        shutil.copyfile(folder / (DATABASE + tail), Path(scratch) / (DATABASE + tail))
                with closing(sqlite3.connect(Path(scratch) / DATABASE)) as db:
                    db.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or copy.execute("PRAGMA foreign_key_check").fetchone():
            raise DataError(f"The history in {folder} is damaged. Nothing was changed.")
        if copy.execute("PRAGMA user_version").fetchone()[0] > SCHEMA_VERSION:
            raise DataError(f"The history in {folder} was written by a newer Focus Tracker. Nothing was changed.")
        copy.execute("SELECT 1 FROM sessions, events LIMIT 1").fetchone()
    except sqlite3.Error as e:
        copy.close()
        raise DataError(f"The history in {folder} cannot be read: {e}. Nothing was changed.") from e
    except DataError:
        copy.close()
        raise
    return copy


def in_use(folder: Path) -> bool:
    """Is the app open on this folder? Only looks at the lock file."""
    from PySide6.QtCore import QLockFile
    if not (folder / LOCK).is_file():
        return False
    known, pid, *_ = QLockFile(str(folder / LOCK)).getLockInfo()
    if not known or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    import subprocess
    name = subprocess.run(["/bin/ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout.lower()
    return "focus" in name


class _Closed:
    """Holds the app's own lock, so that it cannot be opened meanwhile."""
    def __init__(self, folder: Path):
        from PySide6.QtCore import QLockFile
        self.lock = QLockFile(str(folder / LOCK))
        self.lock.setStaleLockTime(0)

    def __enter__(self):
        if not self.lock.tryLock(100):
            raise DataError("Focus Tracker is open. Quit it first.")

    def __exit__(self, *_):
        self.lock.unlock()


def _write(path: Path, content: bytes) -> None:
    """Complete or not at all, and readable by this user only."""
    part = path.with_name(path.name + ".part")
    with open(part, "wb", opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(part, path)


def _settings_ok(path: Path) -> bool:
    try:
        return isinstance(json.loads(path.read_text()), dict)
    except (OSError, ValueError):
        return False


def _new_name(folder: Path, name: str) -> Path:
    path, n = folder / name, 2
    while path.exists():
        path, n = folder / f"{name} ({n})", n + 1
    return path


def import_data(source: Path, target: Path) -> dict:
    """Add the sessions of `source` that `target` does not have. Preferences and
    calibration come along while `target` has no history of its own."""
    from .store import Store
    source, target = source.expanduser(), target.expanduser()
    if target.exists() and source.resolve() == target.resolve():
        raise DataError("That is the folder the app already uses.")
    if in_use(source):
        raise DataError("The earlier Focus Tracker is still open. Quit it first.")
    with closing(snapshot(source)) as old:
        target.mkdir(parents=True, exist_ok=True)
        target.chmod(0o700)
        with _Closed(target):
            store = Store(target / DATABASE)
            try:
                db = store.db
                had = {row[0] for row in db.execute("SELECT id FROM sessions")}
                tables = {}
                for table in ("sessions", "events"):
                    names = [row[1] for row in old.execute(f"PRAGMA table_info({table})")]
                    tables[table] = names, old.execute(f"SELECT {','.join(names)} FROM {table}").fetchall()
                fresh = [r for r in tables["sessions"][1] if dict(zip(tables["sessions"][0], r))["id"] not in had]
                ids = {dict(zip(tables["sessions"][0], r))["id"] for r in fresh}
                parts = [r for r in tables["events"][1] if dict(zip(tables["events"][0], r))["session_id"] in ids]
                db.execute("BEGIN IMMEDIATE")
                try:
                    for table, rows in (("sessions", fresh), ("events", parts)):
                        names = tables[table][0]
                        db.executemany(f"INSERT INTO {table}({','.join(names)}) VALUES({','.join('?' * len(names))})", rows)
                        for row in rows:              # read back before anything is final
                            key = row[names.index("id")]
                            if db.execute(f"SELECT {','.join(names)} FROM {table} WHERE id=?", (key,)).fetchone() != row:
                                raise DataError("The copy differs from the original. Nothing was changed.")
                    db.execute("COMMIT")
                except BaseException:
                    if db.in_transaction:
                        db.execute("ROLLBACK")
                    raise
            except sqlite3.Error as e:
                raise DataError(f"The history could not be written: {e}. Nothing was changed.") from e
            finally:
                store.close()
            for path in source.glob("unsaved-*.json"):       # finished sessions the old app could not save
                if not (target / path.name).exists() and path.stem.removeprefix("unsaved-") not in had:
                    _write(target / path.name, path.read_bytes())
            took_settings = False
            if not had and _settings_ok(source / SETTINGS):
                if (target / SETTINGS).exists():
                    os.replace(target / SETTINGS, _new_name(target, "settings before import.json"))
                _write(target / SETTINGS, (source / SETTINGS).read_bytes())
                took_settings = True
    return {"sessions": len(fresh), "already_there": len(tables["sessions"][1]) - len(fresh),
            "interruptions": len(parts), "preferences": took_settings}


def _save_copy(data: Path, into: Path) -> int:
    with closing(snapshot(data)) as copy:
        count = copy.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        _write(into / DATABASE, copy.serialize())
    for path in [data / SETTINGS, *data.glob("unsaved-*.json")]:
        if path.is_file():
            _write(into / path.name, path.read_bytes())
    return count


def backup(data: Path, where: Path) -> tuple[Path, int]:
    """A dated folder with everything personal. Works while the app is open."""
    where = where.expanduser()
    if not where.is_dir():
        raise DataError(f"There is no folder {where}")
    folder = _new_name(where, f"Focus Tracker Backup {datetime.now():%Y-%m-%d %H.%M}")
    folder.mkdir(mode=0o700)
    try:
        return folder, _save_copy(data, folder)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)            # made a moment ago, and incomplete
        raise


def restore(copy: Path, data: Path) -> tuple[Path | None, int]:
    """Replace everything personal with a backup. The present state is set aside."""
    copy = copy.expanduser()
    if data.exists() and copy.resolve() == data.resolve():
        raise DataError("That is the folder the app already uses.")
    with closing(snapshot(copy)) as db:                       # refuse a bad backup before touching anything
        count = db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        content = db.serialize()
    data.mkdir(parents=True, exist_ok=True)
    data.chmod(0o700)
    with _Closed(data):
        present = [p for p in (data / DATABASE, data / f"{DATABASE}-journal", data / SETTINGS, *data.glob("unsaved-*.json"))
                   if p.is_file()]
        aside = None
        if present:
            aside = _new_name(data, f"Before restore {datetime.now():%Y-%m-%d %H.%M}")
            aside.mkdir(mode=0o700)
            for path in present:
                os.replace(path, aside / path.name)
        try:
            _write(data / DATABASE, content)
            for path in [copy / SETTINGS, *copy.glob("unsaved-*.json")]:
                if path.is_file():
                    _write(data / path.name, path.read_bytes())
        except BaseException:
            for path in present:                              # back to how it was
                os.replace(aside / path.name, path)
            raise
    return aside, count


def command(args: list[str]) -> int | None:
    """Run one of the commands above. None if the arguments ask for something else."""
    from . import paths
    if not args or args[0] not in ("--import-data", "--backup", "--restore"):
        return None
    if len(args) != 2:
        print(f"Name one folder: {args[0]} FOLDER")
        return 2
    folder, data = Path(args[1]), Path(os.environ.get("FOCUS_TRACKER_DATA") or paths.default_data_dir())
    try:
        if args[0] == "--import-data":
            r = import_data(folder, data)
            print(f"Imported {r['sessions']} sessions with {r['interruptions']} interruptions into {data}")
            if r["already_there"]:
                print(f"{r['already_there']} sessions were already there and were left alone.")
            print("Preferences and calibration were taken over." if r["preferences"]
                  else "The preferences of this installation were kept.")
            print(f"Nothing was changed in {folder}")
        elif args[0] == "--backup":
            made, count = backup(data, folder)
            print(f"Saved {count} sessions and your preferences in {made}")
        else:
            aside, count = restore(folder, data)
            print(f"Restored {count} sessions into {data}")
            if aside:
                print(f"What was there before is in {aside}")
    except (DataError, OSError) as e:
        print(f"Not done: {e}")
        return 1
    return 0
