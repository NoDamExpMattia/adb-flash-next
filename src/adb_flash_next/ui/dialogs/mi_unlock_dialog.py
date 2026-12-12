"""Guided Xiaomi bootloader unlock: warning -> Xiaomi account -> server zone -> final confirmation -> result.

Nothing is written to the phone before the last page, and only after an explicit confirmation.
The Xiaomi password is typed on Xiaomi's own page in the browser; this window never sees it.
"""
from __future__ import annotations

import html
from typing import Callable

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from adb_flash_next.core.fastboot_client import FastbootClient
from adb_flash_next.core.mi_unlock import flow
from adb_flash_next.core.mi_unlock.account import (
    ServiceCredentials,
    SessionStore,
    XiaomiHttp,
    detect_zone,
    fetch_service,
    is_safe_login_url,
    request_login_link,
    start_login,
    wait_for_login,
)
from adb_flash_next.core.mi_unlock.errors import MiUnlockError
from adb_flash_next.core.mi_unlock.protocol import ZONES, domain_for_zone
from adb_flash_next.core.models import DeviceInfo
from adb_flash_next.ui.m3.button import M3Button
from adb_flash_next.ui.theme import Colors
from adb_flash_next.ui.widgets.checkbox import M3Checkbox
from adb_flash_next.workers.mi_unlock_worker import MiUnlockWorker

UNLOCK_CONFIRM_WORD = "UNLOCK"

PAGE_WARNING, PAGE_ACCOUNT, PAGE_SERVER, PAGE_CONFIRM, PAGE_RESULT = range(5)


def qr_pixmap(text: str, scale: int = 6, border: int = 3) -> QPixmap | None:
    """A QR code for `text`, or None when the optional 'qrcode' package is missing."""
    try:
        import qrcode
    except ImportError:
        return None
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, border=0)
    qr.add_data(text)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    size = (len(matrix) + 2 * border) * scale
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("black"))
    for y, row in enumerate(matrix):
        for x, cell in enumerate(row):
            if cell:
                painter.drawRect((x + border) * scale, (y + border) * scale, scale, scale)
    painter.end()
    return QPixmap.fromImage(image)


def _card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(8)
    if title:
        header = QLabel(title)
        header.setObjectName("CardTitle")
        header.setWordWrap(True)
        layout.addWidget(header)
    return card, layout


def _rich(text: str, color: str | None = None) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if color:
        label.setStyleSheet(f"color: {color};")
    return label


def _bullets(lines: list[str]) -> str:
    return "<br>".join(f"•&nbsp;&nbsp;{html.escape(line)}" for line in lines)


