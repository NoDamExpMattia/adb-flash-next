"""Background thread for one step of the Xiaomi unlock (sign-in, server check, device check, unlock)."""
from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

from adb_flash_next.core.mi_unlock.account import LoginCancelled, SessionExpired
from adb_flash_next.core.mi_unlock.errors import MiUnlockError

# func(log, cancel, progress) -> result.   log(level, message); progress(object) shows something in the UI.
Job = Callable[[Callable[[str, str], None], threading.Event, Callable[[Any], None]], Any]


class MiUnlockWorker(QThread):
    """Runs `job` once. Exactly one of succeeded / failed / expired / cancelled is emitted."""

    log_message = Signal(str, str)  # level, message
    progress = Signal(object)
    succeeded = Signal(object)
    failed = Signal(str)
    expired = Signal(str)  # the saved Xiaomi sign-in is no longer accepted
    cancelled = Signal()

    def __init__(self, job: Job, parent=None) -> None:
        super().__init__(parent)
        self._job = job
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:  # noqa: D401 (Qt entry point)
        try:
            result = self._job(self.log_message.emit, self._cancel, self.progress.emit)
        except LoginCancelled:
            self.cancelled.emit()
        except SessionExpired as exc:
            self.expired.emit(str(exc))
        except MiUnlockError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # never leave the dialog waiting if something unexpected happens
            self.failed.emit(f"Unexpected error: {exc}")
        else:
            self.succeeded.emit(result)
