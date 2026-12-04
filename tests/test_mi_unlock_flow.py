import threading
import unittest
from pathlib import Path

from tests import _bootstrap  # noqa: F401
from tests import _aes_stub

if not _aes_stub.AVAILABLE:
    raise unittest.SkipTest("pyaes is not installed")

from adb_flash_next.core.mi_unlock import flow  # noqa: E402
from adb_flash_next.core.mi_unlock.account import ServiceCredentials  # noqa: E402
from adb_flash_next.core.mi_unlock.errors import MiUnlockError  # noqa: E402
from adb_flash_next.core.process_runner import CommandResult  # noqa: E402

CREDS = ServiceCredentials(cookies={"userId": "42"}, ssecurity="c2VjdXJpdHk=", device_id="dev", user_id="42")
TOKEN = "ABCDEFGH12345678abcdefgh"


def result(stdout="", stderr="", code=0):
    return CommandResult(("fastboot",), code, stdout, stderr)


class FakeFastboot:
    def __init__(self, product="sweet", token_out=None, stage_ok=True, unlock_ok=True):
        self.product = product
        self.token_out = token_out if token_out is not None else (result(stderr=f"(bootloader) token: {TOKEN}\nOKAY"),)
        self.stage_ok, self.unlock_ok = stage_ok, unlock_ok
        self.calls = []
        self.staged_files = []

    def getvar(self, serial, name, cancel_event=None):
        self.calls.append((serial, "getvar", name))
        return self.product, result()

    def run_device_command(self, serial, *args, timeout, cancel_event=None):
        self.calls.append((serial, *args))
        if args[:2] == ("oem", "get_token"):
            return self.token_out[0]
        if args[:2] == ("getvar", "token"):
            return self.token_out[-1]
        if args[0] == "stage":
            path = Path(args[1])
            self.staged_files.append((path, path.read_bytes()))
            return result(code=0 if self.stage_ok else 1, stderr="" if self.stage_ok else "FAILED (remote: stage)")
        if args[:2] == ("oem", "unlock"):
            return result(code=0 if self.unlock_ok else 1, stderr="" if self.unlock_ok else "FAILED (remote: nope)")
        raise AssertionError(args)


class FakeServer:
    def __init__(self, clean=1, aha=None):
        self.clean = clean
        self.aha = aha if aha is not None else {"code": 0, "encryptData": "0a0b0c"}
        self.requests = []
        self._n = 0

    def __call__(self, path, params, domain, ssecurity, cookies):
        self.requests.append((path, params, domain))
        if path == "/api/v2/nonce":
            self._n += 1
            return {"code": 0, "nonce": f"nonce{self._n}"}
        if path == "/api/v2/unlock/device/clear":
            reply = {"code": 0, "notice": "careful"}
            if self.clean is not None:
                reply["cleanOrNot"] = self.clean
            return reply
        if path == "/api/v3/ahaUnlock":
            return self.aha
        raise AssertionError(path)


LOGS = []


def log(level, message):
    LOGS.append((level, message))


class ParseTokenTests(unittest.TestCase):
    def test_single_and_multi_part_tokens(self):
        self.assertEqual(flow.parse_token_output("(bootloader) token: abc\nOKAY"), "abc")
        self.assertEqual(flow.parse_token_output("(bootloader) token: abc\n(bootloader) token: def"), "abcdef")
        self.assertIsNone(flow.parse_token_output("FAILED (remote: unknown command)"))
        self.assertIsNone(flow.parse_token_output("(bootloader) tokenversion: 2"))


class PrepareTests(unittest.TestCase):
    def test_prepare_reads_the_product_and_asks_the_server(self):
        fastboot, server = FakeFastboot(), FakeServer(clean=1)
        prep = flow.prepare(CREDS, "https://d", fastboot, "SER1", log, send_fn=server)
        self.assertEqual((prep.product, prep.wipes_data, prep.notice), ("sweet", True, "careful"))
        self.assertEqual(fastboot.calls, [("SER1", "getvar", "product")])
        clear = server.requests[1]
        self.assertEqual(clear[0], "/api/v2/unlock/device/clear")
        self.assertEqual(clear[1]["data"], {"product": "sweet"})
        self.assertEqual(clear[1]["nonce"], "nonce1")

    def test_only_an_explicit_zero_means_data_is_kept(self):
        for clean, expected in ((0, False), (1, True), (None, True), (2, True)):
            prep = flow.prepare(CREDS, "d", FakeFastboot(), "S", log, send_fn=FakeServer(clean=clean))
            self.assertEqual(prep.wipes_data, expected, clean)

    def test_missing_or_odd_product_stops_before_asking_the_server_about_it(self):
        server = FakeServer()
        with self.assertRaises(MiUnlockError):
            flow.prepare(CREDS, "d", FakeFastboot(product=None), "S", log, send_fn=server)
        with self.assertRaises(MiUnlockError):
            flow.prepare(CREDS, "d", FakeFastboot(product="a b;rm"), "S", log, send_fn=server)
        self.assertFalse(any(r[0].endswith("/clear") for r in server.requests))

    def test_server_error_is_explained(self):
        def server(path, *args):
            if path.endswith("/nonce"):
                return {"code": 0, "nonce": "n"}
            return {"code": 20031, "descEN": "x"}

        with self.assertRaises(MiUnlockError) as ctx:
            flow.prepare(CREDS, "d", FakeFastboot(), "S", log, send_fn=server)
        self.assertIn("Mi Unlock status", str(ctx.exception))

    def test_network_error_is_explained(self):
        with self.assertRaises(MiUnlockError) as ctx:
            flow.prepare(CREDS, "d", FakeFastboot(), "S", log, send_fn=lambda *a: {"error": "network request failed"})
        self.assertIn("internet", str(ctx.exception))


