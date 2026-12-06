param(
    [string]$Message = "chore(soony): incremental update and release",
    [string]$Details = "",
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

# Safety guard: never stage live secrets in data/settings.json, license_codes_50.txt, or active .swarm runtime files
if (Test-Path "data\settings.json") {
    git rm -r --cached --ignore-unmatch "data/settings.json" | Out-Null
}
if (Test-Path "data\license_codes_50.txt") {
    git rm -r --cached --ignore-unmatch "data/license_codes_50.txt" | Out-Null
}
git rm -r --cached --ignore-unmatch ".swarm" ".swarm-worktrees" | Out-Null

# Compute next non-colliding version tag (never overwrite existing tags/releases)
$existingTags = @(git tag -l "v*")
$prevTag = ($existingTags | Where-Object { $_ -match '^v\d+\.\d+\.\d+' } | Sort-Object {
    if ($_ -match '^v(\d+)\.(\d+)\.(\d+)') { [int]$Matches[1]*1000000 + [int]$Matches[2]*1000 + [int]$Matches[3] } else { 0 }
} | Select-Object -Last 1)

if (-not $Version) {
    if ($prevTag -and $prevTag -match '^v(\d+)\.(\d+)\.(\d+)') {
        $Version = "v$($Matches[1]).$($Matches[2]).$([int]$Matches[3] + 1)"
    } else {
        $Version = "v1.4.6"
    }
}
while ($existingTags -contains $Version) {
    if ($Version -match '^v(\d+)\.(\d+)\.(\d+)$') {
        $Version = "v$($Matches[1]).$($Matches[2]).$([int]$Matches[3] + 1)"
    } else {
        $Version = "$Version.$(Get-Date -Format 'HHmmss')"
    }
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
    details    = $Details
    source_zip = $zipPath
    created_at = (Get-Date).ToString("o")
}
$history = @($entry) + @($history | Where-Object { $_.version -ne $Version } | Select-Object -First 49)
$history | ConvertTo-Json -Depth 4 | Set-Content -Path $manifestPath -Encoding UTF8

# Collect pending changes description & generate release notes BEFORE committing so working tree stays clean
git add -A
git reset HEAD -- "data/settings.json" "data/license_codes_50.txt" 2>$null | Out-Null
$stagedList = @(git diff --cached --name-status | ForEach-Object { "- ``$_``" })
$commitLogLines = if ($prevTag) {
    @(git log "$prevTag..HEAD" --oneline | ForEach-Object { "- $_" })
} else {
    @(git log -n 5 --oneline | ForEach-Object { "- $_" })
}
$changedFilesSection = if ($stagedList.Count -gt 0) {
    ($stagedList | Select-Object -First 60) -join "`n"
} else {
    "- بدون ملفات معدّلة جديدة"
}
$detailsSection = if ($Details.Trim()) { $Details.Trim() } else { $Message }
$notesFile = Join-Path $releasesDir "notes-$Version.md"
$releaseNotes = @"
## Soony $Version — ملخص التحديث

**العنوان:** $Message

### ما تم إضافته وتعديله:
$detailsSection

### سجل الالتزامات منذ الإصدار السابق ($prevTag):
$($commitLogLines -join "`n")

### الملفات المضافة والمعدلة في هذا الإصدار:
$changedFilesSection

> تم الاحتفاظ بجميع الإصدارات والملفات السابقة على المستودع دون حذف أو تعديل.
"@
Set-Content -Path $notesFile -Value $releaseNotes -Encoding UTF8

git add -A
git reset HEAD -- "data/settings.json" "data/license_codes_50.txt" 2>$null | Out-Null
$commitBody = if ($Details.Trim()) { "$Message`n`n$Details" } else { $Message }
$staged = git diff --cached --name-only
if ($staged) {
    git commit -m $commitBody | Out-Null
    Write-Output "COMMITTED: $Message"
} else {
    Write-Output "NO_NEW_CHANGES_TO_COMMIT"
}

$filesToZip = @(git ls-files | Where-Object { $_ -and $_ -notlike ".swarm*" -and (Test-Path $_ -PathType Leaf) })
if ($filesToZip.Count -gt 0) {
    if (Test-Path $zipPath) { Remove-Item $zipPath -Force }
    Compress-Archive -Path $filesToZip -DestinationPath $zipPath -Force
}

$commitSha = (git rev-parse --short HEAD).Trim()
git tag $Version | Out-Null
Write-Output "LOCAL_TAG=$Version COMMIT=$commitSha ZIP=$zipPath"

$assets = @($zipPath)
$setupExe = Get-ChildItem "D:\Soony\release-app\Soony-Setup-*.exe" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
if ($setupExe -and (Test-Path $setupExe.FullName)) {
    $assets += $setupExe.FullName
    Write-Output "SETUP_INSTALLER=$($setupExe.FullName)"
}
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
    & $pyExe $pyHelper --repo-dir $Root --repo-name $RepoName --tag $Version --notes-file $notesFile @assets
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
git push origin $Version

gh release create $Version @assets --title "Soony $Version" --notes-file $notesFile
Write-Output "GITHUB_RELEASE_PUSHED=$Version"
