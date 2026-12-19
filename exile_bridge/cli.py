"""Command line: `exile-bridge COMMAND`. Hyprland binds call price-check / macro."""

from __future__ import annotations

import argparse
import fcntl
import sys
import time

from . import APP, __version__, attach, bridge, config, desktop, hypr, logs, paths, tools
from .config import UserError
from .logs import log


def _single_instance():
    """A held lock, or None if another price check / macro is running."""
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(paths.STATE_DIR / "action.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return None
    return fh


def _print_windows() -> None:
    active = (hypr.active_window() or {}).get("address")
    print(f"{'':2}{'XWAYLAND':9}{'CLASS':32}TITLE")
    for w in hypr.clients():
        mark = "* " if w.get("address") == active else "  "
        print(f"{mark}{'yes' if w.get('xwayland') else 'no':9}{w.get('class', '')[:31]:32}{w.get('title', '')}")
    print("\n* = focused. APT/EE2 can only see windows with XWAYLAND = yes.")


def _calibrate(seconds: int) -> None:
    print("Open the trade tool overlay over the game (Shift+Space), then rest the mouse")
    print("on its 'Price check (Ctrl + V)' field.")
    for left in range(seconds, 0, -1):
        print(f"  capturing in {left}…", end="\r", flush=True)
        time.sleep(1)
    x, y = hypr.cursor_pos()
    bridge.save_paste_field(x, y)
    print(f"\nSaved x={x}, y={y} to {paths.CALIBRATION_FILE}")


def _tools_cmd(cfg: dict, args) -> int:
    ids = [args.tool] if getattr(args, "tool", None) else list(tools.TOOLS)
    if args.tools_cmd == "list":
        for tid in tools.TOOLS:
            t = tools.TOOLS[tid]
            mark = "*" if cfg["tools"]["active"] == tid else " "
            print(f"{mark} {tid:4} {t.name:20} {tools.status(cfg, t)}")
            for v in tools.installed_versions(t):
                print(f"         {v}{'  (current)' if v == tools.current_version(t) else ''}")
        print("\n* = the tool the tray launches")
        return 0
    if args.tools_cmd == "check":
        for tid in ids:
            t = tools.get(tid)
            rel = tools.latest_release(t)
            state = "update available" if tools.update_available(t, rel) else "up to date"
            print(f"{t.name}: latest {rel.version}, installed {tools.current_version(t) or 'none'} ({state})")
        return 0
    t = tools.get(args.tool)
    if args.tools_cmd in ("install", "update"):
        rel = tools.latest_release(t)
        if args.tools_cmd == "update" and not tools.update_available(t, rel):
            print(f"{t.name} {rel.version} is already installed.")
            return 0
        last = [0]

        def progress(done, total):
            pct = done * 100 // total if total else 0
            if pct != last[0]:
                last[0] = pct
                print(f"  downloading {t.name} {rel.version}: {pct}%", end="\r", flush=True)

        path = tools.install(t, rel, progress)
        removed = tools.prune(t, cfg["tools"]["keep_versions"])
        print(f"\nInstalled {path}" + (f" (removed old: {', '.join(removed)})" if removed else ""))
    elif args.tools_cmd == "use":
        tools.set_current(t, args.version)
    elif args.tools_cmd == "remove":
        tools.remove_version(t, args.version)
    elif args.tools_cmd == "launch":
        tools.launch(cfg, t)
    elif args.tools_cmd == "stop":
        tools.stop(t)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog=APP, description="Path of Exile trade tools on GeForce NOW (Linux, Hyprland).")
    ap.add_argument("--version", action="version", version=f"{APP} {__version__}")
    ap.add_argument("--passthrough", metavar="KEY",
                    help="the key this was bound to; sent on to other apps when the game isn't focused")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("tray", help="run the tray icon (the default)")
    sub.add_parser("settings", help="open the settings window")
    sub.add_parser("price-check", help="price-check the item under the cursor")
    sub.add_parser("show-tool", help="open/close the trade tool's overlay (brings it back if hidden)")
    m = sub.add_parser("macro", help="run a chat macro, e.g. hideout")
    m.add_argument("name")
    sub.add_parser("windows", help="list windows: class, title, XWayland")
    c = sub.add_parser("calibrate", help="record the trade tool's paste field position")
    c.add_argument("--seconds", type=int, default=5)
    sub.add_parser("check", help="check the setup")
    at = sub.add_parser("attach", help="rename the GeForce NOW window so the trade tool attaches to it")
    at.add_argument("--watch", action="store_true", help="keep renaming it whenever its title changes")
    sub.add_parser("doc", help="print the Google Doc's text")
    ah = sub.add_parser("apply-hotkeys", help="regenerate the Hyprland binds file and reload Hyprland")
    ah.add_argument("--no-reload", action="store_true", help="only write the file")
    sub.add_parser("paths", help="show where files are kept")

    t = sub.add_parser("tools", help="manage Awakened PoE Trade / Exiled Exchange 2")
    ts = t.add_subparsers(dest="tools_cmd", required=True)
    ts.add_parser("list", help="installed versions and status")
    tc = ts.add_parser("check", help="check GitHub for new versions")
    tc.add_argument("tool", nargs="?", choices=list(tools.TOOLS))
    for name, helptext in (("install", "download the latest version"), ("update", "install the latest if newer"),
                           ("launch", "start it"), ("stop", "stop it")):
        p = ts.add_parser(name, help=helptext)
        p.add_argument("tool", choices=list(tools.TOOLS))
    for name, helptext in (("use", "make an installed version current"), ("remove", "delete an installed version")):
        p = ts.add_parser(name, help=helptext)
        p.add_argument("tool", choices=list(tools.TOOLS))
        p.add_argument("version")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cmd = args.cmd or "tray"
    logs.setup("cli" if cmd not in ("tray", "settings") else cmd)
    cfg = None
    try:
        if cmd in ("tray", "settings"):
            from .gui.app import run  # Qt is only needed for the GUI
            return run(open_settings=(cmd == "settings"))
        if cmd == "windows":
            _print_windows()
            return 0
        if cmd == "paths":
            for label, p in (("config", paths.CONFIG_FILE), ("data", paths.DATA_DIR), ("state/logs", paths.STATE_DIR),
                             ("hyprland binds", paths.HYPR_BINDS_FILE)):
                print(f"{label:15} {p}")
            return 0
        cfg = config.load()
        if cmd == "check":
            results = bridge.check(cfg)
            for ok, msg, hint in results:
                print(f"[{'ok' if ok else '!!'}] {msg}" + (f"\n     {hint}" if hint else ""))
            bad = sum(not ok for ok, _, _ in results)
            print("\nAll good." if not bad else f"\n{bad} problem(s).")
            return 1 if bad else 0
        if cmd == "attach":
            if cfg["attach"]["mode"] != "rename":
                cfg["attach"]["mode"] = "rename"  # asked for explicitly
            while True:
                for msg in attach.sync(cfg):
                    print(msg)
                if not args.watch:
                    return 0
                time.sleep(1)
        if cmd == "calibrate":
            _calibrate(args.seconds)
            return 0
        if cmd == "doc":
            print(bridge.fetch_doc_text(cfg))
            return 0
        if cmd == "apply-hotkeys":
            desktop.apply_hotkeys(cfg, reload=not args.no_reload)
            print(f"Wrote {paths.HYPR_BINDS_FILE}" + ("" if args.no_reload else " and reloaded Hyprland") + ".")
            return 0
        if cmd == "tools":
            return _tools_cmd(cfg, args)

        # price-check / macro: run from a Hyprland bind.
        if args.passthrough and bridge.passthrough(cfg, args.passthrough):
            return 0
        lock = _single_instance()
        if lock is None:
            log.info("%s: ignored, another action is still running", cmd)
            return 0
        if cmd == "price-check":
            bridge.price_check(cfg)
        elif cmd == "show-tool":
            bridge.show_tool(cfg)
        else:
            bridge.run_macro(cfg, args.name)
        return 0
    except UserError as e:
        log.error("%s: %s", cmd, e)
        if cmd in ("price-check", "macro", "show-tool"):
            bridge.notify(cfg, str(e), "critical")
        print(f"error: {e}", file=sys.stderr)
        return 1
    except Exception:
        log.exception("%s failed", cmd)
        if cmd in ("price-check", "macro", "show-tool"):
            bridge.notify(cfg, f"{cmd} failed, see the log", "critical")
        raise
