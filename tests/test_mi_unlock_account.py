import json
import tempfile
import threading
import unittest
from pathlib import Path

from tests import _bootstrap  # noqa: F401
from tests import _aes_stub

if not _aes_stub.AVAILABLE:
    raise unittest.SkipTest("pyaes is not installed")

from adb_flash_next.core.mi_unlock import account as acc  # noqa: E402
from adb_flash_next.core.mi_unlock.errors import MiUnlockError  # noqa: E402

PREFIX = "&&&START&&&"


class FakeCookies(dict):
    def get_dict(self):
        return dict(self)

    def set(self, key, value):
        self[key] = value


class FakeResponse:
    def __init__(self, payload=None, text=None, cookies=None):
        self.text = text if text is not None else PREFIX + json.dumps(payload)
        self.cookies = FakeCookies(cookies or {})

    def raise_for_status(self):
        pass


class FakeSession:
    def __init__(self, routes):
        self.routes = routes  # url prefix -> callable(kwargs) -> FakeResponse
        self.headers = {}
        self.cookies = FakeCookies()
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        for prefix, handler in self.routes.items():
            if url.startswith(prefix):
                return handler(kwargs)
        raise AssertionError(f"unexpected request: {url}")


def http_for(routes):
    return acc.XiaomiHttp(FakeSession(routes))


class SessionStoreTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.store = acc.SessionStore(Path(self._t.name) / "sub" / "mi_session.json")

    def tearDown(self):
        self._t.cleanup()

    def test_round_trip_and_clear(self):
        self.assertIsNone(self.store.load())
        token = {"deviceId": "d", "passToken": "p", "userId": "42", "extra": "ignored"}
        self.assertTrue(self.store.save(token))
        self.assertEqual(self.store.load(), {"deviceId": "d", "passToken": "p", "userId": "42"})
        self.assertEqual(self.store.user_id(), "42")
        self.store.clear()
        self.assertIsNone(self.store.load())
        self.store.clear()  # clearing twice is fine

    def test_damaged_or_incomplete_files_are_ignored(self):
        self.store.path.parent.mkdir(parents=True)
        for text in ("not json", "[]", json.dumps({"deviceId": "d"}), json.dumps({"deviceId": "", "passToken": "p", "userId": "1"})):
            self.store.path.write_text(text)
            self.assertIsNone(self.store.load(), text)


class LoginUrlTests(unittest.TestCase):
    def test_only_https_xiaomi_addresses_are_opened(self):
        for url in ("https://account.xiaomi.com/pass/x?a=b", "https://xiaomi.com/", "https://id.mi.com/login"):
            self.assertTrue(acc.is_safe_login_url(url), url)
        for url in ("http://account.xiaomi.com/", "https://evil.com/xiaomi.com", "https://xiaomi.com.evil.com/",
                    "https://notxiaomi.com/", "file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", "", "https://"):
            self.assertFalse(acc.is_safe_login_url(url), url)


class RegionTests(unittest.TestCase):
    def test_zone_for_region_follows_miunlocktool(self):
        self.assertEqual(acc.zone_for_region("CN"), "China")
        self.assertEqual(acc.zone_for_region("in"), "India")
        self.assertEqual(acc.zone_for_region("RU"), "Russia")
        for code in ("IT", "DE", "UK", "EL"):
            self.assertEqual(acc.zone_for_region(code), "Europe")
        self.assertEqual(acc.zone_for_region("US"), "Singapore")

    def test_detect_zone_uses_the_region_first(self):
        http = http_for({acc.REGION_URL: lambda kw: FakeResponse({"code": 0, "data": {"region": "IT"}})})
        self.assertEqual(acc.detect_zone(http, {"userId": "5", "deviceId": "d", "passToken": "p"}), ("Europe", "IT"))
        self.assertEqual(http.session.cookies, {}, "cookies must not stay in the shared session")

    def test_detect_zone_falls_back_to_the_user_id(self):
        idc = {"data": {"idc": {
            "Singapore": {"userId.min": 1, "userId.max": 100},
            "Europe": {"userId.min": 500, "userId.max": 600, "extend.idRange": [{"userId.min": 900, "userId.max": 999}]},
        }}}
        http = http_for({
            acc.REGION_URL: lambda kw: FakeResponse(text=PREFIX + "{bad"),
            acc.CONFIGURATION_URL: lambda kw: FakeResponse(text=json.dumps(idc)),
        })
        self.assertEqual(acc.detect_zone(http, {"userId": "950"}), ("Europe", None))
        self.assertEqual(acc.detect_zone(http, {"userId": "5000"}), (None, None))


