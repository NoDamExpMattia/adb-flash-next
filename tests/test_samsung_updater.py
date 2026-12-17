import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import _bootstrap  # noqa: F401
from adb_flash_next.core import bundled_tools as BT
from adb_flash_next.core import samsung_updater as S
from adb_flash_next.core.process_runner import CommandResult


def result(stdout="", stderr="", code=0, **kw):
    return CommandResult(("x",), code, stdout, stderr, **kw)


class TempFiles(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.dir = Path(self._t.name).resolve()
        self.tool = self.dir / S.tool_name()
        self.tool.write_bytes(b"x")

    def tearDown(self):
        self._t.cleanup()

    def file(self, name):
        path = self.dir / name
        path.write_bytes(b"data")
        return path


class LocateToolTests(TempFiles):
    def locate(self, configured=None):
        with mock.patch.object(BT, "PROJECT_ROOT", self.dir / "root"), mock.patch.object(BT, "APP_DIR", self.dir / "app"), \
                mock.patch.object(S, "APP_DIR", self.dir / "app"), mock.patch.object(S.shutil, "which", return_value=None):
            return S.locate_tool(configured)

    def test_nothing_found(self):
        self.assertIsNone(self.locate())

    def test_configured_path_wins(self):
        self.assertEqual(self.locate(str(self.tool)), self.tool)

    def test_bin_file_and_bin_subfolder_both_work(self):
        nested_dir = self.dir / "root" / "bin" / "samsung-updater"
        nested_dir.mkdir(parents=True)
        nested = nested_dir / S.tool_name()
        nested.write_bytes(b"x")
        self.assertEqual(self.locate(), nested.resolve(), "bin/samsung-updater/ holds the exe next to its Qt libraries")
        nested.unlink()
        flat = self.dir / "root" / "bin" / S.tool_name(S.UPSTREAM_STEM)
        flat.write_bytes(b"x")
        self.assertEqual(self.locate(), flat.resolve(), "a file straight in bin/ works too")

    def test_brokkrs_own_portable_layout_bin_inside_the_folder(self):
        """The Brokkr ZIP keeps the exe in <folder>/bin/ next to the Qt libraries."""
        exe_dir = self.dir / "root" / "bin" / "samsung-updater" / "bin"
        exe_dir.mkdir(parents=True)
        exe = exe_dir / S.tool_name()
        exe.write_bytes(b"x")
        self.assertEqual(self.locate(), exe.resolve())
        # ... and it wins over an exe placed one level up
        (exe_dir.parent / S.tool_name()).write_bytes(b"x")
        self.assertEqual(self.locate(), exe.resolve())

    def test_the_same_layout_is_found_next_to_the_built_program(self):
        exe_dir = self.dir / "app" / "bin" / "samsung-updater" / "bin"
        exe_dir.mkdir(parents=True)
        exe = exe_dir / S.tool_name(S.UPSTREAM_STEM)  # not renamed
        exe.write_bytes(b"x")
        self.assertEqual(self.locate(), exe.resolve())

    def test_linux_layout_extracted_appimage_usr_bin(self):
        """Brokkr's Linux AppImage, extracted: <folder>/usr/bin/brokkr with its libraries in <folder>/usr/lib."""
        exe_dir = self.dir / "root" / "bin" / "linux" / "samsung-updater" / "usr" / "bin"
        exe_dir.mkdir(parents=True)
        exe = exe_dir / S.tool_name(S.UPSTREAM_STEM)
        exe.write_bytes(b"x")
        with mock.patch.object(BT.sys, "platform", "linux"):
            self.assertEqual(self.locate(), exe.resolve())

    def test_renamed_exe_is_preferred_over_the_original_name(self):
        folder = self.dir / "root" / "bin" / "samsung-updater"
        folder.mkdir(parents=True)
        renamed = folder / S.tool_name()
        renamed.write_bytes(b"x")
        (folder / S.tool_name(S.UPSTREAM_STEM)).write_bytes(b"x")
        self.assertEqual(self.locate(), renamed.resolve())

    def test_not_renamed_brokkr_is_accepted(self):
        folder = self.dir / "app" / "bin" / "samsung-updater"
        folder.mkdir(parents=True)
        upstream = folder / S.tool_name(S.UPSTREAM_STEM)
        upstream.write_bytes(b"x")
        self.assertEqual(self.locate(), upstream.resolve())


class InstallationTests(TempFiles):
    @unittest.skipUnless(sys.platform == "win32", "Qt DLL check is Windows only")
    def test_missing_qt_dll_is_reported_on_windows(self):
        self.assertIn("Qt6Core.dll", S.check_installation(self.tool)[0])
        (self.dir / "Qt6Core.dll").write_bytes(b"x")
        self.assertEqual(S.check_installation(self.tool), [])

    def test_missing_dll_exit_code_is_explained(self):
        for code in (0xC0000135, 0xC0000135 - 2**32):
            text = S.diagnose_failure(result(code=code), self.tool)
            self.assertIn("DLL", text.upper())
        self.assertIsNone(S.diagnose_failure(result(code=1), self.tool))
        # with the Qt libraries present the likely culprit is the Visual C++ runtime, and Brokkr ships its installer
        (self.dir / "Qt6Core.dll").write_bytes(b"x")
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        tool = bin_dir / S.tool_name()
        tool.write_bytes(b"x")
        (bin_dir / "Qt6Core.dll").write_bytes(b"x")
        (self.dir / "redist").mkdir()
        (self.dir / "redist" / "vc_redist.x64.exe").write_bytes(b"x")
        text = S.diagnose_failure(result(code=0xC0000135), tool)
        self.assertIn("vc_redist.x64.exe", text)
        self.assertIn("Visual C++", text)
        self.assertIn("Could not start", S.diagnose_failure(
            CommandResult(("x",), None, error="Could not start the command: boom"), self.tool))


class ParseListTests(unittest.TestCase):
    def test_devices_and_modes(self):
        text = "COM5\tOdin Mode\nCOM7\tNot in Odin Mode\n"
        self.assertEqual(S.parse_list_output(text), [S.SamsungDevice("COM5", True), S.SamsungDevice("COM7", False)])

    def test_no_devices_and_noise(self):
        self.assertEqual(S.parse_list_output("No Samsung devices found.\n"), [])
        self.assertEqual(S.parse_list_output("\x1b[32mhello\x1b[0m\nCOM1\tsomething else\n\tOdin Mode\n"), [])

    def test_ansi_codes_are_ignored(self):
        self.assertEqual(S.parse_list_output("\x1b[0mCOM5\tOdin Mode\x1b[0m"), [S.SamsungDevice("COM5", True)])

    def test_labels(self):
        self.assertEqual(S.SamsungDevice("COM5", True).label, "COM5")
        self.assertIn("not in Download Mode", S.SamsungDevice("COM7", False).label)


class BuildCommandTests(TempFiles):
    def test_flash_command_uses_odin_order_and_flags(self):
        files = {slot: self.file(f"{slot}_X.tar.md5") for slot in reversed(S.SLOTS)}
        command = S.build_flash_command(self.tool, S.FlashRequest(files=files))
        expected = [str(self.tool)]
        for slot, flag in (("BL", "-b"), ("AP", "-a"), ("CP", "-c"), ("CSC", "-s"), ("USERDATA", "-u")):
            expected += [flag, str(files[slot])]
        self.assertEqual(command, expected)

    def test_options(self):
        ap = self.file("AP_X.tar.md5")
        pit = self.file("device.pit")
        command = S.build_flash_command(self.tool, S.FlashRequest({"AP": ap}, pit=pit, auto_reboot=False, target="COM5"))
        self.assertEqual(command[1:], ["-a", str(ap), "--use-pit", str(pit), "--no-reboot", "--target", "COM5"])
        wireless = S.build_flash_command(self.tool, S.FlashRequest({"AP": ap}, wireless=True))
        self.assertEqual(wireless[-1], "--wireless")
        self.assertNotIn("--no-reboot", wireless)

    def test_invalid_requests_are_refused_with_reasons(self):
        ap = self.file("AP_X.tar.md5")
        cases = [
            S.FlashRequest(),
            S.FlashRequest({"AP": self.dir / "missing.tar"}),
            S.FlashRequest({"HACK": ap}),
            S.FlashRequest({"AP": ap}, pit=self.dir / "no.pit"),
            S.FlashRequest({"AP": ap}, wireless=True, target="COM5"),
            S.FlashRequest({"AP": ap}, target="--wireless"),
            S.FlashRequest({"AP": ap}, target="COM5\nCOM6"),
        ]
        for request in cases:
            with self.assertRaises(ValueError, msg=request):
                S.build_flash_command(self.tool, request)

    def test_a_windows_style_sysname_is_accepted_as_one_argument(self):
        ap = self.file("AP_X.tar.md5")
        weird = r"\\.\COM12"
        command = S.build_flash_command(self.tool, S.FlashRequest({"AP": ap}, target=weird))
        self.assertEqual(command[-2:], ["--target", weird])

    def test_simple_commands(self):
        self.assertEqual(S.build_list_command(self.tool), [str(self.tool), "--list"])
        self.assertEqual(S.build_reboot_download_command(self.tool), [str(self.tool), "--reboot-download"])


class RiskTests(TempFiles):
    def test_csc_versus_home_csc(self):
        self.assertTrue(S.csc_wipes_data(Path("CSC_OMC_ABC_G991.tar.md5")))
        self.assertTrue(S.csc_wipes_data(Path("csc_omc_abc.tar.md5")))
        self.assertFalse(S.csc_wipes_data(Path("HOME_CSC_OMC_ABC.tar.md5")))
        self.assertFalse(S.csc_wipes_data(Path("AP_X.tar.md5")))

    def test_notes_and_typed_confirmation(self):
        ap = self.file("AP_X.tar.md5")
        plain = S.FlashRequest({"AP": ap})
        self.assertEqual(S.risk_notes(plain), [])
        self.assertFalse(S.needs_typed_confirmation(plain))

        wipe = S.FlashRequest({"AP": ap, "CSC": self.file("CSC_OMC_X.tar.md5")})
        self.assertIn("ERASE", " ".join(S.risk_notes(wipe)))
        self.assertTrue(S.needs_typed_confirmation(wipe))

        home = S.FlashRequest({"AP": ap, "CSC": self.file("HOME_CSC_OMC_X.tar.md5")})
        self.assertFalse(S.needs_typed_confirmation(home))

        pit = S.FlashRequest({"AP": ap}, pit=self.file("x.pit"))
        self.assertIn("re-partitions", " ".join(S.risk_notes(pit)))
        self.assertTrue(S.needs_typed_confirmation(pit))

        self.assertTrue(S.needs_typed_confirmation(S.FlashRequest({"USERDATA": self.file("USERDATA_X.tar.md5")})))

    def test_misplaced_file_warning(self):
        self.assertIsNone(S.slot_name_warning("AP", Path("AP_G991.tar.md5")))
        self.assertIsNone(S.slot_name_warning("AP", Path("custom_name.tar")))
        self.assertIn("BL file", S.slot_name_warning("AP", Path("BL_G991.tar.md5")))
        self.assertIsNone(S.slot_name_warning("CSC", Path("HOME_CSC_X.tar.md5")))
        self.assertIn("CSC file", S.slot_name_warning("AP", Path("HOME_CSC_X.tar.md5")))


class OutputTests(unittest.TestCase):
    def test_classify_line(self):
        expected = {
            "FAIL! (Device 0) boom": "ERROR",
            "No connected devices detected.": "ERROR",
            "The connected devices do not match!": "ERROR",
            "Please ensure the screen is unlocked": "WARNING",
            "No Reboot": "WARNING",
            "Done (12.3s)": "SUCCESS",
            "Reset": "SUCCESS",
            "1 threads succeeded, 0 failed.": "SUCCESS",
            "2 threads succeeded, 1 failed.": "ERROR",
            "Flashing has begun!": "INFO",
            "\x1b[32mChecking MD5/XXH3 on AP_X.tar.md5\x1b[0m": "INFO",
        }
        for line, level in expected.items():
            self.assertEqual(S.classify_line(line), level, line)

    def test_point_of_no_return(self):
        self.assertTrue(S.is_point_of_no_return("Flashing has begun!"))
        self.assertTrue(S.is_point_of_no_return("Uploading PIT"))
        self.assertFalse(S.is_point_of_no_return("Checking MD5/XXH3 on AP_X"))
        self.assertFalse(S.is_point_of_no_return("Waiting for connection on port 13579"))

    def test_flash_item_is_read_from_the_bare_file_name(self):
        self.assertEqual(S.flash_item("super.img.lz4"), "super.img")
        self.assertEqual(S.flash_item("\x1b[32mNON-HLOS.bin\x1b[0m"), "NON-HLOS.bin")
        self.assertEqual(S.flash_item("xbl.elf"), "xbl.elf")
        for line in ("Done (3s)", "Reset", "1 threads succeeded, 0 failed.", "< Loke", "Uploading PIT"):
            self.assertIsNone(S.flash_item(line), line)

    def test_stage_descriptions(self):
        self.assertIn("MD5", S.describe_stage("Checking MD5/XXH3 on x"))
        self.assertIn("13579", S.describe_stage("Waiting for connection on port 13579"))
        self.assertIn("Do not unplug", S.describe_stage("Flashing has begun!"))
        self.assertEqual(S.describe_stage("Done (3s)"), "Finished.")
        self.assertIsNone(S.describe_stage("AP_X.tar.md5"))


class LinuxHintTests(TempFiles):
    LIB = "./brokkr: error while loading shared libraries: libOpenGL.so.0: cannot open shared object file: No such file or directory"

    def test_missing_system_library_is_explained(self):
        hint = S.linux_hint(self.LIB)
        self.assertIn("libOpenGL.so.0", hint)
        self.assertIn("sudo apt install libopengl0", hint)
        other = S.linux_hint("x: error while loading shared libraries: libfoo.so.9: cannot open")
        self.assertIn("libfoo.so.9", other)
        self.assertNotIn("apt install", other)

    def test_read_only_usb_is_explained(self):
        hint = S.linux_hint("FAIL! UsbFsDevice: opened read-only")
        self.assertIn("udev", hint)
        self.assertIn("plugdev", hint)

    def test_unrelated_output_has_no_hint(self):
        self.assertIsNone(S.linux_hint("Checking MD5 ... Done"))

    def test_exit_127_with_a_missing_library_is_a_startup_failure(self):
        text = S.diagnose_failure(result(stderr=self.LIB, code=127), self.tool)
        self.assertIn("libopengl0", text)
        self.assertIsNone(S.diagnose_failure(result(stderr="something else", code=127), self.tool))

    def test_flash_and_reboot_failures_carry_the_hint(self):
        out = "FAIL! UsbFsDevice: opened read-only"
        self.assertIn("udev", S.summarize_flash(result(stdout=out, code=1), self.tool)[1])
        self.assertIn("udev", S.summarize_reboot_download(result(stdout=out, code=1), self.tool)[1])

    def test_missing_tool_message_matches_the_system(self):
        self.assertIn("bin\\samsung-updater", S.missing_tool_message("win32"))
        self.assertIn("setup_linux_tools.sh", S.missing_tool_message("linux"))


class SummaryTests(TempFiles):
    def test_flash_summary(self):
        self.assertEqual(S.summarize_flash(result(code=0), self.tool)[0], "SUCCESS")
        level, text = S.summarize_flash(result(stdout="Checking MD5\nFAIL! (Device 0) write error", code=1), self.tool)
        self.assertEqual(level, "ERROR")
        self.assertIn("FAIL! (Device 0)", text)
        level, text = S.summarize_flash(result(stdout="No files selected.", code=2), self.tool)
        self.assertIn("did not start", text)
        self.assertEqual(S.summarize_flash(result(code=None, cancelled=True), self.tool)[0], "WARNING")
        self.assertEqual(S.summarize_flash(result(code=None, timed_out=True), self.tool)[0], "ERROR")
        self.assertIn("DLL", S.summarize_flash(result(code=0xC0000135), self.tool)[1].upper())

    def test_reboot_download_summary(self):
        ok = S.summarize_reboot_download(result(stdout="Reboot command sent to 1 Samsung serial port(s)."), self.tool)
        self.assertEqual(ok[0], "SUCCESS")
        already = S.summarize_reboot_download(
            result(stdout="No connected device needs reboot into Download Mode.\nNo files selected.", code=2), self.tool)
        self.assertEqual(already[0], "INFO")
        bad = S.summarize_reboot_download(result(stdout="No Samsung serial port found.", code=1), self.tool)
        self.assertEqual(bad[0], "ERROR")
        self.assertIn("serial port", bad[1])


class SettingsAndVersionTests(unittest.TestCase):
    def test_tool_path_is_saved_and_cleared(self):
        from adb_flash_next.config.settings import Settings

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            settings = Settings(path)
            self.assertIsNone(settings.samsung_updater_path)
            settings.samsung_updater_path = r"C:\tools\samsung-updater.exe"
            self.assertTrue(settings.save())
            reloaded = Settings(path)
            reloaded.load()
            self.assertEqual(reloaded.samsung_updater_path, r"C:\tools\samsung-updater.exe")
            reloaded.samsung_updater_path = None
            self.assertIsNone(reloaded.samsung_updater_path)

    def test_version_has_no_beta_suffix(self):
        from adb_flash_next.config.constants import APP_VERSION

        self.assertEqual(APP_VERSION, "1.4.0")  # "beta" is shown only on the Samsung page


if __name__ == "__main__":
    unittest.main()
