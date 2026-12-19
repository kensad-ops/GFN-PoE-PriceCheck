"""The tray icon: launch/stop the trade tool, updates, settings, logs."""

from __future__ import annotations

import sys

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QFontDatabase, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QMenu, QMessageBox, QPlainTextEdit,
                               QSystemTrayIcon, QVBoxLayout)

import os

from .. import APP, APP_NAME, __version__, attach, bridge, config, desktop, paths, tools, visibility
from ..config import UserError
from ..logs import log
from . import workers
from .logviewer import LogViewer
from .settings import SettingsDialog

SERVER_NAME = f"{APP}-tray"


class CheckDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME}: setup check")
        self.resize(760, 440)
        self.text = QPlainTextEdit(readOnly=True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.text.setPlainText("Checking…")
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(buttons)
        workers.run(lambda: bridge.check(config.load()), on_done=self.show_results,
                    on_failed=lambda m: self.text.setPlainText(f"Error: {m}"))

    def show_results(self, results) -> None:
        lines = []
        for ok, msg, hint in results:
            lines.append(f"[{'ok' if ok else '!!'}] {msg}")
            if hint:
                lines.append(f"     {hint}")
        bad = sum(not ok for ok, _, _ in results)
        lines.append("\nAll good." if not bad else f"\n{bad} problem(s).")
        self.text.setPlainText("\n".join(lines))


class Tray:
    def __init__(self, app: QApplication):
        self.app = app
        self.cfg = self._load_cfg()
        self.icon = QIcon(str(paths.ICON_FILE))
        self.tray = QSystemTrayIcon(self.icon)
        self.tray.setToolTip(APP_NAME)
        self.tray.activated.connect(self._activated)
        self.windows: dict[str, QDialog] = {}
        self.updates: dict[str, tools.Release] = {}
        self.downloading: set[str] = set()

        self.menu = QMenu()
        self.menu.aboutToShow.connect(self.rebuild_menu)
        self.tray.setContextMenu(self.menu)
        self.rebuild_menu()
        self.tray.show()

        # Keep the tooltip current; the menu rebuilds itself whenever it opens.
        self.timer = QTimer(interval=3000, timeout=self.update_tooltip)
        self.timer.start()
        self.update_tooltip()

        # Rename the GFN window whenever its title isn't what the trade tool
        # looks for (it can change when GFN switches games or reconnects).
        self._attach_busy = False
        self._attach_error = None
        self.attach_timer = QTimer(interval=1000, timeout=self.sync_attach)
        self.attach_timer.start()

        # Hide the trade tool as soon as focus leaves it (trade_tool.hide_when_idle).
        self.events = HyprEvents(self.on_hypr_event)
        self.recheck_timer = QTimer(singleShot=True, timeout=self.check_visibility)

        if not paths.HYPR_BINDS_FILE.exists():
            try:
                desktop.write_hypr_binds(self.cfg)
            except OSError as e:
                log.error("couldn't write Hyprland binds: %s", e)
        g = self.cfg["general"]
        if g["launch_tool_on_start"]:
            QTimer.singleShot(500, self.launch_active)
        if g["check_updates_on_start"]:
            QTimer.singleShot(3000, lambda: self.check_updates(quiet=True))

    # ----- helpers

    def _load_cfg(self) -> dict:
        try:
            return config.load()
        except UserError as e:
            QMessageBox.critical(None, APP_NAME, str(e))
            return config.DEFAULTS

    def reload_cfg(self) -> None:
        self.cfg = self._load_cfg()
        self.rebuild_menu()
        self.update_tooltip()

    def message(self, text: str, error: bool = False) -> None:
        icon = QSystemTrayIcon.Warning if error else QSystemTrayIcon.Information
        self.tray.showMessage(APP_NAME, text, icon, 6000)
        (log.error if error else log.info)("tray: %s", text)

    def active_tool(self) -> tools.Tool | None:
        return tools.TOOLS.get(self.cfg["tools"]["active"])

    def update_tooltip(self) -> None:
        lines = [APP_NAME]
        for t in tools.TOOLS.values():
            if tools.is_running(t):
                lines.append(f"{t.name}: running")
        self.tray.setToolTip("\n".join(lines))

    def on_hypr_event(self, name: str, data: str) -> None:
        if name == "activewindowv2" and visibility.enabled(self.cfg):
            self.check_visibility(data)

    def check_visibility(self, address: str | None = None) -> None:
        if not visibility.enabled(self.cfg):
            return
        left = visibility.grace_left()
        if left > 0:
            # A price check just showed the tool; look again once it's done.
            self.recheck_timer.start(int(left * 1000) + 100)
            return
        try:
            visibility.on_focus_change(self.cfg, address)
        except UserError as e:
            log.warning("visibility: %s", e)

    def sync_attach(self) -> None:
        if self._attach_busy or (self.cfg["attach"]["mode"] != "rename" and not visibility.enabled(self.cfg)):
            return
        self._attach_busy = True

        def done(_):
            self._attach_busy = False
            self._attach_error = None

        def failed(msg: str):
            self._attach_busy = False
            if msg != self._attach_error:  # report each new problem once
                self._attach_error = msg
                self.message(f"Background window check failed: {msg}", error=True)

        def job(cfg):
            attach.sync(cfg)
            visibility.idle_check(cfg)

        workers.run(job, self.cfg, on_done=done, on_failed=failed)

    # ----- menu

    def rebuild_menu(self) -> None:
        m = self.menu
        m.clear()
        title = m.addAction(f"{APP_NAME} {__version__}")
        title.setEnabled(False)
        m.addSeparator()

        active = self.active_tool()
        group = QActionGroup(m)
        for t in tools.TOOLS.values():
            label = f"{t.name}  —  {tools.status(self.cfg, t)}"
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(active is not None and active.id == t.id)
            a.triggered.connect(lambda _=False, tid=t.id: self.set_active(tid))
            group.addAction(a)

        if active:
            running = tools.is_running(active)
            if not running:
                m.addAction(f"Launch {active.name}").triggered.connect(self.launch_active)
            else:
                m.addAction(f"Restart {active.name}").triggered.connect(self.restart_active)
                m.addAction(f"Stop {active.name}").triggered.connect(self.stop_active)
        others = [t for t in tools.TOOLS.values() if tools.is_running(t) and t is not active]
        for t in others:
            m.addAction(f"Stop {t.name}").triggered.connect(lambda _=False, tool=t: self.stop(tool))
        m.addSeparator()

        for tid, rel in self.updates.items():
            t = tools.TOOLS[tid]
            if tid in self.downloading:
                a = m.addAction(f"Downloading {t.name} {rel.version}…")
                a.setEnabled(False)
            elif tools.update_available(t, rel):
                m.addAction(f"Update {t.name} to {rel.version}").triggered.connect(
                    lambda _=False, tool=t: self.install(tool))
        m.addAction("Check for updates").triggered.connect(lambda: self.check_updates(quiet=False))
        m.addSeparator()

        m.addAction("Settings…").triggered.connect(self.open_settings)
        m.addAction("Logs…").triggered.connect(self.open_logs)
        m.addAction("Check setup…").triggered.connect(self.open_check)
        m.addAction("Open config folder").triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.CONFIG_DIR))))
        autostart = m.addAction("Start on login")
        autostart.setCheckable(True)
        autostart.setChecked(desktop.autostart_enabled())
        autostart.toggled.connect(desktop.set_autostart)
        m.addSeparator()
        m.addAction("Quit").triggered.connect(self.quit)

    def _activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.open_settings()

    # ----- tool actions

    def set_active(self, tool_id: str) -> None:
        if self.cfg["tools"]["active"] == tool_id:
            return
        previous = self.active_tool()
        self.cfg["tools"]["active"] = tool_id
        config.save(self.cfg)
        log.info("tray: active tool is now %s", tool_id)
        # Both tools use Shift+Space, so switch over if the old one was running.
        if previous and tools.is_running(previous):
            tools.stop(previous)
            self.launch_active()
        self.rebuild_menu()

    def launch_active(self) -> None:
        tool = self.active_tool()
        if not tool:
            return
        if tools.is_running(tool):
            return
        other = [t for t in tools.TOOLS.values() if t is not tool and tools.is_running(t)]
        if other:
            log.info("tray: %s is running too; both use Shift+Space", other[0].name)
        try:
            tools.launch(self.cfg, tool)
        except UserError as e:
            self.message(str(e), error=True)
            if self.cfg["tools"][tool.id].get("source") != "custom" and tools.current_version(tool) is None:
                if QMessageBox.question(None, APP_NAME, f"{tool.name} isn't installed. Download it now?") \
                        == QMessageBox.Yes:
                    self.install(tool, launch_after=True)
        QTimer.singleShot(2000, self.rebuild_menu)

    def stop(self, tool: tools.Tool) -> None:
        workers.run(tools.stop, tool, on_done=lambda _: (self.rebuild_menu(), self.update_tooltip()))

    def stop_active(self) -> None:
        if tool := self.active_tool():
            self.stop(tool)

    def restart_active(self) -> None:
        tool = self.active_tool()
        if tool:
            workers.run(tools.stop, tool, on_done=lambda _: self.launch_active())

    def check_updates(self, quiet: bool) -> None:
        ids = [tid for tid, tc in self.cfg["tools"].items()
               if isinstance(tc, dict) and tc.get("source") != "custom" and tid in tools.TOOLS]
        # Quiet checks (at startup) only look at tools you have installed.
        if quiet:
            ids = [tid for tid in ids if tools.current_version(tools.TOOLS[tid])]

        def job():
            found = {}
            for tid in ids:
                found[tid] = tools.latest_release(tools.TOOLS[tid])
            return found

        def done(found: dict):
            self.updates.update(found)
            news = [f"{tools.TOOLS[tid].name} {rel.version}" for tid, rel in found.items()
                    if tools.update_available(tools.TOOLS[tid], rel)]
            if news:
                self.message("Update available: " + ", ".join(news) + ". Install it from the tray menu.")
            elif not quiet:
                self.message("All trade tools are up to date." if found else "No managed trade tools to check.")
            self.rebuild_menu()

        def failed(msg: str):
            if not quiet:
                self.message(msg, error=True)
            else:
                log.warning("tray: update check failed: %s", msg)

        workers.run(job, on_done=done, on_failed=failed)

    def install(self, tool: tools.Tool, launch_after: bool = False) -> None:
        if tool.id in self.downloading:
            return
        self.downloading.add(tool.id)
        keep = self.cfg["tools"]["keep_versions"]
        was_running = tools.is_running(tool)

        def job(progress, cancelled):
            rel = self.updates.get(tool.id) or tools.latest_release(tool)
            tools.install(tool, rel, progress, cancelled)
            tools.prune(tool, keep)
            return rel

        last = [-1]

        def progress(done, total):
            pct = done * 100 // total if total else 0
            if pct // 10 != last[0]:
                last[0] = pct // 10
                self.tray.setToolTip(f"{APP_NAME}\nDownloading {tool.name}: {pct}%")

        def done(rel):
            self.downloading.discard(tool.id)
            restart = was_running and self.active_tool() is tool
            self.message(f"{tool.name} {rel.version} installed." + (" Restarting it." if restart else ""))
            if restart:
                workers.run(tools.stop, tool, on_done=lambda _: self.launch_active())
            elif launch_after:
                self.launch_active()
            self.rebuild_menu()
            self.update_tooltip()

        def failed(msg):
            self.downloading.discard(tool.id)
            self.message(f"{tool.name}: {msg}", error=True)
            self.rebuild_menu()
            self.update_tooltip()

        self.message(f"Downloading {tool.name}…")
        workers.run(job, on_done=done, on_failed=failed, on_progress=progress)
        self.rebuild_menu()

    # ----- windows

    def _show(self, key: str, factory) -> None:
        win = self.windows.get(key)
        if win is None or not win.isVisible():
            win = factory()
            self.windows[key] = win
            win.finished.connect(lambda _=0, k=key: self.windows.pop(k, None))
            win.show()
        win.raise_()
        win.activateWindow()

    def open_settings(self) -> None:
        def make():
            dlg = SettingsDialog()
            dlg.saved.connect(self.reload_cfg)
            dlg.tools_changed.connect(self.rebuild_menu)
            return dlg
        try:
            self._show("settings", make)
        except UserError as e:
            QMessageBox.critical(None, APP_NAME, str(e))

    def open_logs(self) -> None:
        self._show("logs", LogViewer)

    def open_check(self) -> None:
        self._show("check", CheckDialog)

    def quit(self) -> None:
        if self.cfg["general"]["stop_tool_on_quit"]:
            for t in tools.TOOLS.values():
                tools.stop(t)
        log.info("tray: quit")
        self.tray.hide()
        self.app.quit()


