"""Samsung's Updater page, laid out like Odin3: device slots on top, Log/Options/Pit on the left,
BL/AP/CP/CSC/USERDATA on the right, Start/Reset at the bottom. The work is done by the bundled
updater (Brokkr); MainWindow runs it. This page only collects the choices.
"""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from adb_flash_next.core.bundled_tools import program_file_filter
from adb_flash_next.core.samsung_updater import (
    SLOTS,
    FlashRequest,
    SamsungDevice,
    check_installation,
    missing_tool_message,
    risk_notes,
    tool_name,
)
from adb_flash_next.ui.m3.button import M3Button
from adb_flash_next.ui.m3.segmented import M3Segmented
from adb_flash_next.ui.theme import Colors
from adb_flash_next.ui.widgets.checkbox import M3Checkbox
from adb_flash_next.ui.widgets.elided_label import ElidedLabel
from adb_flash_next.ui.widgets.log_panel import LogPanel
from adb_flash_next.ui.widgets.progress_ring import ProgressRing

SLOT_COUNT = 8  # Odin shows eight device boxes at the top
_FIRMWARE_FILTER = "Samsung firmware (*.tar *.md5 *.lz4 *.bin *.img);;All files (*)"

_TIPS = (
    "Put the phone in Download Mode: switch it off, then hold Volume Up + Volume Down while you connect the "
    "USB cable, and confirm with Volume Up. Press Refresh to see it in the slots above.\n"
    "Keep your data (update): BL + AP + CP + HOME_CSC.     Clean install (erases data): BL + AP + CP + CSC."
)


def _card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(18, 14, 18, 16)
    layout.setSpacing(10)
    if title:
        header = QLabel(title)
        header.setObjectName("CardTitle")
        header.setStyleSheet("font-size: 18px; font-weight: bold;")
        layout.addWidget(header)
    return card, layout


