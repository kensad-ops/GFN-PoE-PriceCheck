"""X11 helpers for windows under X11 or XWayland, shared by Linux backends.

- Renaming: APT / EE2 match the game by its exact X11 title (_NET_WM_NAME),
  which any X client can set (`xprop -set`).
- Focus repair: Electron apps (APT / EE2) take X11 input focus themselves when
  their overlay activates (XSetInputFocus), behind the compositor's back. The
  compositor still believes the game has focus, but inside XWayland every key
  then goes to the trade tool. So before typing into a window we check the X
  server's input focus and set it to that window if needed (python-xlib).

Windows are identified by class + title, found through the root window's
_NET_CLIENT_LIST (PIDs don't help: GFN runs in a Flatpak sandbox).
"""

from __future__ import annotations

import re
import shutil
import subprocess

from ..config import UserError
from ..logs import log

# --------------------------------------------------------------------------- xprop

def _xprop(*args: str) -> str:
    if not shutil.which("xprop"):
        raise UserError("xprop is missing: install xorg-xprop.")
    r = subprocess.run(["xprop", *args], capture_output=True, text=True, timeout=5)
    if r.returncode != 0:
        raise UserError(f"xprop failed: {r.stderr.strip() or r.stdout.strip()}")
    return r.stdout


def _x_clients() -> list[str]:
    out = _xprop("-root", "_NET_CLIENT_LIST")
    return re.findall(r"0x[0-9a-fA-F]+", out)


def _x_props(wid: str) -> tuple[str, str]:
    """(class, title) of an X window."""
    out = _xprop("-id", wid, "WM_CLASS", "_NET_WM_NAME", "WM_NAME")
    cls_m = re.search(r'^WM_CLASS\(\w+\) = "[^"]*", "([^"]*)"', out, re.M)
    # _NET_WM_NAME (UTF-8) if set, else the older WM_NAME
    name_m = (re.search(r'^_NET_WM_NAME\(\w+\) = "(.*)"$', out, re.M)
              or re.search(r'^WM_NAME\(\w+\) = "(.*)"$', out, re.M))
    title = name_m.group(1).replace('\\"', '"').replace("\\\\", "\\") if name_m else ""
    return (cls_m.group(1) if cls_m else ""), title


def find_window(cls: str, title: str) -> str | None:
    """X window id ("0x…") with this class and title, or None."""
    for wid in _x_clients():
        try:
            c, t = _x_props(wid)
        except UserError:
            continue
        if c == cls and t == title:
            return wid
    return None


def set_title(wid: str, title: str) -> None:
    # _NET_WM_NAME is what the overlay library reads; WM_NAME for older tools.
    _xprop("-id", wid, "-f", "_NET_WM_NAME", "8u", "-set", "_NET_WM_NAME", title)
    _xprop("-id", wid, "-f", "WM_NAME", "8u", "-set", "WM_NAME", title)


def xprop_available() -> bool:
    return bool(shutil.which("xprop"))


# --------------------------------------------------------------------------- input focus

_display = None
_ids: dict[str, int] = {}  # cache: caller's window key -> X window id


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


def _wid(key: str, cls: str, title: str) -> int | None:
    if key not in _ids:
        found = find_window(cls, title)
        if found is None:
            return None
        _ids[key] = int(found, 16)
    return _ids[key]


def has_focus(key: str, cls: str, title: str) -> bool:
    """True if the window (or one of its child windows) holds X11 input focus."""
    try:
        d = _get_display()
    except Exception:
        return False
    wid = _wid(key, cls, title)
    return wid is not None and _inside(d, d.get_input_focus().focus, wid)


def ensure_focus(key: str, cls: str, title: str) -> None:
    """Give the window X11 input focus if something else holds it.

    `key` is the caller's stable id for the window (it caches the X id).
    """
    try:
        from Xlib import X
        d = _get_display()
    except Exception as e:  # no python-xlib or no X display: nothing we can do
        log.debug("xfocus: unavailable (%s)", e)
        return
    wid = _wid(key, cls, title)
    if wid is None:
        log.warning("xfocus: no X window found for %r", title)
        return
    current = d.get_input_focus().focus
    current_id = current if isinstance(current, int) else current.id
    if not _inside(d, current, wid):
        d.set_input_focus(d.create_resource_object("window", wid), X.RevertToParent, X.CurrentTime)
        d.sync()
        log.info("xfocus: X input focus was on %#x, moved to %r", current_id, title)
