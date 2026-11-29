import json
import unittest
from base64 import b64decode, b64encode

from tests import _bootstrap  # noqa: F401
from tests import _aes_stub

if not _aes_stub.AVAILABLE:
    raise unittest.SkipTest("pyaes is not installed")

import requests  # noqa: E402

from adb_flash_next.core.mi_unlock import protocol  # noqa: E402

SSECURITY = b64encode(bytes(range(16))).decode()


def server_answer(payload: dict) -> str:
    """What Xiaomi's server sends back: base64(AES(pad(base64(json))))."""
    inner = b64encode(json.dumps(payload).encode())
    return b64encode(protocol.aes_cbc_encrypt(protocol._pad(inner), b64decode(SSECURITY), protocol._IV)).decode()


class FakeResponse:
    def __init__(self, text, fail=False):
        self.text = text
        self._fail = fail

    def raise_for_status(self):
        if self._fail:
            raise requests.exceptions.HTTPError("boom")


class ProtocolTests(unittest.TestCase):
    def test_answer_round_trip(self):
        answer = {"code": 0, "nonce": "abc", "text": "héllo"}
        self.assertEqual(protocol.decode_response(server_answer(answer), SSECURITY), answer)

    def test_bad_answers_become_errors_not_exceptions(self):
        for text in ("", "abc", "A" * 8, b64encode(b"x" * 16).decode()):
            self.assertIn("error", protocol.decode_response(text, SSECURITY), text)

    def test_answer_without_code_is_an_error(self):
        result = protocol.decode_response(server_answer({"hello": 1}), SSECURITY)
        self.assertEqual(result, {"error": {"hello": 1}})

    def test_request_contains_sorted_encrypted_params_and_a_valid_sign(self):
        params = {"appId": "1", "nonce": "n0nce", "data": {"product": "sweet"}}
        before = json.dumps(params, sort_keys=True)
        query = protocol.build_request("/api/v3/ahaUnlock", params, SSECURITY)
        self.assertEqual(json.dumps(params, sort_keys=True), before, "the caller's dict must not change")
        self.assertEqual(set(query), {"appId", "data", "nonce", "sid", "sign", "signature"})
        key = b64decode(SSECURITY)

        def plain(name):
            raw = protocol.aes_cbc_decrypt(b64decode(query[name]), key, protocol._IV)
            return raw[:-raw[-1]]

        self.assertEqual(plain("sid"), protocol.CLIENT_SID.encode())
        self.assertEqual(json.loads(b64decode(plain("data"))), {"product": "sweet"})
        import binascii, hashlib, hmac
        text = "POST\n/api/v3/ahaUnlock\n" + "&".join(
            f"{k}={v}" for k, v in sorted({"appId": "1", "nonce": "n0nce", "sid": protocol.CLIENT_SID,
                                            "data": b64encode(json.dumps({"product": "sweet"}).encode()).decode()}.items()))
        expected = binascii.hexlify(hmac.new(protocol._HMAC_KEY, text.encode(), hashlib.sha1).digest())
        self.assertEqual(plain("sign"), expected)

    def test_send_returns_the_decoded_answer(self):
        seen = {}

        def post(url, params, cookies, headers, timeout):
            seen.update(url=url, cookies=cookies, headers=headers, timeout=timeout)
            return FakeResponse(server_answer({"code": 0, "nonce": "N"}))

        result = protocol.send("/api/v2/nonce", {"r": "abc"}, "https://x", SSECURITY, {"userId": "1"}, post=post)
        self.assertEqual(result, {"code": 0, "nonce": "N"})
        self.assertEqual(seen["url"], "https://x/api/v2/nonce")
        self.assertEqual(seen["headers"], {"User-Agent": "XiaomiPCSuite"})
        self.assertGreater(seen["timeout"], 0)

    def test_network_failure_is_reported(self):
        def post(*args, **kwargs):
            raise requests.exceptions.ConnectionError("down")

        self.assertEqual(protocol.send("/p", {}, "https://x", SSECURITY, {}, post=post), {"error": "network request failed"})
        self.assertEqual(
            protocol.send("/p", {}, "https://x", SSECURITY, {}, post=lambda *a, **k: FakeResponse("", fail=True)),
            {"error": "network request failed"},
        )

    def test_zones_and_domains(self):
        self.assertEqual(set(protocol.ZONES), set(protocol.ZONE_DOMAINS))
        self.assertEqual(protocol.domain_for_zone("Europe"), "https://eu-unlock.update.intl.miui.com")
        with self.assertRaises(ValueError):
            protocol.domain_for_zone("Mars")


if __name__ == "__main__":
    unittest.main()
