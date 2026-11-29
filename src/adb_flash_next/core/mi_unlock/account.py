"""Xiaomi account: sign-in in the user's browser (or by QR code), saved session, region and server zone.

Adapted from migate 1.1.11 (MIT, https://github.com/offici5l/migate). Only the browser and QR sign-in
are supported on purpose: the user types the password on Xiaomi's own page, so this application never
sees it. There is no terminal I/O, and the long wait for the sign-in can be cancelled.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlparse

import requests

from adb_flash_next.core.mi_unlock.errors import MiUnlockError
from adb_flash_next.core.mi_unlock.protocol import ZONES

UNLOCK_SID = "unlockApi"
SERVICELOGIN_URL = "https://account.xiaomi.com/pass/serviceLogin"
LONGPOLLING_URL = "https://account.xiaomi.com/longPolling/loginUrl"
REGION_URL = "https://account.xiaomi.com/pass/user/login/region"
CONFIGURATION_URL = "https://api.account.xiaomi.com/pass/configuration"

_PREFIX_LENGTH = len("&&&START&&&")  # Xiaomi's JSON answers start with this marker
_REQUIRED_COOKIES = ("deviceId", "passToken", "userId")
_HTTP_TIMEOUT = 30.0

EUROPE_REGIONS = frozenset({
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "EL", "HU", "IS", "IE", "IT", "LV",
    "LI", "LT", "LU", "MT", "NL", "NO", "PL", "PT", "RO", "SK", "SI", "ES", "SE", "UK",
})


_ALLOWED_LOGIN_HOSTS = ("xiaomi.com", "mi.com")


def is_safe_login_url(url: str) -> bool:
    """Only an https address on a Xiaomi domain may be opened, whatever the server sent."""
    try:
        parts = urlparse(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == d or host.endswith("." + d) for d in _ALLOWED_LOGIN_HOSTS)


class LoginCancelled(MiUnlockError):
    """The user closed the sign-in before it finished."""


class SessionExpired(MiUnlockError):
    """The saved Xiaomi sign-in is no longer accepted."""


class RequestTimeout(MiUnlockError):
    """A request to Xiaomi took too long."""


class XiaomiHttp:
    """Small wrapper over a requests session that turns every failure into a MiUnlockError."""

    def __init__(self, session: Any | None = None) -> None:
        self.session = session or requests.Session()
        self.session.headers.update({
            "User-Agent": "offici5l/migate",
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json;charset=UTF-8",
            "Accept-Language": "en-US,en;q=0.9",
        })

    def request(self, method: str, url: str, timeout: float = _HTTP_TIMEOUT, **kwargs: Any) -> Any:
        try:
            response = self.session.request(method, url, timeout=timeout, **kwargs)
            response.raise_for_status()
            return response
        except requests.exceptions.Timeout:
            raise RequestTimeout("The request to Xiaomi timed out.") from None
        except requests.exceptions.HTTPError as exc:
            status = getattr(exc.response, "status_code", None)
            if status == 403:
                raise MiUnlockError("Xiaomi refused the request (access denied).") from None
            raise MiUnlockError(f"Xiaomi's server returned an error (HTTP {status}).") from None
        except requests.exceptions.ConnectionError:
            raise MiUnlockError("Could not reach Xiaomi. Check your internet connection.") from None
        except requests.exceptions.RequestException as exc:
            raise MiUnlockError(f"The request to Xiaomi failed: {exc}") from None

    def get(self, url: str, **kwargs: Any) -> Any:
        return self.request("GET", url, **kwargs)

    @staticmethod
    def parse(response: Any) -> dict[str, Any]:
        """Xiaomi's JSON answers start with an 11-character marker."""
        try:
            data = json.loads(response.text[_PREFIX_LENGTH:])
        except (ValueError, TypeError):
            raise MiUnlockError("Xiaomi sent an answer this app does not understand.") from None
        if not isinstance(data, dict):
            raise MiUnlockError("Xiaomi sent an answer this app does not understand.")
        return data


