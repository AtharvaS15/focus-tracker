"""The editable summary of one session."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QDateTime, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDateTimeEdit, QGridLayout, QHeaderView,
                               QLineEdit, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import timeline
from ..accounting import band, suggestion, summarize
from ..model import LABELS, OTHER, UNRESOLVED, US, Interval, fmt_dur, fmt_pct
from .pages import Page, scrolling
from .widgets import NAMES, Breakdown, Score, Swatch, TimelineBar, button, hhmm, label, row, rule, section


class ReviewPage(QWidget):
    done = Signal()
    delete = Signal(str)
    keep_going = Signal(str)

    def __init__(self, store, settings):
        super().__init__()
        self.settings = settings
        self.store, self.session, self.events = store, None, []
        self.current, self.adding, self.loading, self.undo_stack = None, False, False, []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        page = Page()
        outer.addWidget(scrolling(page))
        self.box = page.box
        self.title, self.sub = label("", "title", wrap=True), label("", "dim")
        head = QVBoxLayout()
        head.setSpacing(4)
        head.addWidget(self.title); head.addWidget(self.sub)
        self.box.addLayout(head)

        # numbers
        self.hero, self.adjusted = Score(60, False), Score(60, False)
        self.hero_note = label("", "dim", wrap=True)
        scores = QGridLayout()
        scores.setHorizontalSpacing(56); scores.setVerticalSpacing(0)
        for i, (score, name, hint) in enumerate((
                (self.hero, "Absolute", "of all elapsed time was focused"),
                (self.adjusted, "Adjusted", "of the time without planned breaks"))):
            scores.addWidget(label(name, "heading"), 0, i)
            scores.addWidget(score, 1, i, Qt.AlignmentFlag.AlignLeft)
            scores.addWidget(label(hint, "dim"), 2, i)
        scores.setColumnStretch(2, 1)
        self.box.addLayout(scores)
        self.box.addWidget(self.hero_note)
        self.values = {}
        frame, box = section()
        grid = QGridLayout()
        grid.setHorizontalSpacing(16); grid.setVerticalSpacing(1)
        for i, (key, name) in enumerate((("focused", "Focused"), ("elapsed", "Elapsed"), ("breaks", "Planned breaks"),
                                         ("longest", "Longest block"), ("count", "Interruptions"))):
            self.values[key] = label("", "value")
            grid.addWidget(label(name, "small"), 0, i)
            grid.addWidget(self.values[key], 1, i)
            grid.setColumnStretch(i, 1)
        box.addLayout(grid)
        self.box.addWidget(frame)

        # timeline
        frame, box = section()
        self.undo_button = button("Undo", self._undo, "link")
        self.add_button = button("Add interruption", self._start_adding)
        box.addLayout(row(label("Timeline", "heading"), None, self.undo_button, self.add_button))
        self.bar = TimelineBar()
        self.bar.selected.connect(self.select)
        box.addWidget(self.bar)
        self.legend_holder = QWidget()
        self.legend = QGridLayout(self.legend_holder)
        self.legend.setContentsMargins(0, 0, 0, 0)
        self.legend.setHorizontalSpacing(8)
        box.addWidget(self.legend_holder)
        self.table = QTableWidget(0, 4)
        self.table.setAccessibleName("Interruptions")
        self.table.setHorizontalHeaderLabels(["When", "Length", "Evidence", "Label"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setTabKeyNavigation(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        head = self.table.horizontalHeader()
        head.setHighlightSections(False)
        head.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._table_selected)
        box.addWidget(self.table)
        self.empty = label("No interruptions recorded. If one was missed, add it.", "dim")
        box.addWidget(self.empty)

        # editor
        self.editor, inner = section(spacing=8)
        self.editor_title = label("", "heading")
        self.evidence = label("", "dim", wrap=True)
        inner.addWidget(self.editor_title)
        inner.addWidget(self.evidence)
        self.start, self.end = QDateTimeEdit(), QDateTimeEdit()
        for w, name in ((self.start, "Start"), (self.end, "End")):
            w.setDisplayFormat("d MMM HH:mm:ss")
            w.setAccessibleName(name)
            w.setCurrentSection(QDateTimeEdit.Section.MinuteSection)
            w.editingFinished.connect(self._edited)
        self.kind = QComboBox()
        self.kind.setAccessibleName("Label")
        for key, name in LABELS.items():
            self.kind.addItem(name, key)
        self.kind.activated.connect(self._edited)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note, optional")
        self.note.setAccessibleName("Note")
        self.note.setMaxLength(500)
        self.note.editingFinished.connect(self._edited)
        line = row(label("From"), self.start, label("to"), self.end, self.kind, None)
        inner.addLayout(line)
        inner.addWidget(self.note)
        self.error = label("", wrap=True)
        inner.addWidget(self.error)
        self.save_new = button("Add", self._add, "primary")
        self.cancel_new = button("Cancel", self._cancel)
        self.remove_button = button("Remove", self._remove, "danger", "Counts this time as focused")
        self.trim_button = button("End session here", self._trim,
                                  hint="Cuts the session at the start of this interruption")
        inner.addLayout(row(self.save_new, self.cancel_new, self.remove_button, self.trim_button, None))
        box.addWidget(self.editor)
        self.box.addWidget(frame)

        # findings
        frame, box = section("Confirmed distractions")
        self.by_time, self.by_count = Breakdown(), Breakdown()
        grid = QGridLayout()
        grid.setHorizontalSpacing(40); grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1); grid.setColumnStretch(1, 1)
        grid.addWidget(label("By time", "small"), 0, 0); grid.addWidget(label("By frequency", "small"), 0, 1)
        grid.addWidget(self.by_time, 1, 0, Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.by_count, 1, 1, Qt.AlignmentFlag.AlignTop)
        box.addLayout(grid)
        self.box.addWidget(frame)
        frame, box = section("Suggestion")
        self.suggestion = label("", wrap=True)
        box.addWidget(self.suggestion)
        self.box.addWidget(frame)
        self.box.addStretch(1)
        outer.addWidget(rule())
        foot = QWidget()
        self.continue_button = button("Continue this session", lambda: self.keep_going.emit(self.session.id),
                                      hint="The time since it ended is added as unresolved")
        line = row(button("Delete session…", lambda: self.delete.emit(self.session.id), "danger"), None,
                   self.continue_button, button("Done", self.done.emit, "primary"))
        line.setContentsMargins(40, 12, 40, 16)
        foot.setLayout(line)
        outer.addWidget(foot)

    # ---- loading ----
    def load(self, session, can_continue: bool) -> None:
        self.session, self.events = session, self.store.events(session.id)
        self.undo_stack = []
        self.adding = False
        self.continue_button.setVisible(can_continue)
        self.current = next((e.id for e in self.events if e.label == UNRESOLVED), None)
        self.refresh()

    def refresh(self) -> None:
        s, m = self.session, summarize(self.session.elapsed, self.events)
        self.loading = True
        self.title.setText(s.goal)
        day = datetime.fromtimestamp(s.started_at / US)
        extra = " · ended unexpectedly" if s.status == "recovered" else ""
        self.sub.setText(f"{day:%A %d %B}, {hhmm(s, 0)} – {hhmm(s, s.elapsed)} · {s.mode.capitalize()}{extra}")
        for w, value in ((self.hero, m.percent), (self.adjusted, m.adjusted)):
            w.show_score(fmt_pct(value), band(value, m.elapsed, self.settings.score_low, self.settings.score_high))
        self.hero_note.setText(
            f"Provisional. {fmt_dur(m.unresolved)} still to review; up to {fmt_pct(m.best_case)} absolute if it was all studying."
            if m.provisional else "")
        self.hero_note.setVisible(m.provisional)
        self.values["focused"].setText(fmt_dur(m.focused))
        self.values["elapsed"].setText(fmt_dur(m.elapsed))
        self.values["breaks"].setText(fmt_dur(m.planned) if m.breaks else "None")
        self.values["longest"].setText(fmt_dur(m.longest))
        self.values["count"].setText(str(m.interruptions))
        while self.legend.count():
            self.legend.takeAt(0).widget().deleteLater()
        shown = [("focus", m.focused - m.by_label.get("studying", 0))] + [
            (k, m.by_label[k]) for k in ("studying", "phone", "break", "other", "conversation", "away", "unresolved") if k in m.by_label]
        for i, (key, us) in enumerate(shown):
            holder = QWidget()
            line = row(Swatch(key), label(NAMES[key]), label(fmt_dur(us), "dim"), None, spacing=6)
            line.setContentsMargins(0, 0, 0, 0)
            holder.setLayout(line)
            self.legend.addWidget(holder, i // 3, i % 3)
        self.bar.show_session(s, self.events, self.current)
        self.table.setRowCount(len(self.events))
        for r, e in enumerate(self.events):
            cells = [f"{hhmm(s, e.start, True)} – {hhmm(s, e.end, True)}", fmt_dur(e.end - e.start),
                     e.describe().capitalize() if e.causes else "", LABELS[e.label] if e.label != UNRESOLVED else "Needs review"]
            if e.note:
                cells[3] += f": {e.note}"
            for col, text in enumerate(cells):
                self.table.setItem(r, col, QTableWidgetItem(text))
        self.table.resizeRowsToContents()
        rows = min(8, len(self.events))
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height() + 4
                                  + sum(self.table.rowHeight(r) for r in range(rows)))
        self.table.setVisible(bool(self.events))
        self.empty.setVisible(not self.events)
        index = next((i for i, e in enumerate(self.events) if e.id == self.current), None)
        if index is None:
            self.table.clearSelection()
        else:
            self.table.selectRow(index)
        color = {"Phone": "phone", "Conversation": "conversation"}
        self.by_time.show_rows([(n, t, fmt_dur(t), color.get(n, "other")) for n, t, _ in m.by_time[:5]])
        self.by_count.show_rows([(n, k, f"{k}×", color.get(n, "other")) for n, _, k in m.by_count[:5]])
        self.suggestion.setText(suggestion(m))
        self.undo_button.setVisible(bool(self.undo_stack))
        self.add_button.setEnabled(s.elapsed >= 2 * US and not self.adding)
        self.loading = False
        self._show_editor()

    def _show_editor(self) -> None:
        e = next((e for e in self.events if e.id == self.current), None)
        self.editor.setVisible(self.adding or e is not None)
        self.error.hide()
        for w, on in ((self.save_new, self.adding), (self.cancel_new, self.adding),
                      (self.remove_button, not self.adding), (self.trim_button, not self.adding)):
            w.setVisible(on)
        if self.adding or e is None:
            return
        self.editor_title.setText("Correct this interruption")
        found = []
        if e.evidence:
            steps = e.evidence[:6]
            found.append("Camera: " + ", ".join(f"{state} at {hhmm(self.session, t, True)}" for t, state in steps)
                         + (" …" if len(e.evidence) > 6 else ""))
        if e.detected and e.detected != [e.start, e.end]:
            found.append(f"Originally {hhmm(self.session, e.detected[0], True)} – {hhmm(self.session, e.detected[1], True)}")
        self.evidence.setText(". ".join(found))
        self.evidence.setVisible(bool(found))
        self._fill(e.start, e.end, e.label, e.note)
        self.trim_button.setEnabled(e.start > 0)

    def _fill(self, start, end, kind, note) -> None:
        self.loading = True
        for w, us in ((self.start, start), (self.end, end)):
            w.setDateTime(QDateTime.fromMSecsSinceEpoch((self.session.started_at + us) // 1000))
            w.setProperty("exact", us)
            w.setProperty("shown", w.dateTime())
        self.kind.setCurrentIndex(self.kind.findData(kind))
        self.note.setText(note)
        self.loading = False

    def _time(self, w) -> int:
        """Session time in the field; an untouched field keeps its exact value."""
        if w.dateTime() == w.property("shown"):
            return w.property("exact")
        us = w.dateTime().toMSecsSinceEpoch() * 1000 - self.session.started_at
        # Fields show whole seconds, so snap to the session's own edges.
        if abs(us) < US:
            return 0
        return self.session.elapsed if abs(us - self.session.elapsed) < US else us

    # ---- selecting ----
    def select(self, interval_id: str) -> None:
        self.current, self.adding = interval_id, False
        self.refresh()

    def _table_selected(self) -> None:
        r = self.table.currentRow()
        if not self.loading and self.table.selectedItems() and self.events[r].id != self.current:
            self.select(self.events[r].id)

    # ---- changing ----
    def _commit(self, events, elapsed=None) -> None:
        self.undo_stack.append((self.events, self.session.elapsed, self.current))
        self._write(events, self.session.elapsed if elapsed is None else elapsed)

    def _write(self, events, elapsed) -> None:
        self.events, self.session.elapsed = events, elapsed
        self.store.save(self.session, events)
        self.refresh()

    def _undo(self) -> None:
        if self.undo_stack:
            events, elapsed, self.current = self.undo_stack.pop()
            self._write(events, elapsed)

    def _edited(self, *_) -> None:
        e = next((e for e in self.events if e.id == self.current), None)
        if self.loading or self.adding or e is None:
            return
        new = Interval(self._time(self.start), self._time(self.end), self.kind.currentData(), e.source, e.causes,
                       self.note.text().strip(), e.evidence, e.detected or [e.start, e.end], e.id)
        if (new.start, new.end, new.label, new.note) == (e.start, e.end, e.label, e.note):
            return
        self._place(new)

    def _place(self, new) -> None:
        try:
            events = timeline.place(self.events, new, self.session.elapsed)
        except ValueError as problem:
            self.error.setText(str(problem))
            self.error.show()
            return
        self.current, self.adding = new.id, False
        self._commit(events)

    def _start_adding(self) -> None:
        self.adding, self.current = True, None
        self.refresh()
        end = self.session.elapsed
        start = max(0, end - 5 * 60 * US)
        self.editor_title.setText("Add a missed interruption")
        self.evidence.setText("It replaces any part of other interruptions that it overlaps.")
        self.evidence.show()
        self._fill(start, end, OTHER, "")
        self.start.setFocus()

    def _add(self) -> None:
        a, b = self._time(self.start), self._time(self.end)
        self._place(Interval(a, b, self.kind.currentData(), "user", ["added"], self.note.text().strip()))

    def _cancel(self) -> None:
        self.adding = False
        self.refresh()

    def _remove(self) -> None:
        gone, self_events = self.current, self.events
        events = timeline.remove(self_events, gone)
        self._commit(events)
        self.current = None
        self.refresh()

    def _trim(self) -> None:
        e = next(e for e in self.events if e.id == self.current)
        self._commit(timeline.trim(self.events, e.start), e.start)
        self.current = None
        self.refresh()
