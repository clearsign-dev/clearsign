"""Exercise Expo's Android mods in isolation and test the packaged manifest policy."""

import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from audit_android_apk import ANDROID, audit_apk, check_manifest

MOBILE = Path(__file__).resolve().parents[1]
TOOLS_NODE = "{http://schemas.android.com/tools}node"
INTERNET = "android.permission.INTERNET"


class PrebuildTest(unittest.TestCase):
    def test_release_only_removal_and_repeat_prebuild(self):
        with TemporaryDirectory() as work:
            project = Path(work)
            for name in ("app.json", "package.json", "package-lock.json"):
                shutil.copyfile(MOBILE / name, project / name)
            for name in ("plugins", "assets"):
                shutil.copytree(MOBILE / name, project / name)
            (project / "node_modules").symlink_to(MOBILE / "node_modules", target_is_directory=True)

            def prebuild(mode):
                subprocess.run(
                    [MOBILE / "node_modules/.bin/expo", "prebuild", mode,
                     "--platform", "android", "--no-install"],
                    cwd=project, check=True, timeout=90,
                    env={**os.environ, "CI": "1", "EXPO_OFFLINE": "1", "EXPO_NO_TELEMETRY": "1"},
                )
                src = project / "android/app/src"
                # Check the generated resource on both clean and repeated prebuilds.
                strings = ET.parse(src / "main/res/values/strings.xml")
                names = strings.findall("string[@name='app_name']")
                self.assertEqual([item.text for item in names], ["Taldoko"])
                res = src / "main/res"
                theme = ET.parse(res / "values/styles.xml").find("style[@name='Theme.App.SplashScreen']")
                self.assertIsNotNone(theme)
                image = theme.find("item[@name='windowSplashScreenAnimatedIcon']")
                self.assertEqual(image.text, "@drawable/splashscreen_logo")
                colors = ET.parse(res / "values/colors.xml")
                self.assertEqual(colors.findtext("color[@name='splashscreen_background']"), "#06080B")
                for density, pixels in (("mdpi", 288), ("hdpi", 432), ("xhdpi", 576),
                                        ("xxhdpi", 864), ("xxxhdpi", 1152)):
                    png = (res / f"drawable-{density}/splashscreen_logo.png").read_bytes()
                    self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
                    self.assertEqual(png[16:24], pixels.to_bytes(4, "big") * 2)
                return {variant: (src / variant / "AndroidManifest.xml").read_bytes()
                        for variant in ("main", "debug", "debugOptimized", "release")}

            first = prebuild("--clean")
            self.assertEqual(first, prebuild("--no-clean"))
            main = ET.fromstring(first["main"])
            blocked = ("READ_EXTERNAL_STORAGE", "WRITE_EXTERNAL_STORAGE", "VIBRATE", "SYSTEM_ALERT_WINDOW")
            self.assertCountEqual(
                [(p.get(ANDROID + "name"), p.get(TOOLS_NODE)) for p in main.findall("uses-permission")],
                [(INTERNET, None)] + [("android.permission." + name, "remove") for name in blocked],
            )
            app = main.find("application")
            label = app.get(ANDROID + "label")
            self.assertEqual(label, "@string/app_name")
            launchers = [component for component in app
                         if any(category.get(ANDROID + "name") == "android.intent.category.LAUNCHER"
                                for category in component.findall("intent-filter/category"))]
            self.assertEqual([item.get(ANDROID + "label", label) for item in launchers], [label])
            self.assertEqual(app.get(ANDROID + "allowBackup"), "false")
            updates = {item.get(ANDROID + "name"): item.get(ANDROID + "value")
                       for item in app.findall("meta-data")}
            self.assertEqual(updates["expo.modules.updates.ENABLED"], "false")
            self.assertEqual(updates["expo.modules.updates.EXPO_UPDATES_CHECK_ON_LAUNCH"], "NEVER")
            for variant in ("debug", "debugOptimized"):
                for node in ET.fromstring(first[variant]).findall("uses-permission"):
                    if node.get(ANDROID + "name") == INTERNET:
                        self.assertIsNone(node.get(TOOLS_NODE))
            release = ET.fromstring(first["release"])
            self.assertEqual([p.attrib for p in release.findall("uses-permission")],
                             [{ANDROID + "name": INTERNET, TOOLS_NODE: "remove"}])


