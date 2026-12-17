# Run only after a successful local assembleRelease. Secrets never enter Gradle.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$BuildRoot, [switch]$CreateSigningKey)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$mobile = Split-Path $PSScriptRoot
$unsigned = Join-Path $BuildRoot 'android\app\build\outputs\apk\release\app-release-unsigned.apk'
$tools = Join-Path $env:ANDROID_HOME 'build-tools\37.0.0'
$signer = Join-Path $tools 'apksigner.bat'
$keytool = Join-Path $env:JAVA_HOME 'bin\keytool.exe'
$private = Join-Path $env:LOCALAPPDATA 'AquaTrackSigning'
$key = Join-Path $private 'release.p12'
$vault = Join-Path $private 'release.dpapi'
$out = Join-Path $mobile 'release-output'
$appExpo = (Get-Content (Join-Path $mobile 'app.json') -Raw | ConvertFrom-Json).expo
$version = [string]$appExpo.version
$versionCode = [int]$appExpo.android.versionCode
$apk = Join-Path $out "AquaTrack-$version.apk"
foreach ($file in $unsigned,$signer,$keytool) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
$info = & (Join-Path $tools 'aapt.exe') dump badging $unsigned
if ($LASTEXITCODE -or !($info -match "^package: name='com\.didoyu\.aquatrack'") -or
    !($info -match "versionCode='$versionCode'") -or !($info -match "versionName='$([regex]::Escape($version))'") -or
    ($info -match '^application-debuggable') -or !($info -match "^application-label:'AquaTrack'")) {
    throw "Wrong package, version ($version / $versionCode), branding or debuggable APK"
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [IO.Compression.ZipFile]::OpenRead($unsigned)
try {
    $bundle = $archive.GetEntry('assets/index.android.bundle')
    if (!$bundle -or $bundle.Length -lt 1024) { throw 'Missing embedded JS bundle' }
    foreach ($abi in 'arm64-v8a','x86_64') {
        if (!$archive.GetEntry("lib/$abi/libreactnative.so")) { throw "Missing runtime for $abi" }
    }
} finally { $archive.Dispose() }
& (Join-Path $tools 'zipalign.exe') -c -P 16 4 $unsigned
if ($LASTEXITCODE) { throw 'APK alignment failed' }
if ($CreateSigningKey) {
    if (Test-Path -LiteralPath $private) { throw 'Signing folder already exists. Reuse it without -CreateSigningKey.' }
    New-Item -ItemType Directory -Path $private | Out-Null
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    & icacls.exe $private /inheritance:r /grant:r "*$($sid):(OI)(CI)F" | Out-Null
    if ($LASTEXITCODE) { throw 'Cannot restrict signing folder ACL' }
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $secret = ConvertTo-SecureString ([Convert]::ToBase64String($bytes)) -AsPlainText -Force
    [Array]::Clear($bytes,0,$bytes.Length)
    ConvertFrom-SecureString $secret | Set-Content -LiteralPath $vault -Encoding ASCII
}
if (!(Test-Path -LiteralPath $vault)) { throw 'No signing credential. Use -CreateSigningKey only for the initial signing identity.' }
$secret = Get-Content -LiteralPath $vault | ConvertTo-SecureString
$credential = New-Object System.Management.Automation.PSCredential('aquatrack', $secret)
try {
    $env:AQUA_SIGN_PASS = $credential.GetNetworkCredential().Password
    if ($CreateSigningKey) {
        & $keytool -genkeypair -keystore $key -storetype PKCS12 -storepass:env AQUA_SIGN_PASS -keypass:env AQUA_SIGN_PASS -alias aquatrack -keyalg RSA -keysize 3072 -validity 10000 -dname 'CN=AquaTrack Android Release'
        if ($LASTEXITCODE) { throw 'Release key generation failed' }
    }
    if (!(Test-Path -LiteralPath $key)) { throw 'Missing release key. Restore the original signing identity.' }
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    $staged = Join-Path $out ("pending-" + [guid]::NewGuid() + ".apk")
    & $signer sign --ks $key --ks-key-alias aquatrack --ks-pass env:AQUA_SIGN_PASS --v4-signing-enabled false --out $staged $unsigned
    if ($LASTEXITCODE) { throw 'Release signing failed' }
} finally {
    $env:AQUA_SIGN_PASS = $null
    $secret.Dispose()
}
& $signer verify --verbose --print-certs $staged
if ($LASTEXITCODE) { throw 'Release signature verification failed' }
Move-Item -LiteralPath $staged -Destination $apk -Force
Get-Item -LiteralPath $apk | Select-Object FullName,Length
Get-FileHash -LiteralPath $apk -Algorithm SHA256 | Format-List

