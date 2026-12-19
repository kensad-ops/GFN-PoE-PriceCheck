"""Keep the trade tool's overlay out of the way until it's needed.

APT / EE2's overlay library shows a full-screen, transparent, always-on-top
window whenever the game has focus. That window also takes keyboard focus,
and on Linux any surface on top of the fullscreen game stops direct scanout
(no tearing, a bit more input latency).

With trade_tool.hide_when_idle the platform backend keeps the tool's window
hidden (on Hyprland: a window rule parks it on a special workspace).
Exile Bridge brings it back over the game for a price check or `show-tool`,
and the tray hides it again as soon as focus leaves it.
"""

from __future__ import annotations

import time

from . import backends, paths
from .backends import Window, window_matches
from .logs import log

GRACE_S = 2.0  # don't hide right after showing: the price check is still running
_SHOWN_FILE = paths.STATE_DIR / "tool_shown_at"


def enabled(cfg: dict) -> bool:
    return bool(cfg["trade_tool"].get("hide_when_idle"))


def tool_window(cfg: dict, wins: list[Window] | None = None) -> Window | None:
    pattern = {"class": cfg["trade_tool"]["class"]}
    for w in wins if wins is not None else backends.current().windows():
        if window_matches(w, pattern):
            return w
    return None


def is_hidden(win: Window) -> bool:
    return backends.current().is_hidden(win)


def touch() -> None:
    """Mark the tool as in use, which postpones hiding by GRACE_S."""
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    _SHOWN_FILE.write_text(str(time.time()))


def grace_left() -> float:
    """Seconds until the tool may be hidden again (0 if it may be hidden now)."""
    try:
        return max(0.0, GRACE_S - (time.time() - float(_SHOWN_FILE.read_text())))
    except (OSError, ValueError):
        return 0.0


def in_grace() -> bool:
    return grace_left() > 0


def show(cfg: dict, game: Window) -> Window | None:
    """Bring the tool's window back over the game window. Returns the tool window."""
    tool = tool_window(cfg)
    if tool is None:
        log.warning("visibility: no trade tool window to show")
        return None
    touch()
    backends.current().show_window_over(tool, game)
    log.info("visibility: tool shown over the game")
    return tool


def hide(cfg: dict, tool: Window | None = None) -> bool:
    """Hide the tool's window. True if it was visible."""
    tool = tool or tool_window(cfg)
    if tool is None or is_hidden(tool):
        return False
    backends.current().hide_window(tool)
    log.info("visibility: tool hidden")
    return True


def _in_use(tool: Window, active_id: str | None) -> bool:
    """The tool counts as in use while it has focus, by the window manager's
    account or behind its back (the tool takes X11 focus itself on Linux)."""
    return active_id == tool.id or backends.current().holds_keyboard_focus(tool)


def idle_check(cfg: dict) -> None:
    """Hide the tool if it's shown but nobody is using it.

    Closing the tool's price check doesn't always produce a focus event, so
    the tray calls this every second.
    """
    if not enabled(cfg) or in_grace():
        return
    plat = backends.current()
    tool = tool_window(cfg, plat.windows())
    if tool is None or is_hidden(tool):
        return
    active = plat.active_window()
    if not _in_use(tool, active.id if active else None):
        hide(cfg, tool)


def on_focus_change(cfg: dict, active_id: str | None = None) -> None:
    """Called by the tray for every focus change: hide the tool once focus leaves it."""
    if not enabled(cfg) or in_grace():
        return
    if active_id is None:
        active = backends.current().active_window()
        active_id = active.id if active else ""
    tool = tool_window(cfg)
    if tool and not is_hidden(tool) and tool.id != active_id:
        hide(cfg, tool)