class MiUnlockDialog(QDialog):
    def __init__(
        self,
        store: SessionStore,
        fastboot: FastbootClient,
        device: DeviceInfo,
        log: Callable[[str, str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._store = store
        self._fastboot = fastboot
        self._device = device
        self._log_out = log
        self._worker: MiUnlockWorker | None = None
        self._creds: ServiceCredentials | None = None
        self._prep: flow.UnlockPreparation | None = None
        self._unlocking = False
        self._busy = False  # a worker step is running (set by us, so it never depends on thread timing)
        self._detected_zone: str | None = None

        self.setWindowTitle("Unlock bootloader (Xiaomi)")
        self.resize(780, 720)
        outer = QVBoxLayout(self)
        self._stack = QStackedWidget()
        outer.addWidget(self._stack, 1)
        for build in (self._build_warning, self._build_account, self._build_server, self._build_confirm, self._build_result):
            self._stack.addWidget(build())

        self._log_view = QTextEdit()
        self._log_view.setObjectName("LogView")
        self._log_view.setReadOnly(True)
        self._log_view.setFixedHeight(110)
        self._log_view.viewport().setAutoFillBackground(False)
        outer.addWidget(self._log_view)
        self._go(PAGE_WARNING)

    # ----------------------------------------------------------------- page builders
    def _scrolling_page(self, title: str) -> tuple[QWidget, QVBoxLayout, QHBoxLayout]:
        """(page, content layout, footer layout)."""
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)
        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setSpacing(12)
        heading = QLabel(title)
        heading.setObjectName("PageTitle")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        footer = QHBoxLayout()
        outer.addLayout(footer)
        return page, layout, footer

    def _build_warning(self) -> QWidget:
        page, layout, footer = self._scrolling_page("Unlock bootloader (Xiaomi)")
        card, box = _card("Read this first")
        box.addWidget(_rich(_bullets([
            "Unlocking the bootloader erases ALL data on the phone, voids the warranty and removes security "
            "protections. Back up everything first.",
            "This is Xiaomi's official process. It does not skip Xiaomi's waiting period, which can last "
            "days, and Xiaomi limits how many devices one account can unlock. The server tells you when "
            "you must wait.",
            "On HyperOS you may also need permission from the Xiaomi Community first.",
            "Only for Xiaomi, Redmi and POCO phones.",
        ]), Colors.WARNING))
        layout.addWidget(card)

        card, box = _card("Before you start, on the phone")
        box.addWidget(_rich(_bullets([
            "Tap Build number 7 times to enable Developer options.",
            "Open Settings > Additional settings > Developer options > Mi Unlock status.",
            "Tap 'Add account and device' with the same Xiaomi account you will sign in with here.",
            "Do not add the account again later: it can restart the waiting period.",
        ])))
        layout.addWidget(card)

        card, box = _card("Your privacy")
        box.addWidget(_rich(
            "You sign in on Xiaomi's own page in your browser, so this app never sees your password. "
            "It keeps only the session Xiaomi gives back, on this PC, until you sign out in Settings."
        ))
        layout.addWidget(card)

        who = f"{html.escape(self._device.product_text())} ({html.escape(self._device.serial)})"
        layout.addWidget(_rich(f"<b>Selected device:</b> {who}"))
        self._warn_ack = M3Checkbox("I understand that all data will be erased and I have a backup")
        self._warn_ack.toggled.connect(self._update_warning_button)
        layout.addWidget(self._warn_ack)
        layout.addStretch()

        cancel = M3Button("Cancel", "outlined", height=48)
        cancel.clicked.connect(self.reject)
        self._warn_next = M3Button("Continue", "filled", height=48)
        self._warn_next.clicked.connect(lambda: self._go(PAGE_ACCOUNT))
        footer.addStretch()
        footer.addWidget(cancel)
        footer.addWidget(self._warn_next)
        self._update_warning_button()
        return page

    def _build_account(self) -> QWidget:
        page, layout, footer = self._scrolling_page("Xiaomi account")
        card, box = _card()
        self._account_status = _rich("")
        box.addWidget(self._account_status)
        self._qr_label = QLabel()
        self._qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._qr_label.hide()
        box.addWidget(self._qr_label)
        self._link_label = _rich("")
        self._link_label.hide()
        box.addWidget(self._link_label)
        layout.addWidget(card)
        layout.addStretch()

        self._acc_back = M3Button("Back", "outlined", height=48)
        self._acc_back.clicked.connect(lambda: self._go(PAGE_WARNING))
        self._acc_cancel_login = M3Button("Cancel sign-in", "outlined", height=48)
        self._acc_cancel_login.clicked.connect(self._cancel_worker)
        self._acc_qr = M3Button("Sign in with QR code", "tonal", height=48)
        self._acc_qr.clicked.connect(lambda: self._start_login(qr=True))
        self._acc_browser = M3Button("Sign in with browser", "filled", icon="open", height=48)
        self._acc_browser.clicked.connect(lambda: self._start_login(qr=False))
        self._acc_other = M3Button("Use another account", "text", height=48)
        self._acc_other.clicked.connect(self._sign_out)
        self._acc_next = M3Button("Continue", "filled", height=48)
        self._acc_next.clicked.connect(self._start_service)
        footer.addWidget(self._acc_back)
        footer.addWidget(self._acc_other)
        footer.addStretch()
        for button in (self._acc_cancel_login, self._acc_qr, self._acc_browser, self._acc_next):
            footer.addWidget(button)
        return page

    def _build_server(self) -> QWidget:
        page, layout, footer = self._scrolling_page("Xiaomi server")
        card, box = _card()
        self._server_status = _rich("")
        box.addWidget(self._server_status)
        self._zone_row = QWidget()
        row = QVBoxLayout(self._zone_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(_rich(
            "Server zone. It is chosen from your account's region; change it only if Xiaomi reports a region "
            "mismatch (a Chinese phone needs the China zone)."
        ))
        self._zone_box = QComboBox()
        self._zone_box.addItems(ZONES)
        self._zone_box.currentIndexChanged.connect(self._update_server_button)
        row.addWidget(self._zone_box)
        self._zone_row.hide()
        box.addWidget(self._zone_row)
        layout.addWidget(card)
        layout.addStretch()

        self._srv_back = M3Button("Back", "outlined", height=48)
        self._srv_back.clicked.connect(lambda: self._go(PAGE_ACCOUNT))
        self._srv_next = M3Button("Check the device", "filled", height=48)
        self._srv_next.clicked.connect(self._start_prepare)
        footer.addWidget(self._srv_back)
        footer.addStretch()
        footer.addWidget(self._srv_next)
        return page

    def _build_confirm(self) -> QWidget:
        page, layout, footer = self._scrolling_page("Final confirmation")
        card, box = _card()
        self._confirm_summary = _rich("")
        box.addWidget(self._confirm_summary)
        layout.addWidget(card)

        card, box = _card("Commands that will run on the phone")
        self._confirm_commands = QTextEdit()
        self._confirm_commands.setObjectName("LogView")
        self._confirm_commands.setReadOnly(True)
        self._confirm_commands.viewport().setAutoFillBackground(False)
        self._confirm_commands.setFixedHeight(96)
        box.addWidget(self._confirm_commands)
        box.addWidget(_rich(
            "The unlock signature is requested from Xiaomi right before these commands, because it stops "
            "working if the phone restarts. Keep the phone and the cable still until it finishes."
        ))
        layout.addWidget(card)

        self._confirm_ack = M3Checkbox("I have checked the device and I want to unlock its bootloader")
        self._confirm_ack.toggled.connect(self._update_confirm_button)
        layout.addWidget(self._confirm_ack)
        self._confirm_warning = QLabel(f"Type {UNLOCK_CONFIRM_WORD} to confirm that all data will be erased.")
        self._confirm_warning.setWordWrap(True)
        self._confirm_warning.setStyleSheet(f"color: {Colors.ERROR}; font-weight: 700;")
        layout.addWidget(self._confirm_warning)
        self._confirm_input = QLineEdit()
        self._confirm_input.setPlaceholderText(f"Type {UNLOCK_CONFIRM_WORD}")
        self._confirm_input.textChanged.connect(self._update_confirm_button)
        layout.addWidget(self._confirm_input)
        layout.addStretch()

        self._conf_back = M3Button("Back", "outlined", height=48)
        self._conf_back.clicked.connect(lambda: self._go(PAGE_SERVER))
        self._conf_start = M3Button("Unlock bootloader", "filled", icon="lock", height=48)
        self._conf_start.clicked.connect(self._start_execute)
        footer.addWidget(self._conf_back)
        footer.addStretch()
        footer.addWidget(self._conf_start)
        return page

    def _build_result(self) -> QWidget:
        page, layout, footer = self._scrolling_page("Result")
        card, box = _card()
        self._result_text = _rich("")
        box.addWidget(self._result_text)
        layout.addWidget(card)
        layout.addStretch()
        copy_button = M3Button("Copy log", "tonal", height=48)
        copy_button.clicked.connect(lambda: QApplication.clipboard().setText(self._log_view.toPlainText()))
        self._result_retry = M3Button("Start again", "outlined", height=48)
        self._result_retry.clicked.connect(lambda: self._go(PAGE_ACCOUNT))
        close = M3Button("Close", "filled", height=48)
        close.clicked.connect(self.accept)
        footer.addWidget(copy_button)
        footer.addStretch()
        footer.addWidget(self._result_retry)
        footer.addWidget(close)
        return page

    # ------------------------------------------------------------------ navigation
    def _go(self, page: int) -> None:
        self._stack.setCurrentIndex(page)
        if page == PAGE_ACCOUNT:
            self._refresh_account()
        elif page == PAGE_SERVER:
            self._update_server_button()
        elif page == PAGE_CONFIRM:
            self._update_confirm_button()

    def _update_warning_button(self, *_args) -> None:
        self._warn_next.setEnabled(self._warn_ack.isChecked())

    # --------------------------------------------------------------------- account
    def _refresh_account(self, message: str = "", error: bool = False) -> None:
        user_id = self._store.user_id()
        self._qr_label.hide()
        self._link_label.hide()
        busy = self._busy
        if message:
            color = Colors.ERROR if error else Colors.TEXT
            self._account_status.setText(f'<span style="color:{color}">{html.escape(message)}</span>')
        elif user_id:
            self._account_status.setText(f"Signed in as Xiaomi ID <b>{html.escape(user_id)}</b>.")
        else:
            self._account_status.setText(
                "Sign in with the same Xiaomi account you added in 'Mi Unlock status' on the phone. "
                "You will sign in on Xiaomi's page, not here."
            )
        signed_in = bool(user_id)
        self._acc_back.setVisible(not busy)
        self._acc_cancel_login.setVisible(busy)
        self._acc_browser.setVisible(not busy and not signed_in)
        self._acc_qr.setVisible(not busy and not signed_in)
        self._acc_other.setVisible(not busy and signed_in)
        self._acc_next.setVisible(not busy and signed_in)

    def _start_login(self, qr: bool) -> None:
        store = self._store

        def job(log, cancel, progress):
            http = XiaomiHttp()
            link = request_login_link(http, start_login(http))
            if not is_safe_login_url(link.url):
                raise MiUnlockError("Xiaomi sent an unexpected sign-in address, so it was not opened.")
            progress(link)
            token = wait_for_login(http, link, cancel)
            if not store.save(token):
                raise MiUnlockError("Signed in, but the session could not be saved on this PC.")
            return token["userId"]

        def on_link(link) -> None:
            self._account_status.setText("Waiting for you to finish signing in on Xiaomi's page...")
            self._link_label.setText(f"If nothing opened, copy this address into your browser:<br>{html.escape(link.url)}")
            self._link_label.show()
            if qr:
                pixmap = qr_pixmap(link.url)
                if pixmap is not None:
                    self._qr_label.setPixmap(pixmap)
                    self._qr_label.show()
                    self._account_status.setText(
                        (link.qr_hint or "Scan the code with the Mi Home or Xiaomi app.") + " Waiting for the sign-in..."
                    )
                else:
                    self._account_status.setText("QR codes are not available in this build. Use the browser sign-in.")
            else:
                QDesktopServices.openUrl(QUrl(link.url))

        self._busy = True  # so the page shows the Cancel button while we wait
        self._refresh_account("Contacting Xiaomi...")
        self._run("login", job, self._on_login_done, on_progress=on_link)

    def _on_login_done(self, user_id: object) -> None:
        self._log("SUCCESS", f"Signed in to Xiaomi (ID {user_id}).")
        self._refresh_account()
        self._start_service()

    def _sign_out(self) -> None:
        self._store.clear()
        self._creds = None
        self._log("INFO", "Signed out of the saved Xiaomi session.")
        self._refresh_account()

    # ---------------------------------------------------------------------- server
    def _start_service(self) -> None:
        token = self._store.load()
        if token is None:
            self._go(PAGE_ACCOUNT)
            return

        def job(log, cancel, progress):
            http = XiaomiHttp()
            log("INFO", "Getting access to Xiaomi's unlock service...")
            creds = fetch_service(http, token)
            log("INFO", "Looking up the account's region...")
            zone, region = detect_zone(http, token)
            return creds, zone, region

        self._go(PAGE_SERVER)
        self._zone_row.hide()
        self._server_status.setText("Connecting to Xiaomi...")
        self._run("service", job, self._on_service_ready)

    def _on_service_ready(self, result: object) -> None:
        creds, zone, region = result  # type: ignore[misc]
        self._creds = creds
        self._detected_zone = zone
        if zone:
            index = self._zone_box.findText(zone)
            self._zone_box.setCurrentIndex(index)
            where = f"Account region: {html.escape(region)}. " if region else ""
            self._server_status.setText(f"{where}Suggested server zone: <b>{html.escape(zone)}</b>.")
        else:
            self._zone_box.setCurrentIndex(-1)
            self._server_status.setText("The server zone could not be detected. Choose it below.")
        self._zone_row.show()
        self._update_server_button()

    def _update_server_button(self, *_args) -> None:
        busy = self._busy
        self._srv_next.setEnabled(not busy and self._creds is not None and self._zone_box.currentIndex() >= 0)
        self._srv_back.setEnabled(not busy)

    def _start_prepare(self) -> None:
        creds, serial = self._creds, self._device.serial
        zone = self._zone_box.currentText()
        if creds is None or not zone:
            return
        domain, fastboot = domain_for_zone(zone), self._fastboot

        def job(log, cancel, progress):
            return flow.prepare(creds, domain, fastboot, serial, log)

        self._server_status.setText("Checking the device with Xiaomi's server...")
        self._run("prepare", job, self._on_prepared)

    def _on_prepared(self, prep: object) -> None:
        assert isinstance(prep, flow.UnlockPreparation)
        self._prep = prep
        serial = self._device.serial
        zone = self._zone_box.currentText()
        if prep.wipes_data:
            wipe = f'<span style="color:{Colors.ERROR}"><b>Xiaomi says unlocking this device WILL erase all user data.</b></span>'
        else:
            wipe = f'<span style="color:{Colors.SUCCESS}"><b>Xiaomi says unlocking this device will not erase user data.</b></span>'
        notice = f"<br>Xiaomi's notice: {html.escape(prep.notice)}" if prep.notice else ""
        self._confirm_summary.setText(
            f"<b>Device codename:</b> {html.escape(prep.product)}<br>"
            f"<b>Serial:</b> {html.escape(serial)}<br>"
            f"<b>Xiaomi account:</b> {html.escape(self._store.user_id() or '?')}<br>"
            f"<b>Server zone:</b> {html.escape(zone)}<br>{wipe}{notice}"
        )
        self._confirm_commands.setPlainText("\n".join([
            f"fastboot -s {serial} oem get_token",
            f"fastboot -s {serial} stage <signature file from Xiaomi>",
            f"fastboot -s {serial} oem unlock",
        ]))
        self._confirm_ack.setChecked(False)
        self._confirm_input.clear()
        self._confirm_warning.setVisible(prep.wipes_data)
        self._confirm_input.setVisible(prep.wipes_data)
        self._go(PAGE_CONFIRM)

    # --------------------------------------------------------------------- unlock
    def _update_confirm_button(self, *_args) -> None:
        wipes = self._prep.wipes_data if self._prep else True
        word_ok = (not wipes) or self._confirm_input.text().strip() == UNLOCK_CONFIRM_WORD
        busy = self._unlocking
        self._conf_start.setEnabled(self._prep is not None and self._confirm_ack.isChecked() and word_ok and not busy)
        self._conf_back.setEnabled(not busy)

    def _start_execute(self) -> None:
        creds, prep, serial = self._creds, self._prep, self._device.serial
        if creds is None or prep is None:
            return
        domain, fastboot = domain_for_zone(self._zone_box.currentText()), self._fastboot

        def job(log, cancel, progress):
            return flow.execute(creds, prep, domain, fastboot, serial, log, cancel)

        self._unlocking = True
        self._update_confirm_button()
        self._run("execute", job, self._on_unlocked)

    def _on_unlocked(self, message: object) -> None:
        self._unlocking = False
        self._log("SUCCESS", str(message))
        self._show_result(True, str(message))

    def _show_result(self, success: bool, message: str) -> None:
        color, glyph = (Colors.SUCCESS, "✔") if success else (Colors.ERROR, "✖")
        self._result_text.setText(f'<span style="color:{color}"><b>{glyph} {html.escape(message)}</b></span>')
        self._result_retry.setVisible(not success)
        self._go(PAGE_RESULT)

    # ----------------------------------------------------------------- worker glue
    def _run(self, phase: str, job, on_success, on_progress=None) -> None:
        worker = MiUnlockWorker(job, self)
        worker.log_message.connect(self._log)
        if on_progress is not None:
            worker.progress.connect(on_progress)
        worker.succeeded.connect(lambda result: self._complete(on_success, result))
        worker.failed.connect(lambda message, p=phase: self._on_failed(p, message))
        worker.expired.connect(self._on_expired)
        worker.cancelled.connect(self._on_cancelled)
        self._worker = worker
        self._busy = True
        worker.start()

    def _complete(self, handler, result) -> None:
        self._busy = False
        handler(result)

    def _on_failed(self, phase: str, message: str) -> None:
        self._log("ERROR", message)
        self._busy = False
        self._unlocking = False
        if phase == "login":
            self._refresh_account(message, error=True)
        elif phase in ("service", "prepare"):
            self._creds = self._creds if phase == "prepare" else None
            self._server_status.setText(f'<span style="color:{Colors.ERROR}">{html.escape(message)}</span>')
            self._update_server_button()
        else:
            self._show_result(False, message)

    def _on_expired(self, message: str) -> None:
        self._busy = False
        self._store.clear()
        self._creds = None
        self._log("WARNING", message)
        self._go(PAGE_ACCOUNT)
        self._refresh_account(message, error=True)

    def _on_cancelled(self) -> None:
        self._busy = False
        self._log("INFO", "Sign-in cancelled.")
        self._refresh_account()

    def _cancel_worker(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()

    def _log(self, level: str, message: str) -> None:
        self._log_view.append(f"[{level}] {message}")
        self._log_out(level, f"Mi Unlock: {message}")

    # ----------------------------------------------------------------------- close
    def reject(self) -> None:  # noqa: D401 (Qt override)
        if self._unlocking:
            self._log("WARNING", "The unlock is running and cannot be stopped. Wait for it to finish.")
            return
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            worker.wait(4000)
        super().reject()

    def was_successful(self) -> bool:
        return self._stack.currentIndex() == PAGE_RESULT and self._result_retry.isHidden()
