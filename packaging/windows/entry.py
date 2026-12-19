"""Entry point of the packaged exile-bridge.exe (PyInstaller).

The .exe is a windowed program (no console window for the tray). Run from a
terminal with a command (`exile-bridge.exe check`), it attaches to that
terminal so the output shows up there.
"""

import os
import sys

if sys.platform == "win32" and len(sys.argv) > 1 and sys.stdout is None:
    import ctypes
    if ctypes.windll.kernel32.AttachConsole(-1):  # ATTACH_PARENT_PROCESS
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", buffering=1)
        sys.stderr = sys.stdout
        print()  # the prompt is already printed: start on a new line
for name in ("stdout", "stderr"):
    if getattr(sys, name) is None:  # started from Explorer / autostart
        setattr(sys, name, open(os.devnull, "w"))

from exile_bridge.cli import main  # noqa: E402

sys.exit(main())
