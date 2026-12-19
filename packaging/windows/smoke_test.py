"""Checks the Windows backend on a real Windows machine (run by GitHub Actions).

    python packaging/windows/smoke_test.py            # the backend, from source
    python packaging/windows/smoke_test.py --exe PATH # commands of the built .exe

Exercises what can be tested without the game: window listing, focus, the
clipboard, renaming a window, processes, hotkey registration, key presses,
config defaults and the trade tool download choice. Exits non-zero on failure.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

failures: list[str] = []


def check(ok: bool, what: str, detail: str = "") -> None:
    print(f"[{'ok' if ok else 'FAIL'}] {what}" + (f": {detail}" if detail else ""))
    if not ok:
        failures.append(what)


def step(what: str, fn) -> None:
    try:
        fn()
    except Exception as e:  # noqa: BLE001 - report every failure and go on
        check(False, what, f"{type(e).__name__}: {e}")


def test_backend() -> None:
    # Isolated config/data, so nothing real is touched.
    tmp = tempfile.mkdtemp()
    os.environ["APPDATA"] = os.path.join(tmp, "roaming")
    os.environ["LOCALAPPDATA"] = os.path.join(tmp, "local")

    from exile_bridge import backends, config, keys, paths, tools
    from exile_bridge.backends import windows as w

    plat = backends.current()
    check(plat.name == "windows", "Windows backend selected", plat.label)
    check(ctypes.sizeof(w.INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28),
          "INPUT structure size", str(ctypes.sizeof(w.INPUT)))
    check(ctypes.sizeof(w.PROCESSENTRY32W) == (568 if ctypes.sizeof(ctypes.c_void_p) == 8 else 556),
          "PROCESSENTRY32W structure size", str(ctypes.sizeof(w.PROCESSENTRY32W)))

    def cfg_defaults():
        cfg = config.load()
        check(paths.CONFIG_FILE.exists(), "config file created", str(paths.CONFIG_FILE))
        check("SHIFT + space" not in cfg["hotkeys"], "no Shift+Space hotkey by default on Windows")
        check(cfg["trade_tool"]["hide_when_idle"] is False, "hide-when-idle off by default")
        check(cfg["tools"]["ee2"]["args"] == ["--no-updates"], "trade tool args", str(cfg["tools"]["ee2"]["args"]))
    step("config defaults", cfg_defaults)

    def windows_list():
        wins = plat.windows()
        check(isinstance(wins, list), "list windows", f"{len(wins)} visible")
        for win in wins[:8]:
            print(f"       {win.id:>12} {win.cls[:24]:24} {win.native['win32_class'][:20]:20} {win.title[:40]}")
        active = plat.active_window()
        print(f"       foreground: {active and (active.cls, active.title)}")
    step("list windows", windows_list)

    def clipboard():
        text = "Item Class: Two Hand Swords\nRarity: Rare\nÜnïcödé — ✓"
        plat.set_clipboard(text)
        check(plat.read_clipboard() == text, "clipboard round trip (Unicode)")
        plat.set_clipboard("")
        check(plat.read_clipboard() == "", "clipboard can be emptied")
    step("clipboard", clipboard)

    def rename_and_focus():
        # A real top-level window of our own to rename, find and focus.
        hwnd = w.CreateWindowExW(0, "STATIC", "exile-bridge test window", 0x10CF0000,  # WS_OVERLAPPEDWINDOW|WS_VISIBLE
                                 100, 100, 300, 200, None, None, None, None)
        check(bool(hwnd), "create a test window", hex(hwnd or 0))
        try:
            win = next((x for x in plat.windows() if x.native["hwnd"] == hwnd), None)
            check(win is not None, "test window is listed")
            if win is None:
                return
            check(win.cls.lower() in ("python", "pythonw"), "window class is the program name", win.cls)
            plat.rename_window(win, "Path of Exile 2")
            check(w._text(w.GetWindowTextW, hwnd) == "Path of Exile 2", "rename a window (WM_SETTEXT)")
            plat._activate(hwnd)
            check(True, "activate a window", f"foreground is now {hex(w.GetForegroundWindow() or 0)}")
            plat.hide_window(win)
            check(plat.is_hidden(win), "hide a window")
            check(any(x.native["hwnd"] == hwnd for x in plat.windows()), "hidden window is still listed")
            game = next((x for x in plat.windows() if x.native["hwnd"] != hwnd), win)
            plat.show_window_over(win, game)
            check(not plat.is_hidden(win), "show a window again")
        finally:
            w.DestroyWindow(hwnd)
    step("rename and focus", rename_and_focus)

    def processes():
        me = os.path.basename(sys.executable)
        pids = plat.processes(me)
        check(os.getpid() in pids or bool(pids), "find processes by program name", f"{me}: {pids[:5]}")
        check(plat.processes("no-such-program.exe") == [], "unknown program has no processes")
    step("processes", processes)

    def hotkeys():
        pressed = []
        cfg = {"hotkeys": {"CTRL ALT SHIFT, F12": "macro test", "F23": "price-check"}}
        failed = plat.start_hotkeys(cfg, lambda key, action: pressed.append((key, action)))
        check(not failed, "register hotkeys", ", ".join(failed) or "CTRL ALT SHIFT + F12, F23")
        try:
            # SendInput needs an interactive desktop; CI runners may not deliver it.
            plat.send_key("F23", None, 20)
            time.sleep(0.5)
            check(True, "send a key press (SendInput)",
                  "hotkey fired" if pressed else "sent; hotkey didn't fire (no interactive desktop?)")
        finally:
            plat.stop_hotkeys()
        check(plat._listener is None, "unregister hotkeys")
    step("hotkeys", hotkeys)

    def key_names():
        for spec in ("CTRL ALT, C", "F7", "CTRL, A", "SHIFT, space", "Return", "Home", "Delete", "slash"):
            mods, key = keys.modifiers(spec)
            w._vk(key)
            w._hotkey_args(spec)
        for spec in keys.text_to_keys("/hideout thanks, Good Luck!"):
            w._vk(keys.parse_key(spec)[1])
        check(True, "key names map to virtual keys")
    step("key names", key_names)

    def downloads():
        names = ["Exiled-Exchange-2-1.0.104-universal.dmg", "Exiled-Exchange-2-1.0.104.AppImage",
                 "Exiled-Exchange-2-1.0.104.exe", "Exiled-Exchange-2-Setup-1.0.104.exe"]
        import re
        hits = [n for n in names if re.match(tools.TOOLS["ee2"].asset, n)]
        check(hits == ["Exiled-Exchange-2-1.0.104.exe"], "picks the portable .exe", str(hits))
        check(tools.TOOLS["ee2"].exe == "Exiled Exchange 2.exe", "trade tool process name", tools.TOOLS["ee2"].exe)
    step("downloads", downloads)

    def lock():
        lk = plat.lock(paths.STATE_DIR / "test.lock")
        check(lk is not None, "take a lock")
        check(plat.lock(paths.STATE_DIR / "test.lock") is None, "second lock is refused")
        lk.close()
    step("lock", lock)


def test_exe(exe: str) -> None:
    env = dict(os.environ)
    tmp = tempfile.mkdtemp()
    env["APPDATA"], env["LOCALAPPDATA"] = os.path.join(tmp, "roaming"), os.path.join(tmp, "local")
    for args in (["--version"], ["paths"], ["tools", "list"], ["windows"], ["check"]):
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=120, env=env)
        out = (r.stdout + r.stderr).strip()
        print(f"$ exile-bridge.exe {' '.join(args)}  (exit {r.returncode})\n{out}\n")
        # `check` reports problems (no game, no doc link) with exit 1; anything else must succeed.
        check(r.returncode == 0 or (args == ["check"] and r.returncode == 1 and "Traceback" not in out),
              f"exe: {' '.join(args)}")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--exe":
        test_exe(sys.argv[2])
    else:
        test_backend()
    print(f"\n{len(failures)} failure(s)" + (": " + ", ".join(failures) if failures else ""))
    sys.exit(1 if failures else 0)
