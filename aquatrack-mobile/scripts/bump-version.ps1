[CmdletBinding()]
param(
    [ValidateSet('patch', 'minor', 'major')]
    [string]$Type = 'patch',
    [string]$Version
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$mobile = Split-Path $PSScriptRoot
$appJsonPath = Join-Path $mobile 'app.json'
$pkgJsonPath = Join-Path $mobile 'package.json'
$lockJsonPath = Join-Path $mobile 'package-lock.json'

$appText = Get-Content -LiteralPath $appJsonPath -Raw
$appData = $appText | ConvertFrom-Json
$currentVersion = [string]$appData.expo.version
$currentCode = [int]$appData.expo.android.versionCode

if ($Version) {
    if ($Version -notmatch '^\d+\.\d+\.\d+$') {
        throw "Version must follow semantic versioning (MAJOR.MINOR.PATCH), got '$Version'."
    }
    $nextVersion = $Version
} else {
    $parts = $currentVersion.Split('.') | ForEach-Object { [int]$_ }
    if ($parts.Count -ne 3) {
        throw "Current app.json version '$currentVersion' is not MAJOR.MINOR.PATCH."
    }
    switch ($Type) {
        'major' { $parts[0]++; $parts[1] = 0; $parts[2] = 0 }
        'minor' { $parts[1]++; $parts[2] = 0 }
        'patch' { $parts[2]++ }
    }
    $nextVersion = "$($parts[0]).$($parts[1]).$($parts[2])"
}

$nextCode = $currentCode + 1

function Replace-FirstMatch([string]$Path, [string]$Pattern, [string]$Replacement) {
    $content = Get-Content -LiteralPath $Path -Raw
    $regex = [regex]$Pattern
    if (!$regex.IsMatch($content)) {
        throw "Could not find pattern '$Pattern' in $Path"
    }
    $updated = $regex.Replace($content, $Replacement, 1)
    [System.IO.File]::WriteAllText($Path, $updated, (New-Object System.Text.UTF8Encoding($false)))
}

Replace-FirstMatch $appJsonPath '"version":\s*"[^"]+"' "`"version`": `"$nextVersion`""
Replace-FirstMatch $appJsonPath '"versionCode":\s*\d+' "`"versionCode`": $nextCode"
Replace-FirstMatch $pkgJsonPath '"version":\s*"[^"]+"' "`"version`": `"$nextVersion`""

if (Test-Path -LiteralPath $lockJsonPath -PathType Leaf) {
    $lockContent = Get-Content -LiteralPath $lockJsonPath -Raw
    $lockRegex = [regex]'"name":\s*"aquatrack-mobile",\r?\n(\s*)"version":\s*"[^"]+"'
    $lockUpdated = $lockRegex.Replace($lockContent, "`"name`": `"aquatrack-mobile`",`n`$1`"version`": `"$nextVersion`"", 2)
    [System.IO.File]::WriteAllText($lockJsonPath, $lockUpdated, (New-Object System.Text.UTF8Encoding($false)))
}

Write-Host "Updated AquaTrack mobile version: $currentVersion (build $currentCode) -> $nextVersion (build $nextCode)"
Write-Host "Remember to record the release notes in CHANGELOG.md before running 'npm run apk'."
