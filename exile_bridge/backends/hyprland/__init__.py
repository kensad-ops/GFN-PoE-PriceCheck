"""Hyprland (0.55+, Lua config) with GeForce NOW and the trade tools under XWayland.

- Windows and focus: Hyprland's IPC socket. Wayland apps can't see other
  apps' windows, so the compositor is asked.
- Keys: send_key_state with real modifier presses, after focusing the target
  in Hyprland and in X11 (see ipc.send_shortcut and backends/x11.py).
- Renaming the game window: xprop (it's an XWayland window).
- Hiding the trade tool: a window rule parks it on a hidden special
  workspace; it's moved back over the game when needed.
- Hotkeys: hypr/exile-bridge.lua loads a generated binds file; each bind runs
  `exile-bridge --passthrough KEY ACTION`.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path

from ... import paths
from ...config import UserError
from ...logs import log
from .. import x11
from ..base import Report, Window
from ..linux import LinuxPlatform
from . import ipc

SPECIAL = "special:exile-bridge"   # where the trade tool hides
BINDS_FILE = paths.DATA_DIR / "hypr" / "binds.lua"

CLICK_TOOLS = {
    "wlrctl": ["wlrctl", "pointer", "click", "left"],
    "ydotool": ["ydotool", "click", "0xC0"],
}


def _window(raw: dict) -> Window:
    return Window(id=raw.get("address", ""), cls=raw.get("class", ""), title=raw.get("title", ""), native=raw)


def _target(win: Window | None) -> str:
    return f"address:{win.id}" if win else "activewindow"


def _norm(address: str) -> str:
    """Event addresses omit the 0x."""
    return "0x" + (address or "").lower().removeprefix("0x")


class HyprlandPlatform(LinuxPlatform):
    name = "hyprland"
    label = "Hyprland"
    hotkeys_reload_label = "Reload Hyprland after saving when hotkeys change"

    # ----- windows

    def windows(self) -> list[Window]:
        return [_window(c) for c in ipc.clients()]

    def active_window(self) -> Window | None:
        raw = ipc.active_window()
        return _window(raw) if raw else None

    def window_note(self, win: Window) -> str:
        return "yes" if win.native.get("xwayland") else "no"

    def window_note_header(self) -> str:
        return "XWAYLAND"

    # ----- keyboard

    def send_key(self, spec: str, win: Window | None, hold_ms: float) -> None:
        if win is not None:
            ipc.focus_window(win.id)
            if win.native.get("xwayland"):
                # The trade tool may hold X11 focus behind Hyprland's back.
                x11.ensure_focus(win.id, win.cls, win.title)
        ipc.send_shortcut(spec, _target(win), hold_ms)

    def holds_keyboard_focus(self, win: Window) -> bool:
        # X11 focus: what Hyprland reports is checked separately by callers.
        return bool(win.native.get("xwayland")) and x11.has_focus(win.id, win.cls, win.title)

    # ----- mouse

    def cursor_pos(self) -> tuple[int, int]:
        return ipc.cursor_pos()

    def move_cursor(self, x: int, y: int) -> None:
        ipc.move_cursor(x, y)

    def _click_command(self, cfg: dict) -> list[str]:
        choice = cfg["paste"]["click_tool"]
        names = list(CLICK_TOOLS) if choice == "auto" else [choice]
        for name in names:
            if name not in CLICK_TOOLS:
                raise UserError(f"Unknown click tool {name!r}: use auto, wlrctl or ydotool.")
            if shutil.which(CLICK_TOOLS[name][0]):
                return CLICK_TOOLS[name]
        raise UserError('The "click" paste method needs wlrctl or ydotool. Install one, or use the "hotkey" method.')

    def click_tool(self, cfg: dict) -> str:
        return self._click_command(cfg)[0]

    def click(self, cfg: dict) -> None:
        subprocess.run(self._click_command(cfg), check=True)

    # ----- renaming

    def can_rename(self, win: Window) -> bool:
        return bool(win.native.get("xwayland"))

    def rename_window(self, win: Window, title: str) -> None:
        wid = x11.find_window(win.cls, win.title)
        if wid is None:
            raise UserError(f"no X window found for {win.title!r}")
        x11.set_title(wid, title)
        log.info("attach: X window %s renamed", wid)

    # ----- hiding the trade tool

    def is_hidden(self, win: Window) -> bool:
        return (win.native.get("workspace") or {}).get("name", "") == SPECIAL

    def hide_window(self, win: Window) -> None:
        ipc.dispatch(f"hl.dsp.window.move({{workspace={ipc.lua_str(SPECIAL)}, "
                     f"window={ipc.lua_str(_target(win))}, follow=false}})")

    def show_window_over(self, win: Window, game: Window) -> None:
        target = ipc.lua_str(_target(win))
        tws, gws = win.native.get("workspace") or {}, game.native.get("workspace") or {}
        if self.is_hidden(win) or tws.get("id") != gws.get("id"):
            ws = gws.get("name") or str(gws.get("id"))
            ipc.dispatch(f"hl.dsp.window.move({{workspace={ipc.lua_str(ws)}, window={target}, follow=false}})")
        (x, y), (w, h) = game.native["at"], game.native["size"]
        if list(win.native.get("at", [])) != [x, y]:
            ipc.dispatch(f"hl.dsp.window.move({{x={int(x)}, y={int(y)}, window={target}}})")
        if list(win.native.get("size", [])) != [w, h]:
            ipc.dispatch(f"hl.dsp.window.resize({{x={int(w)}, y={int(h)}, window={target}}})")

    # ----- hotkeys

    def write_binds(self, cfg: dict) -> Path:
        """Write the data file that hypr/exile-bridge.lua loads: binds and window rule patterns."""
        from ...desktop import command_path
        cmd = command_path()
        lua = ipc.lua_str
        lines = [
            "-- Generated by exile-bridge from ~/.config/exile-bridge/config.toml.",
            "-- Don't edit: change hotkeys in the settings window (or the config) instead.",
            "return {",
            f"\tgame_class = {lua(cfg['game'].get('class') or '')},",
            f"\ttool_class = {lua(cfg['trade_tool'].get('class') or '')},",
            f"\thide_tool = {'true' if cfg['trade_tool'].get('hide_when_idle') else 'false'},",
            "\tbinds = {",
        ]
        for key, action in cfg["hotkeys"].items():
            action_args = " ".join(shlex.quote(a) for a in shlex.split(action))
            exec_cmd = f"{shlex.quote(cmd)} --passthrough {shlex.quote(key)} {action_args}"
            lines.append(f"\t\t{{ key = {lua(key)}, cmd = {lua(exec_cmd)}, desc = {lua(action)} }},")
        lines += ["\t},", "}", ""]
        BINDS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = BINDS_FILE.with_suffix(".tmp")
        tmp.write_text("\n".join(lines))
        os.replace(tmp, BINDS_FILE)
        log.info("wrote %s", BINDS_FILE)
        return BINDS_FILE

    def apply_hotkeys(self, cfg: dict, reload: bool = True) -> str:
        self.write_binds(cfg)
        if reload:
            ipc.reload_config()
            log.info("Hyprland config reloaded")
        return f"Wrote {BINDS_FILE}" + (" and reloaded Hyprland" if reload else "")

    def ensure_hotkeys(self, cfg: dict) -> None:
        if not BINDS_FILE.exists():
            try:
                self.write_binds(cfg)
            except OSError as e:
                log.error("couldn't write Hyprland binds: %s", e)

    # ----- tray

    def focus_watcher(self, callback, parent=None):
        from .events import HyprEvents

        def on_event(name: str, data: str) -> None:
            if name == "activewindowv2":
                callback(_norm(data))

        return HyprEvents(on_event, parent)

    # ----- setup check

    def check_basics(self, cfg: dict, report: Report) -> bool:
        try:
            ipc.request("j/version")
            report(True, "Hyprland IPC socket reachable")
        except UserError as e:
            report(False, str(e))
            return False
        report(bool(shutil.which("wl-copy")), "wl-copy installed", "Install wl-clipboard.")
        return True

    def check_game(self, cfg: dict, game: Window, report: Report) -> None:
        hint = "APT/EE2 can't see native Wayland windows."
        if "geforce" in game.cls.lower():
            hint += " Try: flatpak override --user --nosocket=wayland com.nvidia.geforcenow"
        report(bool(game.native.get("xwayland")), "game window runs under XWayland", hint)
        if cfg["attach"]["mode"] == "rename":
            report(x11.xprop_available(), "xprop installed (renames the window)", "Install xorg-xprop.")

    def check_tool(self, cfg: dict, tool: Window, report: Report) -> None:
        if cfg["trade_tool"].get("hide_when_idle"):
            report(BINDS_FILE.exists() and "hide_tool = true" in BINDS_FILE.read_text(),
                   "hide-when-idle window rule generated",
                   "Save the settings (or run exile-bridge apply-hotkeys) to update the Hyprland rules.")
        report(bool(tool.native.get("xwayland")), "trade tool runs under XWayland",
               "Add --ozone-platform=x11 to its launch arguments.")

    def extra_paths(self) -> list[tuple[str, Path]]:
        return [("hyprland binds", BINDS_FILE), *super().extra_paths()]
