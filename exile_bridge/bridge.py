"""The price check and chat macros: the part that talks to the game.

GeForce NOW does not share its clipboard with your PC, so the item text takes a
detour through a Google Doc:

  1. In the game we press the copy-item key, open the Steam overlay's web
     browser (which shows your Google Doc), paste with Ctrl+V and close it.
  2. On this PC we download the doc's text and put it on the clipboard.
  3. We hand it to Awakened PoE Trade / Exiled Exchange 2.

Keys go through Hyprland's send_shortcut dispatcher. Wayland apps can't see
other windows, so the game window is found through Hyprland's IPC, matched
against patterns from the config.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import APP, attach, hypr, paths, visibility, xfocus
from .config import UserError
from .logs import log

# First line of copied item text, per game language (from APT and EE2).
ITEM_PREFIXES = (
    "Item Class: ", "Класс предмета: ", "Classe d'objet: ", "Gegenstandsklasse: ",
    "Classe do Item: ", "Clase de objeto: ", "ชนิดไอเทม: ", "아이템 종류: ",
    "物品種類: ", "物品类别: ", "アイテムクラス: ",
    # Uncut gems in PoE 2 start with the rarity line.
    "Rarity: ", "Редкость: ", "Rareté: ", "Seltenheit: ", "Raridade: ", "Rareza: ",
    "아이템 희귀도: ", "稀有度: ", "レアリティ: ",
)

# Characters we can type, on a US keyboard layout. The streamed game runs on a
# remote PC that reads physical keys, so US-layout keys are what it expects.
_US_PLAIN = {
    " ": "space", "/": "slash", ".": "period", ",": "comma", "'": "apostrophe",
    "-": "minus", "=": "equal", ";": "semicolon", "[": "bracketleft",
    "]": "bracketright", "\\": "backslash", "`": "grave",
}
_US_SHIFTED = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6", "&": "7", "*": "8",
    "(": "9", ")": "0", "_": "minus", "+": "equal", ":": "semicolon",
    '"': "apostrophe", "?": "slash", "<": "comma", ">": "period",
    "{": "bracketleft", "}": "bracketright", "|": "backslash", "~": "grave",
}

CLICK_TOOLS = {
    "wlrctl": ["wlrctl", "pointer", "click", "left"],
    "ydotool": ["ydotool", "click", "0xC0"],
}


def sleep_ms(ms: float) -> None:
    time.sleep(ms / 1000)


def notify(cfg: dict | None, message: str, urgency: str = "normal") -> None:
    if cfg is not None and not cfg["general"]["notify"]:
        return
    if shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", APP, "-i", str(paths.ICON_FILE), "-u", urgency, "Exile Bridge", message],
                       check=False)


# --------------------------------------------------------------------------- keyboard

class Keyboard:
    """Sends key presses to one window."""

    def __init__(self, cfg: dict, window: dict | None):
        self.delay = cfg["timing"]["key_delay_ms"] / 1000
        self.hold_ms = cfg["timing"]["key_hold_ms"]
        self.window = window

    def press(self, spec: str, window: dict | None = None) -> None:
        win = window or self.window
        target = hypr.target_of(win)
        if target.startswith("address:"):
            hypr.focus_window(target.removeprefix("address:"))
        xfocus.ensure(win)  # the trade tool may hold X11 focus behind Hyprland's back
        hypr.send_shortcut(spec, target, self.hold_ms)
        if self.delay:
            time.sleep(self.delay)

    def type_text(self, text: str) -> None:
        for spec in text_to_keys(text):
            self.press(spec)

    def paste_text(self, text: str, sync_ms: float) -> None:
        """Enter text by pasting it, like APT/EE2's chat commands do.

        GeForce NOW sends the local clipboard to the remote PC when it changes,
        so after setting it, wait `sync_ms` for that to happen, then Ctrl+V.
        """
        set_clipboard(text)
        ensure_clipboard(text)
        sleep_ms(sync_ms)
        self.press("CTRL, V")


def text_to_keys(text: str) -> list[str]:
    keys = []
    for ch in text:
        if ch.isascii() and ch.isalnum():
            keys.append(f"SHIFT, {ch.lower()}" if ch.isupper() else ch)
        elif ch in _US_PLAIN:
            keys.append(_US_PLAIN[ch])
        elif ch in _US_SHIFTED:
            keys.append(f"SHIFT, {_US_SHIFTED[ch]}")
        else:
            raise UserError(f"Can't type the character {ch!r}: only US-keyboard ASCII is supported.")
    return keys


# --------------------------------------------------------------------------- google doc

def doc_id(url: str) -> str:
    m = re.search(r"/document/d/([A-Za-z0-9_-]+)", url or "")
    if not m:
        raise UserError("The Google Doc link isn't set, or doesn't look like a Google Doc link.")
    return m.group(1)


def _http_get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.read().decode("utf-8-sig", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 404):
            raise UserError(
                f"Google returned HTTP {e.code} for the doc. Share it as "
                "'Anyone with the link: Editor' and check the link."
            ) from e
        raise UserError(f"Couldn't download the Google Doc: HTTP {e.code}") from e
    except urllib.error.URLError as e:
        raise UserError(f"Couldn't download the Google Doc: {e.reason}") from e


def fetch_doc_text(cfg: dict) -> str:
    gd = cfg["google_doc"]
    did = doc_id(gd["url"])
    bust = int(time.time() * 1000)
    if gd["fetch"] == "edit":
        # The original Windows tool's method: dig the text out of the editor
        # page's embedded document model.
        page = _http_get(f"https://docs.google.com/document/d/{did}/edit?nocache={bust}")
        marker = '"ty":"is","ibi":1,"s":"'
        start = page.find(marker)
        if start < 0:
            return ""
        start += len(marker)
        end = page.find('"},{"ty', start)
        try:
            text = json.loads(f'"{page[start:end if end >= 0 else None]}"')
        except json.JSONDecodeError:
            return ""
    else:
        text = _http_get(f"https://docs.google.com/document/d/{did}/export?format=txt&nocache={bust}")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\u000b", "\n").strip()


def is_item(text: str) -> bool:
    return text.startswith(ITEM_PREFIXES)


def wait_for_item(cfg: dict, baseline: str | None) -> str:
    """Poll the doc until it holds item text different from `baseline`.

    If it still holds the same item after `same_item_wait` seconds, you most
    likely checked the same item twice, so that text is used.
    """
    gd = cfg["google_doc"]
    start = time.monotonic()
    last = ""
    tries = 0
    while True:
        text = fetch_doc_text(cfg)
        tries += 1
        elapsed = time.monotonic() - start
        if is_item(text):
            last = text
            # Text that merely extends the previous item (keys typed into the doc
            # instead of a paste) is still the previous item.
            new = not baseline or not text.startswith(baseline)
            if new or elapsed >= gd["same_item_wait"]:
                log.info("doc: item found after %.2fs (%d fetches, %s)", elapsed, tries,
                         "new" if new else "same as before")
                if baseline and text != baseline and not new:
                    log.warning("doc: text was appended to the previous item instead of replacing it: %r",
                                text[len(baseline):][:40])
                return text
        if elapsed >= gd["timeout"]:
            if last:
                return last
            raise UserError(
                "The Google Doc has no item text. Is the doc open in the Steam overlay "
                "browser, and does the overlay key match steam_overlay_key?"
            )
        time.sleep(gd["poll_interval"])


# --------------------------------------------------------------------------- clipboard / click

def set_clipboard(text: str) -> None:
    if not shutil.which("wl-copy"):
        raise UserError("wl-copy is missing: install wl-clipboard.")
    subprocess.run(["wl-copy", "--type", "text/plain;charset=utf-8"], input=text.encode(), check=True)


def read_clipboard() -> str:
    try:
        r = subprocess.run(["wl-paste", "-n", "-t", "text"], capture_output=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.decode(errors="replace")


def is_tool_marker(text: str) -> bool:
    """The placeholder APT/EE2 write when their price-check hotkey fires."""
    return text.startswith("__") and "_FORCE_EMPTY_" in text


def _wait_focus(win: dict, timeout_ms: float) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        if xfocus.has_focus(win):
            return True
        time.sleep(0.02)
    return False


def wait_for_marker(timeout_ms: float) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        if is_tool_marker(read_clipboard()):
            return True
        time.sleep(0.01)
    return False


def ensure_clipboard(text: str) -> None:
    """Make sure the clipboard still holds `text`; the trade tool may have replaced it.

    APT/EE2 write a "__EE2_FORCE_EMPTY_<time>" / "__APT_FORCE_EMPTY_<time>"
    marker when one of their own price-check hotkeys fires.
    """
    current = read_clipboard()
    if current.strip() != text.strip():
        log.warning("clipboard changed before pasting (%r…), setting it again", current[:30])
        set_clipboard(text)


def click_command(cfg: dict) -> list[str]:
    choice = cfg["paste"]["click_tool"]
    names = list(CLICK_TOOLS) if choice == "auto" else [choice]
    for name in names:
        if name not in CLICK_TOOLS:
            raise UserError(f"Unknown click tool {name!r}: use auto, wlrctl or ydotool.")
        if shutil.which(CLICK_TOOLS[name][0]):
            return CLICK_TOOLS[name]
    raise UserError('The "click" paste method needs wlrctl or ydotool. Install one, or use the "hotkey" method.')


def paste_field(cfg: dict) -> tuple[int, int]:
    field = cfg["paste"]["field"]
    if len(field) == 2:
        return int(field[0]), int(field[1])
    if paths.CALIBRATION_FILE.exists():
        data = json.loads(paths.CALIBRATION_FILE.read_text())
        return int(data["x"]), int(data["y"])
    raise UserError("The trade tool's paste field position isn't set: calibrate it in Settings > Price check.")


def save_paste_field(x: int, y: int) -> None:
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    paths.CALIBRATION_FILE.write_text(json.dumps({"x": x, "y": y}) + "\n")
    log.info("paste field calibrated at %d,%d", x, y)


# --------------------------------------------------------------------------- actions

def require_game(cfg: dict) -> dict:
    g = cfg["game"]
    if not g.get("class") and not g.get("title"):
        raise UserError("The game window isn't set: fill in Settings > Windows.")
    game = game_context(cfg)
    if game is None:
        raise UserError("The GeForce NOW game window isn't focused.")
    return game


def game_context(cfg: dict) -> dict | None:
    """The game window if you're in the game, else None.

    You're in the game when the game window is focused, or when the trade tool
    is: its overlay sits on top of the game and takes focus on Hyprland.
    """
    win = hypr.active_window()
    if not win:
        return None
    if attach.is_game_window(cfg, win):
        return win
    if hypr.window_matches(win, {"class": cfg["trade_tool"]["class"]}):
        return next((w for w in hypr.clients() if attach.is_game_window(cfg, w)), None)
    return None


def price_check(cfg: dict) -> None:
    game = require_game(cfg)
    t, gfn, tool_cfg, paste = cfg["timing"], cfg["gfn"], cfg["trade_tool"], cfg["paste"]
    method = paste["method"]
    if method not in ("click", "hotkey"):
        raise UserError(f'The paste method must be "click" or "hotkey", not {method!r}.')
    if method == "click":  # fail before touching the game
        click = click_command(cfg)
        field = paste_field(cfg)
    log.info("price check: start (game %r, paste=%s)", game.get("title"), method)

    # Read what the doc holds now, while the keys go to the game, to tell the
    # new item from the previous one.
    baseline: dict = {}

    def read_baseline():
        try:
            baseline["text"] = fetch_doc_text(cfg)
        except UserError as e:
            baseline["error"] = e

    reader = threading.Thread(target=read_baseline, daemon=True)
    reader.start()

    kb = Keyboard(cfg, game)
    kb.press(gfn["copy_item_key"])
    sleep_ms(t["after_copy_ms"])
    kb.press(gfn["steam_overlay_key"])
    sleep_ms(t["overlay_open_ms"])
    kb.press("CTRL, A")
    kb.press("CTRL, V")
    sleep_ms(t["doc_paste_ms"])
    kb.press(gfn["steam_overlay_key"])
    sleep_ms(t["overlay_close_ms"])
    log.info("price check: item pasted into the doc in GFN")

    reader.join(timeout=10)
    if "error" in baseline:
        raise baseline["error"]
    item = wait_for_item(cfg, baseline.get("text")) + "\n"
    log.info("price check: %s", item.splitlines()[min(2, len(item.splitlines()) - 1)])

    tool = hypr.find_window(tool_cfg)
    if tool is None:
        log.warning("price check: no trade tool window matches %r", tool_cfg["class"])
    elif visibility.enabled(cfg):
        visibility.show(cfg, game)
    if method == "hotkey":
        # The tool's own price check: when its hotkey fires, APT/EE2 write a
        # "__…_FORCE_EMPTY_<time>" marker to the clipboard, then poll it every
        # 48 ms for half a second for item text. So: press the hotkey, wait for
        # the marker, and put the item on the clipboard right away.
        if is_tool_marker(read_clipboard()):
            set_clipboard(" ")  # an old marker would look like a fresh reaction
        pressed = time.monotonic()
        kb.press(tool_cfg["price_check_key"])
        if wait_for_marker(t["hotkey_wait_ms"]):
            log.info("price check: tool reacted after %.0f ms (limit %d ms)",
                     (time.monotonic() - pressed) * 1000, t["hotkey_wait_ms"])
        else:
            set_clipboard(item)  # still try: the tool may just be slow
            raise UserError(
                f"The trade tool didn't react to {tool_cfg['price_check_key']!r}. Is it running, and is that "
                "its locked price-check hotkey (Settings > Price check)?")
        set_clipboard(item)
        visibility.touch()
        # The tool only focuses its overlay if it was "used recently"; otherwise
        # the price check shows up but can't be clicked or closed with Esc.
        # If it hasn't taken focus shortly after, activate the overlay once.
        tool = hypr.find_window(tool_cfg)
        if tool and not _wait_focus(tool, t["tool_open_ms"]):
            log.info("price check: activating the tool's overlay")
            kb.press(tool_cfg["overlay_key"])
        visibility.touch()
        log.info("price check: done (hotkey)")
        return

    set_clipboard(item)
    old_cursor = hypr.cursor_pos()
    kb.press(tool_cfg["overlay_key"])  # through the game window to the tool's global hotkey
    sleep_ms(t["tool_open_ms"])
    hypr.move_cursor(*field)
    sleep_ms(30)
    subprocess.run(click, check=True)  # focuses the field; no Ctrl+A: the tool clears it after each search
    sleep_ms(50)
    tool = hypr.find_window(tool_cfg) or tool
    ensure_clipboard(item)
    kb.press("CTRL, V", window=tool)
    sleep_ms(30)
    hypr.move_cursor(*old_cursor)
    visibility.touch()
    log.info("price check: done (click)")


def show_tool(cfg: dict) -> None:
    """Toggle the trade tool's overlay, bringing its window back if it's hidden."""
    game = require_game(cfg)
    if visibility.enabled(cfg):
        visibility.show(cfg, game)
    # Through the game window to the tool's global hotkey.
    Keyboard(cfg, game).press(cfg["trade_tool"]["overlay_key"])
    visibility.touch()


def parse_macro_step(step: str, paste: bool = False) -> tuple[str, str]:
    """Split and validate a macro step. `paste`: text is pasted, so any character works."""
    kind, sep, arg = step.partition(":")
    if not sep or kind not in ("key", "text", "sleep"):
        raise UserError(f'Bad macro step {step!r}: use "key:MODS, KEY", "text:..." or "sleep:MS".')
    if kind == "key":
        hypr.parse_key(arg)
    elif kind == "text" and not paste:
        text_to_keys(arg)
    elif kind == "sleep":
        try:
            float(arg)
        except ValueError as e:
            raise UserError(f"Bad macro step {step!r}: sleep needs milliseconds.") from e
    return kind, arg


def run_macro(cfg: dict, name: str) -> None:
    macros = cfg["macros"]
    if name not in macros:
        raise UserError(f"No macro named {name!r} (known: {', '.join(sorted(macros)) or 'none'}).")
    paste = cfg["chat"]["text"] == "paste"
    steps = [parse_macro_step(s, paste) for s in macros[name]]
    kb = Keyboard(cfg, require_game(cfg))
    log.info("macro %s: %d steps (text is %s)", name, len(steps), "pasted" if paste else "typed")
    for kind, arg in steps:
        if kind == "key":
            kb.press(arg)
        elif kind == "text" and paste:
            kb.paste_text(arg, cfg["chat"]["paste_sync_ms"])
        elif kind == "text":
            kb.type_text(arg)
        else:
            sleep_ms(float(arg))


def passthrough(cfg: dict, key: str) -> bool:
    """Re-send a bound key to the focused window when it isn't the game.

    Hyprland binds are global, so a bind on F6 would otherwise swallow F6 in
    every other app. Returns True if the key was passed on.
    """
    if game_context(cfg) is not None:
        return False
    hypr.send_shortcut(key, "activewindow")
    return True


# --------------------------------------------------------------------------- setup check

def _tool_locked_hotkey(tool_dir: str) -> str | None:
    """The trade tool's locked price-check hotkey, from its config file."""
    path = paths.CONFIG_HOME / tool_dir / "apt-data" / "config.json"
    try:
        widgets = json.loads(path.read_text()).get("widgets", [])
    except (OSError, ValueError):
        return None
    for w in widgets:
        if w.get("wmType") == "price-check":
            return w.get("hotkeyLocked")
    return None


