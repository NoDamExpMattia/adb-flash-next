"""Test helper: provides a `pyaes` module when the real one is not installed.

The real package (a dependency of the app) is used whenever it is available. This stand-in
only implements the part the app uses and is built on `cryptography`; if neither exists the
Mi Unlock crypto tests are skipped.
"""
from __future__ import annotations

import sys
import types

try:
    import pyaes  # noqa: F401
    AVAILABLE = True
except ImportError:
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        AVAILABLE = False
    else:
        class AESModeOfOperationCBC:
            def __init__(self, key: bytes, iv: bytes | None = None) -> None:
                cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
                self._enc = cipher.encryptor()
                self._dec = cipher.decryptor()

            def encrypt(self, block: bytes) -> bytes:
                return self._enc.update(block)

            def decrypt(self, block: bytes) -> bytes:
                return self._dec.update(block)

        _module = types.ModuleType("pyaes")
        _module.AESModeOfOperationCBC = AESModeOfOperationCBC
        sys.modules["pyaes"] = _module
        AVAILABLE = True
