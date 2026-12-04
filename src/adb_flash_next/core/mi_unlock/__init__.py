"""Xiaomi bootloader unlock (the official Mi Unlock process, driven from the GUI).

The server protocol and the account login are adapted from two open-source projects:
  * MiUnlockTool 1.7.5 (Apache-2.0)  https://github.com/MiForge/MiUnlockTool
  * migate 1.1.11 (MIT)              https://github.com/offici5l/migate
Their licences are reproduced in THIRD_PARTY_NOTICES.md. The code here was rewritten so that
it has no terminal I/O, uses this application's own Fastboot runner (always with -s SERIAL)
and never handles the Xiaomi password (login happens in the user's browser).
"""
