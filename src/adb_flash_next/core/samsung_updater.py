"""Samsung's Updater: drives the bundled Brokkr Flash command line (an Odin-style flasher).

Brokkr Flash (https://github.com/Gabriel2392/brokkr-flash, GPL-3.0) is NOT part of this program's code.
It is shipped unmodified as a separate program (renamed samsung-updater.exe) and only started as its
own process, with an argument list and no shell. See THIRD_PARTY_NOTICES.md.

Everything here is pure logic (command building, parsing, explaining results) so it can be tested
without a Samsung phone. Nothing in this module starts a process by itself.
"""
from __future__ import annotations

import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from adb_flash_next.config.constants import APP_DIR
from adb_flash_next.core.bundled_tools import bin_directories, executable_name, first_existing_file
from adb_flash_next.core.process_runner import CommandResult

TOOL_STEM = "samsung-updater"
UPSTREAM_STEM = "brokkr"  # accepted too, in case the file was not renamed
WIRELESS_PORT = 13579

SLOTS = ("BL", "AP", "CP", "CSC", "USERDATA")
SLOT_FLAGS = {"BL": "-b", "AP": "-a", "CP": "-c", "CSC": "-s", "USERDATA": "-u"}
SLOT_PREFIXES = {
    "BL": ("BL_",),
    "AP": ("AP_",),
    "CP": ("CP_",),
    "CSC": ("CSC_", "HOME_CSC_"),
    "USERDATA": ("USERDATA_",),
}

# Windows' "a DLL was not found" start-up failure (STATUS_DLL_NOT_FOUND), as signed or unsigned.
_DLL_NOT_FOUND = {0xC0000135, 0xC0000135 - 2**32}
_QT_CORE_DLL = "Qt6Core.dll"

_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_ERROR_HINT = re.compile(
    r"^(fail|error|missing |unknown argument|no (connected|valid|files|samsung serial)|none of the|"
    r"another instance|the connected devices|the device is not|target sysname)|"
    r"\b(failed|disconnected|cannot|could not|mismatch)\b",
    re.IGNORECASE,
)
_WARNING_HINT = re.compile(r"^(warn|please ensure|skipping|no reboot)|\bignoring\b", re.IGNORECASE)
_SUCCESS_HINT = re.compile(r"^(done\b|reset$|reboot command sent)", re.IGNORECASE)
_THREADS = re.compile(r"^(\d+) threads succeeded, (\d+) failed", re.IGNORECASE)

# Lines after which stopping the program could leave the phone half-written.
_POINT_OF_NO_RETURN = ("uploading pit", "flashing has begun")

# While flashing, Brokkr prints the bare file name of each image as it starts to write it (e.g. super.img.lz4).
_FLASH_ITEM = re.compile(r"^[\w.+-]+\.[A-Za-z0-9]{1,8}$")


# ------------------------------------------------------------------------ finding the program
def tool_name(stem: str = TOOL_STEM) -> str:
    return executable_name(stem)


# Where the program can sit inside a bin folder. Windows' portable ZIP keeps it in bin\; on Linux the
# extracted Brokkr AppImage keeps it in usr/bin/. Both hold the libraries the program needs next to it.
_SUBFOLDERS = ("samsung-updater/bin", "samsung-updater/usr/bin", "samsung-updater", "")


def locate_tool(configured: str | None = None) -> Path | None:
    """Find samsung-updater: the saved path, then the bundled bin folders (Windows: bin/samsung-updater/bin/,
    Linux: bin/linux/samsung-updater/usr/bin/), next to the program, PATH."""
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured))
    for stem in (TOOL_STEM, UPSTREAM_STEM):
        name = tool_name(stem)
        for folder in bin_directories():
            candidates += [folder / sub / name if sub else folder / name for sub in _SUBFOLDERS]
        candidates.append(APP_DIR / name)
        on_path = shutil.which(stem)
        if on_path:
            candidates.append(Path(on_path))
    return first_existing_file(candidates)


