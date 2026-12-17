#!/usr/bin/env bash
# Unpacks the Linux programs from third_party/linux/ into bin/linux/, where the app looks for them:
#
#   bin/linux/platform-tools/                 adb, fastboot ...   (platform-tools-latest-linux.zip)
#   bin/linux/payload-dumper-go               (payload-dumper-go_*_linux_amd64.tar.gz)
#   bin/linux/samsung-updater/usr/bin/brokkr  Brokkr Flash, its AppImage unpacked (Brokkr-*-linux-x86_64.AppImage)
#   bin/linux/licenses/                       the licence / notice files that come with them
#
# Run it once before `python main.py` on Linux. tools/build_appimage.sh runs it for you.
#   bash tools/setup_linux_tools.sh [--force]        (--force unpacks again even if bin/linux already has them)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/third_party/linux"
DEST="$ROOT/bin/linux"
FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1

die() { echo "error: $*" >&2; exit 1; }
say() { echo "==> $*"; }
newest() { ls -1 $1 2>/dev/null | sort -V | tail -n 1; }   # newest file matching a glob (unquoted on purpose)

[ "$(uname -s)" = "Linux" ] || die "this script unpacks Linux programs and must run on Linux (or inside WSL)."
[ "$(uname -m)" = "x86_64" ] || die "the bundled programs are x86_64 only (this computer is $(uname -m))."
[ -d "$SRC" ] || die "$SRC not found."
for tool in unzip tar; do command -v "$tool" >/dev/null || die "'$tool' is required (sudo apt install unzip tar)."; done

mkdir -p "$DEST/licenses"
TMPS=()
cleanup() { [ ${#TMPS[@]} -gt 0 ] && rm -rf "${TMPS[@]}"; return 0; }
trap cleanup EXIT
newtmp() { local d; d="$(mktemp -d)"; TMPS+=("$d"); echo "$d"; }

# ---------------------------------------------------------------- platform-tools
ZIP="$(newest "$SRC/platform-tools-*-linux.zip")"
[ -n "$ZIP" ] || die "no platform-tools-*-linux.zip in $SRC"
if [ "$FORCE" = 1 ] || [ ! -x "$DEST/platform-tools/adb" ]; then
    say "platform-tools  <-  $(basename "$ZIP")"
    rm -rf "$DEST/platform-tools"
    T="$(newtmp)"
    unzip -q "$ZIP" -d "$T"
    mv "$T/platform-tools" "$DEST/platform-tools"
    for f in adb fastboot etc1tool hprof-conv make_f2fs make_f2fs_casefold mke2fs sqlite3; do
        if [ -f "$DEST/platform-tools/$f" ]; then chmod +x "$DEST/platform-tools/$f"; fi
    done
    if [ -f "$DEST/platform-tools/NOTICE.txt" ]; then cp "$DEST/platform-tools/NOTICE.txt" "$DEST/licenses/platform-tools-NOTICE.txt"; fi
else
    say "platform-tools already there (use --force to unpack again)"
fi
{ [ -x "$DEST/platform-tools/adb" ] && [ -x "$DEST/platform-tools/fastboot" ]; } || die "adb/fastboot missing after unpacking $ZIP"

# ------------------------------------------------------------- payload-dumper-go
TGZ="$(newest "$SRC/payload-dumper-go_*_linux_amd64.tar.gz")"
[ -n "$TGZ" ] || die "no payload-dumper-go_*_linux_amd64.tar.gz in $SRC"
if [ "$FORCE" = 1 ] || [ ! -x "$DEST/payload-dumper-go" ]; then
    say "payload-dumper-go  <-  $(basename "$TGZ")"
    T="$(newtmp)"
    tar -xzf "$TGZ" -C "$T"
    BIN="$(find "$T" -type f -name payload-dumper-go | head -n 1)"
    [ -n "$BIN" ] || die "payload-dumper-go is not inside $TGZ"
    install -m 0755 "$BIN" "$DEST/payload-dumper-go"
    LIC="$(find "$T" -type f -name 'LICENSE*' | head -n 1)"
    if [ -n "$LIC" ]; then cp "$LIC" "$DEST/licenses/payload-dumper-go-LICENSE.txt"; fi
else
    say "payload-dumper-go already there"
fi

# ------------------------------------------------------------------------ Brokkr
APPIMAGE="$(newest "$SRC/Brokkr-*-linux-x86_64.AppImage")"
[ -n "$APPIMAGE" ] || die "no Brokkr-*-linux-x86_64.AppImage in $SRC"
if [ "$FORCE" = 1 ] || [ ! -x "$DEST/samsung-updater/usr/bin/brokkr" ]; then
    say "samsung-updater (Brokkr)  <-  $(basename "$APPIMAGE")"
    T="$(newtmp)"
    cp "$APPIMAGE" "$T/brokkr.AppImage"
    chmod +x "$T/brokkr.AppImage"
    # --appimage-extract needs neither FUSE nor a display.
    ( cd "$T" && ./brokkr.AppImage --appimage-extract >/dev/null ) \
        || die "could not unpack $(basename "$APPIMAGE") (is /tmp mounted noexec? set TMPDIR to another folder)."
    [ -x "$T/squashfs-root/usr/bin/brokkr" ] || die "usr/bin/brokkr not found inside the unpacked AppImage."
    rm -rf "$DEST/samsung-updater"
    mv "$T/squashfs-root" "$DEST/samsung-updater"
    chmod -R u+rwX,go+rX "$DEST/samsung-updater"
else
    say "samsung-updater already there"
fi
cp "$ROOT/licenses/brokkr-flash-GPL-3.0.txt" "$DEST/licenses/" 2>/dev/null || true
cp "$ROOT/licenses/brokkr-flash-THIRD_PARTY_NOTICES.txt" "$DEST/licenses/" 2>/dev/null || true

say "Done. Linux programs are in $DEST"
