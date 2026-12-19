"""Windows: not written yet. This is the skeleton the Windows backend fills in.

Planned (all through the Win32 API with ctypes, no extra dependencies):

- windows / focus: EnumWindows, GetForegroundWindow, GetClassName,
  GetWindowText, SetForegroundWindow
- keys: SendInput with virtual-key codes (keys use X11 keysym names, so a
  keysym -> VK table is needed), real modifier presses like on Linux
- hotkeys: RegisterHotKey in the tray process (hotkeys_external = False),
  which then runs the action; no passthrough needed, Windows hotkeys are
  only taken while registered
- clipboard: OpenClipboard / SetClipboardData (CF_UNICODETEXT)
- renaming the game window: SetWindowTextW works on other processes' windows,
  as in the original AutoIt tool
- hiding the trade tool: ShowWindow(SW_HIDE / SW_SHOWNOACTIVATE) + SetWindowPos
- autostart: a value under HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
- processes: CreateToolhelp32Snapshot or `tasklist`; TerminateProcess
- notifications: the tray icon's balloon messages

Until then the tray, settings and tool manager can start, and everything
else says it isn't supported.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .base import Platform


class WindowsPlatform(Platform):
    name = "windows"
    label = "Windows"
    os = "windows"
    hotkeys_external = False

    def lock(self, path: Path):
        import msvcrt
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "w")
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            fh.close()
            return None
        return fh

    def spawn_detached(self, cmd: list[str], log_file, cwd: Path) -> None:
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=flags, cwd=str(cwd))