def missing_tool_message(platform: str | None = None) -> str:
    """Plain text: what to do when the updater is not found (differs between Windows and Linux)."""
    name = tool_name()
    if (platform or sys.platform).startswith("win"):
        return (
            f"The Samsung updater ({name}) was not found. Put the whole Brokkr portable folder in "
            "bin\\samsung-updater\\ (the exe goes in its bin subfolder, see the README), or choose the file below."
        )
    return (
        "The Samsung updater (Brokkr) was not found. Run tools/setup_linux_tools.sh once (it unpacks the Linux "
        "programs from third_party/linux into bin/linux), or choose the 'brokkr' file below."
    )


def check_installation(tool: Path) -> list[str]:
    """Problems that would stop the program from even starting. Empty list = looks fine."""
    problems: list[str] = []
    if sys.platform == "win32" and not (tool.parent / _QT_CORE_DLL).is_file():
        problems.append(
            f"{_QT_CORE_DLL} was not found next to {tool.name}. Brokkr needs the Qt libraries that come in its "
            "portable ZIP: keep the WHOLE portable folder (its bin\\ folder holds the exe together with the Qt "
            "libraries), not only the .exe."
        )
    return problems


_MISSING_LIBRARY = re.compile(r"error while loading shared libraries:\s*(\S+?):", re.IGNORECASE)
_LIBRARY_PACKAGES = {  # Debian/Ubuntu package names; other distributions name them differently
    "libOpenGL.so.0": "libopengl0",
    "libGLX.so.0": "libglx0",
    "libGL.so.1": "libgl1",
    "libEGL.so.1": "libegl1",
    "libxkbcommon.so.0": "libxkbcommon0",
    "libfontconfig.so.1": "libfontconfig1",
    "libdbus-1.so.3": "libdbus-1-3",
}


def linux_hint(output: str) -> str | None:
    """A fix for the two things that usually go wrong on Linux, or None for any other output."""
    text = strip_ansi(output)
    missing = _MISSING_LIBRARY.search(text)
    if missing:
        library = missing.group(1)
        package = _LIBRARY_PACKAGES.get(library)
        install = f" On Debian/Ubuntu: sudo apt install {package}." if package else ""
        return f"The Samsung updater needs the system library {library}, which this computer does not have.{install}"
    if "opened read-only" in text.lower():
        return (
            "Linux does not let your user write to the Samsung USB device. Install the udev rule from the README "
            "('Linux USB permissions'), unplug and replug the phone, and make sure you are in the plugdev group."
        )
    return None


def diagnose_failure(result: CommandResult, tool: Path) -> str | None:
    """A clear explanation when the program could not start, otherwise None."""
    if result.error:
        return result.error
    library = linux_hint(result.combined_output) if result.returncode == 127 else None
    if library:
        return library
    if result.returncode in _DLL_NOT_FOUND:
        reasons = check_installation(tool)
        if reasons:
            return reasons[0]
        redist = next(iter(sorted((tool.parent.parent / "redist").glob("vc_redist*.exe"))), None)
        runtime = (
            f"Run {redist.name} from the 'redist' folder of Brokkr, or install"
            if redist is not None
            else "Install"
        )
        return (
            f"{tool.name} could not start because a required DLL is missing, most likely the Microsoft Visual C++ "
            f"runtime. {runtime} the Microsoft Visual C++ Redistributable (x64) and try again."
        )
    return None


# ------------------------------------------------------------------------------ devices
@dataclass(frozen=True)
class SamsungDevice:
    sysname: str  # the identifier Brokkr uses for --target (a COM port on Windows)
    odin_mode: bool

    @property
    def label(self) -> str:
        return self.sysname if self.odin_mode else f"{self.sysname} (not in Download Mode)"


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text)


def parse_list_output(text: str) -> list[SamsungDevice]:
    """Parse `--list`: one `<sysname>\\t<Odin Mode|Not in Odin Mode>` line per device."""
    devices: list[SamsungDevice] = []
    for raw in strip_ansi(text).splitlines():
        if "\t" not in raw:
            continue
        sysname, _sep, mode = raw.partition("\t")
        sysname, mode = sysname.strip(), mode.strip().lower()
        if not sysname or mode not in ("odin mode", "not in odin mode"):
            continue
        devices.append(SamsungDevice(sysname, mode == "odin mode"))
    return devices


