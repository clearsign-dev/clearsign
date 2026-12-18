"""Inspect the unsigned iOS Release app and its main executable without launching it."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import subprocess
from xml.parsers.expat import ExpatError


APP_JSON = Path(__file__).resolve().parents[1] / "app.json"
PRODUCT = Path("Build/Products/Release-iphoneos/ClearSign.app")
BUNDLE_ID = "dev.clearsign.mobile"


def run_tool(*args):
    return subprocess.run(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        encoding="utf-8", env={**os.environ, "LC_ALL": "C"}, timeout=30,
    )


def check_binary(executable):
    archs = run_tool("/usr/bin/lipo", "-archs", executable)
    archs.check_returncode()
    if archs.stdout.split() != ["arm64"]:
        raise ValueError("expected an arm64 executable")

    # Apple Silicon simulator builds can also have a single arm64 slice.
    build = run_tool("/usr/bin/vtool", "-show-build", executable)
    build.check_returncode()
    platforms = [line.split() for line in build.stdout.splitlines()
                 if line.strip().startswith("platform ")]
    if platforms != [["platform", "IOS"]]:
        raise ValueError("expected the iOS device platform in the Mach-O build command")


def signature_kind(app):
    result = run_tool("/usr/bin/codesign", "-d", "--verbose=4", app)
    if result.returncode == 1 and result.stdout.strip() == f"{app}: code object is not signed at all":
        return "unsigned"
    # The linker can add an identity-free ad hoc signature even with signing disabled.
    fields = sorted(line.strip() for line in result.stdout.splitlines()
                    if line.strip().startswith(("Signature", "TeamIdentifier=", "Authority=")))
    if result.returncode == 0 and fields == ["Signature=adhoc", "TeamIdentifier=not set"]:
        return "ad hoc"
    raise ValueError("codesign reported a publisher signature or an unrecognized result")


def require_file(path):
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError(f"expected a nonempty regular file at {path}")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_build(derived_data):
    app = derived_data.resolve(strict=True) / PRODUCT
    if not app.is_dir() or app.resolve(strict=True) != app:
        raise ValueError(f"expected a Release device app at {app} without symlinks")
    profile = app / "embedded.mobileprovision"
    if profile.exists() or profile.is_symlink():
        raise ValueError("unexpected embedded provisioning profile")

    require_file(app / "Info.plist")
    with (app / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    version = json.loads(APP_JSON.read_text(encoding="utf-8"))["expo"]["version"]
    if not isinstance(version, str) or not version.strip():
        raise ValueError("missing expo.version in mobile/app.json")
    for key, expected in {
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleDisplayName": "Taldoko",
        "CFBundlePackageType": "APPL",
        "CFBundleSupportedPlatforms": ["iPhoneOS"],
        "DTPlatformName": "iphoneos",
        "CFBundleShortVersionString": version,
        "CFBundleExecutable": "ClearSign",
    }.items():
        if not isinstance(info, dict) or info.get(key) != expected:
            raise ValueError(f"expected {key} to be {expected!r} in Info.plist")

    executable = app / info["CFBundleExecutable"]
    bundle = app / "main.jsbundle"
    require_file(executable)
    require_file(bundle)
    if not os.access(executable, os.X_OK):
        raise ValueError("ClearSign lacks execute permission")
    check_binary(executable)
    return {
        "inspection": "static", "product": str(PRODUCT), "bundleId": BUNDLE_ID,
        "version": version, "platform": "iphoneos", "architecture": "arm64",
        "appSignature": signature_kind(app),
        "fileSha256": {path.name: sha256(path) for path in (executable, bundle)},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--derived-data", required=True, help="Xcode -derivedDataPath")
    args = parser.parse_args(argv)
    if not args.derived_data.strip():
        parser.error("--derived-data must name a directory")
    try:
        report = inspect_build(Path(args.derived_data))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, plistlib.InvalidFileException,
            ExpatError, subprocess.SubprocessError) as error:
        parser.exit(1, f"iOS device build inspection failed — {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