class LoginTests(unittest.TestCase):
    def test_start_login_collects_the_service_parameters(self):
        reply = {"serviceParam": "sp", "qs": "q", "callback": "cb", "_sign": "sg"}
        http = http_for({acc.SERVICELOGIN_URL: lambda kw: FakeResponse(reply)})
        auth = acc.start_login(http)
        self.assertEqual((auth["sid"], auth["serviceParam"], auth["_sign"]), ("unlockApi", "sp", "sg"))

    def test_start_login_with_a_partial_answer_is_a_clear_error(self):
        http = http_for({acc.SERVICELOGIN_URL: lambda kw: FakeResponse({"serviceParam": "sp"})})
        with self.assertRaises(MiUnlockError):
            acc.start_login(http)

    def test_login_link(self):
        reply = {"loginUrl": "https://login", "lp": "https://poll", "timeout": 90, "qrTips": "Scan"}
        http = http_for({acc.LONGPOLLING_URL: lambda kw: FakeResponse(reply)})
        link = acc.request_login_link(http, {"sid": "unlockApi", "_json": True})
        self.assertEqual((link.url, link.poll_url, link.timeout, link.qr_hint), ("https://login", "https://poll", 90.0, "Scan"))
        self.assertIs(http.session.calls[0][2]["params"]["_json"], False)

    def test_wait_for_login_returns_the_three_values(self):
        def poll(kw):
            http.session.cookies.update({"deviceId": "d", "passToken": "p", "userId": "7", "other": "x"})
            return FakeResponse({})

        http = http_for({"https://poll": poll})
        link = acc.LoginLink("https://login", "https://poll", 5.0)
        token = acc.wait_for_login(http, link, threading.Event())
        self.assertEqual(token, {"deviceId": "d", "passToken": "p", "userId": "7"})
        self.assertEqual(http.session.cookies, {})

    def test_wait_for_login_without_cookies_fails_clearly(self):
        http = http_for({"https://poll": lambda kw: FakeResponse({})})
        with self.assertRaises(MiUnlockError):
            acc.wait_for_login(http, acc.LoginLink("u", "https://poll", 5.0), threading.Event())

    def test_wait_for_login_can_be_cancelled(self):
        release = threading.Event()

        def poll(kw):
            release.wait(5)
            return FakeResponse({})

        http = http_for({"https://poll": poll})
        cancel = threading.Event()
        threading.Timer(0.3, cancel.set).start()
        try:
            with self.assertRaises(acc.LoginCancelled):
                acc.wait_for_login(http, acc.LoginLink("u", "https://poll", 5.0), cancel)
        finally:
            release.set()


class ServiceTests(unittest.TestCase):
    TOKEN = {"deviceId": "dev", "passToken": "pt", "userId": "42"}

    def test_fetch_service(self):
        login = {"nonce": "n1", "ssecurity": "sec", "location": "https://loc?a=b"}
        http = http_for({
            acc.SERVICELOGIN_URL: lambda kw: FakeResponse(login),
            "https://loc": lambda kw: FakeResponse({}, cookies={"serviceToken": "st", "userId": "42"}),
        })
        creds = acc.fetch_service(http, self.TOKEN)
        self.assertEqual((creds.ssecurity, creds.device_id, creds.user_id), ("sec", "dev", "42"))
        self.assertEqual(creds.cookies["serviceToken"], "st")
        self.assertIn("&clientSign=", http.session.calls[-1][1])
        self.assertEqual(http.session.cookies, {})
        self.assertNotIn("sec", repr(creds))
        self.assertNotIn("st", repr(creds).replace("ssecurity", ""))

    def test_expired_session_is_reported_as_such(self):
        http = http_for({acc.SERVICELOGIN_URL: lambda kw: FakeResponse({"code": 70016})})
        with self.assertRaises(acc.SessionExpired):
            acc.fetch_service(http, self.TOKEN)
        self.assertEqual(http.session.cookies, {})


if __name__ == "__main__":
    unittest.main()
