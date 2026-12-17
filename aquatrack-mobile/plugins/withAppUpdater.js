/* global __dirname */
const { withAndroidManifest, withDangerousMod, withMainApplication } = require('expo/config-plugins');
const fs = require('node:fs/promises');
const path = require('node:path');

module.exports = function withAppUpdater(config) {
  config = withAndroidManifest(config, mod => {
    const manifest = mod.modResults.manifest;
    manifest['uses-permission'] = manifest['uses-permission'] || [];
    const permissionName = 'android.permission.REQUEST_INSTALL_PACKAGES';
    const hasPermission = manifest['uses-permission'].some(
      item => item.$ && item.$['android:name'] === permissionName,
    );
    if (!hasPermission) {
      manifest['uses-permission'].push({ $: { 'android:name': permissionName } });
    }

    const app = manifest.application && manifest.application[0];
    if (!app) throw new Error('Unexpected AndroidManifest without <application>');
    app.provider = app.provider || [];
    const authority = '${applicationId}.aquatrack.updater';
    const hasProvider = app.provider.some(
      item => item.$ && item.$['android:authorities'] === authority,
    );
    if (!hasProvider) {
      app.provider.push({
        $: {
          'android:name': 'androidx.core.content.FileProvider',
          'android:authorities': authority,
          'android:exported': 'false',
          'android:grantUriPermissions': 'true',
        },
        'meta-data': [
          {
            $: {
              'android:name': 'android.support.FILE_PROVIDER_PATHS',
              'android:resource': '@xml/aqua_updater_paths',
            },
          },
        ],
      });
    }
    return mod;
  });

  config = withMainApplication(config, mod => {
    const file = mod.modResults;
    if (!file.contents.includes('AquaUpdaterPackage()')) {
      const anchor = 'PackageList(this).packages.apply {';
      if (!file.contents.includes(anchor)) {
        throw new Error('Unexpected MainApplication packages template');
      }
      file.contents = file.contents.replace(
        anchor,
        anchor + '\n          add(AquaUpdaterPackage())',
      );
    }
    return mod;
  });

  return withDangerousMod(config, ['android', async mod => {
    const src = path.join(mod.modRequest.platformProjectRoot, 'app/src/main');
    const pkg = mod.android.package;
    const javaDir = path.join(src, 'java', ...pkg.split('.'));
    const xmlDir = path.join(src, 'res/xml');
    await fs.mkdir(javaDir, { recursive: true });
    await fs.mkdir(xmlDir, { recursive: true });

    const code = await fs.readFile(path.join(__dirname, 'AquaUpdater.kt'), 'utf8');
    await fs.writeFile(path.join(javaDir, 'AquaUpdater.kt'), 'package ' + pkg + '\n\n' + code);
    await fs.writeFile(
      path.join(xmlDir, 'aqua_updater_paths.xml'),
      `<?xml version="1.0" encoding="utf-8"?>
<paths>
  <cache-path name="updates" path="updates/" />
</paths>
`,
    );
    return mod;
  }]);
};
