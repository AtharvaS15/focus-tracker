"""Where data lives, and moving it: import, backup and restore never lose or change a record."""
import json
import os
import plistlib
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from focustracker import __version__, paths, records
from focustracker.model import US, Interval, Session
from focustracker.records import DataError, backup, import_data, restore
from focustracker.store import Store

ROOT = Path(__file__).resolve().parent.parent
POSTURE = {"camera": "cam-1", "pitch": 3.5, "second": [30, 5]}


def fill(folder, ids="ab", settings=True):
    folder.mkdir(parents=True, exist_ok=True)
    store = Store(folder / "focus.sqlite3")
    for n, i in enumerate(ids):
        s = Session(f"Goal {i} ünï", "camera", 0, 1_700_000_000 * US + n * 10**10, 600 * US, "finished", i)
        store.save(s, [Interval(10 * US, 60 * US, "phone", causes=["phone"], note="näh", evidence=[[10 * US, "phone"]]),
                       Interval(100 * US, 130 * US, "break", source="manual", causes=["manual"])])
    store.close()
    if settings:
        (folder / "settings.json").write_text(json.dumps({"away_s": 22, "posture": POSTURE, "second_screen": True}))
    return folder


def content(folder):
    db = sqlite3.connect(folder / "focus.sqlite3")
    out = [sorted(db.execute(f"SELECT * FROM {t}")) for t in ("sessions", "events")]
    db.close()
    return out


def files(folder):
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.iterdir() if p.is_file()}


def test_import_copies_everything_and_only_reads_the_source(tmp_path):
    old = fill(tmp_path / "old"); before = files(old)
    r = import_data(old, tmp_path / "new")
    assert r == dict(sessions=2, already_there=0, interruptions=4, preferences=True)
    assert content(tmp_path / "new") == content(old) and files(old) == before
    assert json.loads((tmp_path / "new/settings.json").read_text())["posture"] == POSTURE
    assert (tmp_path / "new").stat().st_mode & 0o777 == 0o700
    assert all(p.stat().st_mode & 0o077 == 0 for p in (tmp_path / "new").iterdir() if p.suffix != ".lock")


def test_import_twice_and_into_a_folder_with_history(tmp_path):
    old, new = fill(tmp_path / "old"), fill(tmp_path / "new", "bc")
    store = Store(new / "focus.sqlite3")
    s = store.finished()[-1]; assert s.id == "b"
    s.goal = "corrected here"; store.save(s); store.close()
    (new / "settings.json").write_text('{"away_s": 40}')
    r = import_data(old, new)
    assert (r["sessions"], r["already_there"], r["preferences"]) == (1, 1, False)
    goals = {row[0]: row[1] for row in content(new)[0]}
    assert goals == {"a": "Goal a ünï", "b": "corrected here", "c": "Goal c ünï"}
    assert json.loads((new / "settings.json").read_text()) == {"away_s": 40}
    assert import_data(old, new)["sessions"] == 0


def test_app_opened_once_before_the_import_still_gets_the_calibration(tmp_path):
    old, new = fill(tmp_path / "old"), tmp_path / "new"
    new.mkdir(); Store(new / "focus.sqlite3").close(); (new / "settings.json").write_text('{"away_s": 15}')
    assert import_data(old, new)["preferences"]
    assert json.loads((new / "settings.json").read_text())["away_s"] == 22
    assert json.loads((new / "settings before import.json").read_text()) == {"away_s": 15}


@pytest.mark.parametrize("harm", ["missing", "garbage", "newer", "tables"])
def test_unusable_sources_change_nothing(tmp_path, harm):
    old, new = fill(tmp_path / "old"), fill(tmp_path / "new", "c")
    path = old / "focus.sqlite3"
    if harm == "missing":
        path.unlink()
    elif harm == "garbage":
        path.write_bytes(b"not a database" * 500)
    else:
        db = sqlite3.connect(path)
        db.execute("PRAGMA user_version=2" if harm == "newer" else "DROP TABLE events"); db.commit(); db.close()
    before = files(new)
    for action in (lambda: import_data(old, new), lambda: restore(old, new)):
        with pytest.raises(DataError):
            action()
    assert {k: v[0] for k, v in files(new).items()} == {k: v[0] for k, v in before.items()}


def test_import_recovers_a_source_that_died_while_writing(tmp_path):
    """A leftover journal has to be undone. That happens on a copy, not in the source."""
    old = fill(tmp_path / "old")
    code = ("import sqlite3,os,sys; d=sqlite3.connect(sys.argv[1],isolation_level=None); d.execute('PRAGMA cache_size=1');"
            "d.execute('BEGIN IMMEDIATE'); d.execute(\"UPDATE sessions SET goal='half written'\");"
            "d.executemany('INSERT INTO sessions VALUES(?,?,?,?,?,?,?)',[(str(i),'x'*3000,'m',0,0,0,'finished') for i in range(300)]); os._exit(1)")
    good = content(old)
    subprocess.run([sys.executable, "-c", code, str(old / "focus.sqlite3")])
    assert (old / "focus.sqlite3-journal").exists()
    before = files(old)
    assert import_data(old, tmp_path / "new")["sessions"] == 2
    assert content(tmp_path / "new") == good and files(old) == before


def test_running_and_unsaved_sessions_come_along(tmp_path):
    old = fill(tmp_path / "old")
    store = Store(old / "focus.sqlite3")
    store.save(Session("crashed", "manual", 0, 1_800_000_000 * US, 50 * US, "active", "x"), [])
    lost = Session("not saved", "manual", 0, 1_810_000_000 * US, 70 * US, "finished", "y")
    assert store.rescue(lost, []); store.close()
    import_data(old, tmp_path / "new")
    store = Store(tmp_path / "new/focus.sqlite3")
    assert [s.id for s in store.recover()] == ["x"] and {s.id for s in store.finished()} == set("abxy")
    store.close()


