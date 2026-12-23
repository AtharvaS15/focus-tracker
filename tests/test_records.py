import csv
from datetime import datetime, timedelta

import pytest

from focustracker import timeline
from focustracker.accounting import segments, suggestion, summarize, weighted
from focustracker.live import LiveSession
from focustracker.model import US, Interval, Session, fmt_dur, fmt_pct
from focustracker.settings import Settings
from focustracker.store import Store

H, M = 3600 * US, 60 * US


def iv(a, b, label="unresolved", **kw):
    return Interval(int(a), int(b), label=label, **kw)


def day():
    """8 h focused in 11.5 h, of which 30 minutes are unreviewed."""
    return int(11.5 * H), [iv(2 * H, 4 * H, "break"), iv(6 * H, 6.5 * H), iv(8 * H, 9 * H, "away")]


def test_score_example_and_reclassification():
    elapsed, events = day()
    s = summarize(elapsed, events)
    assert s.focused == 8 * H and fmt_pct(s.percent) == "69.6%" and s.provisional
    assert fmt_pct(s.best_case) == "73.9%"
    events[1].label = "studying"
    s = summarize(elapsed, events)
    assert s.focused == 8.5 * H and fmt_pct(s.percent) == "73.9%" and not s.provisional
    assert s.longest == 4 * H                    # 4 h to 8 h, joined through restored time


def test_zero_duration_is_a_dash():
    assert fmt_pct(summarize(0, []).percent) == "–"
    assert summarize(0, [iv(0, 5)]).focused == 0


def test_separate_totals_and_counts():
    s = summarize(100 * M, [iv(0, 5 * M, "phone"), iv(10 * M, 12 * M, "phone"),
                            iv(20 * M, 30 * M, "other", note="Doorbell"),
                            iv(40 * M, 41 * M, "other", note="doorbell "),
                            iv(50 * M, 55 * M, "break"), iv(60 * M, 63 * M, "away"), iv(70 * M, 71 * M)])
    assert s.by_label == {"phone": 7 * M, "other": 11 * M, "break": 5 * M, "away": 3 * M, "unresolved": M}
    assert s.interruptions == 6 and s.breaks == 1 and s.to_review == 1
    assert s.by_time[0] == ("Doorbell", 11 * M, 2)
    assert s.focused == 73 * M


def test_overlaps_are_never_counted_twice():
    s = summarize(100, [iv(10, 50, "phone"), iv(30, 60, "away"), iv(40, 45, "break")])
    assert s.focused == 50 and sum(s.by_label.values()) == 50
    parts = segments(100, [iv(10, 50, "phone"), iv(30, 60, "away")])
    assert parts[0][0] == 0 and parts[-1][1] == 100
    assert all(a[1] == b[0] for a, b in zip(parts, parts[1:]))


def test_weighted_is_pooled_not_averaged():
    pooled = weighted([summarize(1 * H, []), summarize(9 * H, [iv(0, 9 * H, "away")])])
    assert fmt_pct(pooled.percent) == "10.0%"
    assert weighted([]).percent is None


def test_corrections():
    base = [iv(10, 20, "phone"), iv(30, 40, "away")]
    added = timeline.place(base, iv(15, 35, "other"), 100)
    assert [(e.start, e.end, e.label) for e in added] == [
        (10, 15, "phone"), (15, 35, "other"), (35, 40, "away")]
    split = timeline.place(base, iv(12, 14, "studying"), 100)
    assert [(e.start, e.end) for e in split] == [(10, 12), (12, 14), (14, 20), (30, 40)]
    assert len({e.id for e in split}) == 4
    covered = timeline.place(base, iv(0, 500, "break"), 100)
    assert [(e.start, e.end) for e in covered] == [(0, 100)]
    moved = timeline.place(base, Interval(5, 25, "phone", id=base[0].id), 100)
    assert [(e.start, e.end) for e in moved] == [(5, 25), (30, 40)]
    assert len(timeline.remove(base, base[0].id)) == 1
    assert [(e.start, e.end) for e in timeline.trim(base, 35)] == [(10, 20), (30, 35)]
    assert [(e.start, e.end) for e in base] == [(10, 20), (30, 40)]      # inputs untouched
    for a, b in ((20, 20), (30, 20), (100, 120)):
        with pytest.raises(ValueError):
            timeline.place(base, iv(a, b), 100)


def test_suggestions_follow_the_data():
    elapsed, events = day()
    assert "Review the 1 unlabelled pause (30 min)" not in suggestion(summarize(elapsed, events))  # 4 %
    assert "unlabelled" in suggestion(summarize(H, [iv(0, 10 * M)]))
    text = suggestion(summarize(H, [iv(0, 5 * M, "phone"), iv(10 * M, 12 * M, "phone")]))
    assert "7 min" in text and "twice" in text
    assert "Too short" in suggestion(summarize(M, []))
    assert "without a break" in suggestion(summarize(2 * H, []))


def test_durations():
    assert [fmt_dur(x * US) for x in (0, 59, 60, 90, 3600, 5400, 3599)] == [
        "0 s", "59 s", "1 min", "1 min 30 s", "1 h", "1 h 30 min", "59 min"]


