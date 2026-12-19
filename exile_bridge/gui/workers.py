"""Running slow work (network, downloads) off the GUI thread."""

from __future__ import annotations

import traceback
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from ..config import UserError
from ..logs import log


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)


class Task(QRunnable):
    """Runs fn(*args, progress=..., cancelled=...) if fn accepts them, else fn(*args)."""

    def __init__(self, fn: Callable, *args, with_progress: bool = False):
        super().__init__()
        self.fn, self.args, self.with_progress = fn, args, with_progress
        self.signals = _Signals()
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            if self.with_progress:
                result = self.fn(*self.args, progress=self.signals.progress.emit, cancelled=lambda: self._cancel)
            else:
                result = self.fn(*self.args)
        except UserError as e:
            self.signals.failed.emit(str(e))
        except Exception as e:  # keep the tray alive, log the details
            log.error("background task failed:\n%s", traceback.format_exc())
            self.signals.failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.signals.done.emit(result)


_running: set[Task] = set()


def run(fn: Callable, *args, on_done: Callable | None = None, on_failed: Callable | None = None,
        on_progress: Callable | None = None) -> Task:
    """Start fn in the thread pool. Callbacks run on the GUI thread."""
    task = Task(fn, *args, with_progress=on_progress is not None)
    task.setAutoDelete(False)
    _running.add(task)

    def finish(*_):
        _running.discard(task)

    task.signals.done.connect(finish)
    task.signals.failed.connect(finish)
    if on_done:
        task.signals.done.connect(on_done)
    if on_failed:
        task.signals.failed.connect(on_failed)
    if on_progress:
        task.signals.progress.connect(on_progress)
    QThreadPool.globalInstance().start(task)
    return task
