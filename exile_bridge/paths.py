"""File locations, following the XDG Base Directory Specification."""

from __future__ import annotations

import os
from pathlib import Path

from . import APP


def _xdg(var: str, default: str) -> Path:
    value = os.environ.get(var)
    # The spec says relative paths are invalid and must be ignored.
    if value and os.path.isabs(value):
        return Path(value)
    return Path.home() / default


CONFIG_HOME = _xdg("XDG_CONFIG_HOME", ".config")
DATA_HOME = _xdg("XDG_DATA_HOME", ".local/share")
STATE_HOME = _xdg("XDG_STATE_HOME", ".local/state")

CONFIG_DIR = CONFIG_HOME / APP          # settings
DATA_DIR = DATA_HOME / APP              # downloaded AppImages, generated files
STATE_DIR = STATE_HOME / APP            # logs, pid files, calibration

CONFIG_FILE = Path(os.environ.get("EXILE_BRIDGE_CONFIG") or CONFIG_DIR / "config.toml")
TOOLS_DIR = DATA_DIR / "tools"
HYPR_BINDS_FILE = DATA_DIR / "hypr" / "binds.lua"
LOG_FILE = STATE_DIR / f"{APP}.log"
CALIBRATION_FILE = STATE_DIR / "paste_field.json"
AUTOSTART_FILE = CONFIG_HOME / "autostart" / f"{APP}.desktop"

PACKAGE_DIR = Path(__file__).resolve().parent
PACKAGE_DATA = PACKAGE_DIR / "data"
ICON_FILE = PACKAGE_DATA / f"{APP}.svg"
EXAMPLE_CONFIG = PACKAGE_DATA / "config.example.toml"


def tool_log(tool_id: str) -> Path:
    return STATE_DIR / f"{tool_id}.log"


def ensure_dirs() -> None:
    for d in (CONFIG_DIR, DATA_DIR, STATE_DIR, TOOLS_DIR):
        d.mkdir(parents=True, exist_ok=True)
