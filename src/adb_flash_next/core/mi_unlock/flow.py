"""The unlock sequence, split in two so the user can confirm in between.

  prepare()  asks Xiaomi's server about the device (no change on the phone):
             nonce -> `fastboot getvar product` -> "does unlocking erase data?"
  execute()  needs the user's final confirmation: `fastboot oem get_token` -> server signs it
             ("encryptData") -> `fastboot stage` -> `fastboot oem unlock`.

Adapted from MiUnlockTool 1.7.5 (Apache-2.0), miunlock/unlock.py and commands.py. Every Fastboot
command goes through this application's runner with an explicit serial (-s), the temporary file
lives in the system temp folder and is always removed, and a command that already started is
never interrupted.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import string
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from adb_flash_next.core.mi_unlock.account import ServiceCredentials
from adb_flash_next.core.mi_unlock.errors import MiUnlockError, explain_server_result
from adb_flash_next.core.mi_unlock.protocol import send
from adb_flash_next.core.process_runner import CommandResult

Log = Callable[[str, str], None]
SendFn = Callable[..., dict]

TIMEOUT_GET_TOKEN = 30.0
TIMEOUT_STAGE = 120.0
TIMEOUT_OEM_UNLOCK = 180.0

# Value sent to Xiaomi as the "client version" (copied from MiUnlockTool; Xiaomi may require a newer
# one some day, which the server reports as code 20035).
CLIENT_VERSION = "7.6.727.43"

_PRODUCT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")
_TOKEN_PATTERN = re.compile(r"^[\x21-\x7e]{16,8192}$")  # printable ASCII, no spaces


class FastbootLike(Protocol):
    def getvar(self, serial: str, name: str, cancel_event: threading.Event | None = None) -> tuple[str | None, CommandResult]: ...

    def run_device_command(
        self, serial: str, *args: str, timeout: float, cancel_event: threading.Event | None = None
    ) -> CommandResult: ...


@dataclass(frozen=True)
class UnlockPreparation:
    product: str
    wipes_data: bool
    notice: str


def parse_token_output(text: str) -> str | None:
    """Collect the `token: ...` value(s) from Fastboot output; several parts are joined in order."""
    parts = [line.split("token:", 1)[1].strip() for line in text.splitlines() if "token:" in line]
    joined = "".join(part for part in parts if part)
    return joined or None


def _random_text(length: int = 16) -> str:
    return "".join(secrets.choice(string.ascii_lowercase) for _ in range(length))


def _checked(answer: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return the server answer if it succeeded, otherwise raise a readable MiUnlockError."""
    if "error" in answer:
        raise MiUnlockError(
            f"Xiaomi's server could not be reached or its answer could not be read ({answer['error']}). "
            "Check your internet connection. If it keeps happening, sign out and sign in again."
        )
    if answer.get("code") != 0:
        raise MiUnlockError(explain_server_result(answer))
    return answer


def _fresh_nonce(creds: ServiceCredentials, domain: str, send_fn: SendFn) -> str:
    # A nonce can be used only once, so every signed request needs its own.
    answer = _checked(send_fn("/api/v2/nonce", {"r": _random_text()}, domain, creds.ssecurity, creds.cookies))
    nonce = answer.get("nonce")
    if not isinstance(nonce, str) or not nonce:
        raise MiUnlockError("Xiaomi's server did not return a nonce. Try again.")
    return nonce


def prepare(
    creds: ServiceCredentials,
    domain: str,
    fastboot: FastbootLike,
    serial: str,
    log: Log,
    send_fn: SendFn = send,
) -> UnlockPreparation:
    log("INFO", "Asking Xiaomi's server for a session...")
    nonce = _fresh_nonce(creds, domain, send_fn)

    log("INFO", f"fastboot -s {serial} getvar product")
    product, result = fastboot.getvar(serial, "product")
    if not product:
        raise MiUnlockError(
            "Could not read the device codename. Make sure the phone is in Fastboot mode (the bootloader "
            f"screen, not fastbootd). Details: {result.failure_reason()}"
        )
    if not _PRODUCT_PATTERN.match(product):
        raise MiUnlockError("The device reported a codename in an unexpected format. Nothing was sent.")
    log("INFO", f"Device codename: {product}")

    log("INFO", "Asking Xiaomi whether unlocking will erase user data...")
    answer = _checked(send_fn(
        "/api/v2/unlock/device/clear",
        {"appId": "1", "data": {"product": product}, "nonce": nonce},
        domain, creds.ssecurity, creds.cookies,
    ))
    # Only an explicit 0 means "keeps data". Anything else is treated as "erases data" (the safe side).
    wipes = answer.get("cleanOrNot") != 0
    return UnlockPreparation(product=product, wipes_data=wipes, notice=str(answer.get("notice") or ""))


