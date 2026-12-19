"""Logging to ~/.local/state/exile-bridge/exile-bridge.log."""

from __future__ import annotations

import logging
import logging.handlers
import os

from . import APP, paths

log = logging.getLogger(APP)


def setup(component: str) -> None:
    """Log to the shared log file. `component` tells the CLI and the tray apart."""
    if log.handlers:
        return
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        paths.LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(
        f"%(asctime)s %(levelname)-7s [{component}:{os.getpid()}] %(message)s", "%Y-%m-%d %H:%M:%S"
    ))
    log.addHandler(handler)
    log.setLevel(logging.DEBUG if os.environ.get("EXILE_BRIDGE_DEBUG") else logging.INFO)
