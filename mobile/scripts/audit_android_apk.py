"""Check the manifest packaged in a ClearSign release APK without installing it."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from xml.etree import ElementTree as ET

PACKAGE = "dev.clearsign.mobile"
ANDROID = "{http://schemas.android.com/apk/res/android}"
UPDATES = "expo.modules.updates."


def apkanalyzer():
    for variable in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(variable):
            tool = Path(os.environ[variable]) / "cmdline-tools/latest/bin/apkanalyzer"
            if tool.is_file() and os.access(tool, os.X_OK):
                return tool
    tool = shutil.which("apkanalyzer")
    if not tool:
        raise FileNotFoundError("apkanalyzer missing from Android SDK command-line tools and PATH")
    return tool


def check_manifest(xml):
    root = ET.fromstring(xml)
    if root.tag != "manifest" or root.get("package") != PACKAGE:
        raise ValueError(f"expected the {PACKAGE} manifest")
    apps = root.findall("application")
    if len(apps) != 1:
        raise ValueError("expected one application")
    app = apps[0]

    errors = []
    # AndroidX requests a package-local permission for its unexported receivers.
    # Review any new permission, including requests limited to older SDKs.
    for node in root:
        if node.tag == "uses-permission" or node.tag.startswith("uses-permission-sdk-"):
            name = node.get(ANDROID + "name")
            if name != PACKAGE + ".DYNAMIC_RECEIVER_NOT_EXPORTED_PERMISSION":
                errors.append(f"unexpected {node.tag}: {name!r}")

    if app.get(ANDROID + "allowBackup") != "false":
        errors.append("android:allowBackup must be explicitly false")
    for key in ("debuggable", "testOnly", "usesCleartextTraffic", "requestLegacyExternalStorage"):
        if app.get(ANDROID + key, "false") != "false":
            errors.append(f"android:{key} must be false or absent")

    # Check exact counts as well as values so duplicate metadata cannot mask a conflict.
    for key, expected in (
        ("ENABLED", ["false"]),
        ("EXPO_UPDATES_CHECK_ON_LAUNCH", ["NEVER"]),
        ("EXPO_UPDATE_URL", []),
    ):
        values = [
            item.get(ANDROID + "value") for item in app.findall("meta-data")
            if item.get(ANDROID + "name") == UPDATES + key
        ]
        if values != expected:
            errors.append(f"{UPDATES}{key} must be {expected[0] if expected else 'absent'}")

    if errors:
        raise ValueError("\n".join(errors))


def audit_apk(apk):
    if not apk.is_file():
        raise FileNotFoundError(f"APK missing: {apk}")
    result = subprocess.run(
        [apkanalyzer(), "manifest", "print", apk.resolve()],
        stdout=subprocess.PIPE, check=True, timeout=60,
    )
    check_manifest(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    args = parser.parse_args()
    try:
        audit_apk(args.apk)
    except (OSError, subprocess.SubprocessError, ET.ParseError, ValueError) as error:
        sys.exit(f"Android release manifest audit failed: {error}")
    print(f"Passed Android release manifest audit: {args.apk}")


if __name__ == "__main__":
    main()
