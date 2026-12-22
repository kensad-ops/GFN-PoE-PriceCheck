"""The settings window: edits ~/.config/exile-bridge/config.toml."""

from __future__ import annotations

import copy
import re
import shlex

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget)

from .. import attach, backends, bridge, config, desktop, paths, tools
from ..config import UserError
from . import workers

KEY_HINT = 'e.g. "CTRL ALT, C", "F7" or "SHIFT, space"'


def _form(widget: QWidget) -> QFormLayout:
    form = QFormLayout(widget)
    form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
    return form


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: gray")
    label.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
    label.setOpenExternalLinks(True)
    return label


def _spin(value: int, maximum: int = 10000, suffix: str = " ms") -> QSpinBox:
    s = QSpinBox()
    s.setRange(0, maximum)
    s.setSuffix(suffix)
    s.setValue(int(value))
    return s


def _dspin(value: float, maximum: float = 60.0, suffix: str = " s") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(0.0, maximum)
    s.setSingleStep(0.1)
    s.setDecimals(2)
    s.setSuffix(suffix)
    s.setValue(float(value))
    return s


# --------------------------------------------------------------------------- window picker

class WindowPicker(QDialog):
    """Lists the open windows so the user can pick the game window."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Pick the cloud gaming window")
        self.resize(760, 360)
        self.platform = backends.current()
        note = self.platform.window_note_header()
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([note.capitalize() if note else "", "Class", "Title"])
        if note == "XWAYLAND":
            self.table.horizontalHeaderItem(0).setText("XWayland")
        if not note:
            self.table.setColumnHidden(0, True)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.doubleClicked.connect(self.accept)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.load)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(refresh)
        bottom.addStretch(1)
        bottom.addWidget(buttons)
        layout = QVBoxLayout(self)
        layout.addWidget(_note("Start the game in GeForce NOW or Boosteroid first."
                               + (" APT/EE2 can only see windows with XWayland = yes." if note == "XWAYLAND" else "")))
        layout.addWidget(self.table)
        layout.addLayout(bottom)
        self.windows: list[backends.Window] = []
        self.load()

    def load(self) -> None:
        try:
            self.windows = self.platform.windows()
        except UserError as e:
            QMessageBox.warning(self, "Windows", str(e))
            self.windows = []
        self.table.setRowCount(len(self.windows))
        for row, w in enumerate(self.windows):
            for col, text in enumerate((self.platform.window_note(w), w.cls, w.title)):
                self.table.setItem(row, col, QTableWidgetItem(text))

    def selected(self) -> backends.Window | None:
        rows = self.table.selectionModel().selectedRows()
        return self.windows[rows[0].row()] if rows else None


# --------------------------------------------------------------------------- tool panel

class ToolPanel(QGroupBox):
    """Source, versions, install/update and launch controls for one trade tool."""

    changed = Signal()

    def __init__(self, tool: tools.Tool, cfg: dict, parent=None):
        super().__init__(f"{tool.name}  ({tool.game})", parent)
        self.tool, self.cfg = tool, cfg
        tc = cfg["tools"][tool.id]

        self.managed = QRadioButton("Managed AppImage (downloaded from GitHub)")
        self.custom = QRadioButton("Custom command")
        group = QButtonGroup(self)
        group.addButton(self.managed)
        group.addButton(self.custom)
        (self.custom if tc.get("source") == "custom" else self.managed).setChecked(True)

        self.command = QLineEdit(tc.get("command", ""))
        self.command.setPlaceholderText(f"e.g. /usr/bin/{tool.exe}")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        self.args = QLineEdit(shlex.join(tc.get("args", [])))

        self.versions = QComboBox()
        self.use_btn = QPushButton("Use this version")
        self.remove_btn = QPushButton("Remove")
        self.check_btn = QPushButton("Check for updates")
        self.install_btn = QPushButton("Install latest")
        self.progress = QProgressBar()
        self.progress.hide()
        self.status = QLabel()
        self.launch_btn = QPushButton("Launch")
        self.stop_btn = QPushButton("Stop")

        self.use_btn.clicked.connect(self._use)
        self.remove_btn.clicked.connect(self._remove)
        self.check_btn.clicked.connect(self._check)
        self.install_btn.clicked.connect(self._install)
        self.launch_btn.clicked.connect(self._launch)
        self.stop_btn.clicked.connect(self._stop)
        self.managed.toggled.connect(self._update_enabled)

        cmd_row = QHBoxLayout()
        cmd_row.addWidget(self.command, 1)
        cmd_row.addWidget(browse)
        ver_row = QHBoxLayout()
        ver_row.addWidget(self.versions, 1)
        ver_row.addWidget(self.use_btn)
        ver_row.addWidget(self.remove_btn)
        net_row = QHBoxLayout()
        net_row.addWidget(self.check_btn)
        net_row.addWidget(self.install_btn)
        net_row.addWidget(self.progress, 1)
        run_row = QHBoxLayout()
        run_row.addWidget(self.status, 1)
        run_row.addWidget(self.launch_btn)
        run_row.addWidget(self.stop_btn)

        form = _form(self)
        form.addRow(self.managed)
        form.addRow("Installed:", ver_row)
        form.addRow("", net_row)
        form.addRow(self.custom)
        form.addRow("Command:", cmd_row)
        form.addRow("Arguments:", self.args)
        form.addRow(run_row)
        self._browse_widgets = (self.command, browse)
        self._managed_widgets = (self.versions, self.use_btn, self.remove_btn, self.check_btn, self.install_btn)
        self.task = None
        self.refresh()

    def values(self) -> dict:
        return {
            "source": "custom" if self.custom.isChecked() else "managed",
            "command": self.command.text().strip(),
            "args": shlex.split(self.args.text()),
        }

    def _current_cfg(self) -> dict:
        cfg = copy.deepcopy(self.cfg)
        cfg["tools"][self.tool.id] = self.values()
        return cfg

    def refresh(self) -> None:
        current = tools.current_version(self.tool)
        self.versions.clear()
        for v in tools.installed_versions(self.tool):
            self.versions.addItem(f"{v}  (current)" if v == current else v, v)
        if not self.versions.count():
            self.versions.addItem("none installed", None)
        running = tools.is_running(self.tool)
        self.status.setText("● running" if running else "○ stopped")
        self.status.setStyleSheet("color: #3a3" if running else "color: gray")
        self.launch_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self._update_enabled()

    def _update_enabled(self) -> None:
        managed = self.managed.isChecked()
        busy = self.task is not None
        has_version = self.versions.currentData() is not None
        for w in self._browse_widgets:
            w.setEnabled(not managed)
        self.versions.setEnabled(managed and not busy)
        self.use_btn.setEnabled(managed and has_version and not busy)
        self.remove_btn.setEnabled(managed and has_version and not busy)
        self.check_btn.setEnabled(managed and not busy)
        self.install_btn.setEnabled(managed and not busy)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"Choose {self.tool.name}")
        if path:
            self.command.setText(path)

    def _error(self, msg: str) -> None:
        QMessageBox.warning(self, self.tool.name, msg)

    def _use(self) -> None:
        try:
            tools.set_current(self.tool, self.versions.currentData())
        except UserError as e:
            self._error(str(e))
        self.refresh()
        self.changed.emit()

    def _remove(self) -> None:
        v = self.versions.currentData()
        if QMessageBox.question(self, "Remove", f"Delete {self.tool.name} {v}?") != QMessageBox.Yes:
            return
        try:
            tools.remove_version(self.tool, v)
        except UserError as e:
            self._error(str(e))
        self.refresh()
        self.changed.emit()

    def _check(self) -> None:
        self.check_btn.setText("Checking…")
        self.task = True
        self._update_enabled()

        def done(rel: tools.Release):
            self.task = None
            self.check_btn.setText("Check for updates")
            current = tools.current_version(self.tool)
            if tools.update_available(self.tool, rel):
                self.install_btn.setText(f"Install {rel.version}")
                msg = f"{rel.version} is available (installed: {current or 'none'})."
            else:
                msg = f"{current} is the latest version."
            self.status.setText(msg)
            self._update_enabled()

        def failed(msg: str):
            self.task = None
            self.check_btn.setText("Check for updates")
            self._update_enabled()
            self._error(msg)

        workers.run(tools.latest_release, self.tool, on_done=done, on_failed=failed)

    def _install(self) -> None:
        keep = self.cfg["tools"]["keep_versions"]

        def job(progress, cancelled):
            rel = tools.latest_release(self.tool)
            if not tools.update_available(self.tool, rel) and tools.executable_path(self.tool, rel.version):
                return rel.version, []
            tools.install(self.tool, rel, progress, cancelled)
            return rel.version, tools.prune(self.tool, keep)

        def progress(done, total):
            self.progress.setMaximum(max(total, 1))
            self.progress.setValue(done)
            self.progress.setFormat(f"{done / 1e6:.0f} / {total / 1e6:.0f} MB")

        def done(result):
            version, removed = result
            self._finish_install()
            self.install_btn.setText("Install latest")
            note = f" Removed old: {', '.join(removed)}." if removed else ""
            self.status.setText(f"{version} installed.{note}")
            self.changed.emit()

        def failed(msg):
            self._finish_install()
            self._error(msg)

        self.progress.setValue(0)
        self.progress.show()
        self.install_btn.setText("Downloading…")
        self.task = workers.run(job, on_done=done, on_failed=failed, on_progress=progress)
        self._update_enabled()

    def _finish_install(self) -> None:
        self.task = None
        self.progress.hide()
        self.refresh()

    def cancel(self) -> None:
        if isinstance(self.task, workers.Task):
            self.task.cancel()

    def _launch(self) -> None:
        try:
            tools.launch(self._current_cfg(), self.tool)
        except UserError as e:
            self._error(str(e))
        QTimer.singleShot(1500, self.refresh)
        self.changed.emit()

    def _stop(self) -> None:
        tools.stop(self.tool)
        self.refresh()
        self.changed.emit()


# --------------------------------------------------------------------------- settings dialog

class SettingsDialog(QDialog):
    saved = Signal()
    tools_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Exile Bridge: settings")
        self.setWindowIcon(QIcon(str(paths.ICON_FILE)))
        self.resize(780, 640)
        self.cfg = config.load()
        self._orig_hotkey_data = self._hotkey_data(self.cfg)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._general_tab(), "General")
        self.tabs.addTab(self._windows_tab(), "Windows")
        self.tabs.addTab(self._doc_tab(), "Google Doc")
        self.tabs.addTab(self._pricecheck_tab(), "Price check")
        self.tabs.addTab(self._hotkeys_tab(), "Hotkeys")
        self.tabs.addTab(self._macros_tab(), "Macros")
        self.tabs.addTab(self._tools_tab(), "Trade tools")

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Apply | QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Ok).setToolTip("Save the changes and close")
        self.apply_button = buttons.button(QDialogButtonBox.Apply)
        self.apply_button.setToolTip("Save the changes and keep this window open")
        buttons.button(QDialogButtonBox.Close).setToolTip("Close; asks first if there are unsaved changes")
        buttons.accepted.connect(self.save)  # Ok
        self.apply_button.clicked.connect(self.apply)
        buttons.rejected.connect(self.reject)  # Close, Esc, the window's close button
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(_note(f"Config file: {paths.CONFIG_FILE}"))
        layout.addWidget(buttons)

        # Unsaved changes: compare what the widgets say with what was last saved.
        self._title = self.windowTitle()
        self._baseline = self._snapshot()
        self._dirty_timer = QTimer(self, interval=400, timeout=self._update_dirty)
        self._dirty_timer.start()
        self._update_dirty()

    # ----- tabs

    def _general_tab(self) -> QWidget:
        w = QWidget()
        g = self.cfg["general"]
        self.notify = QCheckBox("Show desktop notifications for errors")
        self.notify.setChecked(g["notify"])
        self.check_updates = QCheckBox("Check for trade tool updates when the tray starts")
        self.check_updates.setChecked(g["check_updates_on_start"])
        self.launch_on_start = QCheckBox("Launch the selected trade tool when the tray starts")
        self.launch_on_start.setChecked(g["launch_tool_on_start"])
        self.stop_on_quit = QCheckBox("Stop the trade tool when quitting the tray")
        self.stop_on_quit.setChecked(g["stop_tool_on_quit"])
        self.autostart = QCheckBox("Start Exile Bridge when I log in")
        self.autostart.setChecked(desktop.autostart_enabled())
        form = _form(w)
        for cb in (self.notify, self.check_updates, self.launch_on_start, self.stop_on_quit, self.autostart):
            form.addRow(cb)
        if backends.current().name == "hyprland":
            form.addRow(_note(
                "Login start uses an XDG autostart entry ({}). Under uwsm it runs automatically. "
                "Without uwsm, add  hl.exec_cmd(\"exile-bridge tray\")  to your Hyprland autostart instead.".format(
                    dict(backends.current().extra_paths()).get("autostart", ""))
            ))
        return w

    def _windows_tab(self) -> QWidget:
        w = QWidget()
        self.game_class = QLineEdit(self.cfg["game"]["class"])
        self.game_title = QLineEdit(self.cfg["game"]["title"])
        self.tool_class = QLineEdit(self.cfg["trade_tool"]["class"])
        pick = QPushButton("Pick from open windows…")
        pick.clicked.connect(self._pick_window)
        form = _form(w)
        form.addRow(_note(
            "Wayland apps can't see other apps' windows, so Exile Bridge asks Hyprland which window is focused "
            "and compares it with these patterns (regular expressions). Set at least one; if both are set, both "
            "must match."
        ))
        form.addRow("<b>Game window (GeForce NOW / Boosteroid)</b>", pick)
        form.addRow("Class:", self.game_class)
        form.addRow("Title:", self.game_title)
        self.attach_mode = QComboBox()
        self.attach_mode.addItem("Rename the window to what the trade tool looks for (recommended)", "rename")
        self.attach_mode.addItem("Don't rename", "off")
        self.attach_mode.setCurrentIndex(max(0, self.attach_mode.findData(self.cfg["attach"]["mode"])))
        self.attach_title = QLineEdit(self.cfg["attach"]["title"])
        self.attach_title.setPlaceholderText(
            "automatic: \"{}\" for PoE 2, \"{}\" otherwise".format(
                attach.tool_window_title("ee2"), attach.tool_window_title("apt")))
        form.addRow(_note(
            "APT and EE2 attach only to a window whose title is exactly their 'Window title' setting "
            "(\"Path of Exile\" / \"Path of Exile 2\"), and that setting can't be reached before they attach. "
            "GeForce NOW names its window e.g. \"Path of Exile 2 on GeForce NOW\" and Boosteroid just "
            "\"Boosteroid\", so Exile Bridge renames it while the tray runs. A Boosteroid window is named for "
            "the active trade tool. The window must be under XWayland. "
            "<b>Price check doesn't work on Boosteroid</b>: it can't copy text inside the cloud PC."
        ))
        form.addRow("Window title:", self.attach_mode)
        form.addRow("Rename to:", self.attach_title)
        self.hide_tool = QCheckBox("Hide the trade tool when not in use (recommended)")
        self.hide_tool.setChecked(bool(self.cfg["trade_tool"].get("hide_when_idle")))
        form.addRow("<b>Trade tool window</b>", QLabel())
        form.addRow("Class:", self.tool_class)
        form.addRow(self.hide_tool)
        form.addRow(_note(
            "The trade tool's overlay normally sits on top of the game all the time and takes focus, which "
            "costs tearing / direct scanout and adds a little input latency. When hidden, it's parked on a "
            "hidden workspace and comes back for a price check or the show-tool hotkey (Shift+Space), then "
            "hides again when you go back to the game. Widgets set to \"always show\" won't be visible. "
            "Needs the tray running."
        ))
        return w

    def _doc_tab(self) -> QWidget:
        w = QWidget()
        gd = self.cfg["google_doc"]
        self.doc_url = QLineEdit(gd["url"])
        self.doc_url.setPlaceholderText("https://docs.google.com/document/d/…/edit")
        self.doc_fetch = QComboBox()
        self.doc_fetch.addItem("Plain-text export (recommended)", "export")
        self.doc_fetch.addItem("Parse the editor page (original tool's method)", "edit")
        self.doc_fetch.setCurrentIndex(max(0, self.doc_fetch.findData(gd["fetch"])))
        self.doc_timeout = _dspin(gd["timeout"])
        self.doc_poll = _dspin(gd["poll_interval"], 5)
        self.doc_same = _dspin(gd["same_item_wait"])
        test = QPushButton("Test: read the doc now")
        test.clicked.connect(self._test_doc)
        self.doc_result = QPlainTextEdit(readOnly=True)
        self.doc_result.setMaximumHeight(160)
        form = _form(w)
        form.addRow(_note(
            "The cloud PC can't send its clipboard back to yours, so the item goes through a Google Doc. "
            "Share the doc as <b>Anyone with the link: Editor</b> and keep the link private. Set it as the "
            "Steam overlay browser's home page inside the cloud PC."
        ))
        form.addRow("Doc link:", self.doc_url)
        form.addRow("Read method:", self.doc_fetch)
        form.addRow("Give up after:", self.doc_timeout)
        form.addRow("Check every:", self.doc_poll)
        form.addRow("Same item after:", self.doc_same)
        form.addRow(_note("If the doc still holds the previous item after this long, you checked the same item again."))
        form.addRow(test)
        form.addRow(self.doc_result)
        return w

    def _pricecheck_tab(self) -> QWidget:
        w = QWidget()
        gfn, tc, p, t = self.cfg["gfn"], self.cfg["trade_tool"], self.cfg["paste"], self.cfg["timing"]
        self.copy_key = QLineEdit(gfn["copy_item_key"])
        self.steam_key = QLineEdit(gfn["steam_overlay_key"])
        self.overlay_key = QLineEdit(tc["overlay_key"])
        self.pc_key = QLineEdit(tc["price_check_key"])
        for e in (self.copy_key, self.steam_key, self.overlay_key, self.pc_key):
            e.setPlaceholderText(KEY_HINT)
        self.paste_method = QComboBox()
        self.paste_method.addItem("Use the trade tool's price-check hotkey (recommended)", "hotkey")
        self.paste_method.addItem("Click the trade tool's paste field (like the original tool)", "click")
        self.paste_method.setCurrentIndex(max(0, self.paste_method.findData(p["method"])))
        self.click_tool = QComboBox()
        for name in ("auto", "wlrctl", "ydotool"):
            self.click_tool.addItem(name, name)
        self.click_tool.setCurrentIndex(max(0, self.click_tool.findData(p["click_tool"])))
        self.field = list(p["field"])
        self.field_label = QLabel()
        calibrate = QPushButton("Calibrate…")
        calibrate.clicked.connect(self._calibrate)
        self._update_field_label()
        field_row = QHBoxLayout()
        field_row.addWidget(self.field_label, 1)
        field_row.addWidget(calibrate)

        # Only known delays: old configs may hold keys that are no longer used.
        self.timing = {k: _spin(t.get(k, v)) for k, v in config.DEFAULTS["timing"].items()}
        labels = {
            "key_delay_ms": "After every key", "key_hold_ms": "Hold each key","after_copy_ms": "After copying the item",
            "overlay_open_ms": "Steam overlay opening", "doc_paste_ms": "Pasting into the doc",
            "overlay_close_ms": "Steam overlay closing", "tool_open_ms": "Trade tool overlay opening",
            "hotkey_wait_ms": "Hotkey method: wait for the tool",
        }
        form = _form(w)
        form.addRow("<b>Keys in the game</b>", QLabel(KEY_HINT))
        form.addRow("Copy item:", self.copy_key)
        form.addRow("Steam overlay:", self.steam_key)
        form.addRow(_note("Set the same Steam overlay key in Steam (inside GeForce NOW) > Settings > In Game."))
        form.addRow("<b>Trade tool hotkeys</b>", QLabel())
        form.addRow("Show overlay:", self.overlay_key)
        form.addRow("Price check (locked):", self.pc_key)
        form.addRow("<b>Paste</b>", QLabel())
        form.addRow("Method:", self.paste_method)
        form.addRow("Click tool:", self.click_tool)
        form.addRow("Paste field:", field_row)
        form.addRow("Wait for the tool:", self.timing["hotkey_wait_ms"])
        form.addRow(_note(
            "Hotkey method: after pressing the trade tool's price-check hotkey, exile-bridge watches the clipboard "
            "until the tool reacts (it clears the clipboard and waits about half a second for item text), then "
            "hands it the item immediately. This is the longest it waits. It's a limit, not a fixed delay, so a "
            "higher value never slows a price check down. The log shows each reaction time "
            "(\"tool reacted after … ms\", typically 100–200 ms); keep this well above it. If it's too low, "
            "price checks fail with \"the trade tool didn't react\"."
        ))
        explain = {
            "key_delay_ms": "Pause after every key sent to the game, so the stream keeps up.",
            "key_hold_ms": "How long each key is held down. The remote game polls the keyboard, so a "
                           "too-short press can be missed (e.g. Ctrl+C arriving as plain C).",
            "after_copy_ms": "Pause after the copy-item key, before opening the Steam overlay.",
            "overlay_open_ms": "Time the Steam overlay needs to open and show the Google Doc.",
            "doc_paste_ms": "Time for the paste into the doc to land before the overlay closes.",
            "overlay_close_ms": "Time the Steam overlay needs to close.",
            "tool_open_ms": "How long to wait for the trade tool to take focus after a price check "
                            "(click method: for its overlay to open).",
            "hotkey_wait_ms": "Hotkey method: the longest to wait for the trade tool to react to its "
                              "price-check hotkey. When it reacts, it clears the clipboard and waits about "
                              "half a second for the item, and exile-bridge puts the item there right "
                              "away. The log shows each reaction time (\"tool reacted after … ms\"); keep "
                              "this well above it. Too low and the price check fails with \"didn't react\".",
        }
        timing_box = QGroupBox("Delays (raise them if steps get skipped on a laggy stream; hover for details)")
        tform = _form(timing_box)
        for k, spin in self.timing.items():
            if k == "hotkey_wait_ms":
                continue  # shown in the Paste section
            label = QLabel(labels.get(k, k) + ":")
            if k in explain:
                label.setToolTip(explain[k])
                spin.setToolTip(explain[k])
            tform.addRow(label, spin)
        form.addRow(timing_box)
        return self._scrollable(w)

    @staticmethod
    def _scrollable(w: QWidget) -> QWidget:
        from PySide6.QtWidgets import QScrollArea
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.NoFrame)
        area.setWidget(w)
        return area

    def _hotkeys_tab(self) -> QWidget:
        w = QWidget()
        self.hotkeys = QTableWidget(0, 2)
        self.hotkeys.setHorizontalHeaderLabels(["Key", "Action"])
        self.hotkeys.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for key, action in self.cfg["hotkeys"].items():
            self._add_hotkey_row(key, action)
        add = QPushButton("Add")
        remove = QPushButton("Remove")
        add.clicked.connect(lambda: self._add_hotkey_row("", "price-check"))
        remove.clicked.connect(lambda: self.hotkeys.removeRow(self.hotkeys.currentRow()))
        plat = backends.current()
        self.reload_hypr = QCheckBox(plat.hotkeys_reload_label or "")
        self.reload_hypr.setChecked(plat.hotkeys_reload_label is not None)
        self.reload_hypr.setVisible(plat.hotkeys_reload_label is not None)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        layout = QVBoxLayout(w)
        layout.addWidget(_note(
            "Keys are written like <code>F6</code> or <code>CTRL + D</code>. Actions: "
            "<code>price-check</code>, <code>show-tool</code> (open/close the trade tool) or <code>macro NAME</code>. "
            "In other apps the key works as usual."
            + (" Saved to {}, which hyprland.lua loads through <code>require(\"exile-bridge\")</code>.".format(
                dict(plat.extra_paths()).get("hyprland binds", "")) if plat.name == "hyprland" else "")
        ))
        layout.addWidget(self.hotkeys)
        layout.addLayout(row)
        layout.addWidget(self.reload_hypr)
        return w

    def _add_hotkey_row(self, key: str, action: str) -> None:
        r = self.hotkeys.rowCount()
        self.hotkeys.insertRow(r)
        self.hotkeys.setItem(r, 0, QTableWidgetItem(key))
        combo = QComboBox()
        combo.setEditable(True)
        combo.addItem("price-check")
        combo.addItem("show-tool")
        for name in self.cfg["macros"]:
            combo.addItem(f"macro {name}")
        combo.setCurrentText(action)
        self.hotkeys.setCellWidget(r, 1, combo)

    def _macros_tab(self) -> QWidget:
        w = QWidget()
        self.macros = {k: list(v) for k, v in self.cfg["macros"].items()}
        self.macro_list = QListWidget()
        self.macro_list.addItems(list(self.macros))
        self.macro_edit = QPlainTextEdit()
        self.macro_edit.setPlaceholderText("One step per line:\nkey:CTRL, Return\ntext:/hideout\nsleep:50")
        self._macro_current: str | None = None
        self.macro_list.currentTextChanged.connect(self._select_macro)
        add = QPushButton("Add")
        rename = QPushButton("Rename")
        remove = QPushButton("Remove")
        add.clicked.connect(self._add_macro)
        rename.clicked.connect(self._rename_macro)
        remove.clicked.connect(self._remove_macro)
        left = QVBoxLayout()
        left.addWidget(self.macro_list, 1)
        btns = QHBoxLayout()
        for b in (add, rename, remove):
            btns.addWidget(b)
        left.addLayout(btns)
        body = QHBoxLayout()
        body.addLayout(left, 1)
        body.addWidget(self.macro_edit, 2)
        self.chat_text = QComboBox()
        self.chat_text.addItem("Paste it from the clipboard (fast, any character)", "paste")
        self.chat_text.addItem("Type each key (US layout, ASCII only)", "type")
        self.chat_text.setCurrentIndex(max(0, self.chat_text.findData(self.cfg["chat"]["text"])))
        self.paste_sync = _spin(self.cfg["chat"]["paste_sync_ms"])
        self.paste_sync.setEnabled(self.chat_text.currentData() == "paste")
        self.chat_text.currentIndexChanged.connect(
            lambda: self.paste_sync.setEnabled(self.chat_text.currentData() == "paste"))
        top = QFormLayout()
        top.addRow("Enter text by:", self.chat_text)
        top.addRow("Clipboard sync wait:", self.paste_sync)
        layout = QVBoxLayout(w)
        layout.addLayout(top)
        layout.addWidget(_note(
            "<b>Paste</b> works like the trade tools' own chat commands: the text goes on your clipboard, then "
            "Ctrl+V is pressed in the game. GeForce NOW / Boosteroid copy your clipboard to the game (one way only), which "
            "takes a moment: the sync wait is how long to wait before Ctrl+V. If the game pastes old or empty "
            "text, raise it. Your clipboard keeps the macro's text afterwards. <b>Type</b> presses each key "
            "instead, with the delays from the Price check tab."
        ))
        layout.addWidget(_note(
            "Steps: <code>key:MODS, KEY</code> presses a key, <code>text:…</code> enters text, "
            "<code>sleep:MS</code> waits. Bind a macro under Hotkeys as <code>macro NAME</code>."
        ))
        layout.addLayout(body)
        if self.macro_list.count():
            self.macro_list.setCurrentRow(0)
        return w

    def _tools_tab(self) -> QWidget:
        w = QWidget()
        self.active_tool = QComboBox()
        for t in tools.TOOLS.values():
            self.active_tool.addItem(f"{t.name} ({t.game})", t.id)
        self.active_tool.addItem("None", "none")
        self.active_tool.setCurrentIndex(max(0, self.active_tool.findData(self.cfg["tools"]["active"])))
        self.keep_versions = _spin(self.cfg["tools"]["keep_versions"], 20, "")
        self.keep_versions.setMinimum(1)
        self.tool_panels = {t.id: ToolPanel(t, self.cfg) for t in tools.TOOLS.values()}
        layout = QVBoxLayout(w)
        top_widget = QWidget()
        top = _form(top_widget)
        top.addRow("Tray launches:", self.active_tool)
        top.addRow("Keep versions:", self.keep_versions)
        layout.addWidget(top_widget)
        layout.addWidget(_note(
            f"AppImages are kept in {paths.TOOLS_DIR}. They're started with <code>--no-updates</code> so Exile "
            "Bridge handles updates, and <code>--ozone-platform=x11</code> so their overlay works under Hyprland. "
            "Run only one tool at a time: both use Shift+Space."
        ))
        for panel in self.tool_panels.values():
            panel.changed.connect(self.tools_changed)
            layout.addWidget(panel)
        layout.addStretch(1)
        return w

    # ----- actions

    def _pick_window(self) -> None:
        picker = WindowPicker(self)
        if picker.exec() and (win := picker.selected()):
            self.game_class.setText(f"^{re.escape(win.cls)}$")
            # Loose title pattern: it must keep matching after the window is renamed.
            title = re.sub(r"\s+on GeForce NOW$", "", win.title)
            self.game_title.setText(re.escape(title))

    def _test_doc(self) -> None:
        cfg = self.collect(validate=False)
        self.doc_result.setPlainText("Reading…")

        def done(text: str):
            verdict = "Holds item text." if bridge.is_item(text) else "No item text in it yet."
            self.doc_result.setPlainText(f"{verdict}\n\n{text[:1500] or '(empty)'}")

        workers.run(bridge.fetch_doc_text, cfg, on_done=done,
                    on_failed=lambda m: self.doc_result.setPlainText(f"Error: {m}"))

    def _update_field_label(self) -> None:
        if len(self.field) == 2:
            self.field_label.setText(f"x={self.field[0]}, y={self.field[1]} (set in config)")
            return
        try:
            x, y = bridge.paste_field(self.cfg | {"paste": {"field": []}})
            self.field_label.setText(f"x={x}, y={y}")
        except UserError:
            self.field_label.setText("not calibrated")

    def _calibrate(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Calibrate paste field")
        box.setText("After OK, you have 5 seconds:\n\n1. Focus the game and open the trade tool overlay (Shift+Space).\n"
                    "2. Rest the mouse on its 'Price check (Ctrl + V)' field.")
        box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
        if box.exec() != QMessageBox.Ok:
            return
        self.field_label.setText("capturing in 5 s…")
        remaining = [5]

        def tick():
            remaining[0] -= 1
            if remaining[0] > 0:
                self.field_label.setText(f"capturing in {remaining[0]} s…")
                QTimer.singleShot(1000, tick)
                return
            try:
                x, y = backends.current().cursor_pos()
                bridge.save_paste_field(x, y)
                self.field = []
            except UserError as e:
                QMessageBox.warning(self, "Calibrate", str(e))
            self._update_field_label()

        QTimer.singleShot(1000, tick)

    def _store_macro(self) -> None:
        if self._macro_current is not None and self._macro_current in self.macros:
            steps = [s for s in self.macro_edit.toPlainText().splitlines() if s.strip()]
            self.macros[self._macro_current] = steps

    def _select_macro(self, name: str) -> None:
        self._store_macro()
        self._macro_current = name or None
        self.macro_edit.setPlainText("\n".join(self.macros.get(name, [])))

    def _ask_name(self, title: str, default: str = "") -> str | None:
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, title, "Macro name (letters, digits, - and _):", text=default)
        name = name.strip()
        if not ok or not name:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            QMessageBox.warning(self, title, "Use only letters, digits, - and _.")
            return None
        if name in self.macros and name != default:
            QMessageBox.warning(self, title, f"There already is a macro named {name}.")
            return None
        return name

    def _add_macro(self) -> None:
        if name := self._ask_name("New macro"):
            self._store_macro()
            self.macros[name] = []
            self.macro_list.addItem(name)
            self.macro_list.setCurrentRow(self.macro_list.count() - 1)

    def _rename_macro(self) -> None:
        old = self._macro_current
        if old and (name := self._ask_name("Rename macro", old)) and name != old:
            self._store_macro()
            self.macros[name] = self.macros.pop(old)
            self._macro_current = name
            self.macro_list.currentItem().setText(name)

    def _remove_macro(self) -> None:
        row = self.macro_list.currentRow()
        if row >= 0:
            name = self.macro_list.item(row).text()
            self._macro_current = None
            self.macros.pop(name, None)
            self.macro_list.takeItem(row)

    # ----- save

    @staticmethod
    def _hotkey_data(cfg: dict):
        return (dict(cfg["hotkeys"]), cfg["game"].get("class"), cfg["trade_tool"].get("class"),
                bool(cfg["trade_tool"].get("hide_when_idle")))

    def collect(self, validate: bool = True) -> dict:
        self._store_macro()
        cfg = copy.deepcopy(self.cfg)
        cfg["general"] = {
            "notify": self.notify.isChecked(),
            "check_updates_on_start": self.check_updates.isChecked(),
            "launch_tool_on_start": self.launch_on_start.isChecked(),
            "stop_tool_on_quit": self.stop_on_quit.isChecked(),
        }
        cfg["game"] = {"class": self.game_class.text().strip(), "title": self.game_title.text().strip()}
        cfg["attach"] = {"mode": self.attach_mode.currentData(), "title": self.attach_title.text().strip()}
        cfg["trade_tool"] = {
            "class": self.tool_class.text().strip(),
            "overlay_key": self.overlay_key.text().strip(),
            "price_check_key": self.pc_key.text().strip(),
            "hide_when_idle": self.hide_tool.isChecked(),
        }
        cfg["gfn"] = {"copy_item_key": self.copy_key.text().strip(), "steam_overlay_key": self.steam_key.text().strip()}
        cfg["google_doc"] = {
            "url": self.doc_url.text().strip(),
            "fetch": self.doc_fetch.currentData(),
            "timeout": self.doc_timeout.value(),
            "poll_interval": self.doc_poll.value(),
            "same_item_wait": self.doc_same.value(),
        }
        cfg["paste"] = {"method": self.paste_method.currentData(), "click_tool": self.click_tool.currentData(),
                        "field": self.field}
        cfg["timing"] = {k: s.value() for k, s in self.timing.items()}
        cfg["tools"] = {"active": self.active_tool.currentData(), "keep_versions": self.keep_versions.value()}
        for tid, panel in self.tool_panels.items():
            cfg["tools"][tid] = panel.values()
        hotkeys = {}
        for r in range(self.hotkeys.rowCount()):
            key = (self.hotkeys.item(r, 0).text() if self.hotkeys.item(r, 0) else "").strip()
            action = self.hotkeys.cellWidget(r, 1).currentText().strip()
            if key and action:
                hotkeys[key] = action
        cfg["hotkeys"] = hotkeys
        cfg["macros"] = self.macros
        cfg["chat"] = {"text": self.chat_text.currentData(), "paste_sync_ms": self.paste_sync.value()}
        if validate:
            self._validate(cfg)
        return cfg

    def _validate(self, cfg: dict) -> None:
        for label, pattern in (("Game class", cfg["game"]["class"]), ("Game title", cfg["game"]["title"]),
                               ("Trade tool class", cfg["trade_tool"]["class"])):
            try:
                re.compile(pattern)
            except re.error as e:
                raise UserError(f"{label} isn't a valid regular expression: {e}") from e
        for key, action in cfg["hotkeys"].items():
            words = action.split()
            if words in (["price-check"], ["show-tool"]):
                continue
            if len(words) == 2 and words[0] == "macro" and words[1] in cfg["macros"]:
                continue
            raise UserError(f"Hotkey {key}: unknown action {action!r}.")
        for name, steps in cfg["macros"].items():
            for s in steps:
                try:
                    bridge.parse_macro_step(s, cfg["chat"]["text"] == "paste")
                except UserError as e:
                    raise UserError(f"Macro {name}: {e}") from e

    def _snapshot(self):
        try:
            return self.collect(validate=False), self.autostart.isChecked()
        except Exception:  # half-typed input: count it as a change
            return None

    def is_dirty(self) -> bool:
        snap = self._snapshot()
        return snap is None or snap != self._baseline

    def _update_dirty(self) -> None:
        dirty = self.is_dirty()
        self.apply_button.setEnabled(dirty)
        self.setWindowTitle(self._title + (" (unsaved changes)" if dirty else ""))

    def save(self) -> None:
        """Ok: save, then close."""
        if self.apply():
            self.accept()

    def reject(self) -> None:
        """Close (also Esc and the window's close button): ask about unsaved changes."""
        if self.is_dirty():
            answer = QMessageBox.question(
                self, "Unsaved changes", "Save the changes before closing?",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
            if answer == QMessageBox.Cancel:
                return
            if answer == QMessageBox.Save and not self.apply():
                return  # invalid input: stay open so it can be fixed
        super().reject()

    def apply(self) -> bool:
        """Apply: save and keep the window open. False if the input is invalid."""
        try:
            cfg = self.collect()
        except UserError as e:
            QMessageBox.warning(self, "Settings", str(e))
            return False
        config.save(cfg)
        desktop.set_autostart(self.autostart.isChecked())
        if self._hotkey_data(cfg) == self._orig_hotkey_data:
            backends.current().ensure_hotkeys(cfg)
        else:
            try:
                desktop.apply_hotkeys(cfg, reload=self.reload_hypr.isChecked())
            except UserError as e:
                QMessageBox.warning(self, "Hotkeys", f"Saved, but the hotkeys couldn't be applied: {e}")
        self.cfg = cfg
        self._orig_hotkey_data = self._hotkey_data(cfg)
        self._baseline = self._snapshot()
        self._update_dirty()
        self.saved.emit()
        return True

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        for panel in self.tool_panels.values():
            panel.cancel()
        super().done(result)