def test_open_apps_are_left_alone(tmp_path, monkeypatch):
    from PySide6.QtCore import QLockFile
    old, new = fill(tmp_path / "old"), fill(tmp_path / "new", "c")
    lock = QLockFile(str(new / "app.lock")); assert lock.tryLock(0)
    for action in (lambda: import_data(old, new), lambda: restore(old, new)):
        with pytest.raises(DataError, match="open"):
            action()
    assert backup(new, tmp_path)[1] == 1                       # reading is fine
    lock.unlock()
    monkeypatch.setattr(records, "in_use", lambda folder: folder == old)
    with pytest.raises(DataError, match="open"):
        import_data(old, new)
    assert len(content(new)[0]) == 1


def test_same_folder_is_refused(tmp_path):
    old = fill(tmp_path / "old")
    for action in (import_data, restore):
        with pytest.raises(DataError):
            action(old, old)


def test_backup_and_restore(tmp_path):
    data = fill(tmp_path / "data"); saved = content(data)
    folder, count = backup(data, tmp_path)
    second, _ = backup(data, tmp_path)
    assert count == 2 and second != folder and content(folder) == saved
    assert folder.stat().st_mode & 0o777 == 0o700
    store = Store(data / "focus.sqlite3"); store.delete("a"); store.close()
    (data / "settings.json").write_text('{"away_s": 99}')
    aside, count = restore(folder, data)
    assert count == 2 and content(data) == saved and json.loads((data / "settings.json").read_text())["away_s"] == 22
    assert len(content(aside)[0]) == 1 and json.loads((aside / "settings.json").read_text())["away_s"] == 99
    empty = tmp_path / "new Mac"
    assert restore(folder, empty) == (None, 2) and content(empty) == saved


def test_a_failing_restore_puts_everything_back(tmp_path, monkeypatch):
    data, other = fill(tmp_path / "data"), fill(tmp_path / "other", "c")
    before = content(data)
    monkeypatch.setattr(records, "_write", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        restore(other, data)
    assert content(data) == before and (data / "settings.json").exists()


def test_commands_report_and_never_start_the_window(tmp_path, monkeypatch, capsys):
    old = fill(tmp_path / "old")
    monkeypatch.setenv("FOCUS_TRACKER_DATA", str(tmp_path / "new"))
    assert records.command([]) is None and records.command(["--demo"]) is None
    assert records.command(["--backup"]) == 2
    assert records.command(["--import-data", str(tmp_path / "nowhere")]) == 1
    assert records.command(["--import-data", str(old)]) == 0
    assert "Imported 2 sessions with 4 interruptions" in capsys.readouterr().out
    assert content(tmp_path / "new") == content(old)


def test_folders(monkeypatch):
    monkeypatch.delenv("FOCUS_TRACKER_DATA", raising=False)
    assert paths.default_data_dir() == paths.ROOT / "data"
    monkeypatch.setattr(paths, "PACKAGED", True)
    assert paths.default_data_dir() == Path.home() / "Library/Application Support/Focus Tracker"


def test_bundle_recipe_is_complete():
    recipe = (ROOT / "packaging/FocusTracker.spec").read_text()
    for name in ("NSCameraUsageDescription", "local.focustracker", *(p.name for p in (paths.FACE_MODEL, paths.LANDMARK_MODEL, paths.OBJECT_MODEL))):
        assert name in recipe
    assert "NSMicrophone" not in recipe
    excluded = recipe[recipe.index("excludes="):recipe.index("noarchive")]
    assert '"sounddevice"' in excluded and "CoreAudio" not in excluded      # the camera bridge cannot load without it
    rights = plistlib.loads(re.sub(rb"<!--.*?-->", b"", (ROOT / "packaging/entitlements.plist").read_bytes(), flags=re.S))
    assert rights == {"com.apple.security.device.camera": True, "com.apple.security.cs.disable-library-validation": True}


@pytest.mark.skipif(not (ROOT / "build.noindex/Focus Tracker.app").exists(), reason="run scripts/build_app.sh first")
def test_installer_updates_the_app_and_keeps_data(tmp_path):
    old, home = fill(tmp_path / "old"), tmp_path / "home"
    home.mkdir(); before = files(old)
    env = {"PATH": "/usr/bin:/bin:/usr/sbin", "HOME": str(home), "FOCUS_OLD_DATA": str(old), "TMPDIR": os.environ.get("TMPDIR", "/tmp")}
    go = lambda: subprocess.run(["bash", str(ROOT / "scripts/install_app.sh")], env=env, capture_output=True, text=True)
    p = go()
    data, app = home / "Library/Application Support/Focus Tracker", home / "Applications/Focus Tracker.app"
    assert p.returncode == 0 and "Imported 2 sessions" in p.stdout, p.stdout + p.stderr
    assert content(data) == content(old) and files(old) == before
    store = Store(data / "focus.sqlite3"); store.delete("a"); store.close()
    (app / "Contents/old file").write_text("x")
    p = go()                                                    # an update
    assert p.returncode == 0 and "left as it is" in p.stdout, p.stdout + p.stderr
    assert not (app / "Contents/old file").exists() and [r[0] for r in content(data)[0]] == ["b"]
    assert sorted(x.name for x in (home / "Applications").iterdir()) == ["Focus Tracker.app"]
    assert __version__ in (app / "Contents/Info.plist").read_text()
