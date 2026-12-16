# AquaTrack Phase 3 implementation report

## Starting point and build choice

The Expo project already had AquaTrack icons and splash artwork, the com.didoyu.aquatrack identity, a matching private Firebase client file and a development-client EAS profile. It had no verified local release artifact. The December 15 short-path log ended after Metro generated 1,712 modules and 50 assets, with neither Gradle success nor failure recorded. On resumption there was no active build or APK. I treated this as an interrupted build, matched staged mobile sources to the workspace and resumed Gradle in C:\aq3 without cleaning.

Local Expo prebuild and the Gradle wrapper produce a sideloadable APK without an EAS upload or a cloud signing account. The isolated copy excludes .env files and unrelated project data. Windows Ninja encountered long object paths even in a short directory. The Expo plugin sets CMAKE_OBJECT_PATH_MAX to 250 via a CMake project include. Gradle uses one worker, in-process Kotlin and a 2560 MiB heap to limit pressure on this machine.

## Phase 3 file inventory

Paths below are relative to aquatrack-mobile unless marked as repository root. Earlier work remains in place.

- Added plugins/AquaLan.kt and plugins/withLanRelease.js for Android network and release build configuration.
- Added scripts/build-android.ps1, scripts/sign-android.ps1 and scripts/emulator-smoke.py for staging, signing and isolated UI verification.
- Added eslint.config.js. Updated .gitignore, app.json, package.json and package-lock.json for artifact exclusions, configuration, scripts, lint and compatible dependencies.
- Updated api/client.ts, store/connection.ts and utils/pushNotifications.ts for imports, app/_layout.tsx for readiness subscription, components/AnimatedSplash.tsx for lazy animation state, components/AdminDashboardScreen.tsx for selection handling and components/PushRegistration.tsx for effect dependencies.
- Added AQUATRACK_ANDROID_INSTALLATION.md and AQUATRACK_PHASE_3_IMPLEMENTATION_REPORT.md at repository root. The signed APK goes in ignored release-output. Native intermediates and private signing material stay outside Git.

## Windows reproduction

1. Use PowerShell from the repository root on Windows 11. Recorded tools include Node 24.14, npm 11.9, Android Studio JBR 21.0.7, Gradle wrapper 9.4.1 and AGP 9.2.1. Install Android SDK command-line tools and platform-tools. Set the following paths in this shell and accept SDK licenses interactively if needed.

```powershell
Set-Location aquatrack-mobile
$env:JAVA_HOME = 'C:\Program Files\Android\Android Studio\jbr'
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
$env:Path = "$env:JAVA_HOME\bin;$env:ANDROID_HOME\platform-tools;$env:Path"
& "$env:ANDROID_HOME\cmdline-tools\latest\bin\sdkmanager.bat" "--sdk_root=$env:ANDROID_HOME" 'platforms;android-37.0' 'build-tools;37.0.0' 'ndk;27.1.12297006' 'cmake;3.22.1'
```

2. Restore the authorized google-services.json for this package locally. Keep it out of Git. Use the original Windows signing account. Archive the previous verified APK separately before rebuilding the same version. Run these commands with access to the package registries or populated caches.

```powershell
npm.cmd ci --include=dev
npm.cmd test
npm.cmd run typecheck
npm.cmd run lint -- --no-cache
npx.cmd expo install --check
npx.cmd expo-doctor
npm.cmd run apk
```

3. The script creates a new private short drive-root directory, runs locked npm install, Android prebuild, assembleRelease and local signing. Only for an entirely new distribution identity use `npm.cmd run apk -- -CreateSigningKey` in place of the last command. A different signing key cannot update this release. Keep an encrypted offline backup of the original PKCS12 and its credential using an approved password manager. The local DPAPI file is tied to the Windows account. Do not rely solely on copying it to another machine.
4. For an interrupted build only, verify the stage still matches the source and dependencies. Resume from aquatrack-mobile with the existing stage in the same PowerShell environment.

```powershell
$env:EXPO_NO_DOTENV='1'
$env:EXPO_NO_TELEMETRY='1'
$env:EXPO_OFFLINE='1'
$env:CI='1'
$env:AQUATRACK_LOCAL_RELEASE='1'
$env:NODE_ENV='production'
$env:NODE_OPTIONS='--max-old-space-size=2048'
Push-Location C:\aq3\android
try {
  .\gradlew.bat :app:assembleRelease '-PreactNativeArchitectures=arm64-v8a,x86_64' '-Porg.gradle.jvmargs=-Xmx2560m -XX:MaxMetaspaceSize=640m' '-Pkotlin.compiler.execution.strategy=in-process' --max-workers=1 --no-parallel --console=plain --no-daemon
  if ($LASTEXITCODE) { throw 'Assembly failed' }
} finally { Pop-Location }
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File scripts/sign-android.ps1 -BuildRoot C:\aq3
```

