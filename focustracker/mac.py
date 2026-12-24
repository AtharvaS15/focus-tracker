"""Small macOS integrations. Everything degrades quietly if a framework is absent."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Camera:
    index: int                        # OpenCV's index
    name: str
    uid: str


def cameras() -> list[Camera]:
    """List cameras without starting any. OpenCV numbers AVFoundation devices by
    sorted unique id, so this does the same."""
    try:
        import AVFoundation as av
        found = list(av.AVCaptureDevice.devicesWithMediaType_(av.AVMediaTypeVideo) or [])
        found += list(av.AVCaptureDevice.devicesWithMediaType_(av.AVMediaTypeMuxed) or [])
    except Exception:
        return []
    found.sort(key=lambda d: str(d.uniqueID()))
    return [Camera(i, str(d.localizedName()), str(d.uniqueID())) for i, d in enumerate(found)]


def default_camera(found: list[Camera], uid: str = "") -> int:
    """Position in `found` of the remembered camera, else a built-in one."""
    for i, c in enumerate(found):
        if c.uid == uid:
            return i
    for i, c in enumerate(found):
        if any(word in c.name.lower() for word in ("facetime", "built-in", "macbook", "imac")):
            return i
    return 0


def camera_permission() -> str:
    """'granted', 'ask' or 'denied'."""
    try:
        import AVFoundation as av
        status = av.AVCaptureDevice.authorizationStatusForMediaType_(av.AVMediaTypeVideo)
        return {0: "ask", 3: "granted"}.get(int(status), "denied")
    except Exception:
        return "ask"


def request_camera(callback) -> None:
    """Show the macOS permission question. `callback(bool)` runs on another thread."""
    import AVFoundation as av
    av.AVCaptureDevice.requestAccessForMediaType_completionHandler_(
        av.AVMediaTypeVideo, lambda ok: callback(bool(ok)))


def prevent_app_nap():
    """Keep timers regular while a session runs. The Mac may still sleep."""
    try:
        from Foundation import NSProcessInfo
        info = NSProcessInfo.processInfo()
        token = info.beginActivityWithOptions_reason_(0x00FFFFFF & ~(1 << 20), "Focus session")
        return lambda: info.endActivity_(token)
    except Exception:
        return lambda: None


def show_window_buttons(window_id: int, on: bool) -> None:
    """The three round buttons. The compact timer has none; they would fill half of it."""
    try:
        import objc
        window = objc.objc_object(c_void_p=int(window_id)).window()
        for i in range(3):
            window.standardWindowButton_(i).setHidden_(not on)
    except Exception:
        pass


def black_title_bar(window_id: int) -> None:
    """Continue the black page behind the title bar."""
    try:
        import objc
        from AppKit import NSColor
        window = objc.objc_object(c_void_p=int(window_id)).window()
        window.setTitlebarAppearsTransparent_(True)
        window.setTitleVisibility_(1)
        window.setBackgroundColor_(NSColor.blackColor())
    except Exception:
        pass


def float_over_full_screen(window_id: int, on: bool) -> None:
    """Let the timer sit beside a PDF that fills its own Space."""
    try:
        import objc
        view = objc.objc_object(c_void_p=int(window_id))
        window = view.window()
        window.setCollectionBehavior_((1 << 0) | (1 << 8) if on else 1 << 7)      # else: may fill a Space itself
    except Exception:
        pass