# ------------------------------------------------------------------------------- requests
@dataclass(frozen=True)
class FlashRequest:
    """What the user chose, in the Odin way: BL / AP / CP / CSC / USERDATA, optional PIT, a few options."""

    files: Mapping[str, Path] = field(default_factory=dict)
    pit: Path | None = None
    auto_reboot: bool = True
    wireless: bool = False
    target: str | None = None  # a sysname from --list; None = every device in Download Mode

    def problems(self) -> list[str]:
        """Reasons this request cannot run. Empty list = valid."""
        found: list[str] = []
        if not self.files and self.pit is None:
            found.append("Select at least one file (BL, AP, CP, CSC or USERDATA).")
        for slot, path in self.files.items():
            if slot not in SLOT_FLAGS:
                found.append(f"Unknown slot: {slot}.")
            elif not _is_file(path):
                found.append(f"{slot}: the file was not found ({path}).")
            elif not path.is_absolute():
                found.append(f"{slot}: the path must be absolute.")
        if self.pit is not None and not _is_file(self.pit):
            found.append(f"PIT: the file was not found ({self.pit}).")
        if self.wireless and self.target:
            found.append("Wireless mode cannot be combined with a specific device.")
        if self.target is not None and not _valid_target(self.target):
            found.append("The selected device identifier is not valid.")
        return found


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _valid_target(target: str) -> bool:
    """A sysname comes from --list. It becomes ONE argument, so it only must not look like an option."""
    return bool(target) and len(target) <= 512 and target[0] not in "-\n\r" and "\x00" not in target and target.isprintable()


def build_list_command(tool: Path) -> list[str]:
    return [str(tool), "--list"]


def build_reboot_download_command(tool: Path) -> list[str]:
    return [str(tool), "--reboot-download"]


def build_flash_command(tool: Path, request: FlashRequest) -> list[str]:
    """Argument list for the flash. Raises ValueError (with every problem) if the request is not valid."""
    problems = request.problems()
    if problems:
        raise ValueError(" ".join(problems))
    command = [str(tool)]
    for slot in SLOTS:  # Odin's fixed order, whatever order the dict was filled in
        path = request.files.get(slot)
        if path is not None:
            command += [SLOT_FLAGS[slot], str(path)]
    if request.pit is not None:
        command += ["--use-pit", str(request.pit)]
    if not request.auto_reboot:
        command.append("--no-reboot")
    if request.wireless:
        command.append("--wireless")
    elif request.target:
        command += ["--target", request.target]
    return command


# --------------------------------------------------------------------------- safety notes
def slot_name_warning(slot: str, path: Path) -> str | None:
    """Samsung names its packages BL_/AP_/CP_/CSC_/USERDATA_...; warn when a file looks misplaced."""
    prefixes = SLOT_PREFIXES.get(slot)
    if not prefixes:
        return None
    name = path.name.upper()
    if name.startswith(prefixes):
        return None
    for other, other_prefixes in SLOT_PREFIXES.items():
        if other != slot and name.startswith(other_prefixes):
            return f"This looks like a {other} file, but it is in the {slot} slot."
    return None


def csc_wipes_data(path: Path) -> bool:
    """`CSC_*` packages erase user data; `HOME_CSC_*` keep it."""
    name = path.name.upper()
    return name.startswith("CSC_") and not name.startswith("HOME_CSC_")


def risk_notes(request: FlashRequest) -> list[str]:
    """Short, concrete warnings to show before flashing."""
    notes: list[str] = []
    csc = request.files.get("CSC")
    if csc is not None and csc_wipes_data(csc):
        notes.append("The CSC file (CSC_, not HOME_CSC_) will ERASE all user data.")
    if "USERDATA" in request.files:
        notes.append("A USERDATA file replaces the user data partition.")
    if request.pit is not None:
        notes.append("A PIT file re-partitions the phone. A wrong PIT can make it unbootable.")
    for slot, path in request.files.items():
        warning = slot_name_warning(slot, path)
        if warning:
            notes.append(warning)
    return notes