class SamsungPage(QWidget):
    """Emits requests; MainWindow decides whether and how to run them."""

    refresh_requested = Signal()
    start_requested = Signal(object)  # FlashRequest
    download_mode_requested = Signal()
    cancel_requested = Signal()
    tool_chosen = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tool: Path | None = None
        self._tool_problems: list[str] = []
        self._busy = False
        self._can_cancel = False
        self._devices: list[SamsungDevice] = []
        self._devices_known = False
        self._partition = ""  # image being written right now
        self._target_shown: str | None = None
        self._files: dict[str, Path] = {}
        self._pit: Path | None = None
        self._last_dir = str(Path.home())
        self._rows: dict[str, tuple[M3Checkbox, M3Button, ElidedLabel]] = {}
        self._slot_boxes: list[QLabel] = []
        self._status_state = ("INFO", "Idle")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        root = QVBoxLayout(content)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(14)

        title_row = QHBoxLayout()
        title = QLabel("Samsung's Updater")
        title.setObjectName("PageTitle")
        title_row.addWidget(title)
        self._beta = QLabel("BETA")
        title_row.addWidget(self._beta)
        title_row.addStretch()
        root.addLayout(title_row)

        intro = QLabel(
            "Flash Samsung firmware (BL, AP, CP, CSC) over USB or Wi-Fi, the Odin way. It uses the Brokkr Flash "
            "engine that comes with this app."
        )
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        root.addWidget(intro)

        # --- tool banner (only when the engine is missing or incomplete)
        self._banner = QLabel()
        self._banner.setWordWrap(True)
        self._banner.setTextFormat(Qt.TextFormat.RichText)
        root.addWidget(self._banner)
        banner_row = QHBoxLayout()
        self._choose_tool = M3Button(f"Choose {tool_name()}...", "tonal", height=44)
        self._choose_tool.clicked.connect(self._on_choose_tool)
        banner_row.addWidget(self._choose_tool)
        banner_row.addStretch()
        root.addLayout(banner_row)

        # --- top strip: Odin's "ID:COM" and eight device boxes
        strip, strip_layout = _card()
        top = QHBoxLayout()
        top.setSpacing(8)
        id_label = QLabel("ID:COM")
        id_label.setStyleSheet("font-weight: bold;")
        top.addWidget(id_label)
        for _ in range(SLOT_COUNT):
            box = QLabel()
            box.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.setMinimumHeight(48)  # two lines while flashing: image name above the port
            box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # never widen the page
            top.addWidget(box, 1)
            self._slot_boxes.append(box)
        self._refresh_btn = M3Button("Refresh", "tonal", icon="refresh", height=40)
        self._refresh_btn.clicked.connect(self.refresh_requested.emit)
        top.addWidget(self._refresh_btn)
        strip_layout.addLayout(top)
        self._strip_note = QLabel()
        self._strip_note.setWordWrap(True)
        strip_layout.addWidget(self._strip_note)
        root.addWidget(strip)

        # --- middle: left Log/Options/Pit, right file slots
        middle = QHBoxLayout()
        middle.setSpacing(14)
        root.addLayout(middle)

        left, left_layout = _card()
        self._tabs = M3Segmented([("log", "Log"), ("options", "Options"), ("pit", "Pit")], "log")
        self._tabs.value_changed.connect(self._on_tab)
        left_layout.addWidget(self._tabs)
        self._stack = QStackedWidget()
        left_layout.addWidget(self._stack, 1)
        self._stack.addWidget(self._build_log_tab())
        self._stack.addWidget(self._build_options_tab())
        self._stack.addWidget(self._build_pit_tab())
        middle.addWidget(left, 4)

        right, right_layout = _card()
        for slot in SLOTS:
            right_layout.addLayout(self._build_slot_row(slot))
        self._notes = QLabel()
        self._notes.setWordWrap(True)
        self._notes.setTextFormat(Qt.TextFormat.RichText)
        right_layout.addWidget(self._notes)
        right_layout.addStretch()
        middle.addWidget(right, 6)

        # --- tip (Odin's tip panel)
        tip, tip_layout = _card()
        tip_text = QLabel(_TIPS)
        tip_text.setObjectName("Muted")
        tip_text.setWordWrap(True)
        tip_layout.addWidget(tip_text)
        root.addWidget(tip)

        # --- bottom: status + Start / Reset / Download Mode
        bottom = QHBoxLayout()
        bottom.setSpacing(14)
        self._ring = ProgressRing(thickness=8)
        self._ring.setFixedSize(64, 64)
        bottom.addWidget(self._ring)
        self._status = QLabel("Idle")
        self._status.setStyleSheet("font-size: 15px; font-weight: bold;")
        self._status.setWordWrap(True)
        bottom.addWidget(self._status, 1)
        self._cancel = M3Button("Cancel", "outlined", height=48)
        self._cancel.clicked.connect(self.cancel_requested.emit)
        self._download = M3Button("Download Mode", "tonal", icon="reboot", height=48)
        self._download.setToolTip(
            "Reboot a connected Samsung that is running Android into Download Mode. Unlock its screen and "
            "turn Auto Blocker off first."
        )
        self._download.clicked.connect(self.download_mode_requested.emit)
        self._reset = M3Button("Reset", "outlined", height=48)
        self._reset.clicked.connect(self.reset_selection)
        self._start = M3Button("Start", "filled", icon="flash", height=48)
        self._start.clicked.connect(self._on_start)
        for button in (self._cancel, self._download, self._reset, self._start):
            bottom.addWidget(button)
        root.addLayout(bottom)
        root.addStretch()

        self.apply_theme()

    # ------------------------------------------------------------------ tab builders
    def _build_log_tab(self) -> QWidget:
        self._log = LogPanel()
        self._log.setMinimumHeight(260)
        return self._log

    def _build_options_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(10)
        self._auto_reboot = M3Checkbox("Auto Reboot", checked=True)
        layout.addWidget(self._auto_reboot)
        hint = QLabel("When off, the phone stays in Download Mode after flashing (--no-reboot).")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self._wireless = M3Checkbox("Wireless (flash over Wi-Fi)")
        self._wireless.toggled.connect(self._on_options_changed)
        layout.addWidget(self._wireless)
        wireless_hint = QLabel(
            "The app waits on TCP port 13579 for the phone to connect. Both must be on the same network and the "
            "firewall must allow the port. Cannot be combined with a single chosen phone."
        )
        wireless_hint.setObjectName("Muted")
        wireless_hint.setWordWrap(True)
        layout.addWidget(wireless_hint)
        target_label = QLabel("Phone to flash (USB)")
        layout.addWidget(target_label)
        self._target = QComboBox()
        layout.addWidget(self._target)
        layout.addStretch()
        self._rebuild_targets()
        return page

    def _build_pit_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(10)
        self._use_pit = M3Checkbox("Use a PIT file (re-partition)")
        self._use_pit.toggled.connect(self._on_options_changed)
        layout.addWidget(self._use_pit)
        warn = QLabel(
            "Only for re-partitioning. A PIT file for the wrong model, or a damaged one, can make the phone "
            "unbootable. Leave this off for a normal update: the phone's own partition table is used."
        )
        warn.setObjectName("Muted")
        warn.setWordWrap(True)
        layout.addWidget(warn)
        row = QHBoxLayout()
        self._pit_button = M3Button("PIT", "tonal", height=40)
        self._pit_button.setFixedWidth(96)
        self._pit_button.clicked.connect(self._on_choose_pit)
        self._pit_label = ElidedLabel("No PIT selected")
        row.addWidget(self._pit_button)
        row.addWidget(self._pit_label, 1)
        layout.addLayout(row)
        layout.addStretch()
        return page

    def _build_slot_row(self, slot: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)
        check = M3Checkbox("")
        check.toggled.connect(self._on_options_changed)
        button = M3Button(slot, "tonal", height=44)
        button.setFixedWidth(96)
        button.clicked.connect(lambda _checked=False, s=slot: self._on_choose_file(s))
        label = ElidedLabel("")
        row.addWidget(check)
        row.addWidget(button)
        row.addWidget(label, 1)
        self._rows[slot] = (check, button, label)
        return row

    # -------------------------------------------------------------------- public API
    def set_tool(self, tool: Path | None) -> None:
        self._tool = tool
        self._tool_problems = check_installation(tool) if tool else []
        self._refresh()

    def set_devices(self, devices: list[SamsungDevice]) -> None:
        self._devices = list(devices)
        self._devices_known = True
        self._rebuild_targets()
        self._refresh()

    def set_busy(self, busy: bool, can_cancel: bool = False) -> None:
        self._busy = busy
        self._can_cancel = busy and can_cancel
        self._ring.set_wavy(busy)
        if busy:
            self._ring.set_value(0)  # (when finishing, set_result decides: full on success)
        self._refresh()

    def set_can_cancel(self, can_cancel: bool) -> None:
        self._can_cancel = self._busy and can_cancel
        self._refresh()

    def set_partition(self, name: str) -> None:
        """Show (or with "" clear) the image being written in the phone's box, like Odin does."""
        self._partition = name
        self._target_shown = self._target.currentData() if not self._wireless.isChecked() else None
        self._refresh()

    def devices_known(self) -> bool:
        """True once a device scan has finished (so the page does not scan again by itself)."""
        return self._devices_known

    def set_status(self, text: str) -> None:
        self._status_state = ("INFO", text)
        self._status.setStyleSheet("font-size: 15px; font-weight: bold;")
        self._status.setText(text)

    def set_result(self, level: str, text: str) -> None:
        """Final line under the buttons: coloured by outcome, ring full on success."""
        color = {"SUCCESS": Colors.SUCCESS, "WARNING": Colors.WARNING, "ERROR": Colors.ERROR}.get(level, Colors.TEXT)
        self._status_state = (level, text)
        self._status.setStyleSheet(f"font-size: 15px; font-weight: bold; color: {color};")
        self._status.setText(text)
        self._ring.set_value(100 if level == "SUCCESS" else 0)

    def log(self, level: str, message: str) -> None:
        self._log.append_entry(level, message)

    def show_log(self) -> None:
        self._tabs.set_value("log")
        self._stack.setCurrentIndex(0)

    def set_file(self, slot: str, path: Path) -> None:
        """Put `path` in a slot and tick it (what choosing a file does)."""
        self._files[slot] = path
        check, _button, label = self._rows[slot]
        label.set_full_text(path.name, tooltip=str(path))
        check.setChecked(True)
        self._refresh()

    def set_pit(self, path: Path) -> None:
        self._pit = path
        self._pit_label.set_full_text(path.name, tooltip=str(path))
        self._use_pit.setChecked(True)
        self._refresh()

    def reset_selection(self) -> None:
        if self._busy:
            return
        self._files.clear()
        self._pit = None
        for check, _button, label in self._rows.values():
            check.setChecked(False)
            label.set_full_text("")
        self._use_pit.setChecked(False)
        self._pit_label.set_full_text("No PIT selected")
        self._refresh()

    def build_request(self) -> FlashRequest:
        files = {slot: path for slot, path in self._files.items() if self._rows[slot][0].isChecked()}
        pit = self._pit if self._use_pit.isChecked() else None
        wireless = self._wireless.isChecked()
        target = None if wireless else self._target.currentData()
        return FlashRequest(
            files=files, pit=pit, auto_reboot=self._auto_reboot.isChecked(), wireless=wireless, target=target
        )

    def devices_text(self) -> str:
        """For the confirmation dialog."""
        if self._wireless.isChecked():
            return "over Wi-Fi (the first phone that connects)"
        target = self._target.currentData()
        if target:
            return f"{target} only"
        count = len([d for d in self._devices if d.odin_mode])
        return f"every phone in Download Mode ({count} detected)" if self._devices_known else "every phone in Download Mode"

    def apply_theme(self) -> None:
        self._beta.setStyleSheet(
            f"color: {Colors.ON_PRIMARY}; background: {Colors.ACCENT}; border-radius: 8px; "
            "padding: 2px 8px; font-size: 12px; font-weight: bold;"
        )
        self._log.rebuild()
        self._refresh()
        level, text = self._status_state
        if level == "INFO":
            self.set_status(text)
        else:
            self.set_result(level, text)

    # --------------------------------------------------------------------- internals
    def _on_tab(self, value: str) -> None:
        self._tabs.set_value(value)
        self._stack.setCurrentIndex({"log": 0, "options": 1, "pit": 2}.get(value, 0))

    def _on_choose_tool(self) -> None:
        name = tool_name() if self._tool is None else self._tool.name
        path, _filter = QFileDialog.getOpenFileName(
            self, f"Select {name}", self._last_dir, program_file_filter()
        )
        if path:
            self._last_dir = str(Path(path).parent)
            self.tool_chosen.emit(path)

    def _on_choose_file(self, slot: str) -> None:
        if self._busy:
            return
        path, _filter = QFileDialog.getOpenFileName(self, f"Select the {slot} file", self._last_dir, _FIRMWARE_FILTER)
        if not path:
            return
        self._last_dir = str(Path(path).parent)
        self.set_file(slot, Path(path))

    def _on_choose_pit(self) -> None:
        if self._busy:
            return
        path, _filter = QFileDialog.getOpenFileName(self, "Select the PIT file", self._last_dir, "PIT files (*.pit);;All files (*)")
        if not path:
            return
        self._last_dir = str(Path(path).parent)
        self.set_pit(Path(path))

    def _on_options_changed(self, *_args) -> None:
        self._refresh()

    def _on_start(self) -> None:
        if self._busy or self._tool is None or self._tool_problems:
            return
        request = self.build_request()
        problems = request.problems()
        if problems:
            self.log("ERROR", " ".join(problems))
            self.show_log()
            return
        if not request.wireless and self._devices_known and not any(d.odin_mode for d in self._devices):
            self.log("ERROR", "No phone in Download Mode was detected. Connect it, then press Refresh.")
            self.show_log()
            return
        self.show_log()
        self.start_requested.emit(request)

    def _rebuild_targets(self) -> None:
        current = self._target.currentData() if self._target.count() else None
        self._target.blockSignals(True)
        self._target.clear()
        self._target.addItem("Every phone in Download Mode", None)
        for device in self._devices:
            if device.odin_mode:
                self._target.addItem(device.sysname, device.sysname)
        index = self._target.findData(current) if current else 0
        self._target.setCurrentIndex(max(index, 0))
        self._target.blockSignals(False)

    def _refresh(self) -> None:
        # banner
        if self._tool is None:
            text = html.escape(missing_tool_message())
            self._banner.setText(f'<span style="color:{Colors.WARNING}">{text}</span>')
        elif self._tool_problems:
            self._banner.setText(f'<span style="color:{Colors.ERROR}">{html.escape(self._tool_problems[0])}</span>')
        else:
            self._banner.setText("")
        self._banner.setVisible(bool(self._banner.text()))
        self._choose_tool.setVisible(self._tool is None or bool(self._tool_problems))

        # Odin-style device boxes
        odin = [d for d in self._devices if d.odin_mode]
        for index, box in enumerate(self._slot_boxes):
            port = f"{index}:[{odin[index].sysname}]" if index < len(odin) else ""
            # Every targeted phone is written in step. Wi-Fi or no scan yet: use the first box.
            if port:
                writing = self._target_shown in (None, odin[index].sysname)
            else:
                writing = index == 0 and not odin
            item = self._partition if writing else ""
            box.setToolTip(item)
            if port or item:
                short = box.fontMetrics().elidedText(item, Qt.TextElideMode.ElideMiddle, max(box.width() - 20, 60))
                box.setText("\n".join(part for part in (short, port) if part))
                box.setStyleSheet(
                    f"background: {Colors.ACCENT_SOFT}; color: {Colors.SUCCESS}; border: 1px solid {Colors.SUCCESS}; "
                    "border-radius: 10px; font-weight: bold; padding: 2px 6px;"
                )
            else:
                box.setText("")
                box.setStyleSheet(
                    f"background: {Colors.CARD}; border: 1px solid {Colors.BORDER}; border-radius: 10px;"
                )
        others = [d for d in self._devices if not d.odin_mode]
        if not self._devices_known:
            note, color = "Press Refresh to look for phones in Download Mode.", Colors.MUTED
        elif odin:
            note, color = f"{len(odin)} phone(s) in Download Mode.", Colors.SUCCESS
        elif others:
            note, color = (
                f"{len(others)} Samsung device(s) found, but none is in Download Mode. Use 'Download Mode' or the key "
                "combination.", Colors.WARNING)
        else:
            note, color = "No Samsung device found. Check the cable and the Samsung USB driver.", Colors.WARNING
        self._strip_note.setText(note)
        self._strip_note.setStyleSheet(f"color: {color};")

        # slots, notes
        locked = self._busy
        for slot, (check, button, label) in self._rows.items():
            has_file = slot in self._files
            check.setEnabled(has_file and not locked)
            button.setEnabled(not locked)
        self._use_pit.setEnabled(self._pit is not None and not locked)
        self._pit_button.setEnabled(not locked)
        for widget in (self._auto_reboot, self._wireless):
            widget.setEnabled(not locked)
        self._target.setEnabled(not locked and not self._wireless.isChecked())

        request = self.build_request()
        notes = risk_notes(request)
        self._notes.setText(
            "<br>".join(f'<span style="color:{Colors.WARNING}">⚠ {html.escape(n)}</span>' for n in notes)
        )

        # buttons
        ready = self._tool is not None and not self._tool_problems and bool(request.files or request.pit)
        self._start.setEnabled(ready and not locked)
        self._start.setToolTip("" if ready else "Select at least one file (and make sure the updater is available).")
        self._reset.setEnabled(not locked)
        self._download.setEnabled(self._tool is not None and not self._tool_problems and not locked)
        self._refresh_btn.setEnabled(self._tool is not None and not self._tool_problems and not locked)
        self._cancel.setVisible(self._can_cancel)
