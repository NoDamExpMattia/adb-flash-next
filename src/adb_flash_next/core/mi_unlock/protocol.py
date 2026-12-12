"""Xiaomi unlock-server protocol: sign + encrypt a request, send it, decrypt the answer.

Adapted from MiUnlockTool 1.7.5 (Apache-2.0), miunlock/utils.py. Changes: the request has a timeout,
the caller's dictionary is not modified, the HTTP call can be replaced in tests, and there is no
console output.
"""
from __future__ import annotations

import binascii
import hashlib
import hmac
import json
from base64 import b64decode, b64encode
from typing import Any, Callable, Mapping

import pyaes
import requests

ZONES = ("Singapore", "China", "Russia", "India", "Europe")
ZONE_DOMAINS = {
    "Singapore": "https://unlock.update.intl.miui.com",
    "China": "https://unlock.update.miui.com",
    "India": "https://in-unlock.update.intl.miui.com",
    "Russia": "https://ru-unlock.update.intl.miui.com",
    "Europe": "https://eu-unlock.update.intl.miui.com",
}

CLIENT_SID = "miui_unlocktool_client"
USER_AGENT = "XiaomiPCSuite"
REQUEST_TIMEOUT = 30.0
_IV = b"0102030405060708"
_HMAC_KEY = b"2tBeoEyJTunmWUGq7bQH2Abn0k2NhhurOaqBfyxCuLVgn4AVj7swcawe53uDUno"

Poster = Callable[..., Any]


def domain_for_zone(zone: str) -> str:
    try:
        return ZONE_DOMAINS[zone]
    except KeyError:
        raise ValueError(f"Unknown server zone: {zone!r}") from None


def _pad(data: bytes) -> bytes:
    pad_len = 16 - len(data) % 16
    return data + bytes([pad_len]) * pad_len


def aes_cbc_encrypt(plaintext: bytes, key: bytes, iv: bytes) -> bytes:
    mode = pyaes.AESModeOfOperationCBC(key, iv=iv)
    return b"".join(mode.encrypt(plaintext[i:i + 16]) for i in range(0, len(plaintext), 16))


def aes_cbc_decrypt(ciphertext: bytes, key: bytes, iv: bytes) -> bytes:
    mode = pyaes.AESModeOfOperationCBC(key, iv=iv)
    return b"".join(mode.decrypt(ciphertext[i:i + 16]) for i in range(0, len(ciphertext), 16))


def build_request(path: str, params: Mapping[str, Any], ssecurity: str) -> dict[str, str]:
    """The signed, encrypted query parameters for POST `path`."""
    raw = dict(params)
    raw["sid"] = CLIENT_SID
    if "data" in raw:
        raw["data"] = b64encode(json.dumps(raw["data"]).encode()).decode()
    key = b64decode(ssecurity)
    order = sorted(raw)

    sign_text = f"POST\n{path}\n" + "&".join(f"{k}={raw[k]}" for k in order)
    sign_hex = binascii.hexlify(hmac.new(_HMAC_KEY, sign_text.encode(), hashlib.sha1).digest())
    sign = b64encode(aes_cbc_encrypt(_pad(sign_hex), key, _IV)).decode()

    encrypted = {k: b64encode(aes_cbc_encrypt(_pad(raw[k].encode()), key, _IV)).decode() for k in order}
    parts = [f"{k}={encrypted[k]}" for k in order] + [f"sign={sign}", ssecurity]
    signature = b64encode(hashlib.sha1(f"POST&{path}&{'&'.join(parts)}".encode()).digest()).decode()
    return {**encrypted, "sign": sign, "signature": signature}


def decode_response(text: str, ssecurity: str) -> dict[str, Any]:
    """Decrypt a server answer. Returns the JSON dictionary, or {"error": reason}."""
    if not text:
        return {"error": "empty response"}
    if len(text) % 4 != 0:
        return {"error": "invalid base64 response"}
    key = b64decode(ssecurity)
    try:
        decrypted = aes_cbc_decrypt(b64decode(text), key, _IV)
    except Exception:  # noqa: BLE001 - any decoding problem means "not a valid answer"
        return {"error": "decrypt failed"}
    if not decrypted:
        return {"error": "empty decrypted data"}
    if len(decrypted) % 16 != 0:
        return {"error": "decrypted data not aligned"}
    pad_len = decrypted[-1]
    if pad_len < 1 or pad_len > 16:
        return {"error": "invalid padding length"}
    if decrypted[-pad_len:] != bytes([pad_len]) * pad_len:
        return {"error": "invalid padding"}
    try:
        answer = json.loads(b64decode(decrypted[:-pad_len]).decode())
    except Exception:  # noqa: BLE001
        return {"error": "json parse failed"}
    if isinstance(answer, dict) and "code" in answer:
        return answer
    return {"error": answer}


def send(
    path: str,
    params: Mapping[str, Any],
    domain: str,
    ssecurity: str,
    cookies: Mapping[str, str],
    post: Poster = requests.post,
) -> dict[str, Any]:
    """POST one signed request. Returns the server's dictionary (has "code") or {"error": reason}."""
    try:
        query = build_request(path, params, ssecurity)
        response = post(
            f"{domain}{path}", params=query, cookies=dict(cookies),
            headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
    except requests.exceptions.RequestException:
        return {"error": "network request failed"}
    return decode_response(response.text, ssecurity)
