# ADB Flash Next (Soon getting a new name...)

ADB Flash Next is an experimental Windows desktop app built with Python and PySide6. It provides a graphical workflow for Android device detection, manually mapped Fastboot image flashing, reboot commands, Fastboot utilities, recovery ADB sideload, the official Xiaomi Mi Unlock process, and (beta) Samsung firmware flashing in the style of Odin.

## Project status

New releases drop every week. Currently everything is working but not confirmed to succesfully work since the program hasn't been tested yet.
Supported image destinations are `boot`, `dtbo`, `vendor_boot`, `recovery`, `init_boot`, and `vbmeta`. 

## Safety

- Flashing the wrong image can make a device fail to boot or require a full recovery.
- The app checks basic image headers and, when Fastboot reports it, partition sizes. These checks cannot establish device or ROM compatibility.
- Read the ROM maintainer's installation instructions and back up important data before using the app.
- Erasing `userdata`, `metadata`, or `frp` is destructive. Use these actions only when the official instructions for your device require them.
- The app does not format data for you. The only bootloader unlock it offers is the official Xiaomi Mi Unlock process (see below), which erases all data and is never started without your confirmation.
- Samsung phones are flashed only through **Samsung's Updater** (beta, see below), which is a separate section of the app and never mixes with the Fastboot pages.

## Requirements

- Windows 10 or 11
- Python 3.11 or newer
- Google Android SDK Platform-Tools (`adb` and `fastboot`), installed separately and selected in Settings
- A suitable Windows USB driver for your device, if required

Platform-Tools are not included in this repository. Download them from [Google's Platform-Tools page](https://developer.android.com/tools/releases/platform-tools).

## Run from source

In PowerShell, from the project folder:

```powershell
py -3.11 -m venv .venv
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

## Samsung's Updater (beta)

A new page laid out like Odin3: eight device boxes (`ID:COM`) on top, **Log / Options / Pit** on the left, and the **BL, AP, CP, CSC, USERDATA** file slots on the right, with **Start**, **Reset** and **Download Mode** at the bottom. Tick a slot to include its file. It flashes over USB or Wi-Fi and can reboot a phone into Download Mode.

It is powered by [Brokkr Flash](https://github.com/Gabriel2392/brokkr-flash) (GPL-3.0), which is **bundled with the app** like payload-dumper-go: both the source download and the release `.exe` already contain it, nothing extra to install.

**For the project maintainer: where to put it.** See `bin/README.txt`. In short:

1. Download Brokkr's Windows *portable ZIP* (`Brokkr-<version>-windows-x64.zip`, not the installer).
2. Copy everything inside its `brokkr` folder into `bin\samsung-updater\`, keeping its folders. The program ends up in `bin\samsung-updater\bin\`: rename `brokkr.exe` to `samsung-updater.exe` there.
3. A lone `.exe` does not start: Brokkr is a Qt program, so the `Qt6*.dll` files and the `platforms\` folder must stay next to it in that `bin` folder. The app looks in `bin\samsung-updater\bin\` first, then `bin\samsung-updater\`, and warns clearly if the libraries are missing. On a PC without the Visual C++ runtime, run `redist\vc_redist.x64.exe` once.

`build_exe.ps1` already copies the whole `bin` folder into the build. Brokkr's license texts are in `licenses\`.

**Using it:** put the phone in Download Mode (switch off, hold Volume Up + Volume Down while connecting the cable, confirm with Volume Up) and press *Refresh*. Choose the files, review the *Options* and *Pit* tabs, press *Start* and confirm. Use `HOME_CSC` to keep your data and `CSC` for a clean install (it erases data): the app warns about it, and requires typing `FLASH` for destructive flashes. A PIT file (re-partition) is optional and risky; leave it off for a normal update.

**Limits (beta):** Brokkr's command line does not report a percentage, so the progress shows the current stage, not a bar. A flash that has started cannot be cancelled safely; only waiting for a Wi-Fi connection or the file check can. The Samsung USB driver is needed on Windows, as for Odin. This feature has not been tested on a real device yet.

## Run the test suite

```powershell
python -m unittest discover -s tests -t .
```

The visual smoke test is separate and saves screenshots under `screenshots/`:

```powershell
python tools/smoke_test.py
```

## License

No license has been selected yet for this project's own code. Until a license is added, default copyright rules apply; a public GitHub repository is not automatically open-source software. See [GitHub's licensing guide](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository).

Bundled third-party programs keep their own licenses: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and the `licenses` folder. Brokkr Flash is GPL-3.0 and is shipped unmodified as a separate program; its license text and a link to its source must stay with it whenever you redistribute the app.
