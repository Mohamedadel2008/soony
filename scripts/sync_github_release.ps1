param(
    [string]$Message = "chore(soony): incremental update and release",
    [string]$Details = "",
    [string]$Version = "",
    [string]$RepoName = "soony",
    [string]$NotesFile = "",
    [string]$ZipOut = "",
    [switch]$IncludePackagedZip,
    [switch]$DryRun,
    [switch]$SkipGitHub
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ReleasePy = Join-Path $PSScriptRoot "release.py"

if (-not (Test-Path $ReleasePy)) {
    throw "Canonical release script not found: $ReleasePy"
}

$VenvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (Test-Path $VenvPython) {
    $PyExe = $VenvPython
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $PyExe = (Get-Command python).Source
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $PyExe = (Get-Command py).Source
} else {
    throw "Python interpreter not found. Run uv sync in backend/ first."
}

$argsList = @(
    $ReleasePy,
    "--repo-dir", $Root,
    "--repo-name", $RepoName,
    "--message", $Message
)
if ($Details) { $argsList += @("--details", $Details) }
if ($Version) { $argsList += @("--version", $Version) }
if ($NotesFile) { $argsList += @("--notes-file", $NotesFile) }
if ($ZipOut) { $argsList += @("--zip-out", $ZipOut) }
if ($IncludePackagedZip) { $argsList += "--include-packaged-zip" }
if ($DryRun) { $argsList += "--dry-run" }
if ($SkipGitHub) { $argsList += "--skip-github" }

& $PyExe @argsList
exit $LASTEXITCODE
