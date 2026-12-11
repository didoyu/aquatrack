# AquaTrack Mobile

React Native app for AquaTrack, built with Expo SDK 58 and Expo Router. It uses the existing Django REST API; it does not create a second backend.

## Stack

- Expo SDK 58 / React Native 0.88
- Expo Router for navigation
- Axios for API requests and JWT refresh
- Zustand for the local authentication session and household selection
- TanStack Query for server data caching and refetching
- Expo SecureStore for access and refresh tokens

## Connect to the backend

For a physical phone, set `EXPO_PUBLIC_API_URL` in `.env.local` to the computer's current LAN IP and keep the phone and computer on the same Wi-Fi. Do not use `localhost` from Expo Go on a physical phone. This computer currently uses `http://192.168.1.8:8000/api`; the LAN IP can change, so use the address printed by `start.mjs` if it differs. The app requires this variable rather than falling back to a stale IP.

For this workspace, the current LAN URL is:

```text
http://192.168.1.8:8000/api
```

For the Android Studio emulator, use `http://10.0.2.2:8000/api` instead. `.env.local` is ignored by Git.

## Run on Expo Go

1. Apply database changes, then start the backend so it listens on the LAN interface. In PowerShell:

```powershell
cd aquatrack-backend
.\.venv\Scripts\python.exe manage.py migrate
$env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1,192.168.1.8"
.\.venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```

If your `.env` sets `DJANGO_ALLOWED_HOSTS`, include the computer's current LAN IP there too. Firewall restrictions are deferred until deployment; for local testing, keep both devices on the same trusted Wi-Fi.

2. In another terminal, start Expo (restart it with `--clear` after changing `.env.local` so the new API URL is bundled):

```powershell
cd aquatrack-mobile
npm start -- --lan --clear
```

3. Update Expo Go on your phone to the latest version, then scan the QR code. The phone and development computer must be on the same network. Press `a` in the Expo terminal to open an Android emulator if one is installed.

Create a homeowner account in the app or sign in with an existing account. Public registration always creates a homeowner account. The superuser admin console remains in the web app.

## Mobile features

- Login and homeowner registration with show/hide password controls, capitalized name initials, an 8-character minimum password, and separate zone, barangay, municipality/city, and province fields
- Top-left app menu with logout, a saved dark-mode preference, and an "Update app" link to the project's GitHub Releases page
- Securely persisted JWT session and access-token refresh
- Dashboard polling continues in the background without showing a refresh spinner; the spinner appears only during a manual pull-to-refresh
- Household dashboard with 3-second refresh, current flow, cumulative meter volume, per-sensor status, and pull-to-refresh
- Superuser admin dashboard with selectable household users, dashboard metrics, monthly comparisons, sensor readings, and a separate Devices & logs screen with live diagnostics
- Monthly comparisons for water consumption and estimated bills (totals) plus average pressure and flow, with daily/weekly summaries and recent readings
- Leak warnings, recommended checklists, and inspect/resolve/false-alarm actions
- Household alerts with mark-as-read
- Phone push notifications and optional email alerts through Away Mode
- Current bill-to-date amount, month-end forecast, and COWD rate-tier breakdown

## Push and email alerts

Push notifications are delivered to registered phones through Expo Push Service; the backend and phone both need internet access. This app is linked to an EAS project, with its project ID in `app.json` and `.env.example`. Expo Go on Android can fail when creating notification channels, so use a development build to test push notifications:

```powershell
npx eas-cli@latest build --profile development --platform android
```

Install the build on a physical Android phone, then start Metro for that build:

```powershell
npx expo start --dev-client
```

Android push requires a Firebase Android app registered with package ID `com.didoyu.aquatrack`. Download its `google-services.json` to this project folder and set `expo.android.googleServicesFile` in `app.json`; then create and install a new development build because Firebase configuration is compiled into the native app. To deliver through Expo Push Service, also configure an FCM V1 service-account key in EAS Credentials. Follow the [Expo FCM credentials guide](https://docs.expo.dev/push-notifications/fcm-credentials/); keep the service-account key out of Git and do not share it.

The mobile app registers its push token after sign-in. In the Alerts tab, enable **Away Mode** to keep push alerts enabled and also email new alerts to the homeowner's account email. The backend prints email contents in its console by default. To deliver actual email, configure SMTP in `aquatrack-backend/.env` using the variables in `aquatrack-backend/.env.example`. Do not commit real SMTP credentials.
