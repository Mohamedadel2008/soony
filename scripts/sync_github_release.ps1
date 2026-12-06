param(
    [string]$Message = "chore(soony): sync latest updates and build",
    [string]$Version = "",
    [string]$RepoName = "soony",
    [switch]$IncludePackagedZip
)

$ErrorActionPreference = "Stop"
$Root = "D:\Soony"
Set-Location $Root

if (-not (Test-Path ".git")) {
    git init -b main | Out-Null
}
if (-not (git config user.name)) {
    git config user.name "Soony AI" | Out-Null
}
if (-not (git config user.email)) {
    git config user.email "soony@local.mam" | Out-Null
}

# Safety guard: never stage live secrets in data/settings.json or active .swarm runtime files
if (Test-Path "data\settings.json") {
    git rm -r --cached --ignore-unmatch "data/settings.json" | Out-Null
}
git rm -r --cached --ignore-unmatch ".swarm" | Out-Null

if (-not $Version) {
    $stamp = Get-Date -Format "yyyy.MM.dd-HHmm"
    $Version = "v1.4.$stamp"
}

$releasesDir = Join-Path $Root "releases"
New-Item -ItemType Directory -Force -Path $releasesDir | Out-Null
$zipPath = Join-Path $releasesDir "soony-src-$Version.zip"
$manifestPath = Join-Path $releasesDir "versions.json"
$history = @()
if (Test-Path $manifestPath) {
    try { $history = @(Get-Content $manifestPath -Raw | ConvertFrom-Json) } catch { $history = @() }
}
$entry = [PSCustomObject]@{
    version    = $Version
    message    = $Message
    source_zip = $zipPath
    created_at = (Get-Date).ToString("o")
}
$history = @($entry) + @($history | Where-Object { $_.version -ne $Version } | Select-Object -First 29)
$history | ConvertTo-Json -Depth 4 | Set-Content -Path $manifestPath -Encoding UTF8

git add -A
$staged = git diff --cached --name-only
if ($staged) {
    git commit -m $Message | Out-Null
    Write-Output "COMMITTED: $Message"
} else {
    Write-Output "NO_NEW_CHANGES_TO_COMMIT"
}

$filesToZip = @(git ls-files | Where-Object { $_ -and $_ -notlike ".swarm/*" -and $_ -ne ".swarm" -and (Test-Path $_) })
if ($filesToZip.Count -gt 0) {
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
    Compress-Archive -Path $filesToZip -DestinationPath $zipPath -Force
}

$commitSha = (git rev-parse --short HEAD).Trim()
git tag -f $Version | Out-Null
Write-Output "LOCAL_TAG=$Version COMMIT=$commitSha ZIP=$zipPath"

$assets = @($zipPath)
$exeZip = Join-Path $releasesDir "soony-win-$Version.zip"
if ($IncludePackagedZip -and (Test-Path "D:\Soony\release-app\win-unpacked\Soony.exe")) {
    if (Test-Path $exeZip) { Remove-Item $exeZip -Force }
    Compress-Archive -Path "D:\Soony\release-app\win-unpacked\*" -DestinationPath $exeZip -Force
    $assets += $exeZip
    Write-Output "PACKAGED_ZIP=$exeZip"
}

$pyHelper = Join-Path $Root "scripts\github_release_helper.py"
$pyExe = "D:\Soony\backend\.venv\Scripts\python.exe"
if ((Test-Path $pyHelper) -and (Test-Path $pyExe)) {
    & $pyExe $pyHelper --repo-dir $Root --repo-name $RepoName --tag $Version --notes $Message @assets
    exit $LASTEXITCODE
}

$gh = Get-Command gh -ErrorAction SilentlyContinue
if (-not $gh) {
    Write-Output "GITHUB_SYNC_BLOCKED: gh CLI not found"
    exit 2
}

$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
$authCheck = & gh auth status 2>&1
$authExit = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($authExit -ne 0) {
    Write-Output "GITHUB_AUTH_REQUIRED: Run 'gh auth login' first, then re-run scripts\sync_github_release.ps1"
    exit 3
}

$remoteUrl = (git remote get-url origin 2>$null)
if (-not $remoteUrl) {
    gh repo create $RepoName --public --source $Root --remote origin --push
} else {
    git push -u origin main
}
git push origin $Version --force

gh release create $Version @assets --title "Soony $Version" --notes $Message
Write-Output "GITHUB_RELEASE_PUSHED=$Version"