# ------------------------------------------------------------------- saved session
class SessionStore:
    """The saved sign-in (three cookie values) in one small JSON file in the app's data folder."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> dict[str, str] | None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict):
            return None
        if not all(isinstance(data.get(key), str) and data[key] for key in _REQUIRED_COOKIES):
            return None
        return {key: data[key] for key in _REQUIRED_COOKIES}

    def user_id(self) -> str | None:
        session = self.load()
        return session["userId"] if session else None

    def save(self, token: dict[str, str]) -> bool:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps({key: token[key] for key in _REQUIRED_COOKIES}), encoding="utf-8")
            try:
                os.chmod(tmp, 0o600)  # best effort; meaningful on Linux/macOS
            except OSError:
                pass
            os.replace(tmp, self._path)
            return True
        except (OSError, KeyError):
            return False

    def clear(self) -> None:
        try:
            self._path.unlink()
        except OSError:
            pass


# ------------------------------------------------------------------------ sign-in
@dataclass(frozen=True)
class LoginLink:
    url: str  # the page the user opens (or scans) to sign in
    poll_url: str
    timeout: float
    qr_hint: str = ""


def start_login(http: XiaomiHttp) -> dict[str, Any]:
    """First step: ask Xiaomi for the parameters of a sign-in for the unlock service."""
    auth: dict[str, Any] = {"sid": UNLOCK_SID, "checkSafeAddress": True, "_json": True}
    data = http.parse(http.get(SERVICELOGIN_URL, params=auth))
    for key in ("serviceParam", "qs", "callback", "_sign"):
        if key not in data:
            raise MiUnlockError("Xiaomi's sign-in answer was incomplete. Try again in a moment.")
        auth[key] = data[key]
    return auth


def request_login_link(http: XiaomiHttp, auth: dict[str, Any]) -> LoginLink:
    params = {**auth, "_json": False}
    data = http.parse(http.get(LONGPOLLING_URL, params=params))
    try:
        return LoginLink(
            url=str(data["loginUrl"]),
            poll_url=str(data["lp"]),
            timeout=float(data.get("timeout") or 120),
            qr_hint=str(data.get("qrTips") or ""),
        )
    except (KeyError, TypeError, ValueError):
        raise MiUnlockError("Xiaomi did not provide a sign-in link. Try again in a moment.") from None


def _run_interruptible(func: Callable[[], Any], cancel: threading.Event, poll: float = 0.2) -> Any:
    """Run a blocking call in a helper thread so a cancel request is noticed within `poll` seconds."""
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["value"] = func()
        except BaseException as exc:  # noqa: BLE001 - handed back to the caller below
            box["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    while thread.is_alive():
        thread.join(poll)
        if cancel.is_set() and thread.is_alive():
            raise LoginCancelled("Sign-in cancelled.")
    if "error" in box:
        raise box["error"]
    return box.get("value")


def wait_for_login(http: XiaomiHttp, link: LoginLink, cancel: threading.Event) -> dict[str, str]:
    """Wait until the user finishes signing in; returns the three values to save."""
    try:
        _run_interruptible(lambda: http.get(link.poll_url, timeout=link.timeout), cancel)
    except RequestTimeout:
        raise MiUnlockError("The Xiaomi sign-in page was not completed in time. Start the sign-in again.") from None
    cookies = http.session.cookies.get_dict()
    missing = [key for key in _REQUIRED_COOKIES if not cookies.get(key)]
    if missing:
        raise MiUnlockError(
            "The sign-in did not finish (Xiaomi returned no account data). Try again and complete every "
            "step on the Xiaomi page."
        )
    token = {key: str(cookies[key]) for key in _REQUIRED_COOKIES}
    http.session.cookies.clear()
    return token


# ------------------------------------------------------------- unlock service access
@dataclass(frozen=True)
class ServiceCredentials:
    """What the unlock server needs. Secrets are kept out of repr() so they never reach a log."""

    cookies: dict[str, str] = field(repr=False)
    ssecurity: str = field(repr=False)
    device_id: str = field(repr=False)
    user_id: str = ""


def fetch_service(http: XiaomiHttp, pass_token: dict[str, str]) -> ServiceCredentials:
    """Turn the saved sign-in into credentials for the unlock server."""
    params = {"sid": UNLOCK_SID, "checkSafeAddress": True, "_json": True}
    try:
        for key, value in pass_token.items():
            http.session.cookies.set(key, value)
        data = http.parse(http.get(SERVICELOGIN_URL, params=params))
        nonce = data.get("nonce")
        ssecurity = data.get("ssecurity")
        location = data.get("location")
        if not nonce or not ssecurity or not location:
            raise SessionExpired("Your saved Xiaomi sign-in is no longer valid. Sign in again.")
        client_sign = quote(base64.b64encode(hashlib.sha1(f"nonce={nonce}&{ssecurity}".encode()).digest()))
        response = http.get(f"{location}&clientSign={client_sign}")
        service_cookies = response.cookies.get_dict()
    finally:
        http.session.cookies.clear()
    return ServiceCredentials(
        cookies=dict(service_cookies),
        ssecurity=str(ssecurity),
        device_id=str(pass_token["deviceId"]),
        user_id=str(service_cookies.get("userId") or pass_token["userId"]),
    )


def zone_for_region(region: str) -> str:
    """Map an account region code to a server zone (same rules as MiUnlockTool)."""
    code = region.strip().upper()
    if code == "CN":
        return "China"
    if code == "IN":
        return "India"
    if code == "RU":
        return "Russia"
    if code in EUROPE_REGIONS:
        return "Europe"
    return "Singapore"


def fetch_region(http: XiaomiHttp, pass_token: dict[str, str]) -> str | None:
    try:
        for key, value in pass_token.items():
            http.session.cookies.set(key, value)
        data = http.parse(http.get(REGION_URL))
    except MiUnlockError:
        return None
    finally:
        http.session.cookies.clear()
    region = (data.get("data") or {}).get("region") if isinstance(data.get("data"), dict) else None
    return str(region) if region else None


def zone_for_user_id(http: XiaomiHttp, user_id: str) -> str | None:
    try:
        number = int(user_id)
        response = http.get(CONFIGURATION_URL, params={"keys": "idc"})
        idc = json.loads(response.text)["data"]["idc"]
    except (MiUnlockError, ValueError, KeyError, TypeError):
        return None
    for name, info in idc.items():
        try:
            ranges = [(info["userId.min"], info["userId.max"])]
            ranges += [(ext["userId.min"], ext["userId.max"]) for ext in info.get("extend.idRange", [])]
        except (KeyError, TypeError):
            continue
        if any(low <= number <= high for low, high in ranges):
            return name if name in ZONES else None
    return None


def detect_zone(http: XiaomiHttp, pass_token: dict[str, str]) -> tuple[str | None, str | None]:
    """(server zone or None if unknown, account region or None)."""
    region = fetch_region(http, pass_token)
    if region:
        return zone_for_region(region), region
    return zone_for_user_id(http, pass_token["userId"]), None
