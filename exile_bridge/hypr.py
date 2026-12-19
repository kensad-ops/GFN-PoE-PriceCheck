"""Talking to Hyprland over its IPC socket (what hyprctl does)."""

from __future__ import annotations

import json
import os
import re
import socket
import time

from .config import UserError


def _socket_path() -> str:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if not sig or not runtime:
        raise UserError("Not running inside a Hyprland session (HYPRLAND_INSTANCE_SIGNATURE is not set).")
    return f"{runtime}/hypr/{sig}/.socket.sock"


def request(msg: str) -> str:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(5)
        try:
            s.connect(_socket_path())
        except OSError as e:
            raise UserError(f"Can't reach Hyprland's IPC socket: {e}") from e
        s.sendall(msg.encode())
        chunks = []
        while chunk := s.recv(65536):
            chunks.append(chunk)
    return b"".join(chunks).decode(errors="replace")


def query(what: str):
    return json.loads(request(f"j/{what}"))


def lua_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dispatch(lua_dispatcher: str) -> None:
    reply = request(f"dispatch {lua_dispatcher}").strip()
    if reply != "ok":
        raise UserError(f"Hyprland refused {lua_dispatcher}: {reply}")


def reload_config() -> None:
    reply = request("reload").strip()
    if reply != "ok":
        raise UserError(f"Hyprland config reload failed: {reply}")


def clients() -> list[dict]:
    return query("clients")


def active_window() -> dict | None:
    win = query("activewindow")
    return win if win and win.get("address") else None


def cursor_pos() -> tuple[int, int]:
    pos = query("cursorpos")
    return int(pos["x"]), int(pos["y"])


def focus_window(address: str, settle_ms: float = 15) -> None:
    """Give a window keyboard focus, if it doesn't have it already."""
    active = active_window()
    if active and active.get("address") == address:
        return
    dispatch(f"hl.dsp.focus({{window={lua_str('address:' + address)}}})")
    time.sleep(settle_ms / 1000)


def move_cursor(x: int, y: int) -> None:
    dispatch(f"hl.dsp.cursor.move({{x={int(x)}, y={int(y)}}})")


# --------------------------------------------------------------------------- keys

def parse_key(spec: str) -> tuple[str, str]:
    """Split a key spec into (mods, key).

    Accepts "CTRL ALT, C" (config style) and "CTRL + ALT + C" (Hyprland bind
    style); "F7" has no mods.
    """
    spec = spec.strip()
    if "," in spec:
        mods, key = spec.rsplit(",", 1)
    elif "+" in spec.strip("+"):
        *mods_list, key = [p.strip() for p in spec.split("+")]
        mods = " ".join(mods_list)
    else:
        return "", spec
    return " ".join(mods.upper().split()), key.strip()


_MOD_KEYS = {"SHIFT": "Shift_L", "CTRL": "Control_L", "CONTROL": "Control_L", "ALT": "Alt_L",
             "SUPER": "Super_L", "WIN": "Super_L", "LOGO": "Super_L", "MOD4": "Super_L"}


def send_shortcut(spec: str, target: str = "activewindow", hold_ms: float = 20) -> None:
    """Press a key combination as real key events.

    Hyprland's send_shortcut only marks modifiers as held alongside the key;
    it never sends the Ctrl/Shift/Alt key presses. GeForce NOW forwards raw
    key presses to the remote PC, so the game would see a plain "a" instead
    of Ctrl+A. So each modifier is pressed for real (send_key_state), the
    held-modifier state is passed along too (X11 global hotkeys check it),
    and everything is released in reverse order.

    send_key_state ignores its window argument and always types into the
    focused window, so the target window is focused first. Otherwise keys
    meant for the game land in the trade tool whenever it has focus.
    """
    mods, key = parse_key(spec)
    mod_names = mods.split()
    for m in mod_names:
        if m not in _MOD_KEYS:
            raise UserError(f"Unknown modifier {m!r} in {spec!r}: use SHIFT, CTRL, ALT or SUPER.")
    if target.startswith("address:"):
        focus_window(target.removeprefix("address:"))

    def key_state(k: str, state: str, held: list[str]) -> None:
        dispatch(f"hl.dsp.send_key_state({{mods={lua_str(' '.join(held))}, key={lua_str(k)}, "
                 f"state={lua_str(state)}}})")

    held: list[str] = []
    for m in mod_names:
        key_state(_MOD_KEYS[m], "down", held)
        held.append(m)
    key_state(key, "down", held)
    if hold_ms:
        time.sleep(hold_ms / 1000)  # let the remote game see the combination
    key_state(key, "up", held)
    for m in reversed(mod_names):
        held.remove(m)
        key_state(_MOD_KEYS[m], "up", held)


# --------------------------------------------------------------------------- windows

def window_matches(win: dict, patterns: dict) -> bool:
    """True if the window matches every pattern that is set (class, title)."""
    cls, title = patterns.get("class") or "", patterns.get("title") or ""
    if not cls and not title:
        return False
    try:
        if cls and not re.search(cls, win.get("class", "")):
            return False
        if title and not re.search(title, win.get("title", "")):
            return False
    except re.error as e:
        raise UserError(f"Bad window pattern: {e}") from e
    return True


def find_window(patterns: dict) -> dict | None:
    return next((w for w in clients() if window_matches(w, patterns)), None)


def target_of(win: dict | None) -> str:
    return f"address:{win['address']}" if win else "activewindow"
