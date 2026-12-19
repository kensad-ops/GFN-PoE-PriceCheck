"""What every Linux desktop shares: processes, notifications, autostart, locks, clipboard.

Window handling, keys and hotkeys depend on the compositor and live in
subclasses (hyprland.py). On a Linux desktop without one, this class still
runs the tray and the trade tool manager; the rest says it isn't supported.
"""

from __future__ import annotations

import fcntl
import os
import shutil
import signal
import subprocess
from pathlib import Path

from .. import APP, paths
from ..config import UserError
from .base import Platform

AUTOSTART_FILE = paths.CONFIG_HOME / "autostart" / f"{APP}.desktop"


class LinuxPlatform(Platform):
    name = "linux"
    label = "this Linux desktop"
    os = "linux"
    unsupported_hint = ": only Hyprland is supported so far"

    # ----- clipboard (Wayland)

    def set_clipboard(self, text: str) -> None:
        if not shutil.which("wl-copy"):
            raise UserError("wl-copy is missing: install wl-clipboard.")
        subprocess.run(["wl-copy", "--type", "text/plain;charset=utf-8"], input=text.encode(), check=True)

    def read_clipboard(self) -> str:
        try:
            r = subprocess.run(["wl-paste", "-n", "-t", "text"], capture_output=True, timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return r.stdout.decode(errors="replace")

    # ----- operating system

    def notify(self, message: str, urgency: str = "normal", icon: Path | None = None) -> None:
        if shutil.which("notify-send"):
            cmd = ["notify-send", "-a", APP, "-u", urgency]
            if icon:
                cmd += ["-i", str(icon)]
            subprocess.run([*cmd, "Exile Bridge", message], check=False)

    def lock(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(path, "w")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fh.close()
            return None
        return fh

    def autostart_enabled(self) -> bool:
        return AUTOSTART_FILE.exists()

    def set_autostart(self, enabled: bool, command: list[str]) -> None:
        if not enabled:
            AUTOSTART_FILE.unlink(missing_ok=True)
            return
        from ..desktop import desktop_entry
        AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
        AUTOSTART_FILE.write_text(desktop_entry(command, autostart=True))

    def processes(self, exe: str) -> list[int]:
        pids = []
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                exe_path = os.readlink(entry / "exe")
                cmdline = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            argv0 = cmdline.split(b"\0", 1)[0].decode(errors="replace")
            # argv[0] covers packages that run the app through a shared electron binary.
            # Skip Electron's helper processes (zygote, renderer, ...): they go with the main one.
            if exe in (os.path.basename(exe_path), os.path.basename(argv0)) and b"--type=" not in cmdline:
                pids.append(int(entry.name))
        return pids

    def terminate(self, pid: int, force: bool = False) -> None:
        try:
            os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
        except ProcessLookupError:
            pass

    def spawn_detached(self, cmd: list[str], log_file, cwd: Path) -> None:
        env = dict(os.environ)
        if cmd[0].endswith(".AppImage") and not shutil.which("fusermount") and not shutil.which("fusermount3"):
            env["APPIMAGE_EXTRACT_AND_RUN"] = "1"  # no FUSE: unpack to /tmp instead of mounting
        subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         env=env, start_new_session=True, cwd=str(cwd))

    def extra_paths(self) -> list[tuple[str, Path]]:
        return [("autostart", AUTOSTART_FILE)]
