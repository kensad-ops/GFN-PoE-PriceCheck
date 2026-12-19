"""Make sure XWayland delivers keys to the right X11 window.

Electron apps (APT / EE2) take X11 input focus themselves when their overlay
activates (XSetInputFocus), behind Hyprland's back. Hyprland still believes
the game window has focus, but inside XWayland every key then goes to the
trade tool. So before typing into an XWayland window we check the X server's
input focus and set it to that window if needed.
"""

from __future__ import annotations

from .logs import log

_display = None
_ids: dict[str, int] = {}


def _get_display():
    global _display
    if _display is None:
        from Xlib import display  # python-xlib
        _display = display.Display()
    return _display


def _inside(d, window, wid: int) -> bool:
    """True if `window` is `wid` or one of its child windows."""
    root = d.screen().root.id
    for _ in range(32):  # walk up the window tree
        if isinstance(window, int) or window is None:
            return window == wid
        if window.id == wid:
            return True
        if window.id == root:
            return False
        try:
            window = window.query_tree().parent
        except Exception:
            return False
    return False


def _wid(win: dict) -> int | None:
    addr = win.get("address", "")
    if addr not in _ids:
        from . import attach  # finds the X window id through _NET_CLIENT_LIST
        found = attach.find_x_window(win)
        if found is None:
            return None
        _ids[addr] = int(found, 16)
    return _ids[addr]


def has_focus(win: dict | None) -> bool:
    """True if `win` (or one of its child windows) holds X11 input focus."""
    if not win or not win.get("xwayland"):
        return False
    try:
        d = _get_display()
    except Exception:
        return False
    wid = _wid(win)
    return wid is not None and _inside(d, d.get_input_focus().focus, wid)


def ensure(win: dict | None) -> None:
    """Give `win` (a Hyprland client dict) X11 input focus if it's an XWayland window."""
    if not win or not win.get("xwayland"):
        return
    try:
        from Xlib import X
        d = _get_display()
    except Exception as e:  # no python-xlib or no X display: nothing we can do
        log.debug("xfocus: unavailable (%s)", e)
        return
    wid = _wid(win)
    if wid is None:
        log.warning("xfocus: no X window found for %r", win.get("title"))
        return
    current = d.get_input_focus().focus
    current_id = current if isinstance(current, int) else current.id
    if not _inside(d, current, wid):
        d.set_input_focus(d.create_resource_object("window", wid), X.RevertToParent, X.CurrentTime)
        d.sync()
        log.info("xfocus: X input focus was on %#x, moved to %r", current_id, win.get("title"))
