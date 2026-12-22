"""Rename the cloud gaming window so APT / EE2 attach to it.

APT and EE2 find the game by an exact match of the window title against their
"Window title" setting: "Path of Exile" and "Path of Exile 2" by default.
That setting is only reachable from their overlay, which only opens once they
have found the game, so it can't be changed in practice. GeForce NOW titles
its window e.g. "Path of Exile 2 on GeForce NOW" and Boosteroid just
"Boosteroid", so we rename the window
instead, like the original Windows tool does. The trade tools are left
untouched. How a window is renamed is up to the platform backend.
"""

from __future__ import annotations

import json
import re

from . import backends, paths
from .backends import Window, window_matches
from .config import UserError
from .logs import log

DEFAULT_TITLES = {"apt": "Path of Exile", "ee2": "Path of Exile 2"}
_TOOL_DIRS = {"apt": "awakened-poe-trade", "ee2": "exiled-exchange-2"}

# Window id -> the title the service gave it, from before we renamed it.
_original_titles: dict[str, str] = {}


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
    # Auto: from the service's title when it names the game (GeForce NOW:
    # "Path of Exile 2 on GeForce NOW"), else for the active trade tool
    # (Boosteroid's title is just "Boosteroid").
    titles = {tid: tool_window_title(tid) for tid in DEFAULT_TITLES}
    if current_title in titles.values():
        return current_title  # already renamed, and we don't know the original
    if "Path of Exile 2" in current_title:
        return titles["ee2"]
    if "Path of Exile" in current_title:
        return titles["apt"]
    return titles.get(cfg["tools"].get("active"), titles["apt"])


def is_game_window(cfg: dict, win: Window) -> bool:
    """Game window match that still holds after the rename."""
    if window_matches(win, cfg["game"]):
        return True
    cls = cfg["game"].get("class") or ""
    renamed = {cfg["attach"]["title"]} | {tool_window_title(t) for t in DEFAULT_TITLES}
    renamed.discard("")
    return bool(cls) and bool(re.search(cls, win.cls)) and win.title in renamed


def is_boosteroid(win: Window) -> bool:
    """Boosteroid's window (its class stays "Boosteroid" after the rename)."""
    return "boosteroid" in win.cls.lower()


def find_game(cfg: dict, wins: list[Window] | None = None) -> Window | None:
    wins = backends.current().windows() if wins is None else wins
    return next((w for w in wins if is_game_window(cfg, w)), None)


# --------------------------------------------------------------------------- the job

def sync(cfg: dict) -> list[str]:
    """Rename every game window whose title isn't the target yet.

    Cheap when nothing needs doing (one window list), so the tray can run it
    every second. Returns a description of each rename.
    """
    if cfg["attach"]["mode"] != "rename":
        return []
    plat = backends.current()
    done = []
    renamed = {tool_window_title(t) for t in DEFAULT_TITLES} | {cfg["attach"]["title"]}
    for win in plat.windows():
        if not plat.can_rename(win) or not is_game_window(cfg, win):
            continue
        if win.title not in renamed:
            _original_titles[win.id] = win.title
        # From the original title, so switching the trade tool re-renames a
        # Boosteroid window that's already named for the other tool.
        want = target_title(cfg, _original_titles.get(win.id, win.title))
        if not want or win.title == want:
            continue
        try:
            plat.rename_window(win, want)
        except UserError as e:
            log.warning("attach: %s", e)
            continue
        msg = f"renamed {win.title!r} to {want!r}"
        log.info("attach: %s", msg)
        done.append(msg)
    return done