def needs_typed_confirmation(request: FlashRequest) -> bool:
    """Typing a word is required when the flash is destructive beyond a normal update."""
    return request.pit is not None or any("ERASE" in note or "replaces" in note for note in risk_notes(request))


# ---------------------------------------------------------------------- reading the output
def classify_line(text: str) -> str:
    """Log level (INFO/SUCCESS/WARNING/ERROR) for one line of the program's output."""
    line = strip_ansi(text).strip()
    threads = _THREADS.match(line)
    if threads:  # "N threads succeeded, M failed." is only an error when M > 0
        return "ERROR" if int(threads.group(2)) > 0 else "SUCCESS"
    if _ERROR_HINT.search(line):
        return "ERROR"
    if _WARNING_HINT.search(line):
        return "WARNING"
    if _SUCCESS_HINT.search(line):
        return "SUCCESS"
    return "INFO"


def is_point_of_no_return(text: str) -> bool:
    """True once the phone is being written: from here the program must never be interrupted."""
    low = strip_ansi(text).strip().lower()
    return any(low.startswith(marker) for marker in _POINT_OF_NO_RETURN)


def flash_item(text: str) -> str | None:
    """The image being written ("super.img"), or None. Only meaningful after "Flashing has begun!"."""
    line = strip_ansi(text).strip()
    if not _FLASH_ITEM.match(line):
        return None
    return line[:-4] if line.lower().endswith(".lz4") else line


def describe_stage(text: str) -> str | None:
    """A short status for the page, or None when the line is not a stage change."""
    line = strip_ansi(text).strip()
    low = line.lower()
    if low.startswith("checking md5") or low.startswith("checking package"):
        return "Checking the files (MD5)..."
    if low.startswith("waiting for connection"):
        return f"Waiting for the phone to connect over Wi-Fi (port {WIRELESS_PORT})..."
    if low.startswith("> odin") or low.startswith("< loke"):
        return "Talking to the phone..."
    if low.startswith("get pit") or low.startswith("verifying pit"):
        return "Reading the partition table..."
    if low.startswith("uploading pit"):
        return "Uploading the PIT..."
    if low.startswith("flashing has begun"):
        return "Flashing. Do not unplug the phone."
    if low.startswith("done"):
        return "Finished."
    return None


def summarize_flash(result: CommandResult, tool: Path) -> tuple[str, str]:
    """(level, message) for the end of a flash."""
    problem = diagnose_failure(result, tool)
    if problem:
        return "ERROR", problem
    if result.cancelled:
        return "WARNING", "Cancelled before anything was written to the phone."
    if result.timed_out:
        return "ERROR", "The program did not finish in time and was stopped."
    if result.returncode == 0:
        return "SUCCESS", "Flash finished successfully."
    hint = linux_hint(result.combined_output)
    extra = f" {hint}" if hint else ""
    if result.returncode == 2:
        return "ERROR", f"The flash did not start: {_last_meaningful_line(result)}{extra}"
    return "ERROR", f"The flash failed: {_last_meaningful_line(result)}{extra}"


def _last_meaningful_line(result: CommandResult) -> str:
    lines = [strip_ansi(line).strip() for line in result.combined_output.splitlines() if line.strip()]
    for line in reversed(lines):
        if classify_line(line) == "ERROR":
            return line
    return lines[-1] if lines else f"exit code {result.returncode}"


def summarize_reboot_download(result: CommandResult, tool: Path) -> tuple[str, str]:
    """(level, message) for `--reboot-download`."""
    problem = diagnose_failure(result, tool)
    if problem:
        return "ERROR", problem
    text = strip_ansi(result.combined_output).lower()
    if "no connected device needs reboot" in text:
        return "INFO", "No connected Samsung needs to be rebooted: it is already in Download Mode."
    if result.returncode == 0:
        return "SUCCESS", "The reboot command was sent. Wait for the Download Mode screen on the phone."
    hint = linux_hint(result.combined_output)
    return "ERROR", f"Could not reboot into Download Mode: {_last_meaningful_line(result)}" + (f" {hint}" if hint else "")
