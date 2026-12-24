"""The stopwatch. One window with two shapes: a large timer, and a compact one to keep
beside your work. Prompts and the live camera view open underneath the time and make the
window taller; they never open a window of their own and never take the keyboard."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QProgressBar, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from .. import mac
from ..accounting import band
from ..explain import CUE as PENDING
from ..model import (AWAY, BREAK, OTHER, PHONE, STUDYING, TALK, UNRESOLVED, US, fmt_clock, fmt_dur, fmt_pct)
from .live_view import LiveView
from .widgets import ControlButton, Dot, IconButton, Score, Stopwatch, button, hhmm, label, row, rule

PENDING_SHOWN = 3 * US
STALE = 2 * US                            # the shown time is recomputed at least this often
MARGIN = 12                               # kept free around a window that is moved back into view
METRICS = {"absolute": ("Absolute", "abs", "Focused time as a share of all elapsed time"),
           "adjusted": ("Adjusted", "adj", "Focused time as a share of elapsed time without planned breaks")}
# One extra way out of a false alarm, depending on what caused it.
FIXES = (({"phone"}, "resting", "That is my phone resting on the desk",
          "Restores the time and ignores the phone in this place"),
         ({"talk", "speech"}, "aloud", "I am reading aloud. Ignore it this session",
          "Restores the time and ignores speech while you face the screen, until the session ends"),
         ({"down", "side"}, "facing", "I am facing the screen now. Use this posture",
          "Restores the time and takes your posture right now as the normal one"))


class Shape:
    """Measures of the two window shapes."""
    def __init__(self, least, usual, side, top, bar):
        self.least, self.usual, self.side, self.top, self.bar = QSize(*least), QSize(*usual), side, top, bar


LARGE = Shape((600, 460), (860, 640), 40, 16, 52)
COMPACT = Shape((240, 152), (320, 176), 16, 10, 60)
ARROW = 24                            # height of the row with the chevron in the compact shape


def onto_screen(want: QRect, screens: list[QRect]) -> QRect:
    """The rectangle, moved and if needed shrunk so that all of it is on one screen: the
    one it overlaps most, or the first if its own is no longer connected."""
    def shared(s): return max(0, (o := s.intersected(want)).width()) * max(0, o.height())
    home = max(screens, key=shared)
    w, h = min(want.width(), home.width()), min(want.height(), home.height())
    if not shared(home):                  # its screen is gone: top right, out of the way
        return QRect(home.right() - w - MARGIN + 1, home.top() + MARGIN, w, h)
    return QRect(min(max(want.x(), home.left()), home.right() - w + 1),
                 min(max(want.y(), home.top()), home.bottom() - h + 1), w, h)


def read_place(raw: dict, least: QSize) -> QRect | None:
    try:
        x, y, w, h = (int(raw[k]) for k in "xywh")
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    ok = max(abs(x), abs(y)) < 100_000 and 0 < w < 20_000 and 0 < h < 20_000
    return QRect(x, y, max(w, least.width()), max(h, least.height())) if ok else None


class Line(QLabel):
    """One line that ends in an ellipsis where the window is too narrow for it."""
    def __init__(self, role: str = "dim"):
        super().__init__()
        self.setProperty("role", role)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def minimumSizeHint(self) -> QSize:
        return QSize(20, super().minimumSizeHint().height())

    def paintEvent(self, _):
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        p.drawText(self.rect(), self.alignment() | Qt.AlignmentFlag.AlignVCenter, text)


class WrapButton(QPushButton):
    """A quiet button whose words may take two lines."""
    def __init__(self, text: str, slot, hint: str = ""):
        super().__init__(text)
        self.setAutoDefault(False)
        self.setToolTip(hint)
        self.setAccessibleDescription(hint)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.clicked.connect(lambda *_: slot())

    def _bounds(self, width: int) -> QRect:
        return self.fontMetrics().boundingRect(QRect(0, 0, width, 500), Qt.TextFlag.TextWordWrap, self.text())

    def heightForWidth(self, width: int) -> int:
        return self._bounds(width).height() + 8

    def sizeHint(self) -> QSize:
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 2, self.fontMetrics().height() + 8)

    def minimumSizeHint(self) -> QSize:
        return QSize(100, self.fontMetrics().height() + 8)

    def paintEvent(self, _):
        from . import theme
        p = QPainter(self)
        font = self.font()
        font.setUnderline(self.underMouse() or self.hasFocus())
        p.setFont(font)
        p.setPen(theme.c("ink" if self.underMouse() or self.hasFocus() else "dim"))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, self.text())


class TimerWindow(QWidget):
    toggle = Signal()
    finish = Signal()
    stop_camera = Signal()
    start_camera = Signal()
    go_manual = Signal()
    labelled = Signal(str, str, object)       # interval id, label, note or None
    resting = Signal(str)
    aloud = Signal(str)
    facing = Signal(str)
    second = Signal(str)
    diagnose = Signal()
    pinned = Signal(bool)
    viewing = Signal(bool)                    # is anybody looking at the live view?
    changed = Signal()                        # a display preference to be saved

    def __init__(self, link, settings):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.ExpandedClientAreaHint
                         | Qt.WindowType.NoTitleBarBackgroundHint)
        self.settings = settings
        self.setWindowTitle("Focus Tracker")
        self.subject = None                   # interval the prompt is about
        self.subject_label = UNRESOLVED
        self.dismissed: set[str] = set()
        self.live = None
        self.shape, self.compact = LARGE, False
        self.base = LARGE.usual               # size without prompts and camera view
        self.view_open = False
        self.has_view = False                 # a camera session has a live view, whatever the camera is doing
        self._was_viewing = False
        self._fitting = False
        self._home: tuple[int, int] | None = None     # (wanted y, y it was moved to) while there was no room below
        self._mode_after_full: bool | None = None
        self._focused_at = (0, 0, False)      # session time, focused time then, and is it growing
        self._drag: QPoint | None = None
        self.on_close = None
        self.is_paced = lambda: True          # tests stop the clockwork and drive time themselves
        self.on_stale = lambda: None

        self._build(link)
        self.beat = QTimer(self)              # moves the tenths, only while they are visible
        self.beat.setSingleShot(True)
        self.beat.timeout.connect(self._beat)
        self._shortcuts()
        self._dress(False)
        app = QGuiApplication.instance()
        app.screenRemoved.connect(lambda *_: QTimer.singleShot(400, self, self.keep_on_screen))
        app.screenAdded.connect(lambda *_: QTimer.singleShot(400, self, self.keep_on_screen))

    # ---- building ----
    def _build(self, link) -> None:
        A = Qt.AlignmentFlag
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # the time
        self.top = QWidget()
        self.top_box = box = QVBoxLayout(self.top)
        box.setSpacing(0)
        self.simulated = label("SIMULATED DATA. Not your history.", "small")
        self.simulated.setVisible(link.simulated)
        self.goal = Line("dim")
        self.stopwatch = Stopwatch()
        self.stopwatch.laid_out.connect(self._follow_digits)
        self.focused = self.stopwatch
        self.target_bar = QProgressBar()
        self.target_bar.setTextVisible(False)
        self.target_bar.setFixedHeight(2)
        self.target_bar.setAccessibleName("Progress to your focus target")
        self.elapsed_name, self.elapsed = label("Elapsed", "dim"), label("0:00:00", "clock2")
        self.elapsed.setAccessibleName("Elapsed time")
        self.percent, self.score_note = Score(), label("", "dim")
        self.percent.clicked.connect(self.switch_metric)
        self.figures, self.gap_d = QWidget(), QWidget()
        line = row(self.elapsed_name, self.elapsed, self.gap_d, self.percent, self.score_note)
        line.setContentsMargins(0, 0, 0, 0)
        self.figures.setLayout(line)
        self.dot, self.status = Dot(), Line("dim")
        self.status.setAccessibleName("Status")
        self.status_row = QWidget()
        line = row(None, self.dot, self.status, None, spacing=7)
        line.setContentsMargins(0, 0, 0, 0)
        self.status_row.setLayout(line)
        self.target_text = label("", "small")
        self.main = ControlButton("Pause", self.toggle.emit, True, {"Pause": "pause", "Resume": "play"}, "Pause or resume (P)")
        self.done = ControlButton("Finish", self.finish.emit, False, {"Finish": "stop", "Save again": "stop"},
                                  "End the session and open the summary (⌘↩)")
        self.controls = QWidget()
        line = row(self.main, self.done, spacing=14)
        line.setContentsMargins(0, 0, 0, 0)
        self.controls.setLayout(line)
        box.addWidget(self.simulated, 0, A.AlignHCenter)
        box.addWidget(self.goal, 0, A.AlignHCenter)
        box.addStretch(3)
        box.addWidget(self.stopwatch, 100)
        self.gap_a, self.gap_b, self.gap_c, self.gap_e, self.gap_f = (QWidget() for _ in range(5))      # their heights follow the shape
        box.addWidget(self.gap_a)
        box.addWidget(self.target_bar, 0, A.AlignHCenter)
        box.addWidget(self.gap_b)
        box.addWidget(self.figures, 0, A.AlignHCenter)
        box.addWidget(self.gap_e)
        box.addWidget(self.status_row)
        box.addWidget(self.gap_f)
        box.addWidget(self.target_text, 0, A.AlignHCenter)
        box.addWidget(self.gap_c)
        box.addWidget(self.controls, 0, A.AlignHCenter)
        self.gap_g = QWidget()
        box.addWidget(self.gap_g)
        self.chevron = IconButton("down", "Show the camera view", "Show the camera view (C)", self.switch_view, 32, "ink")
        self.chevron.hide()
        box.addWidget(self.chevron, 0, A.AlignHCenter)      # directly beneath the controls in both shapes
        box.addStretch(4)
        outer.addWidget(self.top, 1)

        # the bar
        self.bar = QWidget()
        self.camera_dot, self.camera_text = Dot(), label("", "small")
        self.camera_button = button("Stop camera", self._camera_pressed, "tiny")
        self.camera_row = QWidget()
        line = row(self.camera_dot, self.camera_text, self.camera_button, None, spacing=7)
        line.setContentsMargins(0, 0, 0, 0)
        self.camera_row.setLayout(line)
        self.light = Dot()                    # the camera in the compact shape
        self.pin = IconButton("pin", "Keep above other windows", slot=None, size=26)
        self.pin.setCheckable(True)
        self.pin.toggled.connect(self._pin)
        self.shape_button = IconButton("compact", "Compact timer", "Compact timer (M)", self.switch_shape, 26)
        self.full_button = IconButton("full", "Full screen", "Full screen (F)", self.switch_full, 26)
        self.left, self.right = QWidget(), QWidget()
        self.left_box, self.right_box = QHBoxLayout(self.left), QHBoxLayout(self.right)
        for side, inner in ((self.left, self.left_box), (self.right, self.right_box)):
            inner.setContentsMargins(0, 0, 0, 0)
            inner.setSpacing(8)
            side.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)   # so that both are equal
        self.right_box.addStretch(1)
        self.left_box.addStretch(1)
        for w in (self.pin, self.shape_button, self.full_button):
            self.right_box.addWidget(w)
        self.bar_rows = QVBoxLayout(self.bar)
        self.bar_rows.setContentsMargins(0, 0, 0, 0)
        self.bar_rows.setSpacing(0)
        self.bar_box = QHBoxLayout()
        self.bar_box.setSpacing(4)
        self.bar_box.addWidget(self.left, 1)
        self.bar_box.addWidget(self.right, 1)
        self.bar_rows.addLayout(self.bar_box, 1)
        outer.addWidget(self.bar)

        # what needs an answer
        self.notes = QWidget()
        self.notes_box = QVBoxLayout(self.notes)
        self.notes_box.setSpacing(12)
        self.trouble, inner = self._note()
        self.trouble_text = label("", wrap=True)
        inner.addWidget(self.trouble_text)
        inner.addLayout(row(button("Try again", self.start_camera.emit), button("Continue manually", self.go_manual.emit, "link"), None))
        self.unsaved, inner = self._note()
        self.unsaved_text = label("", wrap=True)
        inner.addWidget(self.unsaved_text)
        self._build_prompt()
        outer.addWidget(self.notes)

        # the live view
        self.holder = QWidget()
        self.holder_box = QVBoxLayout(self.holder)
        self.holder_box.setSpacing(6)
        self.view = LiveView(link, self.settings)
        self.labels_button = button("", self.switch_labels, "tiny", "Outlines and names on the picture (A)")
        self.foot = row(None, self.labels_button)
        self.holder_box.addWidget(self.view, 1)
        self.holder_box.addLayout(self.foot)
        self.holder.hide()
        outer.addWidget(self.holder)

    def _note(self) -> tuple[QFrame, QVBoxLayout]:
        f = QFrame()
        f.setProperty("role", "plain")
        box = QVBoxLayout(f)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        box.addWidget(rule())
        box.addSpacing(2)
        self.notes_box.addWidget(f)
        f.hide()
        return f, box

    def _build_prompt(self) -> None:
        self.prompt, inner = self._note()
        self.prompt_text = label("", "heading", wrap=True)
        self.prompt_detail = label("", "dim", wrap=True)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(self.prompt_text); words.addWidget(self.prompt_detail)
        inner.addLayout(words)
        self.chip_grid = QGridLayout()
        self.chip_grid.setSpacing(6)
        self.chip_plan = (0, 0)               # columns, buttons
        self.chips = {}
        for key, text in ((STUDYING, "Still studying"), (PHONE, "Phone"), (TALK, "Conversation"), (BREAK, "Break"), (AWAY, "Away"),
                          (OTHER, "Other…"), ("later", "Review later")):
            self.chips[key] = b = button(text, lambda k=key: self._chip(k), "chip")
            b.setParent(self.prompt)
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        inner.addLayout(self.chip_grid)
        self.note = QLineEdit()
        self.note.setPlaceholderText("What was it? Press Return to save")
        self.note.setAccessibleName("Note for other interruption")
        self.note.returnPressed.connect(self._note_done)
        inner.addWidget(self.note)
        self.fix = "resting"
        self.rest = WrapButton("", self._rest)
        self.offer_second = lambda: False     # the app knows whether a second screen is set
        self.screen = WrapButton("That is my second screen. Remember it", lambda: self.second.emit(self.subject),
                                 "Restores the time and stops reporting that direction")
        self.more = label("", "small")
        for w in (self.rest, self.screen, self.more):
            inner.addWidget(w)

    def _shortcuts(self) -> None:
        for keys, slot in ((Qt.Key.Key_P, self.toggle.emit), (Qt.Key.Key_D, self.diagnose.emit),
                           (Qt.Key.Key_C, self.switch_view), (Qt.Key.Key_A, self.switch_labels),
                           (Qt.Key.Key_M, self.switch_shape), (Qt.Key.Key_F, self.switch_full),
                           (Qt.Key.Key_S, self.switch_metric), (Qt.Key.Key_Escape, self._escape),
                           ("Ctrl+Return", self.finish.emit)):
            QShortcut(QKeySequence(keys), self, slot)

    # ---- the two shapes ----
    def _dress(self, compact: bool) -> None:
        """Arrange the same widgets for one of the shapes."""
        self.compact, self.shape = compact, COMPACT if compact else LARGE
        s, side = self.shape, self.shape.side
        self.setAttribute(Qt.WidgetAttribute.WA_ContentsMarginsRespectsSafeArea, not compact)
        self.top_box.setContentsMargins(side, s.top, side, 0)
        self._size_bar()
        self.bar_box.setContentsMargins(*((side - 4, 0, side - 4, 2) if compact else (20, 0, 16, 8)))
        self.notes_box.setContentsMargins(side, 2, side, 14)
        self.holder_box.setContentsMargins(side, 2, side, 8)
        for w, high in ((self.gap_a, 2 if compact else 18), (self.gap_b, 4 if compact else 18), (self.gap_c, 0 if compact else 34),
                        (self.gap_e, 0 if compact else 12), (self.gap_f, 0 if compact else 6), (self.gap_g, 0 if compact else 10)):
            w.setFixedHeight(high)
        self.gap_d.setFixedWidth(2 if compact else 14)
        for w in (self.main, self.done):
            w.set_small(compact)
        self.controls.layout().setSpacing(8 if compact else 14)
        self.chevron.setFixedSize(*((ARROW, ARROW) if compact else (32, 32)))
        if compact:
            self.left_box.insertWidget(0, self.light, 0, Qt.AlignmentFlag.AlignVCenter)
            self.bar_box.insertWidget(1, self.controls)
            self.bar_rows.addWidget(self.chevron, 0, Qt.AlignmentFlag.AlignHCenter)
            self.foot.insertWidget(0, self.camera_row)
        else:
            self.top_box.removeWidget(self.controls)
            self.top_box.insertWidget(self.top_box.indexOf(self.gap_c) + 1, self.controls, 0, Qt.AlignmentFlag.AlignHCenter)
            self.top_box.removeWidget(self.chevron)
            self.top_box.insertWidget(self.top_box.indexOf(self.gap_g) + 1, self.chevron, 0, Qt.AlignmentFlag.AlignHCenter)
            self.left_box.insertWidget(0, self.camera_row)
        for w in (self.goal, self.elapsed_name, self.full_button):
            w.setVisible(not compact)
        self.pin.setVisible(compact)
        self.zoom = 0.0
        self._size_text(1.0)
        self.figures.layout().setSpacing(6 if compact else 9)
        self.shape_button.show_icon("expand" if compact else "compact", "Large timer" if compact else "Compact timer",
                                    "Large timer (M)" if compact else "Compact timer (M)")
        self.setMinimumSize(s.least)
        self._show_metric()

    def _size_bar(self) -> None:
        self.bar_high = self.shape.bar - (ARROW if self.compact and not self.has_view else 0)
        self.bar.setFixedHeight(self.bar_high)

    def _offer_view(self, on: bool) -> None:
        """The chevron belongs to camera sessions, also while the camera starts, fails or is off."""
        self._show(self.chevron, on)
        if on == self.has_view:
            return
        self.has_view = on
        self._size_bar()
        if not on:
            self.set_view(False)
        self.fit()

    def _size_text(self, zoom: float) -> None:
        """The small lines grow a little with very large numerals."""
        if zoom == self.zoom:
            return
        self.zoom = zoom
        big, small = (13, 11) if self.compact else (round(20 * zoom), round(13 * zoom))
        for w, size in ((self.elapsed, big), (self.elapsed_name, small), (self.score_note, small), (self.status, small),
                        (self.goal, small), (self.target_text, round(12 * zoom))):
            w.setStyleSheet(f"font-size: {size}px")
        self.percent.set_pixels(big)

    def _follow_digits(self, width: float, size: float) -> None:
        self.target_bar.setFixedWidth(max(60, round(width)))
        if not self.compact:
            self._size_text(min(2.0, max(1.0, round(size / 160 * 4) / 4)))

    def switch_shape(self) -> None:
        self.set_shape(not self.compact)

    def set_shape(self, compact: bool) -> None:
        if compact == self.compact:
            return
        if self.isFullScreen():               # macOS takes a moment to leave full screen
            self._mode_after_full = compact
            self.showNormal()
            return
        self.remember_place()
        self.settings.compact = compact
        self._dress(compact)
        self._place()
        self._native()
        if self.live:
            self.refresh(self.live, self.view.link)
        self.main.setFocus()                  # moving the buttons sent the focus elsewhere
        self.changed.emit()

    def _place(self) -> None:
        """Take up the remembered place of this shape."""
        self._home = None
        saved = read_place(self.settings.compact_place if self.compact else self.settings.window_place, self.shape.least)
        screens = [s.availableGeometry() for s in QGuiApplication.screens()]
        if saved is None:
            here = QWidget.screen(self).availableGeometry()
            size = self.shape.usual
            saved = QRect(here.right() - size.width() - 24, here.top() + 24, *size.toTuple()) if self.compact else QRect(
                here.center() - QPoint(size.width() // 2, size.height() // 2), size)
        want = onto_screen(saved, screens)
        self.base = want.size()
        self._fitting = True
        self.setMinimumSize(self.shape.least)
        self.setGeometry(want)
        self._fitting = False
        self.fit()

    def remember_place(self) -> None:
        """Where this shape is, without whatever is open underneath the time."""
        if not self.isVisible() or self.windowState() & (Qt.WindowState.WindowFullScreen | Qt.WindowState.WindowMaximized):
            return
        g = self.geometry()
        y = self._home[0] if self._home and self._home[1] == g.y() else g.y()
        place = dict(x=g.x(), y=y, w=self.base.width(), h=self.base.height())
        if self.compact:
            self.settings.compact_place = place
        else:
            self.settings.window_place = place

    def keep_on_screen(self) -> None:
        """A monitor was connected or removed."""
        if self.isVisible() and not self.isFullScreen():
            g = onto_screen(self.geometry(), [s.availableGeometry() for s in QGuiApplication.screens()])
            if g != self.geometry():
                self._home = None
                self.setGeometry(g)
                self.fit()

    def _native(self) -> None:
        """What Qt cannot say to macOS. Changing a flag brings the round buttons back."""
        handle = self.windowHandle()
        if handle is None:
            return
        on_top = self.compact and self.pin.isChecked()
        handle.setFlag(Qt.WindowType.WindowStaysOnTopHint, on_top)
        if QGuiApplication.platformName() == "cocoa":
            mac.black_title_bar(self.winId())
            mac.float_over_full_screen(self.winId(), on_top)
            self._buttons()

    def _buttons(self) -> None:
        """Resizing brings them back as well, so this follows every new size."""
        if QGuiApplication.platformName() == "cocoa" and self.windowHandle() and not self.isFullScreen():
            mac.show_window_buttons(self.winId(), not self.compact)

    def _pin(self, on: bool) -> None:
        self._native()
        self.pinned.emit(on)

    def switch_full(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        elif self.compact:
            self.set_shape(False)
            self.showFullScreen()
        else:
            self.remember_place()
            self.showFullScreen()

    def _escape(self) -> None:
        if self.isFullScreen():
            self.showNormal()

    # ---- fitting everything in ----
    def _notes_height(self, width: int) -> int:
        if not any(w.isVisibleTo(self.notes) for w in (self.trouble, self.unsaved, self.prompt)):
            return 0
        inner = width - 2 * self.shape.side
        shown = [c for c in self.chips.values() if c.isVisibleTo(self.prompt)]
        columns = len(shown) if inner >= 620 else 3 if inner >= 280 else 2
        if (columns, len(shown)) != self.chip_plan:
            self.chip_plan = (columns, len(shown))
            for i, chip in enumerate(shown):
                self.chip_grid.addWidget(chip, i // columns, i % columns)
            for i in range(len(self.chips)):
                self.chip_grid.setColumnStretch(i, 1 if i < columns else 0)
        for w in (self.trouble, self.unsaved, self.prompt):      # hidden and shown parts count at once
            w.layout().invalidate()
            w.updateGeometry()
        self.notes_box.invalidate()
        return max(self.notes_box.totalHeightForWidth(width), self.notes_box.totalMinimumSize().height())

    def _view_height(self, width: int) -> int:
        if not self.view_open:
            return 0
        return self.view.height_for(width - 2 * self.shape.side) + 44

    def _windowed(self) -> bool:
        return not self.windowState() & (Qt.WindowState.WindowFullScreen | Qt.WindowState.WindowMaximized)

    def fit(self) -> None:
        """Give prompts and the camera view their height, by making the window taller where
        there is room and by making the time smaller where there is none."""
        if self._fitting:
            return
        self._fitting = True
        try:
            width = self.width()
            notes, view = self._notes_height(width), self._view_height(width)
            self.notes.setVisible(notes > 0)
            self.notes.setFixedHeight(notes)
            self.holder.setVisible(self.view_open)
            self.view.arrange(width - 2 * self.shape.side)
            self._show_labels_button()
            fixed = self.bar_high + self.contentsMargins().top()      # macOS keeps a strip for the round buttons
            least = self.shape.least.height() - fixed
            if not self._windowed():
                self.top.setMinimumHeight(least); self.top.setMaximumHeight(16777215)
                self.holder.setFixedHeight(min(view, round(.42 * self.height())))
                return
            self.holder.setMinimumHeight(0); self.holder.setMaximumHeight(16777215)
            room = QWidget.screen(self).availableGeometry()
            want = self.base.height() + notes + view
            total = min(want, room.height())
            spare = view - self.view.least_for(width - 2 * self.shape.side) - 44 if view else 0
            top = max(least, self.base.height() - fixed - max(0, want - total - spare))
            if self.view_open:                # the time keeps its place, the picture takes the rest
                self.top.setFixedHeight(top)
            else:
                self.top.setMinimumHeight(least); self.top.setMaximumHeight(16777215)
            floor = least + fixed + notes + (180 if self.view_open else 0)
            total = max(total, floor)
            at = self.geometry()              # not x() and y(): those include a frame
            y = at.y()
            if self._home and self._home[1] == y:
                y = self._home[0]
            up = max(room.top(), min(y, room.bottom() + 1 - total)) if notes or view else y
            self._home = (y, up) if up != y else None
            self.setMinimumHeight(min(floor, room.height()))
            if (at.y(), at.height()) != (up, total):
                self.setGeometry(at.x(), up, width, total)
        finally:
            self._fitting = False

    def resizeEvent(self, event) -> None:
        if not self._fitting and self._windowed() and self.isVisible():     # the user drags an edge
            width = self.width()
            notes = self._notes_height(width)
            self.notes.setFixedHeight(notes)
            self.view.arrange(width - 2 * self.shape.side)
            self._show_labels_button()
            self.base = QSize(width, self.base.height() if self.view_open else max(self.shape.least.height(), self.height() - notes))
        QTimer.singleShot(0, self, self._shape_digits)
        QTimer.singleShot(0, self, self._buttons)
        self._shape_digits()
        super().resizeEvent(event)

    def _shape_digits(self) -> None:
        """No taller than the numerals can be at this width, so that the lines stay close."""
        width = self.width() - 2 * self.shape.side
        tall = self.stopwatch.size_for(width, 10_000) * self.stopwatch._cap + 8
        self.stopwatch.setMaximumHeight(max(26, round(tall)))

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            if self._mode_after_full is not None and not self.isFullScreen():
                mode, self._mode_after_full = self._mode_after_full, None
                QTimer.singleShot(0, self, lambda: self.set_shape(mode))
            full = self.isFullScreen()
            self.full_button.show_icon("compact" if full else "full", "Leave full screen" if full else "Full screen",
                                       "Leave full screen (F)" if full else "Full screen (F)")
            self.fit()
            self._look()

    # ---- the live view ----
    def switch_view(self) -> None:
        self.set_view(not self.view_open)

    def set_view(self, on: bool) -> None:
        if on == self.view_open or on and not self.has_view:
            return
        self.view_open = on
        self.chevron.show_icon("up" if on else "down", f"{'Hide' if on else 'Show'} the camera view",
                               f"{'Hide' if on else 'Show'} the camera view (C)")
        if on and self.live:
            self.view.refresh(self.live)
        if not on:
            self.view.clear()
        self.fit()
        self._look()

    def _exposed(self) -> bool:
        handle = self.windowHandle()
        return self.isVisible() and not self.isMinimized() and handle is not None and handle.isExposed()

    def watching(self) -> bool:
        return self.view_open and self._exposed()

    def _look(self) -> None:
        """Tell the camera whether pictures are wanted, and move the tenths only if seen."""
        now = self.watching()
        if now != self._was_viewing:
            self._was_viewing = now
            self.viewing.emit(now)
        if self._exposed():
            self._start_beat()
        else:
            self.beat.stop()

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Expose:        # covered, uncovered, or on another desktop
            QTimer.singleShot(0, self, self._look)
        return False

    def switch_labels(self) -> None:
        self.settings.annotations = not self.settings.annotations
        self._show_labels_button()
        if not self.settings.annotations:
            self.view.preview.boxes = []
            self.view.preview.update()
        self.viewing.emit(self.watching())            # other objects are looked up only to be shown
        self.changed.emit()

    def _show_labels_button(self) -> None:
        narrow = self.width() < 300
        self._show(self.camera_text, not (narrow and self.camera_button.isVisibleTo(self.camera_row)))   # the button tells
        what = "labels" if self.width() < 360 else "annotations"
        self.labels_button.setText(f"{'Hide' if self.settings.annotations else 'Show'} {what}")

    def show_sample(self, detection) -> None:
        if self.watching():
            self.view.show_sample(detection)

    # ---- display ----
    def open_for(self, session, on_top: bool) -> None:
        self.dismissed.clear()
        self.subject = None
        self.live = None
        self.goal.setText(session.goal)
        self.goal.setToolTip(session.goal)
        self.stopwatch.setToolTip(session.goal)
        self.stopwatch.set_tenths(self.settings.tenths)
        self._show(self.prompt, False)
        self.view_open = False
        self.view.clear()
        self.chevron.show_icon("down", "Show the camera view", "Show the camera view (C)")
        self._show_labels_button()
        self._dress(self.settings.compact)
        self.pin.blockSignals(True)
        self.pin.setChecked(on_top)
        self.pin.blockSignals(False)
        self._place()
        self.show()
        self.windowHandle().installEventFilter(self)
        self._native()
        self.main.setFocus()

    def refresh(self, live, link) -> None:
        self.live = live
        engine, session, now = live.engine, live.session, live.now()
        s = live.summary()
        self._focused_at = (now, s.focused, engine.status == "running")
        self.stopwatch.set_time(s.focused)
        self.elapsed.setText(fmt_clock(s.elapsed))
        self._show_score(s)
        for w in (self.target_bar, self.target_text):
            self._show(w, session.target > 0 and not (self.compact and w is self.target_text))
        if session.target:
            self.target_bar.setValue(min(100, int(100 * s.focused / session.target)))
            left = session.target - s.focused
            self.target_text.setText(f"{fmt_dur(-(-left // (60 * US)) * 60 * US)} to your target" if left > 0 else "Target reached")
        self._status(live, link, now)
        self._camera(session, engine, link)
        self._prompt(live)
        self._saving(live)
        if self.watching():
            self.view.refresh(live)
        self._refit()
        self._start_beat()

    def _refit(self) -> None:
        """Only if what is open underneath needs another height than it has."""
        need = self._notes_height(self.width())
        if need != (self.notes.height() if self.notes.isVisibleTo(self) else 0):
            self.fit()

    def _show_score(self, s) -> None:
        metric = self.settings.metric if self.settings.metric in METRICS else "absolute"
        value = s.score(metric)
        self.percent.show_score(fmt_pct(value), band(value, s.elapsed, self.settings.score_low, self.settings.score_high))
        long, short, hint = METRICS[metric]
        note = short if self.compact else long + (", provisional" if s.provisional else "")
        if self.score_note.text() != note:
            self.score_note.setText(note)
        hint += ". Click to change." + (" Provisional until every pause has an answer." if s.provisional else "")
        if self.percent.toolTip() != hint:
            self.percent.setToolTip(hint)
            self.score_note.setToolTip(hint)
            self.percent.setAccessibleDescription(hint)

    def _show_metric(self) -> None:
        if self.live:
            self._show_score(self.live.summary())

    def switch_metric(self) -> None:
        self.settings.metric = "absolute" if self.settings.metric == "adjusted" else "adjusted"
        self._show_metric()
        self.changed.emit()

    # The tenths move by themselves between two refreshes, on arithmetic alone.
    def _start_beat(self) -> None:
        if self.beat.isActive() or not (self._focused_at[2] and self.settings.tenths and self.live
                                        and self.is_paced() and self._exposed()):
            return
        self.beat.start(103 - self.stopwatch.us // 1000 % 100)

    def _beat(self) -> None:
        then, focused, running = self._focused_at
        if not running or not self.live or self.live.engine.finished or not self.is_paced():
            return
        passed = self.live.now() - then
        if passed > STALE:                    # the Mac slept or the app hung: do not guess
            self.on_stale()
        else:
            self.stopwatch.set_time(focused + passed)
        self._start_beat()

    def _saving(self, live) -> None:
        over = live.engine.finished
        self.main.setEnabled(not over)
        self.done.setText("Save again" if over else "Finish")
        self._show(self.unsaved, bool(live.save_error))
        if live.save_error:
            self.unsaved_text.setText(
                f"This session is finished but not saved ({live.save_error}). It is kept here. "
                "Free some disk space or close other programs using the file, then press Save again."
                if over else
                f"Recent changes are not saved ({live.save_error}). Timing continues and saving is retried.")

    def _status(self, live, link, now) -> None:
        e, open_ = live.engine, live.engine.open
        since = f"since {hhmm(live.session, open_.start)}" if open_ else ""
        if e.status == "finished":
            text, look = "Finished, not saved yet", ("pause", "warn")
        elif e.status == "paused":
            text = (f"Paused by you {since}" if open_.source == "manual" else f"Paused {since}. Press Resume")
            look = ("pause", "dim")
        elif e.status == "interrupted":
            back = e.clear_since is not None
            text = "Welcome back. Resuming shortly" if back else f"Paused: {open_.describe()} {since}"
            look = ("pause", "ink" if back else "warn")
        else:
            text, look = "Focusing", ("on", "ink")
            building = e.pending(now)
            if building and building[1] >= PENDING_SHOWN:
                limit = getattr(e.cfg, building[0]) / US
                text = f"Focusing. {PENDING[building[0]]} for {building[1] // US} of {limit:g} s"
        self.dot.show_as(*look)
        if self.status.text() != text:
            self.status.setText(text)
            self.status.setToolTip(text)
        self.main.setText("Resume" if open_ else "Pause")

    def _camera(self, session, engine, link) -> None:
        has_camera = session.mode == "camera"
        self._show(self.camera_row, has_camera and (not engine.finished or link.releasing))
        self._offer_view(has_camera and not engine.finished)
        self._show(self.light, self.compact and has_camera)
        on = link.state not in ("off", "failed")
        text = {"off": "Camera off", "asking": "Camera: waiting for permission", "starting": "Camera starting",
                "on": "Camera on", "lost": "On, but no picture", "closing": "Camera is closing",
                "failed": "Camera off after a problem"}[link.state]
        if link.releasing:
            text = "Camera not closing. Quit to release it" if link.stuck else "Camera is closing"
        self._show(self.camera_button, not link.releasing)
        self.camera_text.setText(text)
        self.camera_dot.setToolTip(text)
        look = "on" if on else "off", {"on": "good", "lost": "warn", "closing": "warn"}.get(link.state, "dim")
        for dot in (self.camera_dot, self.light):
            dot.show_as(*look)
        self.light.setToolTip(text)
        self.camera_button.setText("Stop camera" if on else "Turn camera on")
        self._show_labels_button()
        self._camera_is_on = on
        missing = engine.camera and engine.lost and engine.status == "interrupted"
        self._show(self.trouble, missing)
        if missing:
            self.trouble_text.setText((link.message or "No usable picture is arriving.")
                                      + " The time since then is marked for review.")

    def _prompt(self, live) -> None:
        e = live.engine
        waiting = [iv for iv in live.to_review() if iv.id not in self.dismissed]
        held = e.open if e.open and e.open.source == "manual" and e.open.id not in self.dismissed else None
        subject = held or (waiting[-1] if waiting else None)
        changed = (subject.id if subject else None) != self.subject
        self.subject = subject.id if subject else None
        self.subject_label = subject.label if subject else UNRESOLVED
        self._show(self.prompt, subject is not None)
        if subject is None:
            return
        if changed:
            self.note.hide()
            self.note.clear()
        start, end = subject.start, subject.end
        length = fmt_dur((live.now() if end is None else end) - start)
        what = subject.describe()
        if held and held.label == BREAK:
            title, detail = "Planned break", f"This pause ({length}) counts as a planned break. Change it if it was something else."
        else:
            title = f"{what[0].upper()}{what[1:]}"
            detail = f"From {hhmm(live.session, start, True)}, {length}. What was it?"
        self.prompt_text.setText(title)
        self.prompt_detail.setText(detail)
        for key, chip in self.chips.items():
            chip.setCheckable(key == subject.label)
            chip.setChecked(key == subject.label)
        self._show(self.chips[TALK], bool({"talk", "speech"} & set(subject.causes)))
        fix = next((f for f in FIXES if f[0] & set(subject.causes)), None)
        self._show(self.rest, fix is not None and subject.end is None)
        if fix:
            _, self.fix, text, hint = fix
            self.rest.setText(text)
            self.rest.setToolTip(hint)
            self.rest.setAccessibleDescription(hint)
        self._show(self.screen, "side" in subject.causes and subject.end is None and self.offer_second())
        others = len(live.to_review()) - (subject.label == "unresolved")
        self._show(self.more, others > 0)
        self.more.setText(f"{others} more to review at the end")

    @staticmethod
    def _show(w, on: bool) -> None:
        if w.isVisibleTo(w.parentWidget()) != on:
            w.setVisible(on)

    # ---- actions ----
    def _camera_pressed(self) -> None:
        (self.stop_camera if self._camera_is_on else self.start_camera).emit()

    def _chip(self, key: str) -> None:
        if not self.subject:
            return
        if key == OTHER:
            self.note.show()
            self.fit()
            self.note.setFocus()
            return
        subject = self.subject
        self.dismissed.add(subject)
        if key != "later":
            self.labelled.emit(subject, key, None)
        elif self.subject_label != UNRESOLVED:    # a pause of your own counts as a break until you say otherwise
            self.labelled.emit(subject, UNRESOLVED, None)
        elif self.live:
            self.refresh(self.live, self.view.link)

    def _note_done(self) -> None:
        if self.subject:
            self.dismissed.add(self.subject)
            self.labelled.emit(self.subject, OTHER, self.note.text().strip())
            self.main.setFocus()

    def _rest(self) -> None:
        if self.subject:
            getattr(self, self.fix).emit(self.subject)

    # ---- mouse, menu and closing ----
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._windowed():
            if not (self.windowHandle() and self.windowHandle().startSystemMove()):
                self._drag = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _event) -> None:
        self._drag = None

    def menu(self) -> QMenu:
        """Everything the small buttons do, in words."""
        m = QMenu(self)

        def add(text, slot, keys="", checked=None, on=True):
            a = QAction(text, m)
            a.triggered.connect(lambda *_: slot())
            a.setEnabled(on)
            if keys:
                a.setShortcut(QKeySequence(keys))
            if checked is not None:
                a.setCheckable(True); a.setChecked(checked)
            m.addAction(a)
        running = bool(self.live and not self.live.engine.finished)
        add(self.main.text(), self.toggle.emit, "P", on=running)
        add(self.done.text(), self.finish.emit, "Ctrl+Return")
        m.addSeparator()
        add("Camera view", self.switch_view, "C", self.view_open, self.has_view)
        add("Annotations", self.switch_labels, "A", self.settings.annotations, self.view_open)
        add("Adjusted score", self.switch_metric, "S", self.settings.metric == "adjusted")
        m.addSeparator()
        add("Compact timer", self.switch_shape, "M", self.compact)
        add("Keep compact timer on top", self.pin.toggle, "", self.pin.isChecked())
        add("Full screen", self.switch_full, "F", self.isFullScreen())
        return m

    def contextMenuEvent(self, event) -> None:
        self.menu().exec(event.globalPos())

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self.beat.stop()
        self._look()

    def closeEvent(self, event) -> None:
        if self.on_close and not self.on_close():
            event.ignore()                    # the session could not be saved; keep it in sight
        else:
            event.accept()
