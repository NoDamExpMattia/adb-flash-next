# ADB Flash Next

<img width="1125" height="813" alt="2_dashboard_device" src="https://github.com/user-attachments/assets/b7487659-2e35-46f8-bf78-d23f46ac0b13" />


ADB Flash Next is a Windows desktop app built with Python and PySide6. It provides a graphical workflow for Android device detection, manually mapped Fastboot image flashing, reboot commands, Fastboot utilities, and recovery ADB sideload.

## Project status

New releases drop based on what I need to test first and find a way to implement and add more code and more features. Everything is working and is confirmed to.

## Safety

- Flashing the wrong image can make a device fail to boot or require a full recovery.
- The app checks basic image headers and, when Fastboot reports it, partition sizes. These checks cannot establish device or ROM compatibility.
- Read the ROM maintainer's installation instructions and back up important data before using the app.
- Erasing `userdata`, `metadata`, or `frp` is destructive. Use these actions only when the official instructions for your device require them.
- The app does not format data for you. The only bootloader unlock it offers is the official Xiaomi Mi Unlock process (see below), which erases all data and is never started without your confirmation.
- Samsung devices are soon getting something possibly in ADB Flash Next 1.4.0 or 1.5.0

## Requirements

- Windows 10 or 11
- Python 3.11 or newer
- Google Android SDK Platform-Tools (`adb` and `fastboot`), installed separately and selected in Settings
- A suitable Windows USB driver for your device, if required

## Run from source

In PowerShell, from the project folder:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python main.py
```

On first launch, use **Settings → Auto-detect** or **Browse…** to select the extracted `platform-tools` folder.

## Flashing workflow

1. Connect the device and select it on the Dashboard. Use **Refresh** after changing its mode.
2. Open **Images** and select an image for each partition you intend to flash.
3. Every partition row starts included. Untick every unused row; a checked row without an image blocks the plan.
4. On A/B devices, review the slot choice for each selected partition.
5. Press **Flash partitions**, inspect the exact commands and device details, acknowledge the review, then start.

The app performs preflight checks, executes one Fastboot command at a time, and stops after the first failed step. Do not disconnect the device during a flash.

## Xiaomi bootloader unlock

**Utilities → Unlock bootloader for Xiaomi devices** guides you through Xiaomi's official Mi Unlock process (Xiaomi, Redmi and POCO phones, device in Fastboot).

1. On the phone add your Xiaomi account in **Settings → Additional settings → Developer options → Mi Unlock status**.
2. In the app read the warning, then sign in on Xiaomi's page (browser or QR code). The app never sees your password; it keeps only the session Xiaomi returns, on your PC. Sign out any time in **Settings → Xiaomi account**.
3. Check the suggested server zone, let the app ask Xiaomi about the device, then confirm. Because data is erased you must type `UNLOCK`.

It does not bypass Xiaomi's waiting period or limits: when Xiaomi refuses, the app explains why. Users of the built `.exe` do not need Python; everything is bundled. The protocol code is adapted from MiUnlockTool and migate, see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Run the test suite

```powershell
python -m unittest discover -s tests -t .
```

The visual smoke test is separate and saves screenshots under `screenshots/`:

```powershell
python tools/smoke_test.py
```

## License

No license has been selected yet. Until a license is added, default copyright rules apply; a public GitHub repository is not automatically open-source software. See [GitHub's licensing guide](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository).
