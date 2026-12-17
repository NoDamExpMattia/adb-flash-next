"""Background thread that runs the bundled Samsung updater (Brokkr) and streams its output."""
from __future__ import annotations

import threading
from typing import Sequence

from PySide6.QtCore import QThread, Signal

from adb_flash_next.core.process_runner import CommandResult, run_streaming
from adb_flash_next.core.samsung_updater import (
    classify_line,
    describe_stage,
    flash_item,
    is_point_of_no_return,
    strip_ansi,
)


class SamsungWorker(QThread):
    """One run of the program. `finished_result` carries the CommandResult.

    Cancelling is only honoured BEFORE the phone is written to: once the program reports that flashing
    (or the PIT upload) started, stopping it could leave the phone half-written, so the request is ignored.
    """

    log_message = Signal(str, str)  # level, message
    stage_changed = Signal(str)
    partition_changed = Signal(str)  # image now being written, e.g. "super.img"
    committed = Signal()  # the phone is now being written: no more cancelling
    finished_result = Signal(object)  # CommandResult

    def __init__(self, command: Sequence[str], mode: str, max_seconds: float | None = None, parent=None) -> None:
        super().__init__(parent)
        self._command = list(command)
        self.mode = mode  # "list", "reboot" or "flash"
        self._max_seconds = max_seconds
        self._cancel = threading.Event()
        self._committed = False
        self._flashing = False

    def is_committed(self) -> bool:
        return self._committed

    def cancel(self) -> bool:
        """Ask the program to stop. Returns False (and does nothing) once the phone is being written."""
        if self._committed:
            return False
        self._cancel.set()
        return True

    def _on_line(self, stream: str, text: str) -> None:
        line = strip_ansi(text).strip()
        if not line:
            return
        if is_point_of_no_return(line) and not self._committed:
            self._committed = True
            self.committed.emit()
        item = flash_item(line) if self._flashing else None
        if item:
            self.log_message.emit("INFO", f"Flashing {item}")
            self.stage_changed.emit(f"Flashing {item}. Do not unplug the phone.")
            self.partition_changed.emit(item)
            return
        if line.lower().startswith("flashing has begun"):
            self._flashing = True
        level = classify_line(line)
        if stream == "stderr" and level == "INFO":
            level = "WARNING"
        if self.mode != "list":  # the device list is shown in the strip, not in the log
            self.log_message.emit(level, line)
        stage = describe_stage(line)
        if stage:
            self.stage_changed.emit(stage)

    def run(self) -> None:
        try:
            result = run_streaming(
                self._command, on_line=self._on_line, cancel_event=self._cancel, max_seconds=self._max_seconds
            )
        except Exception as exc:  # never leave the UI waiting
            result = CommandResult(tuple(self._command), None, error=f"Unexpected error: {exc}")
        self.finished_result.emit(result)