MANIFEST = b"""<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="dev.clearsign.mobile">
  <uses-permission android:name="dev.clearsign.mobile.DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION"/>
  <application android:allowBackup="false">
    <meta-data android:name="expo.modules.updates.ENABLED" android:value="false"/>
    <meta-data android:name="expo.modules.updates.EXPO_UPDATES_CHECK_ON_LAUNCH" android:value="NEVER"/>
  </application>
</manifest>"""


class ApkAuditTest(unittest.TestCase):
    def test_packaged_policy(self):
        check_manifest(MANIFEST)
        for tag in ("uses-permission", "uses-permission-sdk-23", "uses-permission-sdk-m"):
            for perm in ("INTERNET", "VIBRATE", "SYSTEM_ALERT_WINDOW", "READ_EXTERNAL_STORAGE",
                         "WRITE_EXTERNAL_STORAGE", "MANAGE_EXTERNAL_STORAGE", "CAMERA", "READ_MEDIA_IMAGES"):
                with self.subTest(tag=tag, permission=perm), self.assertRaisesRegex(ValueError, perm):
                    root = ET.fromstring(MANIFEST)
                    ET.SubElement(root, tag, {ANDROID + "name": "android.permission." + perm,
                                              ANDROID + "maxSdkVersion": "32"})
                    check_manifest(ET.tostring(root))

    def test_invalid_or_ambiguous_manifest(self):
        for source, replacement in (
            (b"dev.clearsign.mobile", b"another.app"),
            (b'android:allowBackup="false"', b""),
            (b'allowBackup="false"', b'allowBackup="true"'),
            (b"<application ", b'<application android:debuggable="true" '),
            (b"<application ", b'<application android:testOnly="true" '),
            (b"<application ", b'<application android:usesCleartextTraffic="true" '),
            (b"<application ", b'<application android:requestLegacyExternalStorage="true" '),
            (b"ENABLED", b"OTHER"),
            (b'value="false"', b'value="true"'),
            (b"NEVER", b"ALWAYS"),
            (b"</application>", b'<meta-data android:name="expo.modules.updates.ENABLED" '
                                b'android:value="true"/></application>'),
            (b"</application>", b'<meta-data android:name="expo.modules.updates.EXPO_UPDATE_URL"/></application>'),
            (b"</manifest>", b"<application/></manifest>"),
        ):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                check_manifest(MANIFEST.replace(source, replacement))
        with self.assertRaises(ET.ParseError):
            check_manifest(b"")

    def test_sdk_invocation_and_failures(self):
        with TemporaryDirectory() as work, patch.dict(os.environ, {"ANDROID_HOME": work}):
            apk = Path(work) / "release build.apk"
            apk.write_bytes(b"fixture")
            tool = Path(work) / "cmdline-tools/latest/bin/apkanalyzer"
            tool.parent.mkdir(parents=True)
            tool.write_bytes(b'#!/bin/sh\n[ "$1 $2" = "manifest print" ] && [ -f "$3" ] || exit 1\n'
                             b"cat <<'XML'\n" + MANIFEST + b"\nXML\n")
            tool.chmod(0o755)
            audit_apk(apk)
            self.assertEqual(apk.read_bytes(), b"fixture")
            tool.write_text("#!/bin/sh\nexit 1\n")
            with self.assertRaises(subprocess.CalledProcessError):
                audit_apk(apk)
            with self.assertRaises(FileNotFoundError):
                audit_apk(apk.with_name("missing.apk"))
            with patch.dict(os.environ, {"PATH": ""}, clear=True), self.assertRaises(FileNotFoundError):
                audit_apk(apk)


if __name__ == "__main__":
    unittest.main()
