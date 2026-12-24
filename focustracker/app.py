"""Entry point: python -m focustracker.app [--demo]. See records.py for the data commands."""
from __future__ import annotations

import os
import signal
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")


def icon(size: int = 512):
    """A stopwatch in black and white, drawn for each size, on Apple's icon grid of 1024."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 1024, size / 1024)
    p.setPen(QPen(QColor("#3a3a3c"), 6))                      # an edge on a dark Dock
    p.setBrush(QColor("#000000"))
    p.drawRoundedRect(QRectF(103, 103, 818, 818), 184, 184)
    thick = 56 if size > 32 else 80
    white, cap = QColor("#ffffff"), Qt.PenCapStyle.RoundCap
    ring = QRectF(292, 328, 440, 440)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#48484a"), thick)); p.drawEllipse(ring)
    p.setPen(QPen(white, thick, Qt.PenStyle.SolidLine, cap)); p.drawArc(ring, 90 * 16, -270 * 16)
    p.drawLine(QPointF(462, 218), QPointF(562, 218))          # the crown
    p.end()
    return QIcon(pm)


def main() -> int:
    from . import records
    done = records.command(sys.argv[1:])
    if done is not None:
        return done
    if "--self-test" in sys.argv[1:]:
        from .selfcheck import main as check
        return check(sys.argv[sys.argv.index("--self-test") + 1:])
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
    if not paths.PACKAGED:                # the bundle has its own
        app.setWindowIcon(icon())
    app.styleHints().setTabFocusBehavior(Qt.TabFocusBehavior.TabFocusAllControls)
    theme.apply(app)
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