def read_device_token(fastboot: FastbootLike, serial: str, log: Log) -> str:
    log("INFO", f"fastboot -s {serial} oem get_token")
    result = fastboot.run_device_command(serial, "oem", "get_token", timeout=TIMEOUT_GET_TOKEN)
    token = parse_token_output("\n".join(part for part in (result.stderr, result.stdout) if part))
    if not token:
        log("INFO", f"fastboot -s {serial} getvar token")
        result = fastboot.run_device_command(serial, "getvar", "token", timeout=TIMEOUT_GET_TOKEN)
        token = parse_token_output("\n".join(part for part in (result.stderr, result.stdout) if part))
    if not token or not _TOKEN_PATTERN.match(token):
        raise MiUnlockError(
            "The device did not return an unlock token. Check that it is in Fastboot mode and that the USB "
            f"cable and driver work. Details: {result.failure_reason()}"
        )
    return token


def execute(
    creds: ServiceCredentials,
    prep: UnlockPreparation,
    domain: str,
    fastboot: FastbootLike,
    serial: str,
    log: Log,
    cancel: threading.Event,
    send_fn: SendFn = send,
    temp_dir: Path | None = None,
) -> str:
    """Run the unlock. Returns a success message, or raises MiUnlockError."""
    token = read_device_token(fastboot, serial, log)

    log("INFO", "Asking Xiaomi's server to sign the device token...")
    nonce = _fresh_nonce(creds, domain, send_fn)
    data = {
        "clientId": "2",
        "clientVersion": CLIENT_VERSION,
        "deviceInfo": {"boardVersion": "", "deviceName": "", "product": prep.product, "socId": ""},
        "deviceToken": token,
        "language": "en",
        "operate": "unlock",
        "pcId": hashlib.md5(creds.device_id.encode()).hexdigest(),
        "region": "",
        "uid": creds.user_id,
    }
    answer = _checked(send_fn(
        "/api/v3/ahaUnlock", {"appId": "1", "data": data, "nonce": nonce}, domain, creds.ssecurity, creds.cookies,
    ))
    try:
        signed = bytes.fromhex(str(answer["encryptData"]))
    except (KeyError, ValueError):
        raise MiUnlockError("Xiaomi's server did not return a valid unlock signature. Try again.") from None

    if cancel.is_set():
        raise MiUnlockError("Cancelled before anything was written to the phone.")

    handle, name = tempfile.mkstemp(prefix="mi_encryptdata_", dir=str(temp_dir) if temp_dir else None)
    path = Path(name)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(signed)
        # From here on nothing is interrupted: a half-finished unlock is worse than a finished one.
        log("INFO", f"fastboot -s {serial} stage {path.name}")
        staged = fastboot.run_device_command(serial, "stage", str(path), timeout=TIMEOUT_STAGE)
        if not staged.ok:
            raise MiUnlockError(f"Sending the signature to the phone failed: {staged.failure_reason()}")
        log("INFO", f"fastboot -s {serial} oem unlock")
        unlocked = fastboot.run_device_command(serial, "oem", "unlock", timeout=TIMEOUT_OEM_UNLOCK)
        if not unlocked.ok:
            raise MiUnlockError(f"The phone did not accept the unlock command: {unlocked.failure_reason()}")
    finally:
        try:
            path.unlink()
        except OSError:
            pass

    return (
        "The unlock command was accepted. The phone may restart by itself"
        + (" and erase all data" if prep.wipes_data else "")
        + ". Afterwards check Settings > Additional settings > Developer options > Mi Unlock status, "
        "or run 'fastboot getvar unlocked' once back in Fastboot."
    )
