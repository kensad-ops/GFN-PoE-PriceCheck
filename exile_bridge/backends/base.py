"""What Exile Bridge needs from a platform, in one interface.

Everything that depends on the desktop or the operating system goes through a
Platform object (backends.current()): finding windows, sending keys, the
clipboard, renaming the game window, hiding the trade tool, hotkeys,
notifications, autostart, processes. The rest of the code (price check, doc,
macros, tray, settings, tool manager) is the same everywhere.

To add a platform, subclass Platform (or LinuxPlatform for a Linux desktop),
implement what it supports, and register it in backends/__init__.py.
Anything left unimplemented raises a UserError saying so, which the UI shows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..config import UserError


@dataclass
class Window:
    """A top-level window, as the backend sees it."""
    id: str                       # backend's id: Hyprland address, HWND, X window id…
    cls: str                      # window class / app id / exe name: what the class patterns match
    title: str
    native: dict[str, Any] = field(default_factory=dict, repr=False)  # backend's own data


def window_matches(win: Window, patterns: dict) -> bool:
    """True if the window matches every pattern that is set ("class", "title" regexes)."""
    cls, title = patterns.get("class") or "", patterns.get("title") or ""
    if not cls and not title:
        return False
    try:
        if cls and not re.search(cls, win.cls):
            return False
        if title and not re.search(title, win.title):
            return False
    except re.error as e:
        raise UserError(f"Bad window pattern: {e}") from e
    return True


Report = Callable[..., None]  # report(ok: bool, message: str, hint: str = "")


class Platform:
    name = "unsupported"
    label = "this platform"
    os = "unknown"                 # "linux" | "windows": picks trade tool downloads
    # Shown in Settings > Hotkeys if saving hotkeys can reload something; None hides the checkbox.
    hotkeys_reload_label: str | None = None
    # True if hotkeys are handled by the desktop (compositor binds that run
    # `exile-bridge --passthrough KEY ACTION`); False if the tray grabs them itself.
    hotkeys_external = True
    unsupported_hint = ""          # added to "not supported" errors
    notifier: Callable[[str, str], None] | None = None  # set by the tray: notifier(message, urgency)

    def _unsupported(self, what: str):
        raise UserError(f"{what} isn't supported on {self.label} yet{self.unsupported_hint}.")

    # ----- windows

    def windows(self) -> list[Window]:
        self._unsupported("Listing windows")

    def active_window(self) -> Window | None:
        self._unsupported("Finding the focused window")

    def find_window(self, patterns: dict) -> Window | None:
        return next((w for w in self.windows() if window_matches(w, patterns)), None)

    def window_note(self, win: Window) -> str:
        """Short extra info for window lists (e.g. "XWayland"); "" for none."""
        return ""

    def window_note_header(self) -> str:
        return ""

    # ----- keyboard

    def send_key(self, spec: str, win: Window | None, hold_ms: float) -> None:
        """Press a key combination (keys.parse_key format) in `win` (None: the focused window).

        Modifiers must be real key presses: GeForce NOW forwards raw keys, so
        "Ctrl+A" has to arrive as Ctrl down, A down, A up, Ctrl up. Hold the
        key for `hold_ms` so the remote game sees the combination.
        """
        self._unsupported("Sending keys")

    def pass_key(self, spec: str) -> None:
        """Send a hotkey on to the focused app (see hotkeys_external)."""
        self.send_key(spec, None, 20)

    def holds_keyboard_focus(self, win: Window) -> bool:
        """True if `win` gets keyboard input, even if the window manager doesn't know it."""
        active = self.active_window()
        return bool(active and active.id == win.id)

    # ----- mouse (only for the "click" paste method)

    def cursor_pos(self) -> tuple[int, int]:
        self._unsupported("Reading the mouse position")

    def move_cursor(self, x: int, y: int) -> None:
        self._unsupported("Moving the mouse")

    def click_tool(self, cfg: dict) -> str:
        """Name of what clicks; raises if clicking isn't possible."""
        self._unsupported("Clicking")

    def click(self, cfg: dict) -> None:
        self._unsupported("Clicking")

    # ----- clipboard

    def set_clipboard(self, text: str) -> None:
        self._unsupported("Setting the clipboard")

    def read_clipboard(self) -> str:
        self._unsupported("Reading the clipboard")

    # ----- attaching the trade tool (renaming the game window)

    def can_rename(self, win: Window) -> bool:
        return False

    def rename_window(self, win: Window, title: str) -> None:
        self._unsupported("Renaming windows")

    # ----- hiding the trade tool when idle

    def is_hidden(self, win: Window) -> bool:
        return False

    def hide_window(self, win: Window) -> None:
        self._unsupported("Hiding the trade tool")

    def show_window_over(self, win: Window, game: Window) -> None:
        """Bring `win` back, on top of and the same size as `game`."""
        self._unsupported("Showing the trade tool")

    # ----- hotkeys

    def apply_hotkeys(self, cfg: dict, reload: bool = True) -> str:
        """Install the [hotkeys] table. Returns a one-line description of what was done."""
        self._unsupported("Hotkeys")

    def ensure_hotkeys(self, cfg: dict) -> None:
        """At tray start: install hotkeys if they never were (no reload)."""

    def start_hotkeys(self, cfg: dict, callback: Callable[[str, str], None]) -> list[str]:
        """Only when hotkeys_external is False: grab the [hotkeys] keys in the tray.

        callback(key, action) is called on a background thread for each press.
        Returns the keys that couldn't be registered.
        """
        return []

    def stop_hotkeys(self) -> None:
        pass

    # ----- tray integration

    def focus_watcher(self, callback: Callable[[str], None], parent=None):
        """A Qt object calling callback(window_id) on every focus change, or None.

        Optional: the tray also checks once a second.
        """
        return None

    # ----- operating system

    def notify(self, message: str, urgency: str = "normal", icon: Path | None = None) -> None:
        """Desktop notification; does nothing where there's none."""

    def lock(self, path: Path):
        """Take an exclusive, non-blocking lock on `path`. Returns a handle to keep, or None if taken."""
        self._unsupported("Locking")

    def autostart_enabled(self) -> bool:
        return False

    def set_autostart(self, enabled: bool, command: list[str]) -> None:
        self._unsupported("Start on login")

    def processes(self, exe: str) -> list[int]:
        """Main processes (not helpers) whose executable is `exe`."""
        return []

    def terminate(self, pid: int, force: bool = False) -> None:
        self._unsupported("Stopping processes")

    def spawn_detached(self, cmd: list[str], log_file, cwd: Path) -> None:
        self._unsupported("Starting programs")

    # ----- setup check

    def check_basics(self, cfg: dict, report: Report) -> bool:
        """Report on the platform itself. Return False to stop checking (nothing else can work)."""
        return True

    def check_game(self, cfg: dict, game: Window, report: Report) -> None:
        pass

    def check_tool(self, cfg: dict, tool: Window, report: Report) -> None:
        pass

    def extra_paths(self) -> list[tuple[str, Path]]:
        """Platform files worth showing in `exile-bridge paths`."""
        return []