5. Verify the resulting file independently. Compare the certificate to the trusted release identity. File hashes identify individual artifacts and can differ across rebuilds.

```powershell
$apk='release-output\AquaTrack-1.0.0.apk'
$tools="$env:ANDROID_HOME\build-tools\37.0.0"
& "$tools\apksigner.bat" verify --verbose --print-certs $apk
& "$tools\aapt.exe" dump badging $apk
& "$tools\zipalign.exe" -c -P 16 4 $apk
Get-FileHash $apk -Algorithm SHA256
```

## Release results

- December 16, 2026. Gradle BUILD SUCCESSFUL in 5m 36s on resume, 463 tasks executed and 300 up-to-date. Release lint passed. Gradle reported deprecated features that require review before Gradle 10 and multiple Kotlin daemon sessions.
- [AquaTrack-1.0.0.apk](aquatrack-mobile/release-output/AquaTrack-1.0.0.apk) in aquatrack-mobile/release-output, 59,446,355 bytes.
- File SHA-256 `1F28CA9CA2997BE8197C85E8C762593EE3414CA8B3D9130E657EAC422E5BAF4C`
- Certificate SHA-256 `6967b20e310981db5daa8225ddce7b87f10cfeb4a82e343c670b01d233945f7d`
- One local RSA 3072-bit signer. Android apksigner verified v2 and v3. The new identity lives under %LOCALAPPDATA%\AquaTrackSigning with restricted permissions. No private key in the project.
- Signed APK verified by aapt as AquaTrack, com.didoyu.aquatrack 1.0.0 (1), min SDK 24, target 36, compile 37, arm64-v8a and x86_64. No application-debuggable flag. ZIP inspection found assets/index.android.bundle (3,819,264 bytes). Native React Native libraries present for both ABIs. Signed zipalign check passed.

## Software validation

Phase 3 checks passed with the aligned lockfile including Expo 58.1.3 and React Native 0.88.2. Node connection tests passed 5/5 covering validation, saved fallback, session isolation, refresh and reconnection. TypeScript, Expo lint, Expo public configuration, dependency tree, Expo dependency check and expo-doctor (20/20) passed. npm audit still reported three moderate findings in the minimatch and Expo tooling chain. The forced remediation proposed a major SDK downgrade and was skipped. Review upstream fixes before wider distribution.

## Emulator validation

Android Emulator 36.1.9 with AEHD, dedicated AquaRelease API 36 Google Play x86_64, two virtual CPUs, 1664 MiB RAM, software graphics. The signed release installed with adb and opened its first connection screen. No Expo Go package, Metro listener on port 8081 or adb reverse mapping was present. Android System UI briefly stopped responding during first boot. The first automation run entered a duplicated digit under load and failed before reaching the fixture. The harness now checks field content before submission.

Early HTTP/1.0 runs had intermittent failures after the server received health or household requests. The precise cause was not isolated. The final fixture uses HTTP/1.1 with Content-Length. Verify the actual hub response path on a phone, including connection close behavior. A UI selector initially chose the chart filter and was corrected to use the bottom navigation label. The same signed APK was used throughout.

The final run passed the initial disconnected state, manual private-IP fallback, health check, login, dashboard, monthly usage (300 L), billing forecast (QA tariff and 123.00) and force-stop/relaunch with fresh authenticated requests using the persisted backend and session. Repeated HTTP 503 responses and dropped TCP connections separately produced the disconnected screen. Each time, restoring the fixture resulted in automatic health verification and a fresh authenticated dashboard fetch. The entire successful run recorded exactly one login. No physical Wi-Fi switch was simulated. Installed package flags also confirmed no DEBUGGABLE flag. ALLOW_BACKUP was present. Verify SecureStore backup exclusions and restore behavior before distribution. The emulator was shut down after testing.

Reproduce with a fresh dedicated test AVD named AquaRelease using the Android 36 Google Play x86_64 image. From aquatrack-mobile with the SDK environment above, start it in one shell and wait for boot. Use the same ANDROID_AVD_HOME used to create it. For this run that directory was %TEMP%\aqua-phase3-qa\avd.

```powershell
$env:ANDROID_AVD_HOME="$env:TEMP\aqua-phase3-qa\avd"
& "$env:ANDROID_HOME\emulator\emulator.exe" -avd AquaRelease -port 5584 -memory 1664 -cores 2 -no-snapshot -no-audio -no-window -no-boot-anim -gpu swiftshader_indirect -camera-back none -camera-front none -dns-server 127.0.0.1
```

