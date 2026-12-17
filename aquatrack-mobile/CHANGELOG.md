# AquaTrack Mobile Changelog

All notable changes to the AquaTrack mobile app are recorded here.
APK builds use the version from `app.json` (`release-output/AquaTrack-<version>.apk`).

## [1.2.0] - 2026-12-17 (Android versionCode 3)

### Added
- **Manual COWD Bill Calculator & Consistency Check:** Consumers can now manually enter water usage (`cu.m` or `Liters`), prefill from the device's current month total, compare against an optional paper COWD bill (`₱`), and preview an optional COWD rate increase (`%`) with full tier breakdown via `/api/billing/calculate/`.

### Improved
- **Consistent breadcrumbs & page headers:** Standardized every tab's breadcrumb (`AQUATRACK · HOME`, `USAGE`, `LEAKS`, `ALERTS`, `BILLING`, `ADMIN · DASHBOARD`, `ADMIN · DEVICES`), fixed menu button vertical alignment across screens, and added keyboard avoidance to `Page`.

## [1.1.0] - 2026-12-17 (Android versionCode 2)

### Added
- **In-app Android updater:** Tapping **Update app** in the menu now checks GitHub Releases against the installed version, shows release notes, downloads the signed APK in-app with a progress bar, verifies package identity (and SHA-256 when listed in release notes), and launches Android's system update prompt.
- **Change password:** Signed-in users can now change their password directly from the AquaTrack menu (`POST /api/auth/change-password/`) with current-password verification, 12-character minimum check, confirmation matching, and show/hide toggles.
- **App versioning:** Added version tracking (`app.json`, `package.json`, `constants/version.ts`, `scripts/bump-version.ps1`) and visible version info in the app menu and sign-in footer.

### Improved
- **Login & Registration UI and keyboard handling:** Enabled Android and iOS keyboard avoidance (`KeyboardAvoidingView behavior="padding"`), auto-scrolling to the active input field, keyboard Next/Done navigation, Sign in / Create account tabs, clear field labels, compact side-by-side registration rows, and active input focus styling.
- **Auth token refresh:** Authenticated `/auth/` endpoints such as `/auth/change-password/` now refresh expired access tokens automatically.

## [1.0.0] - 2026-12-16 (Android versionCode 1)

### Added
- Initial standalone Android release (`AquaTrack-1.0.0.apk`) with local LAN hub connection (`aquatrack.local` / private IPv4 fallback), login & registration, homeowner water monitoring dashboard, leak alerts, billing, device diagnostics, admin views, and light/dark themes.
