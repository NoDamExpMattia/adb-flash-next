"""Where the programs that ship with the app live, on Windows and on Linux alike.

The `bin` folder can hold the programs of both systems at once, so one source tree builds on either:

    bin/payload-dumper-go.exe            Windows file, directly in bin/ (the original layout)
    bin/windows/...                      the same, organised by system
    bin/linux/payload-dumper-go          Linux file (no extension)
    bin/linux/samsung-updater/usr/bin/brokkr    Brokkr's extracted AppImage

Each system looks in its own folder first and then in bin/ itself, and only accepts the file name of its
own system (`.exe` on Windows, none on Linux), so the two never get mixed up.
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from typing import Iterable

from adb_flash_next.config.constants import APP_DIR, PROJECT_ROOT


def _system(platform: str | None = None) -> str:
    value = platform or sys.platform
    if value.startswith("win"):
        return "windows"
    if value.startswith("linux"):
        return "linux"
    if value == "darwin":
        return "macos"
    return value


def os_folder(platform: str | None = None) -> str:
    """'windows', 'linux' or 'macos': the sub-folder of bin/ that belongs to this system."""
    return _system(platform)


def executable_name(stem: str, platform: str | None = None) -> str:
    """'adb' -> 'adb.exe' on Windows, 'adb' elsewhere."""
    return f"{stem}.exe" if _system(platform) == "windows" else stem


def program_file_filter(platform: str | None = None) -> str:
    """Filter text for a Qt 'choose a program' dialog."""
    if _system(platform) == "windows":
        return "Programs (*.exe);;All files (*)"
    return "All files (*)"


def bin_directories(platform: str | None = None, roots: Iterable[Path] | None = None) -> list[Path]:
    """Folders that may hold bundled programs, best first, without duplicates."""
    found: list[Path] = []
    for root in roots if roots is not None else (PROJECT_ROOT, APP_DIR):
        for folder in (root / "bin" / os_folder(platform), root / "bin"):
            if folder not in found:
                found.append(folder)
    return found


def ensure_executable(path: Path, platform: str | None = None) -> None:
    """On Linux, give a program the execute bit when a ZIP or a copy dropped it (best effort).

    Inside a read-only AppImage this does nothing: the build script sets the bits there.
    """
    if _system(platform) == "windows":
        return
    try:
        if not os.access(path, os.X_OK):
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def first_existing_file(candidates: Iterable[Path], platform: str | None = None) -> Path | None:
    """The first candidate that is a file (resolved), made executable where that is needed."""
    for candidate in candidates:
        try:
            if candidate.is_file():
                resolved = candidate.resolve()
                ensure_executable(resolved, platform)
                return resolved
        except OSError:
            continue
    return None
