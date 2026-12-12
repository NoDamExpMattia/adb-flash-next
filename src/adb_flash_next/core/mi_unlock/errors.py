"""Plain-language explanations for the codes Xiaomi's unlock server returns.

Codes and causes come from MiUnlockTool's "miunlock-codes-reference.md" (Apache-2.0).
"""
from __future__ import annotations

import re
from typing import Any, Mapping


class MiUnlockError(Exception):
    """Something stopped the unlock; the message is written for the end user."""


_BIND = (
    "Your Xiaomi account is not linked to this phone. On the phone: Settings > Additional settings > "
    "Developer options > Mi Unlock status > Agree > Add account and device. If you already did, "
    "go back and choose another server zone."
)

_MESSAGES: dict[int, str] = {
    10000: "The server rejected the request (invalid device token or product). Restart the process.",
    10005: "The server rejected the request (invalid nonce). Restart the process.",
    10023: "This account cannot unlock another device. Xiaomi allows one device per account per year: "
           "use another account or wait.",
    20030: "This account already requested an unlock token this month. Try again on the 1st of next month.",
    20031: _BIND,
    20033: "Xiaomi's server restricted this account because of suspicious activity. Try enabling "
           "'Find device' on the phone. If that does not help, use another account.",
    20035: "Xiaomi's server says the unlock client is too old. This app's built-in client version needs "
           "an update: check for a newer version of the app.",
    20038: "The phone is locked by a Xiaomi account through 'Find device'. Sign in at i.mi.com/mobile/find "
           "with that account, select the phone and turn off 'Locate device'.",
    20039: "The device token is incomplete, so the server refused it. No confirmed fix exists. "
           "Reboot to Fastboot and try again.",
    20041: "This Xiaomi account has no phone number linked. Add one to the account and try again.",
    30002: _BIND,
}


def _hours(text: str) -> str | None:
    match = re.search(r"(\d+)\s*(?:hour|hours|h)\b", text, re.IGNORECASE)
    return match.group(1) if match else None


def explain_server_result(result: Mapping[str, Any]) -> str:
    """One readable message for a non-zero server answer (never raises)."""
    code = result.get("code")
    description = str(result.get("descEN") or result.get("description") or "").strip()
    if isinstance(code, str) and code.isdigit():
        code = int(code)

    if code == 10013:
        low = description.lower()
        if "7 days" in low or "less than 7" in low or "too short" in low:
            return (
                "The device has not been active long enough (Xiaomi requires about 7 days). "
                "Keep the SIM active, wait for the time shown by the server, then try again."
                + (f" Server message: {description}" if description else "")
            )
        return (
            "The server says the device is not activated. Disable custom DNS, put the SIM in the other "
            "slot, turn 'Find device' off and on, and re-add the account in Developer options. "
            "If it persists, wait about 24 hours or contact Xiaomi."
        )
    if code == 20036:
        hours = _hours(description)
        wait = f"about {hours} hours" if hours else "the time shown by the server"
        return (
            f"Xiaomi's mandatory waiting period is not over: wait {wait}, then run this again. "
            "Do NOT add the account on the phone again, or the wait restarts from zero. If the number "
            "of hours never goes down or resets to 144, the account is suspended: use another account."
        )
    if code == 20045:
        return (
            "Account region and server zone do not match. Go back and choose the zone that matches where "
            "the phone was sold (a Chinese phone needs a Chinese account and the China zone), or use an "
            "account from the phone's region."
        )
    if isinstance(code, int) and code in _MESSAGES:
        return _MESSAGES[code]
    shown = f"code {code}" if code is not None else "an unknown code"
    return f"The server refused the request ({shown})" + (f": {description}" if description else ".")
