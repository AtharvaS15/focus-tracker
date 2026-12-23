"""Entry point: python -m focustracker.app [--demo]"""
from __future__ import annotations

import os
import signal
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")


def icon():
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
    pm = QPixmap(512, 512)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#1b3a5e"))
    p.drawRoundedRect(QRectF(40, 40, 432, 432), 100, 100)
    p.setBrush(Qt.BrushStyle.NoBrush)
    ring = QRectF(140, 140, 232, 232)
    p.setPen(QPen(QColor("#4a6a90"), 34)); p.drawEllipse(ring)
    p.setPen(QPen(QColor("#ffffff"), 34, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawArc(ring, 90 * 16, -250 * 16)
    p.end()
    return QIcon(pm)


def main() -> int:
    demo = "--demo" in sys.argv[1:]
    scratch = tempfile.TemporaryDirectory(prefix="focus-tracker-demo-") if demo else None
    from PySide6.QtCore import QLockFile, Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    from . import paths
    from .ui import theme
    from .ui.window import FocusApp
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Focus Tracker")
    app.setApplicationDisplayName("Focus Tracker")
    app.setStyle("Fusion")
    app.setWindowIcon(icon())
    app.styleHints().setTabFocusBehavior(Qt.TabFocusBehavior.TabFocusAllControls)
    theme.apply(app)
    app.styleHints().colorSchemeChanged.connect(lambda *_: theme.apply(app))
    folder = Path(scratch.name) if demo else paths.data_dir()
    lock = QLockFile(str(folder / "app.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, "Focus Tracker", "Focus Tracker is already open.")
        return 1
    extra = {}
    if demo:
        from .ui.demo import SimulatedWorker, seed_history
        extra = dict(make_worker=SimulatedWorker, seed=seed_history)
    focus = FocusApp(folder, **extra)
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: app.quit())     # finishes the session, releases the camera
    focus.main.show()
    code = app.exec()
    lock.unlock()
    if scratch:
        scratch.cleanup()
    if focus.link.releasing:
        # A native capture call is stuck. Everything is saved; ending the process is
        # the one sure way to release the camera, and avoids destroying a live thread.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    return code


if __name__ == "__main__":
    sys.exit(main())
