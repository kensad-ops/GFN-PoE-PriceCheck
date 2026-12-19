"""Rename the GeForce NOW window so APT / EE2 attach to it.

APT and EE2 find the game by an exact match of the X11 window title
(_NET_WM_NAME) against their "Window title" setting: "Path of Exile" and
"Path of Exile 2" by default. That setting is only reachable from their
overlay, which only opens once they have found the game, so it can't be
changed in practice. GeForce NOW titles its window e.g. "Path of Exile 2 on
GeForce NOW", so we rename the window instead, like the original Windows tool
does. The trade tools are left untouched.

The window is an XWayland window, so its title is an X11 property that any X
client can set: `xprop -set`. Hyprland's IPC tells us which window is the
game; the X window id is found through the root window's _NET_CLIENT_LIST,
matching class and title (PIDs don't match: GFN runs in a Flatpak sandbox).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess

from . import hypr, paths
from .config import UserError
from .logs import log

DEFAULT_TITLES = {"apt": "Path of Exile", "ee2": "Path of Exile 2"}
_TOOL_DIRS = {"apt": "awakened-poe-trade", "ee2": "exiled-exchange-2"}


def tool_window_title(tool_id: str) -> str:
    """The title a trade tool looks for: its own setting, else its default."""
    path = paths.CONFIG_HOME / _TOOL_DIRS[tool_id] / "apt-data" / "config.json"
    try:
        title = json.loads(path.read_text()).get("windowTitle")
    except (OSError, ValueError):
        title = None
    return title or DEFAULT_TITLES[tool_id]


def target_title(cfg: dict, current_title: str) -> str | None:
    """The title the game window should have, or None to leave it alone."""
    a = cfg["attach"]
    if a["mode"] != "rename":
        return None
    if a["title"]:
        return a["title"]
    # Auto: PoE 2 goes to Exiled Exchange 2, anything else to Awakened PoE Trade.
    titles = {tid: tool_window_title(tid) for tid in DEFAULT_TITLES}
    if current_title in titles.values():
        return current_title  # already renamed
    return titles["ee2"] if "Path of Exile 2" in current_title else titles["apt"]


def is_game_window(cfg: dict, win: dict) -> bool:
    """Game window match that still holds after the rename."""
    if hypr.window_matches(win, cfg["game"]):
        return True
    cls = cfg["game"].get("class") or ""
    renamed = {cfg["attach"]["title"]} | {tool_window_title(t) for t in DEFAULT_TITLES}
    renamed.discard("")
    return bool(cls) and bool(re.search(cls, win.get("class", ""))) and win.get("title") in renamed


# --------------------------------------------------------------------------- X11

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


def find_x_window(win: dict) -> str | None:
    for wid in _x_clients():
        try:
            cls, title = _x_props(wid)
        except UserError:
            continue
        if cls == win.get("class") and title == win.get("title"):
            return wid
    return None


def set_x_title(wid: str, title: str) -> None:
    # _NET_WM_NAME is what the overlay library reads; WM_NAME for older tools.
    _xprop("-id", wid, "-f", "_NET_WM_NAME", "8u", "-set", "_NET_WM_NAME", title)
    _xprop("-id", wid, "-f", "WM_NAME", "8u", "-set", "WM_NAME", title)


# --------------------------------------------------------------------------- the job

def sync(cfg: dict) -> list[str]:
    """Rename every game window whose title isn't the target yet.

    Cheap when nothing needs doing (one Hyprland query), so the tray can run it
    every second. Returns a description of each rename.
    """
    if cfg["attach"]["mode"] != "rename":
        return []
    done = []
    for win in hypr.clients():
        if not win.get("xwayland") or not is_game_window(cfg, win):
            continue
        want = target_title(cfg, win.get("title", ""))
        if not want or win.get("title") == want:
            continue
        wid = find_x_window(win)
        if wid is None:
            log.warning("attach: no X window found for %r", win.get("title"))
            continue
        set_x_title(wid, want)
        msg = f"renamed {win.get('title')!r} to {want!r}"
        log.info("attach: %s (X window %s)", msg, wid)
        done.append(msg)
    return done
