import unittest

from tests import _bootstrap  # noqa: F401
from adb_flash_next.core.models import ConnectionMode as M
from adb_flash_next.core.models import DeviceInfo, Transport
from adb_flash_next.core.utilities import ACTIONS, XIAOMI_UNLOCK, xiaomi_unlock_readiness


def device(**kw):
    base = dict(serial="ABC123", transport=Transport.FASTBOOT, mode=M.FASTBOOT, product="sweet")
    base.update(kw)
    return DeviceInfo(**base)


class XiaomiReadinessTests(unittest.TestCase):
    def test_it_is_a_guided_process_not_one_of_the_single_commands(self):
        self.assertNotIn(XIAOMI_UNLOCK.key, ACTIONS)

    def test_ready_in_the_bootloader(self):
        self.assertTrue(xiaomi_unlock_readiness(device())[0])
        self.assertTrue(xiaomi_unlock_readiness(device(bootloader_unlocked="no", is_userspace=False))[0])

    def test_blocked_without_a_device_or_outside_fastboot(self):
        self.assertFalse(xiaomi_unlock_readiness(None)[0])
        self.assertFalse(xiaomi_unlock_readiness(DeviceInfo(serial="A", transport=Transport.ADB, mode=M.ANDROID))[0])

    def test_blocked_in_fastbootd(self):
        ready, text, hint = xiaomi_unlock_readiness(device(is_userspace=True))
        self.assertFalse(ready)
        self.assertIn("fastbootd", text)
        self.assertIn("bootloader", hint)

    def test_blocked_when_already_unlocked(self):
        for value in ("yes", "YES", " yes "):
            ready, text, _hint = xiaomi_unlock_readiness(device(bootloader_unlocked=value))
            self.assertFalse(ready, value)
            self.assertIn("already unlocked", text)

    def test_blocked_for_excluded_manufacturers(self):
        self.assertFalse(xiaomi_unlock_readiness(device(manufacturer="samsung"))[0])


if __name__ == "__main__":
    unittest.main()