# ---- storage ----------------------------------------------------------------

def add(store, start, elapsed, events, goal="Read"):
    s = Session(goal=goal, started_at=int(start.timestamp() * US), elapsed=elapsed, status="done")
    store.save(s, events)
    return s


def test_history_persists_and_seven_day_window(tmp_path):
    path, now = tmp_path / "h.sqlite3", datetime(2026, 5, 20, 15)
    store = Store(path)
    add(store, now, *day())
    add(store, now - timedelta(days=6), H, [])
    add(store, now - timedelta(days=7), H, [])
    store.close()
    store = Store(path)
    assert len(store.finished()) == 3
    recent = store.recent(7, now)
    assert len(recent) == 2
    assert fmt_pct(weighted([store.summary(s) for s in recent]).percent) == "72.0%"   # 9 / 12.5 h
    store.close()


def test_delete_leaves_no_text_behind(tmp_path):
    path = tmp_path / "d.sqlite3"
    store = Store(path)
    a = add(store, datetime.now(), H, [iv(0, M, "other", note="SECRETNOTE")], "SECRETGOAL")
    b = add(store, datetime.now(), H, [iv(0, M)])
    store.delete(a.id)
    assert [s.id for s in store.finished()] == [b.id] and store.events(a.id) == []
    assert b"SECRET" not in path.read_bytes()
    store.delete_all()
    assert store.finished() == [] and store.events(b.id) == []
    store.close()


def test_csv(tmp_path, store):
    add(store, datetime.now(), H, [iv(0, 6 * M, "other", note="=cmd()")], "Thesis, ch. 2")
    out = tmp_path / "x.csv"
    store.export_csv(out, include_text=True)
    rows = list(csv.DictReader(out.open(encoding="utf-8-sig")))
    assert [r["row"] for r in rows] == ["session", "event"]
    assert rows[0]["goal"] == "Thesis, ch. 2" and rows[0]["focused_pct"] == "90.0"
    assert rows[1]["note"] == "'=cmd()" and rows[1]["duration_s"] == "360.0"
    store.export_csv(out, include_text=False)
    assert "Thesis" not in out.read_text() and "cmd" not in out.read_text()


def test_settings_reject_nonsense(tmp_path):
    p = tmp_path / "s.json"
    p.write_text('{"away_s": -4, "phone_s": "x", "always_on_top": false, "clear_s": 8}')
    s = Settings.load(p)
    assert (s.away_s, s.phone_s, s.always_on_top, s.clear_s) == (1, 10, False, 8)
    s.save(p); assert Settings.load(p) == s
    p.write_text("broken"); assert Settings.load(p) == Settings()


# ---- live sessions with fake clocks -------------------------------------------

def play(live, clock, seconds, face=True, phone=False, step=0.3):
    for _ in range(round(seconds / step)):
        clock.run(step)
        live.observe(clock.now(), face, phone)
        live.tick()


def test_crash_recovery_is_conservative(store, clock):
    live = LiveSession.begin(store, Settings(), "x", 0, "camera", clock)
    play(live, clock, 60)
    play(live, clock, 30, phone=True)
    assert live.engine.status == "interrupted"
    saved = store.sessions("WHERE status='active'")[0].elapsed
    del live                                             # crash: finish() never ran
    clock.run(4000)
    s, = store.recover()
    assert s.status == "recovered" and s.elapsed == saved <= 90 * US
    e, = store.events(s.id)
    assert e.end == s.elapsed and e.label == "unresolved"
    assert store.recover() == []
    again = LiveSession.carry_on(store, Settings(), s, clock)
    clock.run(100); again.tick(); again.finish()
    m = store.summary(store.finished()[0])
    assert 3990 * US < m.unresolved < 4100 * US          # the gap is unresolved, not focus
    assert 155 * US < m.focused < 165 * US


def test_live_sleep_and_blinks(store, clock):
    live = LiveSession.begin(store, Settings(), "x", 0, "camera", clock)
    play(live, clock, 20)
    for _ in range(10):                                  # a phone detector that drops 1 in 3
        play(live, clock, .6, phone=True); play(live, clock, .3)
    play(live, clock, 3, phone=True)
    assert live.engine.status == "interrupted"
    assert live.engine.open.start == 20.4 * US          # the first sample with a phone
    live.act("still_studying")
    play(live, clock, .3); play(live, clock, 30, phone=True)   # one blink does not re-arm it
    assert live.engine.status == "running"
    play(live, clock, 10)
    clock.sleep(600); live.tick()
    assert live.engine.status == "interrupted" and "sleep" in live.engine.open.causes
    play(live, clock, 10)
    assert live.engine.status == "running"
    done = live.finish()
    m = store.summary(done)
    assert m.to_review == 1 and 600 * US <= m.unresolved < 602 * US


def test_manual_session_long_accounting(store, clock):
    live = LiveSession.begin(store, Settings(), "x", 0, "manual", clock)
    clock.run(8 * 3600); live.tick(); live.act("pause")
    assert live.summary().focused == 8 * H
    clock.run(3.5 * 3600); live.tick()
    done = live.finish()
    assert fmt_pct(store.summary(done).percent) == "69.6%"
    assert store.finished()[0].status == "done"