class ExecuteTests(unittest.TestCase):
    PREP = flow.UnlockPreparation("sweet", True, "")

    def run_execute(self, fastboot=None, server=None, cancel=None):
        fastboot = fastboot or FakeFastboot()
        server = server or FakeServer()
        message = flow.execute(CREDS, self.PREP, "https://d", fastboot, "SER1", log, cancel or threading.Event(), send_fn=server)
        return message, fastboot, server

    def test_happy_path_runs_the_commands_in_order_with_the_serial(self):
        message, fastboot, server = self.run_execute()
        self.assertEqual([c[:3] for c in fastboot.calls], [
            ("SER1", "oem", "get_token"), ("SER1", "stage", fastboot.calls[1][2]), ("SER1", "oem", "unlock"),
        ])
        self.assertTrue(all(call[0] == "SER1" for call in fastboot.calls))
        self.assertIn("accepted", message)
        self.assertIn("erase all data", message)

    def test_the_server_gets_the_token_a_fresh_nonce_and_the_device_info(self):
        _message, _fastboot, server = self.run_execute()
        paths = [r[0] for r in server.requests]
        self.assertEqual(paths, ["/api/v2/nonce", "/api/v3/ahaUnlock"])
        _path, params, _domain = server.requests[1]
        self.assertEqual(params["nonce"], "nonce1")
        data = params["data"]
        self.assertEqual((data["deviceToken"], data["uid"], data["operate"]), (TOKEN, "42", "unlock"))
        self.assertEqual(data["deviceInfo"]["product"], "sweet")
        import hashlib
        self.assertEqual(data["pcId"], hashlib.md5(b"dev").hexdigest())

    def test_the_signature_is_staged_as_raw_bytes_and_the_temp_file_is_removed(self):
        _message, fastboot, _server = self.run_execute()
        path, content = fastboot.staged_files[0]
        self.assertEqual(content, bytes.fromhex("0a0b0c"))
        self.assertFalse(path.exists())

    def test_no_token_means_nothing_is_sent_to_the_server(self):
        server = FakeServer()
        fastboot = FakeFastboot(token_out=(result(stderr="FAILED (remote: unknown)"),))
        with self.assertRaises(MiUnlockError):
            self.run_execute(fastboot, server)
        self.assertEqual(server.requests, [])
        self.assertIn(("SER1", "getvar", "token"), fastboot.calls)

    def test_getvar_token_is_the_fallback(self):
        fastboot = FakeFastboot(token_out=(result(stderr="FAILED"), result(stderr=f"token: {TOKEN}")))
        self.run_execute(fastboot)
        self.assertIn(("SER1", "getvar", "token"), fastboot.calls)

    def test_server_refusal_stops_before_touching_the_phone(self):
        server = FakeServer(aha={"code": 20036, "descEN": "Please unlock 72 hours later"})
        fastboot = FakeFastboot()
        with self.assertRaises(MiUnlockError) as ctx:
            self.run_execute(fastboot, server)
        self.assertIn("72 hours", str(ctx.exception))
        self.assertEqual([c[1] for c in fastboot.calls], ["oem"])  # only get_token

    def test_cancel_before_staging_writes_nothing(self):
        cancel = threading.Event()
        cancel.set()
        fastboot = FakeFastboot()
        with self.assertRaises(MiUnlockError):
            self.run_execute(fastboot, cancel=cancel)
        self.assertEqual(fastboot.staged_files, [])

    def test_stage_failure_removes_the_file_and_does_not_unlock(self):
        fastboot = FakeFastboot(stage_ok=False)
        with self.assertRaises(MiUnlockError):
            self.run_execute(fastboot)
        self.assertFalse(fastboot.staged_files[0][0].exists())
        self.assertNotIn("unlock", [c[2] for c in fastboot.calls if len(c) > 2 and c[1] == "oem"])

    def test_unlock_command_failure_is_reported(self):
        with self.assertRaises(MiUnlockError) as ctx:
            self.run_execute(FakeFastboot(unlock_ok=False))
        self.assertIn("did not accept", str(ctx.exception))

    def test_invalid_signature_from_the_server(self):
        with self.assertRaises(MiUnlockError):
            self.run_execute(server=FakeServer(aha={"code": 0, "encryptData": "zz"}))

    def test_message_does_not_claim_a_wipe_when_data_is_kept(self):
        prep = flow.UnlockPreparation("mido", False, "")
        message = flow.execute(CREDS, prep, "d", FakeFastboot(), "S", log, threading.Event(), send_fn=FakeServer())
        self.assertNotIn("erase", message)


if __name__ == "__main__":
    unittest.main()
