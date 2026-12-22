"""Loading and saving ~/.config/exile-bridge/config.toml."""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import sys
import tomllib

from . import paths


class UserError(Exception):
    """An error message meant for the user, shown as-is."""


DEFAULTS: dict = {
    "general": {
        "notify": True,
        "check_updates_on_start": True,
        "launch_tool_on_start": True,
        "stop_tool_on_quit": False,
    },
    # The cloud gaming window. GeForce NOW names it after the game ("Path of
    # Exile 2 on GeForce NOW"); Boosteroid calls it just "Boosteroid".
    "game": {
        "class": r"^(GeForceNOW|com\.nvidia\.geforcenow|Boosteroid)$",
        "title": r"Path of Exile|^Boosteroid$",
    },
    "attach": {"mode": "rename", "title": ""},
    "trade_tool": {
        # Linux: window class "exiled-exchange-2"; Windows: program "Exiled Exchange 2.exe".
        "class": r"(?i)^(awakened[- ]poe[- ]trade|exiled[- ]exchange[- ]2)$",
        "overlay_key": "SHIFT, space",
        "price_check_key": "CTRL ALT, D",
        "hide_when_idle": True,
    },
    "gfn": {"copy_item_key": "CTRL ALT, C", "steam_overlay_key": "F7"},
    "google_doc": {
        "url": "",
        "fetch": "export",
        "timeout": 8.0,
        "poll_interval": 0.4,
        "same_item_wait": 2.5,
    },
    "paste": {"method": "hotkey", "click_tool": "auto", "field": []},
    "timing": {
        "key_delay_ms": 60,
        "key_hold_ms": 25,
        "after_copy_ms": 150,
        "overlay_open_ms": 700,
        "doc_paste_ms": 250,
        "overlay_close_ms": 300,
        "tool_open_ms": 350,
        "hotkey_wait_ms": 450,
    },
    "tools": {
        "active": "apt",
        "keep_versions": 2,
        "apt": {"source": "managed", "command": "", "args": ["--ozone-platform=x11", "--no-updates"]},
        "ee2": {"source": "managed", "command": "", "args": ["--ozone-platform=x11", "--no-updates"]},
    },
    "hotkeys": {
        "F6": "price-check",
        "SHIFT + space": "show-tool",
        "F5": "macro hideout",
        "F8": "macro kingsmarch",
        "F4": "macro invite",
        "F9": "macro thanks",
    },
    # How macros enter text. "paste": put it on the clipboard and press Ctrl+V
    # in the game, like APT/EE2's chat commands (GeForce NOW passes your
    # clipboard to the game, one way). "type": press each key.
    "chat": {"text": "paste", "paste_sync_ms": 150},
    "macros": {
        "hideout": ["key:Return", "text:/hideout", "key:Return"],
        "kingsmarch": ["key:Return", "text:/kingsmarch", "key:Return"],
        "invite": [
            "key:CTRL, Return", "text:Hi, the item is ready to be picked up", "key:Return",
            "key:CTRL, Return", "key:Home", "key:Delete", "text:/invite ", "key:Return",
        ],
        "thanks": ["key:CTRL, Return", "key:CTRL, A", "text:thanks and good luck", "key:Return"],
    },
}

if sys.platform == "win32":
    # EE2/APT register Shift+Space themselves, and Windows gives a hotkey to one
    # program only. Hiding the overlay is for Linux compositors (direct scanout);
    # --ozone-platform is a Linux (X11/Wayland) flag.
    del DEFAULTS["hotkeys"]["SHIFT + space"]
    DEFAULTS["trade_tool"]["hide_when_idle"] = False
    for _tool in ("apt", "ee2"):
        DEFAULTS["tools"][_tool]["args"] = ["--no-updates"]

# Earlier defaults, upgraded on load when the user never changed them.
_OLD_GAME_DEFAULTS = [
    {"class": r"^(GeForceNOW|com\.nvidia\.geforcenow)$", "title": "Path of Exile"},
]

# Tables whose keys are user data: the user's table replaces the default one
# instead of being merged into it, so deleted entries stay deleted.
_REPLACE_TABLES = {("hotkeys",), ("macros",)}


def _merge(base: dict, override: dict, path: tuple = ()) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        sub = path + (key,)
        if isinstance(value, dict) and isinstance(out.get(key), dict) and sub not in _REPLACE_TABLES:
            out[key] = _merge(out[key], value, sub)
        else:
            out[key] = copy.deepcopy(value)
    return out


def ensure_config() -> None:
    """Create the config file if there is none: from the commented example on
    Linux, from the defaults elsewhere (the example's values are Linux ones)."""
    if not paths.CONFIG_FILE.exists():
        paths.CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            save(DEFAULTS)
        else:
            shutil.copyfile(paths.EXAMPLE_CONFIG, paths.CONFIG_FILE)


def load() -> dict:
    ensure_config()
    with paths.CONFIG_FILE.open("rb") as f:
        try:
            user = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise UserError(f"{paths.CONFIG_FILE} is not valid TOML: {e}") from e
    game = user.get("game")
    if isinstance(game, dict) and any(game == old for old in _OLD_GAME_DEFAULTS):
        user["game"] = dict(DEFAULTS["game"])
    return _merge(DEFAULTS, user)


def save(cfg: dict) -> None:
    """Write the config atomically. Comments in the file are not kept."""
    paths.CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = paths.CONFIG_FILE.with_suffix(".toml.tmp")
    tmp.write_text(
        "# exile-bridge config, written by the settings window.\n"
        f"# Every option is explained in {paths.EXAMPLE_CONFIG}\n\n" + dumps(cfg)
    )
    os.replace(tmp, paths.CONFIG_FILE)


# --------------------------------------------------------------------------- minimal TOML writer

_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


def _key(k: str) -> str:
    return k if _BARE_KEY.match(k) else json.dumps(k, ensure_ascii=False)


def _value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        items = [_value(x) for x in v]
        one_line = "[" + ", ".join(items) + "]"
        if len(one_line) <= 80:
            return one_line
        return "[\n" + "".join(f"  {i},\n" for i in items) + "]"
    raise TypeError(f"can't write {type(v).__name__} to TOML")


def dumps(data: dict, prefix: tuple = ()) -> str:
    lines = []
    scalars = {k: v for k, v in data.items() if not isinstance(v, dict)}
    tables = {k: v for k, v in data.items() if isinstance(v, dict)}
    if prefix and (scalars or not tables):
        lines.append("[" + ".".join(_key(p) for p in prefix) + "]")
    for k, v in scalars.items():
        lines.append(f"{_key(k)} = {_value(v)}")
    if scalars or (prefix and not tables):
        lines.append("")
    for k, v in tables.items():
        lines.append(dumps(v, prefix + (k,)))
    return "\n".join(lines)
