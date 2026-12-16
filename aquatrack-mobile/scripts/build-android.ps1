[CmdletBinding()]
param(
    [switch]$CreateSigningKey,
    [string]$Stage = ("C:\aq" + [guid]::NewGuid().ToString('N').Substring(0,6))
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
Set-Location -LiteralPath (Split-Path $PSScriptRoot)
if (!$env:ANDROID_HOME) { $env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk" }
if (!$env:JAVA_HOME) { $env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jbr' }
$env:Path = "$env:JAVA_HOME\bin;$env:ANDROID_HOME\platform-tools;$env:Path"
$env:EXPO_NO_DOTENV = '1'
$env:EXPO_NO_TELEMETRY = '1'
$env:EXPO_OFFLINE = '1'
$env:CI = '1'
$env:AQUATRACK_LOCAL_RELEASE = '1'
$env:NODE_OPTIONS = '--max-old-space-size=2048'
if (!(Test-Path 'google-services.json')) { throw 'Restore the private Firebase Android client config first.' }
$clients = (Get-Content google-services.json -Raw | ConvertFrom-Json).client
if ('com.didoyu.aquatrack' -notin $clients.client_info.android_client_info.package_name) { throw 'Firebase Android package mismatch' }
if ($Stage -notmatch '^[a-zA-Z]:\\[a-zA-Z0-9_-]{1,9}$') { throw 'Use a new short drive-root build directory.' }
# Never clean or overwrite an existing native project or a previous staging directory.
New-Item -ItemType Directory -Path $Stage -ErrorAction Stop | Out-Null
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
& icacls.exe $Stage /inheritance:r /grant:r "*$($sid):(OI)(CI)F" | Out-Null
if ($LASTEXITCODE) { throw 'Could not restrict staging directory permissions.' }
Write-Host "Private Android staging directory: $Stage"
Copy-Item -Path api,app,assets,components,constants,hooks,models,store,utils,plugins,app.config.ts,app.json,package.json,package-lock.json,tsconfig.json,google-services.json -Destination $Stage -Recurse
Set-Location -LiteralPath $Stage
& npm.cmd ci --include=dev --prefer-offline --no-audit --no-fund
if ($LASTEXITCODE) { throw 'Locked dependency installation failed' }
$env:NODE_ENV = 'production'
& .\node_modules\.bin\expo.cmd prebuild --platform android --no-install
if ($LASTEXITCODE) { throw 'Expo prebuild failed' }
Push-Location android
try {
    & .\gradlew.bat :app:assembleRelease '-PreactNativeArchitectures=arm64-v8a,x86_64' '-Porg.gradle.jvmargs=-Xmx2560m -XX:MaxMetaspaceSize=640m' '-Pkotlin.compiler.execution.strategy=in-process' --max-workers=1 --no-parallel --console=plain --no-daemon
    if ($LASTEXITCODE) { throw 'Gradle release build failed' }
} finally { Pop-Location }
& "$PSScriptRoot\sign-android.ps1" -BuildRoot $Stage -CreateSigningKey:$CreateSigningKey

