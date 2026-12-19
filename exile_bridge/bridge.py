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

from . import APP, hypr, paths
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
        self.target = hypr.target_of(window)

    def press(self, spec: str, target: str | None = None) -> None:
        hypr.send_shortcut(spec, target or self.target)
        if self.delay:
            time.sleep(self.delay)

    def type_text(self, text: str) -> None:
        for spec in text_to_keys(text):
            self.press(spec)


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
            if text != baseline or elapsed >= gd["same_item_wait"]:
                log.info("doc: item found after %.2fs (%d fetches, %s)", elapsed, tries,
                         "new" if text != baseline else "same as before")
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
    win = hypr.active_window()
    if not win or not hypr.window_matches(win, g):
        raise UserError("The GeForce NOW game window isn't focused.")
    return win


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
    if method == "hotkey":
        # APT/EE2 clear the clipboard when their hotkey fires, then poll it for
        # about half a second, so the item goes on the clipboard right after.
        kb.press(tool_cfg["price_check_key"])
        sleep_ms(t["hotkey_clipboard_ms"])
        set_clipboard(item)
        log.info("price check: done (hotkey)")
        return

    set_clipboard(item)
    old_cursor = hypr.cursor_pos()
    kb.press(tool_cfg["overlay_key"])  # through the game window to the tool's global hotkey
    sleep_ms(t["tool_open_ms"])
    hypr.move_cursor(*field)
    sleep_ms(30)
    subprocess.run(click, check=True)
    sleep_ms(50)
    tool = hypr.find_window(tool_cfg) or tool
    kb.press("CTRL, V", target=hypr.target_of(tool))
    sleep_ms(30)
    hypr.move_cursor(*old_cursor)
    log.info("price check: done (click)")


def parse_macro_step(step: str) -> tuple[str, str]:
    kind, sep, arg = step.partition(":")
    if not sep or kind not in ("key", "text", "sleep"):
        raise UserError(f'Bad macro step {step!r}: use "key:MODS, KEY", "text:..." or "sleep:MS".')
    if kind == "text":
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
    steps = [parse_macro_step(s) for s in macros[name]]
    kb = Keyboard(cfg, require_game(cfg))
    log.info("macro %s: %d steps", name, len(steps))
    for kind, arg in steps:
        if kind == "key":
            kb.press(arg)
        elif kind == "text":
            kb.type_text(arg)
        else:
            sleep_ms(float(arg))


def passthrough(cfg: dict, key: str) -> bool:
    """Re-send a bound key to the focused window when it isn't the game.

    Hyprland binds are global, so a bind on F6 would otherwise swallow F6 in
    every other app. Returns True if the key was passed on.
    """
    win = hypr.active_window()
    if win and hypr.window_matches(win, cfg["game"]):
        return False
    hypr.send_shortcut(key, "activewindow")
    return True


# --------------------------------------------------------------------------- setup check

def _tool_window_titles() -> dict[str, str]:
    """The 'Window title' setting of installed APT / EE2."""
    found = {}
    for name in ("awakened-poe-trade", "exiled-exchange-2"):
        path = paths.CONFIG_HOME / name / "apt-data" / "config.json"
        try:
            found[name] = json.loads(path.read_text()).get("windowTitle", "")
        except (OSError, ValueError):
            pass
    return found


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
        game = hypr.find_window(g)
        report(game is not None, "GeForce NOW window found" + (f": {game['title']!r}" if game else ""),
               "Start the game in GeForce NOW, then pick its window in Settings > Windows.")
        if game:
            report(bool(game.get("xwayland")), "GeForce NOW runs under XWayland",
                   "APT/EE2 can't see native Wayland windows. Try: "
                   "flatpak override --user --nosocket=wayland com.nvidia.geforcenow")
            for name, title in _tool_window_titles().items():
                report(title == game["title"], f"{name} 'Window title' setting is {title!r}",
                       f"Set it to {game['title']!r} in {name}'s settings if you use it for this game "
                       "(it must match exactly).")

    tool = hypr.find_window(cfg["trade_tool"])
    report(tool is not None, "trade tool window found" + (f": {tool['class']}" if tool else ""),
           "Start a trade tool from the tray menu.")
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
                parse_macro_step(s)
        except UserError as e:
            report(False, f"macro {name}: {e}")
    return out
