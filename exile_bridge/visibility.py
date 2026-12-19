"""Keep the trade tool's overlay out of the way until it's needed.

APT / EE2's overlay library shows a full-screen, transparent, always-on-top
window whenever the game has focus. On Hyprland that window also takes
keyboard focus, and any surface on top of the fullscreen game stops direct
scanout (no tearing, a bit more input latency).

With trade_tool.hide_when_idle, a window rule (hypr/exile-bridge.lua) puts
the tool's window on a hidden special workspace whenever it maps, without
focus. Exile Bridge moves it back over the game for a price check or
`show-tool`, and the tray moves it away again as soon as focus leaves it.
"""

from __future__ import annotations

import time

from . import hypr, paths
from .logs import log

SPECIAL = "special:exile-bridge"
GRACE_S = 2.0  # don't hide right after showing: the price check is still running
_SHOWN_FILE = paths.STATE_DIR / "tool_shown_at"


def enabled(cfg: dict) -> bool:
    return bool(cfg["trade_tool"].get("hide_when_idle"))


def tool_window(cfg: dict, wins: list[dict] | None = None) -> dict | None:
    pattern = {"class": cfg["trade_tool"]["class"]}
    for w in wins if wins is not None else hypr.clients():
        if hypr.window_matches(w, pattern):
            return w
    return None


def is_hidden(win: dict) -> bool:
    return (win.get("workspace") or {}).get("name", "") == SPECIAL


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


def show(cfg: dict, game: dict) -> dict | None:
    """Bring the tool's window back over the game window. Returns the tool window."""
    tool = tool_window(cfg)
    if tool is None:
        log.warning("visibility: no trade tool window to show")
        return None
    touch()
    target = hypr.target_of(tool)
    if is_hidden(tool) or tool["workspace"].get("id") != game["workspace"].get("id"):
        ws = game["workspace"].get("name") or str(game["workspace"].get("id"))
        hypr.dispatch(f"hl.dsp.window.move({{workspace={hypr.lua_str(ws)}, window={hypr.lua_str(target)}, follow=false}})")
    (x, y), (w, h) = game["at"], game["size"]
    if list(tool.get("at", [])) != [x, y]:
        hypr.dispatch(f"hl.dsp.window.move({{x={int(x)}, y={int(y)}, window={hypr.lua_str(target)}}})")
    if list(tool.get("size", [])) != [w, h]:
        hypr.dispatch(f"hl.dsp.window.resize({{x={int(w)}, y={int(h)}, window={hypr.lua_str(target)}}})")
    log.info("visibility: tool shown over the game")
    return tool


def hide(cfg: dict, tool: dict | None = None) -> bool:
    """Send the tool's window to the hidden workspace. True if it moved."""
    tool = tool or tool_window(cfg)
    if tool is None or is_hidden(tool):
        return False
    hypr.dispatch(f"hl.dsp.window.move({{workspace={hypr.lua_str(SPECIAL)}, "
                  f"window={hypr.lua_str(hypr.target_of(tool))}, follow=false}})")
    log.info("visibility: tool hidden")
    return True


def idle_check(cfg: dict) -> None:
    """Hide the tool if it's shown but nobody is using it.

    The tool takes X11 focus behind Hyprland's back, so closing its price
    check doesn't always produce a Hyprland focus event. The tray calls this
    every second: the tool counts as in use while it holds Hyprland's or
    X11's keyboard focus.
    """
    if not enabled(cfg) or in_grace():
        return
    wins = hypr.clients()
    tool = tool_window(cfg, wins)
    if tool is None or is_hidden(tool):
        return
    active = hypr.active_window() or {}
    from . import xfocus
    if active.get("address") != tool.get("address") and not xfocus.has_focus(tool):
        hide(cfg, tool)


def on_focus_change(cfg: dict, active_address: str | None = None) -> None:
    """Called by the tray for every focus change: hide the tool once focus leaves it."""
    if not enabled(cfg) or in_grace():
        return
    if active_address is None:
        active_address = (hypr.active_window() or {}).get("address", "")
    tool = tool_window(cfg)
    norm = lambda a: (a or "").lower().removeprefix("0x")  # events omit the 0x
    if tool and not is_hidden(tool) and norm(tool.get("address")) != norm(active_address):
        hide(cfg, tool)
