"""Platform backends: everything that depends on the desktop or OS.

backends.current() picks one: Hyprland when running inside it, Windows on
Windows, else a plain Linux backend that runs the tray and tool manager but
can't touch windows yet. EXILE_BRIDGE_BACKEND=<name> forces one.
"""

from __future__ import annotations

import os
import sys

from .base import Platform, Window, window_matches

__all__ = ["Platform", "Window", "window_matches", "current"]

_current: Platform | None = None


def _detect() -> str:
    forced = os.environ.get("EXILE_BRIDGE_BACKEND")
    if forced:
        return forced
    if sys.platform == "win32":
        return "windows"
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "hyprland"
    return "linux"


def current() -> Platform:
    global _current
    if _current is None:
        name = _detect()
        if name == "hyprland":
            from .hyprland import HyprlandPlatform
            _current = HyprlandPlatform()
        elif name == "windows":
            from .windows import WindowsPlatform
            _current = WindowsPlatform()
        elif name == "linux":
            from .linux import LinuxPlatform
            _current = LinuxPlatform()
        else:
            from ..config import UserError
            raise UserError(f"Unknown EXILE_BRIDGE_BACKEND {name!r}: use hyprland, linux or windows.")
    return _current
