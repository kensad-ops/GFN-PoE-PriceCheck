"""Desktop integration: hotkeys and autostart, through the platform backend."""

from __future__ import annotations

import shlex
import shutil
import sys
from pathlib import Path

from . import APP, APP_NAME, backends, paths


def command_path() -> str:
    """How hotkeys and autostart should run us: the ~/.local/bin link if there is one."""
    if getattr(sys, "frozen", False):  # packaged .exe (PyInstaller)
        return sys.executable
    found = shutil.which(APP)
    if found:
        return found
    launcher = paths.PACKAGE_DIR.parent / APP
    return str(launcher if launcher.exists() else Path(sys.argv[0]).resolve())


def tray_command() -> list[str]:
    return [command_path(), "tray"]


def apply_hotkeys(cfg: dict, reload: bool = True) -> str:
    return backends.current().apply_hotkeys(cfg, reload)


def autostart_enabled() -> bool:
    return backends.current().autostart_enabled()


def set_autostart(enabled: bool) -> None:
    backends.current().set_autostart(enabled, tray_command())


def desktop_entry(command: list[str] | None = None, autostart: bool = False) -> str:
    """A freedesktop .desktop entry (Linux app menus and autostart)."""
    command = command or tray_command()
    extra = "X-GNOME-Autostart-enabled=true\n" if autostart else ""
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        "Comment=Path of Exile trade tools on GeForce NOW\n"
        f"Exec={' '.join(shlex.quote(c) for c in command)}\n"
        f"Icon={APP}\n"
        "Terminal=false\n"
        "Categories=Game;Utility;\n"
        f"{extra}"
    )
