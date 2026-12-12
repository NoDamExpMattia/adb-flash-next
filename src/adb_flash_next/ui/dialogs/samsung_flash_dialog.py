"""Final confirmation before flashing a Samsung phone with the bundled updater."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from adb_flash_next.core.samsung_updater import SLOTS, FlashRequest, needs_typed_confirmation, risk_notes
from adb_flash_next.ui.m3.button import M3Button
from adb_flash_next.ui.theme import Colors
from adb_flash_next.ui.widgets.checkbox import M3Checkbox

FLASH_CONFIRM_WORD = "FLASH"


def describe_request(request: FlashRequest, devices_text: str) -> str:
    """Rich-text summary of what is about to happen (also used by tests)."""
    rows = [f"<b>{slot}</b>: {html.escape(request.files[slot].name)}" for slot in SLOTS if slot in request.files]
    if request.pit is not None:
        rows.append(f"<b>PIT</b>: {html.escape(request.pit.name)}")
    rows.append(f"<b>Phone</b>: {html.escape(devices_text)}")
    rows.append("<b>After flashing</b>: " + ("reboot automatically" if request.auto_reboot else "stay in Download Mode"))
    return "<br>".join(rows)


class SamsungFlashDialog(QDialog):
    def __init__(self, request: FlashRequest, devices_text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._typed = needs_typed_confirmation(request)
        self.setWindowTitle("Start flashing?")
        self.setModal(True)
        self.setMinimumWidth(560)
        root = QVBoxLayout(self)
        root.setSpacing(12)

        title = QLabel("Flash this Samsung phone?")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 14, 18, 14)
        summary = QLabel(describe_request(request, devices_text))
        summary.setTextFormat(Qt.TextFormat.RichText)
        summary.setWordWrap(True)
        summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card_layout.addWidget(summary)
        root.addWidget(card)

        notes = risk_notes(request)
        if notes:
            warn = QLabel("<br>".join("⚠ " + html.escape(note) for note in notes))
            warn.setTextFormat(Qt.TextFormat.RichText)
            warn.setWordWrap(True)
            warn.setStyleSheet(f"color: {Colors.WARNING}; font-weight: 600;")
            root.addWidget(warn)

        general = QLabel(
            "Do not unplug the cable or switch the phone off while flashing, and use a charged battery. "
            "Only flash firmware made for this exact model and region: the wrong firmware, or one with an older "
            "bootloader than the phone has, can be refused or leave the phone unbootable."
        )
        general.setWordWrap(True)
        general.setObjectName("Muted")
        root.addWidget(general)

        self._ack = M3Checkbox("I checked the files and the phone and I want to flash it")
        self._ack.toggled.connect(self._update)
        root.addWidget(self._ack)

        self._input: QLineEdit | None = None
        if self._typed:
            prompt = QLabel(f"This flash is destructive. Type {FLASH_CONFIRM_WORD} to confirm.")
            prompt.setStyleSheet(f"color: {Colors.ERROR}; font-weight: 700;")
            root.addWidget(prompt)
            self._input = QLineEdit()
            self._input.setPlaceholderText(f"Type {FLASH_CONFIRM_WORD}")
            self._input.textChanged.connect(self._update)
            root.addWidget(self._input)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = M3Button("Cancel", "outlined", height=48)
        cancel.clicked.connect(self.reject)
        self._start = M3Button("Start flashing", "filled", icon="flash", height=48)
        self._start.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self._start)
        root.addLayout(buttons)
        self._update()

    def _update(self, *_args) -> None:
        typed_ok = self._input is None or self._input.text().strip() == FLASH_CONFIRM_WORD
        self._start.setEnabled(self._ack.isChecked() and typed_ok)
