"""Hyprland's event socket (.socket2.sock), read inside the tray's Qt event loop."""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, QTimer
from PySide6.QtNetwork import QLocalSocket

from ...logs import log


class HyprEvents(QObject):
    """Calls callback(name, data) for each Hyprland event; reconnects if Hyprland restarts."""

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