def check(cfg: dict) -> list[tuple[bool, str, str]]:
    """Check the setup. Returns (ok, message, hint) entries."""
    out: list[tuple[bool, str, str]] = []

    def report(ok: bool, msg: str, hint: str = "") -> None:
        out.append((ok, msg, "" if ok else hint))

    try:
        hypr.request("j/version")
        report(True, "Hyprland IPC socket reachable")
    except UserError as e:
        report(False, str(e))
        return out
    report(bool(shutil.which("wl-copy")), "wl-copy installed", "Install wl-clipboard.")
    if cfg["paste"]["method"] == "click":
        try:
            report(True, f"click tool: {click_command(cfg)[0]}")
        except UserError as e:
            report(False, str(e))
        try:
            report(True, "paste field position: {}, {}".format(*paste_field(cfg)))
        except UserError as e:
            report(False, str(e))

    g = cfg["game"]
    if not g.get("class") and not g.get("title"):
        report(False, "game window not set", "Fill in Settings > Windows.")
    else:
        game = next((w for w in hypr.clients() if attach.is_game_window(cfg, w)), None)
        report(game is not None, "GeForce NOW window found" + (f": {game['title']!r}" if game else ""),
               "Start the game in GeForce NOW, then pick its window in Settings > Windows.")
        if game:
            report(bool(game.get("xwayland")), "GeForce NOW runs under XWayland",
                   "APT/EE2 can't see native Wayland windows. Try: "
                   "flatpak override --user --nosocket=wayland com.nvidia.geforcenow")
            wanted = {attach.tool_window_title(t) for t in attach.DEFAULT_TITLES}
            if cfg["attach"]["mode"] == "rename":
                want = attach.target_title(cfg, game["title"])
                report(game["title"] == want, f"window title is what the trade tool looks for ({want!r})",
                       "The tray renames it within a second; or run: exile-bridge attach")
                report(bool(shutil.which("xprop")), "xprop installed (renames the window)", "Install xorg-xprop.")
            else:
                report(game["title"] in wanted,
                       f"window title {game['title']!r} is one the trade tools look for ({', '.join(sorted(wanted))})",
                       "Turn on window renaming in Settings > Windows.")

    tool = hypr.find_window(cfg["trade_tool"])
    report(tool is not None, "trade tool window found" + (f": {tool['class']}" if tool else ""),
           "Start a trade tool from the tray menu.")
    if cfg["paste"]["method"] == "hotkey":
        active = {"apt": ("awakened-poe-trade", "APT"), "ee2": ("exiled-exchange-2", "EE2")}.get(cfg["tools"]["active"])
        for tid, title in [active] if active else []:
            locked = _tool_locked_hotkey(tid)
            if locked is None:
                continue
            want = hypr.parse_key(cfg["trade_tool"]["price_check_key"])
            have = hypr.parse_key(locked)
            same = (sorted(want[0].split()), want[1].upper()) == (sorted(have[0].split()), have[1].upper())
            report(same, f"{title}'s locked price-check hotkey is {locked!r}",
                   f"Set Settings > Price check > 'Price check (locked)' to {locked!r}, or change it in {title}.")
    if tool and visibility.enabled(cfg):
        report(paths.HYPR_BINDS_FILE.exists() and "hide_tool = true" in paths.HYPR_BINDS_FILE.read_text(),
               "hide-when-idle window rule generated",
               "Save the settings (or run exile-bridge apply-hotkeys) to update the Hyprland rules.")
    if tool:
        report(bool(tool.get("xwayland")), "trade tool runs under XWayland",
               "Add --ozone-platform=x11 to its launch arguments.")

    try:
        text = fetch_doc_text(cfg)
        first = text.splitlines()[0] if text else "(empty)"
        report(True, f"Google Doc readable, first line: {first[:60]!r}")
    except UserError as e:
        report(False, str(e))

    for name, steps in cfg["macros"].items():
        try:
            for s in steps:
                parse_macro_step(s, cfg["chat"]["text"] == "paste")
        except UserError as e:
            report(False, f"macro {name}: {e}")
    return out