In another configured shell, confirm the serial belongs to the dedicated test AVD before proceeding. Python 3 uses only its standard library. Start each independent test run with a fresh test profile. Credentials are randomized per process. To reset only a disposable AquaRelease test installation between runs, confirm the AVD name first and run `adb -s emulator-5584 shell pm clear com.didoyu.aquatrack`. This erases that emulator app's settings and tokens.

```powershell
adb -s emulator-5584 emu avd name
adb -s emulator-5584 shell input keyevent 82
adb -s emulator-5584 install -r release-output/AquaTrack-1.0.0.apk
adb -s emulator-5584 shell wm size 720x1560
adb -s emulator-5584 shell wm density 290
adb -s emulator-5584 shell settings put global window_animation_scale 0
adb -s emulator-5584 shell settings put global transition_animation_scale 0
adb -s emulator-5584 shell settings put global animator_duration_scale 0.5
adb -s emulator-5584 shell settings put secure show_ime_with_hard_keyboard 0
adb -s emulator-5584 shell settings put system screen_off_timeout 1800000
python -B -u scripts/emulator-smoke.py
adb -s emulator-5584 emu kill
```

The [emulator host alias](https://developer.android.com/studio/run/emulator-networking-address) 10.0.2.2:18432 reaches a synthetic HTTP fixture bound to 127.0.0.1. The fixture checks Host, health requests without authorization, generated credentials and bearer tokens. It does not exercise Django, real billing calculations, native multicast delivery or a physical radio.

## Network behavior and limits

The release plugin installs the Android React Native OkHttp factory before React Native loads. The network security configuration denies cleartext by default. For API traffic the factory handles .local names and RFC1918 IPv4 addresses, restricts resolution to private IPv4, rejects proxied HTTP routes and disables redirects. It uses an internal .aqua-ip.invalid alias for numeric cleartext with the original Host header and an in-process address mapping. This avoids permitting general cleartext to arbitrary domains. It is specific to this client, not a device firewall. HTTPS integrations such as existing notification services remain separate.

Android system [mDNS resolution](https://source.android.com/docs/core/ota/modular-system/dns-resolver) depends on device software and multicast availability. The app tries aquatrack.local and offers private IPv4 fallback. There is no native service browser. Review [LAN permission requirements](https://developer.android.com/privacy-and-security/local-network-permission) before raising the target SDK. [Android network security configuration](https://developer.android.com/privacy-and-security/security-config) does not encrypt HTTP. Use a trusted isolated LAN for development. A malicious LAN peer could impersonate the hub or read tokens. Do not expose port 8000 publicly. Push delivery may need external connectivity and Firebase setup. No push delivery or iPhone test was performed. The existing Expo Go development path remains available via `npx.cmd expo start --go --lan`.

## Installation and physical acceptance

See [homeowner installation guide](AQUATRACK_ANDROID_INSTALLATION.md). Obtain the signed file and its checksum from a trusted installer, join the hub's household Wi-Fi, open the APK in Files, allow installation for that source only if required, install and restore the permission. Launch AquaTrack, wait for the hub check, use the private address if needed and sign in.

**All physical checks below are pending.** Record handset model, ABI, Android version, app version, date and actual result for each. Use an approved test account and hub. Avoid capturing credentials in evidence.

- [ ] Verify the file hash and signing certificate, install on ARM64 with Play Protect enabled and check icon, splash, layout and keyboard behavior.
- [ ] Turn off the development laptop and mobile data. Launch without Expo Go or Metro. Verify the first connection, login and dashboard work without internet on household Wi-Fi.
- [ ] Verify aquatrack.local on a multicast-capable router. With multicast unavailable, try an invalid address and then the hub's actual private IP. Confirm retry, saved settings and correct port.
- [ ] Reject public addresses. Switch between authorized test endpoints and confirm sign-out without sending the old credentials to the new endpoint.
- [ ] Try invalid then valid login. Check dashboard readings, timestamps, monthly usage, current bill and forecast against authorized reference values. Review alerts with notification permission denied.
- [ ] Force-stop and relaunch, then reboot the phone. Confirm the saved address and session. Test token renewal and explicit logout.
- [ ] Toggle phone Wi-Fi briefly, then for a sustained outage. Confirm disconnected status and automatic recovery without another login. Repeat after an approved network change and DHCP renewal.
- [ ] Check same-key upgrade and persistence using a newer test build. Check notification delivery separately with permission granted where configured.

## Rollback

Stop distributing a failed build. Keep the last trusted APK, checksum and signing identity. Prefer rebuilding the previously validated mobile source with a higher versionCode and the original key. Android may reject downgrades or mismatched signatures. Only with owner consent, uninstall the test app in Settings, reinstall the prior trusted package and reconnect and sign in. Uninstall clears local settings and tokens. No hub changes, database migration or firmware rollback is required. For development, use a separate clean checkout with the previous mobile lockfile and configuration. Preserve unrelated workspace edits and the signing backup.

