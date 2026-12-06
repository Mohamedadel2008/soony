param(
    [switch]$SkipInstaller,
    [switch]$SkipDir,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$SpecPath = Join-Path $BackendDir "soony-backend.spec"
$VersionFile = Join-Path $RepoRoot "VERSION"
$AppVersion = if (Test-Path $VersionFile) { (Get-Content $VersionFile -Raw).Trim() } else { "1.4.10" }

Write-Output "=== Soony Reproducible Build (v$AppVersion) ==="

# Stop running packaged processes cleanly so PyInstaller / Electron output files are unlocked
Get-Process -Name "Soony", "soony-backend" -ErrorAction SilentlyContinue | ForEach-Object {
    Write-Output "Stopping running process: $($_.ProcessName) (PID $($_.Id))"
    Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
}

if ($Clean) {
    foreach ($cleanDir in @(
        (Join-Path $BackendDir "build"),
        (Join-Path $BackendDir "dist"),
        (Join-Path $FrontendDir "dist")
    )) {
        if (Test-Path $cleanDir) {
            Remove-Item $cleanDir -Recurse -Force
        }
    }
}

# 1. Build PyInstaller backend first using portable spec
if (-not (Test-Path $SpecPath)) {
    throw "PyInstaller spec not found: $SpecPath"
}

$PyInstallerExe = Join-Path $BackendDir ".venv\Scripts\pyinstaller.exe"
$UvCmd = Get-Command uv -ErrorAction SilentlyContinue

Push-Location $BackendDir
try {
    Write-Output "[1/3] Building backend via PyInstaller ($SpecPath)..."
    if (Test-Path $PyInstallerExe) {
        & $PyInstallerExe -y $SpecPath
    } elseif ($UvCmd) {
        & $UvCmd.Source run pyinstaller -y $SpecPath
    } else {
        throw "PyInstaller not found at $PyInstallerExe and 'uv' is not installed. Run 'uv sync' in backend/."
    }
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

$BackendExe = Join-Path $BackendDir "dist\soony-backend\soony-backend.exe"
if (-not (Test-Path $BackendExe)) {
    throw "Expected backend executable missing after PyInstaller build: $BackendExe"
}
Write-Output "Backend bundle ready: $BackendExe"

# 2. Build & package Electron app
Push-Location $FrontendDir
try {
    if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
        Write-Output "Installing frontend dependencies via npm ci..."
        npm ci
        if ($LASTEXITCODE -ne 0) { throw "npm ci failed with exit code $LASTEXITCODE" }
    }

    if (-not $SkipDir) {
        Write-Output "[2/3] Packaging unpacked Electron directory (npm run pack:dir)..."
        npm run pack:dir
        if ($LASTEXITCODE -ne 0) { throw "npm run pack:dir failed with exit code $LASTEXITCODE" }
    }

    if (-not $SkipInstaller) {
        Write-Output "[3/3] Packaging Windows NSIS installer (npm run pack:installer)..."
        npm run pack:installer
        if ($LASTEXITCODE -ne 0) { throw "npm run pack:installer failed with exit code $LASTEXITCODE" }
    }
} finally {
    Pop-Location
}

Write-Output "=== Build Complete ==="
if (-not $SkipDir) {
    $UnpackedExe = Join-Path $RepoRoot "release-app\win-unpacked\Soony.exe"
    if (Test-Path $UnpackedExe) { Write-Output "Unpacked App: $UnpackedExe" }
}
if (-not $SkipInstaller) {
    $Installer = Get-ChildItem (Join-Path $RepoRoot "release-app\Soony-Setup-*.exe") -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if ($Installer) { Write-Output "NSIS Installer: $($Installer.FullName)" }
}
