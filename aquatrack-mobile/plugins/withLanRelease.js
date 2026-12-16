/* global __dirname */
const { withAppBuildGradle, withMainApplication, withDangerousMod } = require('expo/config-plugins');
const fs = require('node:fs/promises');
const path = require('node:path');

module.exports = function withLanRelease(config) {
  config = withAppBuildGradle(config, mod => {
    // Only this local distribution is signed after Gradle finishes, outside the build daemon.
    if (process.env.AQUATRACK_LOCAL_RELEASE === '1') {
      const file = mod.modResults;
      // AGP passes CMAKE_OBJECT_PATH_MAX=1024 on Windows. Shorten generated
      // object filenames before the SDK's Ninja encounters MAX_PATH.
      if (!file.contents.includes('aqua-paths.cmake')) {
        file.contents = file.contents.replace(/defaultConfig\s*\{/, match =>
          match + '\n        externalNativeBuild { cmake { arguments "-DCMAKE_PROJECT_INCLUDE=${projectDir}/aqua-paths.cmake" } }');
      }
      file.contents = file.contents.replace(/(release\s*\{[^{}]*?)signingConfig signingConfigs\.debug/, '$1signingConfig null');
      if (!/release\s*\{[^{}]*?signingConfig null/.test(file.contents)) throw Error('Unexpected release signing template');
    }
    return mod;
  });
  config = withMainApplication(config, mod => {
    const file = mod.modResults;
    if (!file.contents.includes('AquaLan.install(')) {
      const anchor = 'loadReactNative(this)';
      if (!file.contents.includes(anchor)) throw Error('Unexpected MainApplication template');
      file.contents = file.contents.replace(anchor, 'if (!BuildConfig.DEBUG) AquaLan.install(this)\n    ' + anchor);
    }
    return mod;
  });
  return withDangerousMod(config, ['android', async mod => {
    const src = path.join(mod.modRequest.platformProjectRoot, 'app/src');
    await fs.writeFile(path.join(src, '../aqua-paths.cmake'), 'set(CMAKE_OBJECT_PATH_MAX 250)\n');
    const pkg = mod.android.package;
    const java = path.join(src, 'main/java', ...pkg.split('.'));
    await fs.mkdir(java, { recursive: true });
    await fs.mkdir(path.join(src, 'release/res/xml'), { recursive: true });
    const code = await fs.readFile(path.join(__dirname, 'AquaLan.kt'), 'utf8');
    await fs.writeFile(path.join(java, 'AquaLan.kt'), 'package ' + pkg + '\n\n' + code);
    await fs.writeFile(path.join(src, 'release/AndroidManifest.xml'), `<manifest xmlns:android="http://schemas.android.com/apk/res/android" xmlns:tools="http://schemas.android.com/tools">
  <uses-permission android:name="android.permission.SYSTEM_ALERT_WINDOW" tools:node="remove" />
  <uses-permission android:name="android.permission.READ_EXTERNAL_STORAGE" tools:node="remove" />
  <uses-permission android:name="android.permission.WRITE_EXTERNAL_STORAGE" tools:node="remove" />
  <application android:networkSecurityConfig="@xml/aqua_network" android:usesCleartextTraffic="false" />
</manifest>`);
    await fs.writeFile(path.join(src, 'release/res/xml/aqua_network.xml'), `<network-security-config>
  <base-config cleartextTrafficPermitted="false" />
  <domain-config cleartextTrafficPermitted="true">
    <domain includeSubdomains="true">local</domain>
    <domain includeSubdomains="true">aqua-ip.invalid</domain>
  </domain-config>
</network-security-config>`);
    return mod;
  }]);
};

