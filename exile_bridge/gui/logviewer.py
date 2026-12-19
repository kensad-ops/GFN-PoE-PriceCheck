"""A window that shows exile-bridge's log and the trade tools' output, live."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase, QTextCursor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
                               QPushButton, QVBoxLayout)

from .. import paths, tools

MAX_BYTES = 512_000  # show the tail of big logs


def log_files() -> list[tuple[str, Path]]:
    files = [("Exile Bridge", paths.LOG_FILE)]
    files += [(t.name, paths.tool_log(t.id)) for t in tools.TOOLS.values()]
    return files


class LogViewer(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Exile Bridge: logs")
        self.resize(900, 560)

        self.picker = QComboBox()
        for label, path in log_files():
            self.picker.addItem(label, str(path))
        self.follow = QCheckBox("Follow")
        self.follow.setChecked(True)
        self.path_label = QLabel()
        self.path_label.setStyleSheet("color: gray")

        self.text = QPlainTextEdit(readOnly=True)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)

        refresh = QPushButton("Refresh")
        clear = QPushButton("Clear log")
        folder = QPushButton("Open folder")
        close = QPushButton("Close")
        refresh.clicked.connect(lambda: self.load(force=True))
        clear.clicked.connect(self.clear)
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.STATE_DIR))))
        close.clicked.connect(self.close)

        top = QHBoxLayout()
        top.addWidget(QLabel("Log:"))
        top.addWidget(self.picker, 1)
        top.addWidget(self.follow)
        bottom = QHBoxLayout()
        bottom.addWidget(self.path_label, 1)
        for b in (refresh, clear, folder, close):
            bottom.addWidget(b)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.text, 1)
        layout.addLayout(bottom)

        self._sig = None
        self.picker.currentIndexChanged.connect(lambda: self.load(force=True))
        self.timer = QTimer(self, interval=1000, timeout=self.load)
        self.timer.start()
        self.load(force=True)

    def current_path(self) -> Path:
        return Path(self.picker.currentData())

    def load(self, force: bool = False) -> None:
        path = self.current_path()
        self.path_label.setText(str(path))
        try:
            st = path.stat()
            sig = (st.st_size, st.st_mtime_ns)
        except FileNotFoundError:
            sig = None
        if sig == self._sig and not force:
            return
        self._sig = sig
        if sig is None:
            self.text.setPlainText("(no log yet)")
            return
        with path.open("rb") as f:
            if st.st_size > MAX_BYTES:
                f.seek(-MAX_BYTES, 2)
            data = f.read().decode(errors="replace")
        bar = self.text.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        old = bar.value()
        self.text.setPlainText(data)
        if self.follow.isChecked() or at_bottom:
            self.text.moveCursor(QTextCursor.End)
        else:
            bar.setValue(old)

    def clear(self) -> None:
        path = self.current_path()
        if QMessageBox.question(self, "Clear log", f"Empty {path.name}?") == QMessageBox.Yes:
            if path.exists():
                path.write_text("")
            self.load(force=True)
