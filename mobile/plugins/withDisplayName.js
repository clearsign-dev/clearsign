const { AndroidConfig, withInfoPlist, withStringsXml } = require('expo/config-plugins');

// Expo also uses expo.name for the native project, scheme and executable.
// Set the public labels separately so existing build paths stay stable.
module.exports = function withDisplayName(config, { name }) {
  config.web = { ...config.web, name, shortName: name };
  config = withInfoPlist(config, mod => {
    mod.modResults.CFBundleDisplayName = name;
    mod.modResults.CFBundleName = name;
    return mod;
  });
  return withStringsXml(config, mod => {
    const label = AndroidConfig.Resources.buildResourceItem({ name: 'app_name', value: name });
    mod.modResults = AndroidConfig.Strings.setStringItem([label], mod.modResults);
    return mod;
  });
};
