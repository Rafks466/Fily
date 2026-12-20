"""Reusable QThread background worker so the UI stays responsive."""

from __future__ import annotations

import inspect
from typing import Any, Callable

from PyQt6.QtCore import QThread, pyqtSignal


class Worker(QThread):
    finished = pyqtSignal(object)
    progress = pyqtSignal(int)
    status = pyqtSignal(str)
    error = pyqtSignal(str)

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def run(self) -> None:
        try:
            sig = inspect.signature(self.fn)
            if "progress_cb" in sig.parameters and "progress_cb" not in self.kwargs:
                self.kwargs["progress_cb"] = self._emit_progress
            result = self.fn(*self.args, **self.kwargs)
            if not self._cancelled:
                self.finished.emit(result)
        except Exception as exc:
            if not self._cancelled:
                message = str(exc).strip() or exc.__class__.__name__
                self.error.emit(message)

    def _emit_progress(self, value: int, message: str = "") -> None:
        if self._cancelled:
            return
        self.progress.emit(max(0, min(100, int(value))))
        if message:
            self.status.emit(message)
