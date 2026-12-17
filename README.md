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

- **Windows 10 or 11**, or **Linux x86_64** (AppImage, or from source)
- Python 3.11 or newer (only to run or build from source)
- Google Android SDK Platform-Tools (`adb` and `fastboot`). The Linux AppImage already contains them; on Windows install them separately and select them in Settings
- A suitable Windows USB driver for your device, if required (on Linux see *Linux USB permissions* below)

On Windows, Platform-Tools are not included in this repository. Download them from [Google's Platform-Tools page](https://developer.android.com/tools/releases/platform-tools).

### One source tree, two systems

The `bin` folder can hold the programs of both systems at once and each system only picks its own:

| Program | Windows | Linux |
|---|---|---|
| payload-dumper-go | `bin\payload-dumper-go.exe` (or `bin\windows\`) | `bin/linux/payload-dumper-go` |
| Samsung updater (Brokkr) | `bin\samsung-updater\bin\samsung-updater.exe` | `bin/linux/samsung-updater/usr/bin/brokkr` |
| Platform-Tools | chosen in Settings | `bin/linux/platform-tools/` |

On Linux nothing has to be placed by hand: the three programs travel as the original downloads in `third_party/linux/` and `bash tools/setup_linux_tools.sh` unpacks them into `bin/linux/` (the AppImage build does it for you). A Windows `.exe` is never used on Linux, and the Windows build leaves `bin/linux` out.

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

## Linux

### AppImage

`tools/build_appimage.ps1` (or `bash tools/build_appimage.sh`) builds `dist/ADB_Flash_Next-<version>-x86_64.AppImage`, a single file that contains the app, Python, Qt, adb, fastboot, payload-dumper-go and the Samsung updater. It runs on x86_64 distributions with the same glibc as the build computer or newer, so build it on an older one (for example Ubuntu 22.04).

```powershell
pwsh tools/build_appimage.ps1          # on Linux (PowerShell 7)
.\tools\build_appimage.ps1            # on Windows: it runs the build inside WSL
```

or simply `bash tools/build_appimage.sh` on Linux. Options: `-SkipPyInstaller` / `--skip-pyinstaller` (reuse the last PyInstaller output), `-NoAppImage` / `--no-appimage` (stop at the AppDir), `-Out` / `--out` (output folder). The first run downloads `appimagetool` into `tools/.cache`.

On the build computer install first: `sudo apt install python3 python3-venv unzip curl libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 libxcb-xkb1 libxkbcommon-x11-0` (the `libxcb-*` libraries are copied into the AppImage, because Qt's X11 plugin needs them and many systems lack them).

**To run it:** `chmod +x ADB_Flash_Next-*.AppImage && ./ADB_Flash_Next-*.AppImage`. AppImages need FUSE 2 (`sudo apt install libfuse2`); without it, run `./ADB_Flash_Next-*.AppImage --appimage-extract-and-run`. The Samsung updater also needs the system library `libOpenGL.so.0` (`sudo apt install libopengl0`); the app tells you if it is missing.

### From source

```bash
bash tools/setup_linux_tools.sh          # unpacks adb, fastboot, payload-dumper-go and Brokkr into bin/linux
python3 -m venv .venv-linux && . .venv-linux/bin/activate
python -m pip install -r requirements.txt
python main.py
```

### Linux USB permissions

Without a udev rule only root can talk to the phone over USB. The AppImage prints the rules it needs:

```bash
./ADB_Flash_Next-*.AppImage --print-udev-rules | sudo tee /etc/udev/rules.d/51-adb-flash-next.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
sudo usermod -aG plugdev $USER      # then log out and in, and replug the phone
```

(The same file is `packaging/linux/51-adb-flash-next.rules`.) The Samsung rule is the one recommended by Brokkr Flash; the generic Android rule is best effort, so if a phone is still not seen add a rule for its vendor id (`lsusb`) or install your distribution's Android udev rules. If Brokkr reports `opened read-only`, this is the missing rule.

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

**Limits (beta):** Brokkr's command line does not report a percentage, so the progress shows the current stage, not a bar. A flash that has started cannot be cancelled safely; only waiting for a Wi-Fi connection or the file check can. The Samsung USB driver is needed on Windows, as for Odin; on Linux see *Linux USB permissions*. This feature has not been tested on a real device yet.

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
