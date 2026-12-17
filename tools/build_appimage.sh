#!/usr/bin/env bash
# Builds  dist/ADB_Flash_Next-<version>-x86_64.AppImage  (Linux x86_64 only).
#
#   bash tools/build_appimage.sh [--skip-pyinstaller] [--no-appimage] [--out DIR]
#   (or  pwsh tools/build_appimage.ps1   /   .\tools\build_appimage.ps1 from Windows, through WSL)
#
# Steps:  1. unpack the Linux programs (adb, fastboot, payload-dumper-go, Brokkr) into bin/linux
#         2. build the app with PyInstaller (own virtual environment: .venv-linux)
#         3. put everything in an AppDir (AppRun, .desktop file, icon, udev rules, licences)
#         4. turn the AppDir into an AppImage with appimagetool (downloaded once into tools/.cache)
#
#   --skip-pyinstaller   reuse build/linux/pyi-dist/adb-flash-next from an earlier run
#   --no-appimage        stop after step 3 (the AppDir is left in build/linux/AppDir)
#   --out DIR            where the AppImage goes (default: dist)
#
# Build on an OLD enough distribution (for example Ubuntu 22.04): the AppImage runs on systems with
# the same glibc or newer. Needs: python3 + venv, curl, unzip, tar, and for the Qt X11 plugin on the
# build computer:  sudo apt install libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
#                                   libxcb-render-util0 libxcb-xinerama0 libxcb-xkb1 libxkbcommon-x11-0
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

die()  { echo "error: $*" >&2; exit 1; }
say()  { echo "==> $*"; }
warn() { echo "warning: $*" >&2; }

SKIP_PYI=0
NO_APPIMAGE=0
OUT=""
while [ $# -gt 0 ]; do
    case "$1" in
        --skip-pyinstaller) SKIP_PYI=1 ;;
        --no-appimage) NO_APPIMAGE=1 ;;
        --out) [ $# -ge 2 ] || die "--out needs a folder"; OUT="$2"; shift ;;
        -h|--help) sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) die "unknown option: $1 (see --help)" ;;
    esac
    shift
done

[ "$(uname -s)" = "Linux" ] || die "the AppImage must be built on Linux (use WSL from Windows: .\\tools\\build_appimage.ps1)."
[ "$(uname -m)" = "x86_64" ] || die "the bundled programs are x86_64 only (this computer is $(uname -m))."

