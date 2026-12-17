"""Run a standalone XCUITest on the disposable simulator owned by smoke.py."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import signal
import subprocess
import sys
import tempfile

BUNDLE = "dev.clearsign.mobile"
PRODUCT = Path("Build/Products/Release-iphonesimulator/ClearSign.app")
SCHEME = "ClearSignUITests"
PROJECT = Path(__file__).resolve().with_name(SCHEME + ".xcodeproj")
TEST = f"{SCHEME}/ReleaseJourneyTests/testPublicExamples"


def xcrun(*args):
    result = subprocess.run(
        ["/usr/bin/xcrun", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        encoding="utf-8", check=True, timeout=45,
    )
    return result.stdout.strip()


def destination(udid):
    if not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", udid):
        raise ValueError("An explicit simulator UUID is required")
    inventory = json.loads(xcrun("simctl", "list", "devices", "--json"))["devices"]
    matches = [device for runtime, devices in inventory.items()
               if runtime.startswith("com.apple.CoreSimulator.SimRuntime.iOS-")
               for device in devices if device["udid"].lower() == udid.lower()]
    if len(matches) != 1:
        raise ValueError("Expected one matching iOS simulator")
    phone = matches[0]
    if (phone.get("state") != "Booted" or phone.get("isAvailable") is not True
            or not re.fullmatch(r"ClearSign-smoke-[a-f0-9]{12}", phone.get("name", ""))
            or not phone.get("deviceTypeIdentifier", "").startswith("com.apple.CoreSimulator.SimDeviceType.iPhone-")):
        raise ValueError("Expected the booted disposable iPhone from smoke.py")
    return f"platform=iOS Simulator,id={udid}"


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def signing_state(app):
    result = subprocess.run(
        ["/usr/bin/codesign", "-d", "--verbose=4", app], stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
        env={**os.environ, "LC_ALL": "C"}, timeout=30,
    )
    unsigned = f"{app}: code object is not signed at all"
    if result.returncode == 1 and result.stdout.strip() == unsigned:
        return "unsigned"
    fields = sorted(line.strip() for line in result.stdout.splitlines()
                    if line.strip().startswith(("Authority=", "TeamIdentifier=", "Signature")))
    if result.returncode == 0 and fields == ["Signature=adhoc", "TeamIdentifier=not set"]:
        return "ad hoc"
    raise ValueError("Publisher signature or unknown signing state")


def identity(app):
    """Compare all bundle file bytes and link targets, ignoring install metadata outside the app."""
    if app.is_symlink() or not app.is_dir():
        raise ValueError("Expected a regular .app directory")
    with (app / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    if (info["CFBundleIdentifier"] != BUNDLE or info["CFBundleExecutable"] != "ClearSign"
            or info["CFBundleSupportedPlatforms"] != ["iPhoneSimulator"]
            or info.get("DTPlatformName", "iphonesimulator") != "iphonesimulator"
            or os.path.lexists(app / "embedded.mobileprovision")):
        raise ValueError("Unexpected ClearSign simulator product")
    files = {}

    def visit(folder):
        for item in folder.iterdir():
            key = str(item.relative_to(app))
            if item.is_symlink():
                files[key] = "link " + os.readlink(item)
            elif item.is_dir():
                visit(item)
            elif item.is_file():
                files[key] = digest(item)
            else:
                raise ValueError(f"Unexpected entry in bundle {key}")

    visit(app)
    names = ("Info.plist", "ClearSign", "main.jsbundle")
    for name in names:
        if files[name].startswith("link ") or not (app / name).stat().st_size:
            raise ValueError(f"Missing regular bundled {name}")
    manifest = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    return {"bundleFilesSha256": hashlib.sha256(manifest).hexdigest(),
            "fileSha256": {name: files[name] for name in names}}


def installed(udid, expected):
    path = Path(xcrun("simctl", "get_app_container", udid, BUNDLE, "app"))
    if not path.is_absolute() or path.name != PRODUCT.name or identity(path) != expected:
        raise ValueError("The installed bundle differs from the supplied Release product")
    return path.resolve(strict=True)


def command(target, derived, result):
    return [
        "/usr/bin/xcodebuild", "-project", str(PROJECT), "-scheme", SCHEME,
        "-configuration", "Debug", "-sdk", "iphonesimulator",
        "-destination", target, "-destination-timeout", "60",
        "-derivedDataPath", str(derived), "-resultBundlePath", str(result),
        "-parallel-testing-enabled", "NO", "-enableCodeCoverage", "NO",
        "-test-timeouts-enabled", "YES", "-default-test-execution-time-allowance", "360",
        "-maximum-test-execution-time-allowance", "360", "-only-testing:" + TEST, "test",
    ]


def test_once(args):
    # Own only this build process group. Simulator cleanup belongs to smoke.py.
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        status = process.wait(timeout=600)
        if status:
            raise subprocess.CalledProcessError(status, args)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=5)


def verify_summary(summary):
    required = {"result": "Passed", "totalTestCount": 1, "passedTests": 1,
                "failedTests": 0, "skippedTests": 0}
    if any(summary.get(key) != value for key, value in required.items()):
        raise ValueError("Expected exactly one passing journey and no skips in the xcresult")


def run(udid, app, evidence):
    if (sys.platform != "darwin" or os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise ValueError("Use only on a disposable GitHub-hosted macOS runner")
    temp = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if (not app.is_absolute() or not app.is_relative_to(temp) or
            app.resolve(strict=True) != temp / "clearsign-ios" / PRODUCT):
        raise ValueError("Expected the current job's Release simulator product")
    if evidence.resolve() != temp / "clearsign-ios-evidence" / "ui":
        raise ValueError("Expected the simulator evidence directory under RUNNER_TEMP")
    target = destination(udid)
    expected = identity(app)
    signing = signing_state(app)
    before = installed(udid, expected)
    evidence.mkdir(mode=0o700)
    result = evidence / "PublicExamples.xcresult"
    report = {"status": "failed", "simulatorId": udid, "test": TEST,
              "appSignature": signing, **expected}
    try:
        with tempfile.TemporaryDirectory(prefix="clearsign-ui-", dir=temp) as derived:
            test_once(command(target, derived, result))
        summary = json.loads(xcrun("xcresulttool", "get", "test-results", "summary",
                                   "--path", str(result)))
        verify_summary(summary)
        if installed(udid, expected) != before or identity(app) != expected:
            raise ValueError("The app container or Release product changed during testing")
        report.update(status="passed", passedTests=1)
    finally:
        (evidence / "result.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Passed {TEST} on {udid}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--udid", required=True)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    def interrupted(signum, _frame):
        raise KeyboardInterrupt(f"Received signal {signum}")

    signal.signal(signal.SIGTERM, interrupted)
    try:
        run(args.udid, args.app, args.evidence)
    except (OSError, ValueError, KeyError, KeyboardInterrupt, plistlib.InvalidFileException,
            subprocess.SubprocessError) as error:
        parser.exit(1, f"UI test failed — {error}\n")


if __name__ == "__main__":
    main()