class HyprEvents(QObject):
    """Reads Hyprland's event socket (.socket2.sock) and calls back for each event."""

    def __init__(self, callback, parent=None):
        super().__init__(parent)
        self.callback = callback
        self.buffer = b""
        # Socket and timer are children, so they're destroyed together: on
        # quit the socket's "disconnected" signal can't reach a deleted timer.
        self.sock = QLocalSocket(self)
        self.sock.readyRead.connect(self._read)
        self.sock.disconnected.connect(self._reconnect_later)
        self.sock.errorOccurred.connect(lambda _err: self._reconnect_later())
        self.retry = QTimer(self, singleShot=True, interval=3000, timeout=self._connect)
        self._connect()

    def _connect(self) -> None:
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if not sig or not runtime:
            log.warning("tray: not in a Hyprland session, can't follow window focus")
            return
        self.sock.abort()
        self.sock.connectToServer(f"{runtime}/hypr/{sig}/.socket2.sock")

    def _reconnect_later(self) -> None:
        try:
            if not self.retry.isActive():
                self.retry.start()
        except RuntimeError:  # being destroyed (tray quitting)
            pass

    def _read(self) -> None:
        self.buffer += bytes(self.sock.readAll())
        *lines, self.buffer = self.buffer.split(b"\n")
        for line in lines:
            name, _, data = line.decode(errors="replace").partition(">>")
            try:
                self.callback(name, data)
            except Exception:  # never let one event kill the tray
                log.exception("tray: event handler failed")


