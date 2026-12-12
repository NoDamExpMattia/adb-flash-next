"""Brand artwork that is a picture rather than a drawn icon (the Samsung wordmark).

Two files in assets/: samsung_on_light.png (black, for light themes) and samsung_on_dark.png (light,
for dark themes). Both have a transparent background, so the one that matches the current theme is
drawn straight on the rail. If a file is missing the caller falls back to the drawn icon.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap

from adb_flash_next.config.constants import ASSETS_DIR

SAMSUNG_FILES = {False: "samsung_on_light.png", True: "samsung_on_dark.png"}

_originals: dict[bool, QPixmap | None] = {}
_scaled: dict[tuple[bool, int, float], QPixmap] = {}


def _original(dark: bool) -> QPixmap | None:
    if dark not in _originals:
        pixmap = QPixmap(str(ASSETS_DIR / SAMSUNG_FILES[dark]))
        _originals[dark] = None if pixmap.isNull() else pixmap
    return _originals[dark]


def samsung_wordmark(dark: bool, width: float, device_ratio: float = 1.0) -> QPixmap | None:
    """The wordmark for the current theme, scaled to `width` logical pixels (sharp on high-DPI screens)."""
    source = _original(dark)
    if source is None or width <= 0:
        return None
    target = max(1, int(round(width * device_ratio)))
    key = (dark, target, device_ratio)
    if key not in _scaled:
        height = max(1, int(round(target * source.height() / source.width())))
        scaled = source.scaled(target, height, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(device_ratio)
        _scaled[key] = scaled
    return _scaled[key]
