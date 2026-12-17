<#
.SYNOPSIS
    Builds the Linux AppImage of ADB Flash Next (ADB_Flash_Next-<version>-x86_64.AppImage).

.DESCRIPTION
    The build itself is tools/build_appimage.sh. This script starts it:
      - on Linux (PowerShell 7, "pwsh") it runs it directly;
      - on Windows it runs it inside WSL (Windows Subsystem for Linux), because an AppImage can only be
        built on Linux. Install WSL once with:  wsl --install -d Ubuntu-22.04
        and, inside it:  sudo apt install python3 python3-venv unzip curl libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 libxcb-xkb1 libxkbcommon-x11-0

    What the build does: unpacks the Linux programs (adb, fastboot, payload-dumper-go, Brokkr) from
    third_party/linux, builds the app with PyInstaller, creates the AppDir and turns it into an AppImage with
    appimagetool (downloaded once into tools/.cache). The result is written to dist\.

.PARAMETER SkipPyInstaller
    Reuse the PyInstaller output of an earlier run (build/linux/pyi-dist) instead of building it again.

.PARAMETER NoAppImage
    Stop after creating the AppDir (build/linux/AppDir); do not create the .AppImage file.

.PARAMETER Out
    Folder for the finished AppImage (default: dist).

.EXAMPLE
    .\tools\build_appimage.ps1
.EXAMPLE
    pwsh tools/build_appimage.ps1 -Out ~/Downloads
#>
[CmdletBinding()]
param(
    [switch]$SkipPyInstaller,
    [switch]$NoAppImage,
    [string]$Out
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

# Windows PowerShell 5.1 has no $IsWindows; PowerShell 7 reports its platform.
$onWindows = ($PSVersionTable.PSEdition -eq "Desktop") -or ($PSVersionTable.Platform -eq "Win32NT")

$bashArgs = @()
if ($SkipPyInstaller) { $bashArgs += "--skip-pyinstaller" }
if ($NoAppImage) { $bashArgs += "--no-appimage" }

if (-not $onWindows) {
    if ($Out) { $bashArgs += @("--out", $Out) }
    if (-not (Get-Command bash -ErrorAction SilentlyContinue)) { throw "bash was not found." }
    & bash (Join-Path $repo "tools/build_appimage.sh") @bashArgs
    exit $LASTEXITCODE
}

# ---- Windows: run the same script inside WSL ---------------------------------------------------------------
if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw "WSL is needed to build an AppImage on Windows. Install it with:  wsl --install -d Ubuntu-22.04  (then restart and run this script again)."
}

function ConvertTo-BashQuoted([string]$text) { "'" + ($text -replace "'", "'\''") + "'" }

$wslRepo = (& wsl.exe wslpath -a ($repo -replace '\\', '/') | Out-String).Trim()
if (-not $wslRepo) { throw "WSL could not translate the folder $repo. Is a Linux distribution installed (wsl -l -v)?" }

if ($Out) {
    $fullOut = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Out)
    $wslOut = (& wsl.exe wslpath -a ($fullOut -replace '\\', '/') | Out-String).Trim()
    $bashArgs += @("--out", $wslOut)
}

$argText = ($bashArgs | ForEach-Object { ConvertTo-BashQuoted $_ }) -join " "
$command = "cd $(ConvertTo-BashQuoted $wslRepo) && bash tools/build_appimage.sh $argText"
Write-Host "Running the Linux build inside WSL..."
& wsl.exe bash -lc $command
if ($LASTEXITCODE -ne 0) { throw "The AppImage build failed (exit code $LASTEXITCODE)." }

$target = if ($Out) { $fullOut } else { Join-Path $repo "dist" }
Write-Host "Done. The AppImage is in $target"
