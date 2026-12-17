# Builds:  dist\ADB Flash Next\ADB Flash Next.exe
# Run from anywhere:  .\tools\build_exe.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "The virtual environment .venv was not found in $(Get-Location)." }

New-Item -ItemType Directory -Force assets | Out-Null
& $py -m pip install --quiet -r requirements.txt -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "Installing the build tools failed." }

# Use a ready-made assets\app.ico if there is one, otherwise create it from assets\logo.png.
if (-not (Test-Path "assets\app.ico")) {
    if (Test-Path "assets\logo.png") {
        & $py tools\make_icon.py
        if ($LASTEXITCODE -ne 0) { throw "Creating the icon failed." }
    } else {
        Write-Warning "No assets\app.ico and no assets\logo.png: the exe will get the default icon."
    }
}
$binArgs = @()
if (Test-Path "bin") {
    # bin\linux holds the Linux programs (unpacked from third_party\linux); they have no place in the Windows build.
    # (outside build\ on purpose: pyinstaller --clean empties that folder)
    $binStage = Join-Path ([System.IO.Path]::GetTempPath()) "adb-flash-next-bin-windows"
    if (Test-Path $binStage) { Remove-Item $binStage -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $binStage | Out-Null
    robocopy "bin" $binStage /E /XD linux /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Could not prepare the bin folder (robocopy exit code $LASTEXITCODE)." }
    $binArgs = @("--add-data", "$binStage;bin")
}
$samsungDir = $null
foreach ($candidate in @("bin\samsung-updater\bin", "bin\samsung-updater")) {
    if ((Test-Path "$candidate\samsung-updater.exe") -or (Test-Path "$candidate\brokkr.exe")) { $samsungDir = $candidate; break }
}
if ($null -eq $samsungDir) {
    Write-Warning "samsung-updater.exe not found in bin\samsung-updater\bin: the build will have no Samsung engine (see bin\README.txt)."
} elseif (-not (Test-Path "$samsungDir\Qt6Core.dll")) {
    Write-Warning "$samsungDir\Qt6Core.dll not found: keep the WHOLE Brokkr portable folder, not only the .exe."
}
$iconArgs = @()
if (Test-Path "assets\app.ico") { $iconArgs = @("--icon", "assets\app.ico") }

& $py -m PyInstaller --noconfirm --clean --windowed --name "ADB Flash Next" @iconArgs @binArgs `
    --add-data "assets;assets" --paths src main.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

Copy-Item THIRD_PARTY_NOTICES.md "dist\ADB Flash Next\THIRD_PARTY_NOTICES.md" -Force
if (Test-Path "licenses") { Copy-Item licenses "dist\ADB Flash Next\licenses" -Recurse -Force }

$exe = "dist\ADB Flash Next\ADB Flash Next.exe"
if (-not (Test-Path $exe)) { throw "The build finished but $exe was not created." }
Write-Host ""
Write-Host "Done: $((Resolve-Path $exe).Path)" -ForegroundColor Green
