const { existsSync } = require('node:fs');
const path = require('node:path');
const { AndroidConfig, withDangerousMod } = require('expo/config-plugins');

// Expo's blockedPermissions applies to main. Keep INTERNET there for Metro
// and override both main and library requests in the release source set.
module.exports = function withOfflineAndroidRelease(config) {
  return withDangerousMod(config, ['android', async (mod) => {
    const file = path.join(mod.modRequest.platformProjectRoot, 'app/src/release/AndroidManifest.xml');
    const manifest = existsSync(file)
      ? await AndroidConfig.Manifest.readAndroidManifestAsync(file)
      : { manifest: { $: { 'xmlns:android': 'http://schemas.android.com/apk/res/android' } } };

    AndroidConfig.Manifest.ensureToolsAvailable(manifest);
    AndroidConfig.Permissions.addBlockedPermissions(manifest, ['android.permission.INTERNET']);
    await AndroidConfig.Manifest.writeAndroidManifestAsync(file, manifest);
    return mod;
  }]);
};