# A Windows drive seen from WSL (/mnt/c/...) cannot hold Linux file permissions: build in a copy on the
# Linux side and bring the AppImage back. ADBFN_FORCE_COPY=1 forces this (used for testing).
if [ -z "${ADBFN_IN_COPY:-}" ] && { [[ "$ROOT" == /mnt/* ]] || [ "${ADBFN_FORCE_COPY:-0}" = 1 ]; }; then
    WORK="${ADBFN_COPY_DIR:-$HOME/.cache/adb-flash-next-build}"
    say "Copying the project to $WORK (a Windows drive cannot keep Linux permissions)..."
    mkdir -p "$WORK"
    tar -C "$ROOT" --exclude=./.git --exclude=./.venv --exclude=./.venv-linux --exclude=./build --exclude=./dist \
        --exclude=./tools/.cache -cf - . | tar -C "$WORK" -xf -
    ADBFN_IN_COPY=1 bash "$WORK/tools/build_appimage.sh" "$@" --out "${OUT:-$ROOT/dist}"
    exit $?
fi

OUT="${OUT:-$ROOT/dist}"
BUILD="$ROOT/build/linux"
APPDIR="$BUILD/AppDir"
APPLIB="$APPDIR/usr/lib/adb-flash-next"
VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"/\1/p' "$ROOT/src/adb_flash_next/config/constants.py" | head -n 1)"
[ -n "$VERSION" ] || die "could not read APP_VERSION from constants.py"
NAME="ADB_Flash_Next-${VERSION// /_}-x86_64.AppImage"

# ------------------------------------------------------------------ 1. the Linux programs
say "1/4  Linux programs"
bash "$ROOT/tools/setup_linux_tools.sh"

# ---------------------------------------------------------------------- 2. PyInstaller
PYI_DIST="$BUILD/pyi-dist"
if [ "$SKIP_PYI" = 1 ]; then
    say "2/4  PyInstaller skipped (--skip-pyinstaller)"
else
    say "2/4  PyInstaller"
    PYTHON="${PYTHON:-python3}"
    command -v "$PYTHON" >/dev/null || die "$PYTHON not found (sudo apt install python3 python3-venv)."
    VENV="$ROOT/.venv-linux"
    if [ ! -x "$VENV/bin/python" ]; then
        "$PYTHON" -m venv "$VENV" || die "could not create the virtual environment (sudo apt install python3-venv)."
    fi
    "$VENV/bin/python" -m pip install --quiet --upgrade pip
    "$VENV/bin/python" -m pip install --quiet -r "$ROOT/requirements.txt" -r "$ROOT/requirements-dev.txt" \
        || die "installing the Python packages failed."
    rm -rf "$PYI_DIST" "$BUILD/pyi-work"
    "$VENV/bin/python" -m PyInstaller --noconfirm --clean --name adb-flash-next \
        --distpath "$PYI_DIST" --workpath "$BUILD/pyi-work" --specpath "$BUILD" \
        --add-data "$ROOT/assets:assets" --paths "$ROOT/src" "$ROOT/main.py" \
        || die "PyInstaller failed."
fi
[ -x "$PYI_DIST/adb-flash-next/adb-flash-next" ] || die "$PYI_DIST/adb-flash-next/adb-flash-next not found."

# ------------------------------------------------------------------------ 3. the AppDir
say "3/4  AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/lib" "$APPDIR/usr/bin" "$APPDIR/usr/lib/extra" \
         "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps" \
         "$APPDIR/usr/share/adb-flash-next/udev"
cp -a "$PYI_DIST/adb-flash-next" "$APPLIB"

# The programs go in <app folder>/bin, where the app looks first (see core/bundled_tools.py).
mkdir -p "$APPLIB/bin"
cp -a "$ROOT/bin/linux/." "$APPLIB/bin/"
for f in "$APPLIB/bin/payload-dumper-go" "$APPLIB/bin/samsung-updater/usr/bin/brokkr" \
         "$APPLIB/bin/platform-tools/adb" "$APPLIB/bin/platform-tools/fastboot"; do
    [ -f "$f" ] || die "missing in the AppDir: ${f#$APPLIB/}"
    chmod +x "$f"
done
[ -f "$ROOT/THIRD_PARTY_NOTICES.md" ] && cp "$ROOT/THIRD_PARTY_NOTICES.md" "$APPLIB/"
[ -f "$ROOT/README.md" ] && cp "$ROOT/README.md" "$APPLIB/"
[ -d "$ROOT/licenses" ] && cp -a "$ROOT/licenses" "$APPLIB/licenses"

# Qt's X11 plugin needs these; many systems lack some of them (libxcb-cursor above all). Copy the ones the
# build computer has; they are used from usr/lib/extra by AppRun.
for soname in libxcb-cursor.so.0 libxcb-icccm.so.4 libxcb-image.so.0 libxcb-keysyms.so.1 \
              libxcb-render-util.so.0 libxcb-xinerama.so.0 libxcb-xkb.so.1 libxkbcommon-x11.so.0; do
    path="$(ldconfig -p 2>/dev/null | awk -v n="$soname" '$1 == n && /x86-64/ { print $NF; exit }')"
    if [ -n "$path" ]; then
        cp -L "$path" "$APPDIR/usr/lib/extra/"
    elif [ "$soname" = "libxcb-cursor.so.0" ]; then
        warn "libxcb-cursor0 is not installed here, so it cannot travel in the AppImage: users without it will not get a window (sudo apt install libxcb-cursor0, then build again)."
    else
        warn "$soname not found on this computer (not bundled)."
    fi
done

ln -s ../lib/adb-flash-next/adb-flash-next "$APPDIR/usr/bin/adb-flash-next"
install -m 0755 "$ROOT/packaging/linux/AppRun" "$APPDIR/AppRun"
install -m 0644 "$ROOT/packaging/linux/adb-flash-next.desktop" "$APPDIR/adb-flash-next.desktop"
install -m 0644 "$ROOT/packaging/linux/adb-flash-next.desktop" "$APPDIR/usr/share/applications/adb-flash-next.desktop"
install -m 0644 "$ROOT/packaging/linux/adb-flash-next.png" "$APPDIR/adb-flash-next.png"
install -m 0644 "$ROOT/packaging/linux/adb-flash-next.png" "$APPDIR/usr/share/icons/hicolor/256x256/apps/adb-flash-next.png"
ln -s adb-flash-next.png "$APPDIR/.DirIcon"
install -m 0644 "$ROOT/packaging/linux/51-adb-flash-next.rules" "$APPDIR/usr/share/adb-flash-next/udev/51-adb-flash-next.rules"
chmod -R a+rX "$APPDIR"

if [ "$NO_APPIMAGE" = 1 ]; then
    say "AppDir ready: $APPDIR  (--no-appimage)"
    exit 0
fi

# ----------------------------------------------------------------------- 4. AppImage
say "4/4  AppImage"
TOOL="$(command -v appimagetool || true)"
if [ -z "$TOOL" ]; then
    CACHE="$ROOT/tools/.cache"
    TOOL="$CACHE/appimagetool-x86_64.AppImage"
    if [ ! -x "$TOOL" ]; then
        command -v curl >/dev/null || die "curl is needed to download appimagetool (sudo apt install curl)."
        mkdir -p "$CACHE"
        say "Downloading appimagetool..."
        curl -fL --retry 3 -o "$TOOL" \
            "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage" \
            || { rm -f "$TOOL"; die "could not download appimagetool (no internet? put an 'appimagetool' in your PATH)."; }
        chmod +x "$TOOL"
    fi
fi
mkdir -p "$OUT"
rm -f "$OUT/$NAME"
# APPIMAGE_EXTRACT_AND_RUN lets appimagetool itself run on computers without FUSE.
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" "$APPDIR" "$OUT/$NAME" || die "appimagetool failed."
chmod +x "$OUT/$NAME"

say "Done: $OUT/$NAME ($(du -h "$OUT/$NAME" | cut -f1))"
echo "    Run it with:  chmod +x $NAME && ./$NAME     (needs FUSE 2: sudo apt install libfuse2, or run it with --appimage-extract-and-run)"
