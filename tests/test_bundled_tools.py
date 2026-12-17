import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import _bootstrap  # noqa: F401
from adb_flash_next.core import bundled_tools as BT
from adb_flash_next.core import payload_extractor as P
from adb_flash_next.core.process_runner import child_environment


class NamingTests(unittest.TestCase):
    def test_file_names_follow_the_system(self):
        self.assertEqual(BT.executable_name("adb", "win32"), "adb.exe")
        self.assertEqual(BT.executable_name("adb", "linux"), "adb")
        self.assertEqual(BT.executable_name("adb", "linux2"), "adb")
        self.assertEqual(BT.executable_name("payload-dumper-go", "win32"), "payload-dumper-go.exe")

    def test_system_folders(self):
        self.assertEqual(BT.os_folder("win32"), "windows")
        self.assertEqual(BT.os_folder("linux"), "linux")
        self.assertEqual(BT.os_folder("darwin"), "macos")

    def test_dialog_filter_only_mentions_exe_on_windows(self):
        self.assertIn("*.exe", BT.program_file_filter("win32"))
        self.assertNotIn("*.exe", BT.program_file_filter("linux"))
        self.assertIn("All files", BT.program_file_filter("linux"))

    def test_search_order_is_own_system_first_then_plain_bin(self):
        roots = [Path("/r"), Path("/app")]
        self.assertEqual(
            BT.bin_directories("linux", roots),
            [Path("/r/bin/linux"), Path("/r/bin"), Path("/app/bin/linux"), Path("/app/bin")],
        )
        self.assertEqual(BT.bin_directories("win32", roots)[0], Path("/r/bin/windows"))
        self.assertEqual(BT.bin_directories("linux", [Path("/r"), Path("/r")]), [Path("/r/bin/linux"), Path("/r/bin")])


class LocateTests(unittest.TestCase):
    """One bin folder that holds the Windows AND the Linux program: each system must pick its own."""

    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.root = Path(self._t.name).resolve()
        (self.root / "bin" / "linux").mkdir(parents=True)
        (self.root / "bin" / "payload-dumper-go.exe").write_bytes(b"win")
        (self.root / "bin" / "linux" / "payload-dumper-go").write_bytes(b"lin")
        self.patches = [
            mock.patch.object(BT, "PROJECT_ROOT", self.root), mock.patch.object(BT, "APP_DIR", self.root / "app"),
            mock.patch.object(P, "APP_DIR", self.root / "app"), mock.patch.object(P.shutil, "which", return_value=None),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self._t.cleanup()

    def test_windows_takes_the_exe(self):
        with mock.patch.object(BT.sys, "platform", "win32"):
            self.assertEqual(P.locate_tool(), self.root / "bin" / "payload-dumper-go.exe")

    def test_linux_takes_the_linux_file_and_ignores_the_exe(self):
        with mock.patch.object(BT.sys, "platform", "linux"):
            self.assertEqual(P.locate_tool(), self.root / "bin" / "linux" / "payload-dumper-go")
        (self.root / "bin" / "linux" / "payload-dumper-go").unlink()
        with mock.patch.object(BT.sys, "platform", "linux"):
            self.assertIsNone(P.locate_tool(), "a Windows .exe is never used on Linux")

    def test_linux_also_accepts_the_file_directly_in_bin(self):
        (self.root / "bin" / "linux" / "payload-dumper-go").unlink()
        (self.root / "bin" / "payload-dumper-go").write_bytes(b"lin")
        with mock.patch.object(BT.sys, "platform", "linux"):
            self.assertEqual(P.locate_tool(), self.root / "bin" / "payload-dumper-go")

    @unittest.skipIf(sys.platform == "win32", "execute bits are a POSIX thing")
    def test_a_program_that_lost_its_execute_bit_gets_it_back(self):
        program = self.root / "bin" / "linux" / "payload-dumper-go"
        program.chmod(0o644)
        self.assertFalse(os.access(program, os.X_OK))
        with mock.patch.object(BT.sys, "platform", "linux"):
            found = P.locate_tool()
        self.assertEqual(found, program)
        self.assertTrue(program.stat().st_mode & stat.S_IXUSR)

    def test_a_saved_path_wins(self):
        custom = self.root / "mine"
        custom.write_bytes(b"x")
        with mock.patch.object(BT.sys, "platform", "linux"):
            self.assertEqual(P.locate_tool(str(custom)), custom)


class ChildEnvironmentTests(unittest.TestCase):
    env_for = staticmethod(child_environment)

    BUNDLE = {"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/tmp/_MEI123:/home/u/lib", "LD_LIBRARY_PATH_ORIG": "/home/u/lib"}

    def test_not_frozen_or_not_linux_changes_nothing(self):
        self.assertIsNone(self.env_for(self.BUNDLE, frozen=False, platform="linux"))
        self.assertIsNone(self.env_for(self.BUNDLE, frozen=True, platform="win32"))

    def test_frozen_linux_gets_the_original_library_path_back(self):
        env = self.env_for(self.BUNDLE, frozen=True, platform="linux")
        self.assertEqual(env["LD_LIBRARY_PATH"], "/home/u/lib")
        self.assertNotIn("LD_LIBRARY_PATH_ORIG", env)
        self.assertEqual(env["PATH"], "/usr/bin")
        self.assertEqual(self.BUNDLE["LD_LIBRARY_PATH"], "/tmp/_MEI123:/home/u/lib", "the input must not change")

    def test_without_an_original_the_variable_is_removed(self):
        env = self.env_for({"PATH": "/usr/bin", "LD_LIBRARY_PATH": "/tmp/_MEI123"}, frozen=True, platform="linux")
        self.assertNotIn("LD_LIBRARY_PATH", env)

    def test_an_empty_original_is_restored_as_empty(self):
        env = self.env_for({"LD_LIBRARY_PATH": "/tmp/_MEI1", "LD_LIBRARY_PATH_ORIG": ""}, frozen=True, platform="linux")
        self.assertEqual(env["LD_LIBRARY_PATH"], "")

    @unittest.skipIf(sys.platform == "win32", "uses /bin/sh")
    def test_run_command_still_works(self):
        from adb_flash_next.core.process_runner import run_command

        result = run_command(["/bin/sh", "-c", "echo hello"], timeout=10)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "hello"))


if __name__ == "__main__":
    unittest.main()
