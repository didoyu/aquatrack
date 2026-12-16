# Install AquaTrack on Android

You need an Android phone with a 64-bit ARM processor, Android 7 or later, the signed AquaTrack APK from your installer, and a working AquaTrack hub. Use a trusted home Wi-Fi network. This Android file cannot be installed on an iPhone.

1. **Check the source.** Get the APK directly from the installer. Confirm its filename and, if available, its SHA-256 checksum against the release report. Do not install a modified copy.
2. **Connect to home Wi-Fi.** The phone and hub must be on the same local network. Leave the hub and sensor setup networks first. Avoid a guest network that separates devices.
3. **Open the APK.** In Files or Downloads, tap the file. If Android asks for permission to install apps from this source, allow only the file manager you are using. Tap **Install**. Restore the permission to its previous setting afterward. Leave Play Protect enabled. Stop and contact the installer if Android reports a conflicting signature or blocks the file.
4. **Open AquaTrack.** No QR code, Expo Go, Metro or laptop is needed. The app checks the hub at `aquatrack.local`. After it connects, sign in using your AquaTrack account. Check the most recent reading and the Wi-Fi connection before relying on a displayed value.
5. **If the hub cannot be found**, wait for the hub to finish starting, then tap **Retry saved address**. If needed, enter the hub's current private IPv4 address from the router's connected-device list and tap **Connect**. Port 8000 is the default. Do not enter a public address, the router's address or the sensor's setup address.
6. **If the hub moves**, open **Connection settings** from the app menu or login screen. Try the hostname first. Selecting a different server address signs you out for protection. A brief Wi-Fi interruption normally preserves your login.
7. **Notifications** are optional for opening the app. Existing push delivery may require internet access and permission. Open the Alerts screen to review alerts over home Wi-Fi.

For updates, install the newer signed APK over the existing app. Do not uninstall simply to bypass a signature warning. Uninstalling clears this phone's saved address and login, but does not delete records on the hub.

