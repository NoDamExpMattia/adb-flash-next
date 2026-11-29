import unittest

from tests import _bootstrap  # noqa: F401
from adb_flash_next.core.mi_unlock.errors import explain_server_result as explain


class ErrorMessageTests(unittest.TestCase):
    def test_waiting_period_shows_the_hours(self):
        text = explain({"code": 20036, "descEN": "Please unlock 168 hours later"})
        self.assertIn("168 hours", text)
        self.assertIn("do not add the account", text.lower())

    def test_waiting_period_without_hours(self):
        self.assertIn("time shown by the server", explain({"code": 20036}))

    def test_not_bound_account_codes_explain_mi_unlock_status(self):
        for code in (20031, 30002):
            self.assertIn("Mi Unlock status", explain({"code": code}))

    def test_code_10013_has_two_different_causes(self):
        young = explain({"code": 10013, "descEN": "activated for less than 7 days"})
        other = explain({"code": 10013, "descEN": "device is not activated"})
        self.assertIn("7 days", young)
        self.assertNotEqual(young, other)
        self.assertIn("not activated", other)

    def test_codes_also_work_as_text_and_unknown_codes_are_shown(self):
        self.assertIn("one device per account", explain({"code": "10023"}))
        self.assertIn("code 99999", explain({"code": 99999, "descEN": "weird"}))
        self.assertIn("weird", explain({"code": 99999, "descEN": "weird"}))
        self.assertIn("unknown code", explain({}))

    def test_region_mismatch(self):
        self.assertIn("zone", explain({"code": 20045}))


if __name__ == "__main__":
    unittest.main()