def _send_to_running(message: str) -> bool:
    """Hand the request to an already running tray. True if one answered."""
    sock = QLocalSocket()
    sock.connectToServer(SERVER_NAME)
    if not sock.waitForConnected(300):
        return False
    sock.write(message.encode())
    sock.flush()
    sock.waitForBytesWritten(300)
    sock.disconnectFromServer()
    return True


def run(open_settings: bool = False) -> int:
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP)
    app.setWindowIcon(QIcon(str(paths.ICON_FILE)))
    app.setQuitOnLastWindowClosed(False)

    if _send_to_running("settings" if open_settings else "ping"):
        if not open_settings:
            print(f"{APP_NAME} is already running in the tray.")
        return 0

    if not QSystemTrayIcon.isSystemTrayAvailable():
        log.warning("no system tray found; is Waybar's tray module enabled?")

    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    server.listen(SERVER_NAME)
    paths.ensure_dirs()
    log.info("tray: started (%s %s)", APP, __version__)
    tray = Tray(app)

    def on_connection():
        sock = server.nextPendingConnection()

        def read():
            if bytes(sock.readAll()).decode().strip() == "settings":
                tray.open_settings()
        sock.readyRead.connect(read)

    server.newConnection.connect(on_connection)
    if open_settings or not QSystemTrayIcon.isSystemTrayAvailable():
        tray.open_settings()
    return app.exec()
