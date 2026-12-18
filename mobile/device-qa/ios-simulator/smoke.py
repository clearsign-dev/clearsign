"""Launch the existing ClearSign Release build on a disposable iOS Simulator."""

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
import time
import unicodedata
import uuid


BUNDLE_ID = "dev.clearsign.mobile"
PRODUCT = Path("Build/Products/Release-iphonesimulator/ClearSign.app")
OCR = Path(__file__).resolve().with_name("recognize.swift")
BANNER = "Rust engine loaded. Reviews stay on this device."
HEADING = "Review the signed fields"
UNAVAILABLE = "Native engine unavailable in this preview build."


class SmokeError(Exception):
    pass


def xcrun(*args, timeout=60):
    phase = "simctl " + args[1] if args[0] == "simctl" else "Swift Vision"
    try:
        result = subprocess.run(
            ["/usr/bin/xcrun", *args], stdin=subprocess.DEVNULL, capture_output=True,
            encoding="utf-8", errors="replace", timeout=timeout,
            env={k: v for k, v in os.environ.items() if not k.startswith("SIMCTL_CHILD_")},
        )
    except subprocess.TimeoutExpired as error:
        message = f"{phase} timed out after {timeout:g}s"
        if phase == "simctl bootstatus" and error.stdout:
            # TimeoutExpired can contain bytes even in subprocess text mode.
            output = error.stdout
            if isinstance(output, bytes):
                output = output.decode("utf-8", errors="replace")
            message += " " + " ".join(output.split())[-400:]
        raise SmokeError(message) from error
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-2000:]
        raise SmokeError(f"{phase} exited {result.returncode}: {detail}")
    return result.stdout.strip()


def product(derived_data):
    app = derived_data.resolve() / PRODUCT
    if app.is_symlink() or not app.is_dir():
        raise SmokeError(f"Missing Release simulator product at {app}")
    with (app / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    if (info.get("CFBundleIdentifier") != BUNDLE_ID
            or info.get("CFBundleSupportedPlatforms") != ["iPhoneSimulator"]
            or info.get("DTPlatformName", "iphonesimulator") != "iphonesimulator"):
        raise SmokeError(f"Expected the iPhoneSimulator build of {BUNDLE_ID}")
    if info.get("CFBundleDisplayName") != "Taldoko":
        raise SmokeError("Expected CFBundleDisplayName to be Taldoko")
    executable = info.get("CFBundleExecutable")
    if not executable or Path(executable).name != executable:
        raise SmokeError("Missing or invalid CFBundleExecutable")
    digests = {}
    for name in (executable, "main.jsbundle"):
        path = app / name
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise SmokeError(f"Expected a nonempty bundled {name}")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        digests[name] = digest.hexdigest()
    return app, info, digests


def version(value):
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", value):
        raise SmokeError(f"Unexpected OS version {value!r}")
    return (tuple(map(int, value.split("."))) + (0, 0))[:3]


def choose_profile(inventory, minimum):
    # Reuse an installed profile, never a device or its data. Prefer a wide
    # iPhone for the small status text on the newest compatible iOS runtime.
    choices = []
    for runtime in inventory["runtimes"]:
        identifier = runtime["identifier"]
        if (runtime.get("isAvailable") is not True or not re.fullmatch(
                r"com\.apple\.CoreSimulator\.SimRuntime\.iOS-[0-9]+(?:-[0-9]+)*", identifier)):
            continue
        ios = version(runtime["version"])
        if ios < version(minimum):
            continue
        profiles = [device.get("deviceTypeIdentifier")
                    for device in inventory["devices"].get(identifier, [])
                    if device.get("isAvailable") is True]
        profiles.extend(item.get("identifier") if isinstance(item, dict) else item
                        for item in runtime.get("supportedDeviceTypes", []))
        for profile in profiles:
            if profile and profile.startswith("com.apple.CoreSimulator.SimDeviceType.iPhone-"):
                generation = tuple(map(int, re.findall(r"[0-9]+", profile)))
                choices.append((ios, "Pro-Max" in profile, generation, profile, identifier))
    if not choices:
        raise SmokeError(f"No installed, available iPhone Simulator for iOS {minimum} or newer")
    return max(choices)[-2:]


def create_simulator(inventory, profile, runtime):
    existing = {device["udid"].lower() for devices in inventory["devices"].values()
                for device in devices}
    name = f"ClearSign-smoke-{uuid.uuid4().hex[:12]}"
    udid = xcrun("simctl", "create", name, profile, runtime)
    if (not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", udid)
            or udid.lower() in existing):
        raise SmokeError("simctl create did not return a fresh simulator UUID")
    return udid


def recognize(png, cache, timeout):
    raw = xcrun("--sdk", "macosx", "swift", "-module-cache-path", str(cache),
                str(OCR), str(png), timeout=timeout)
    lines = json.loads(raw)
    if not isinstance(lines, list) or not all(isinstance(line, str) for line in lines):
        raise SmokeError("Invalid Vision response")
    return "\n".join(lines)


def words(text):
    # Accept wrapped lines, ligatures, case and punctuation differences only.
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " " + " ".join(re.findall(r"[a-z0-9]+", folded)) + " "


def screen_state(text):
    text = words(text)
    if any(words(marker) in text for marker in (
            UNAVAILABLE, "engine unavailable", "preview build", "no bundle URL present",
            "unable to load script", "could not connect to development server")):
        return "unavailable"
    if words(BANNER) in text and words(HEADING) in text:
        return "ready"
    return "waiting"


def observe(udid, pid, evidence, frames):
    deadline = time.monotonic() + 360
    streak = 0
    with tempfile.TemporaryDirectory(prefix="clearsign-vision-") as cache:
        for attempt in range(1, 13):
            time.sleep(2)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            png = evidence / f"screen-{attempt:02}.png"
            # A cold image service can take over 30s even after launch. Wait for
            # command success. Never accept the partial PNG left by a timeout.
            started = time.monotonic()
            xcrun("simctl", "io", udid, "screenshot", str(png), timeout=min(120, remaining))
            frame = {"screenshot": png.name, "captureSeconds": round(time.monotonic() - started, 1)}
            frames.append(frame)
            text = recognize(png, cache, timeout=max(1, deadline - time.monotonic()))
            transcript = png.with_suffix(".txt")
            transcript.write_text(text + "\n", encoding="utf-8")
            state = screen_state(text)
            frame.update(transcript=transcript.name, state=state)
            print(f"{png.name}  {state}", flush=True)
            if state == "unavailable":
                raise SmokeError("The screen reports a missing native engine or bundle")
            try:
                os.kill(pid, 0)  # Existence check only. No signal is delivered.
            except ProcessLookupError as error:
                raise SmokeError("ClearSign exited after launch") from error
            streak = streak + 1 if state == "ready" else 0
            if streak == 2:
                return
    raise SmokeError("Two consecutive screens did not show the Rust banner and Review heading")


def exercise_ui(udid, app, evidence, digests):
    """Test this already-installed product. The outer smoke owns the simulator."""
    ui = evidence / "ui"
    subprocess.run(
        [sys.executable, "-I", "-B", "-S",
         str(Path(__file__).with_name("release-ui") / "run_ui.py"),
         "--udid", udid, "--app", str(app), "--evidence", str(ui)],
        stdin=subprocess.DEVNULL, check=True, timeout=900,
    )
    receipt = json.loads((ui / "result.json").read_text(encoding="utf-8"))
    if (receipt["status"] != "passed" or receipt["simulatorId"] != udid
            or receipt["passedTests"] != 1
            or any(receipt["fileSha256"][key] != sha for key, sha in digests.items())):
        raise SmokeError("UI evidence does not match the launch check")
    return receipt


def smoke(derived_data, evidence, *, journey=False):
    evidence = evidence.absolute()
    # Never consume a previous run's screenshots or overwrite a previous result.
    evidence.mkdir(mode=0o700, parents=True, exist_ok=False)
    summary = {"target": "iOS Simulator", "bundleId": BUNDLE_ID, "frames": [],
               "errors": [], "status": "failed"}
    udid = None
    try:
        app, info, digests = product(derived_data)
        summary.update(version=info.get("CFBundleShortVersionString"),
                       build=info.get("CFBundleVersion"), fileSha256=digests)
        inventory = json.loads(xcrun("simctl", "list", "--json"))
        profile, runtime = choose_profile(inventory, info["MinimumOSVersion"])
        summary.update(deviceType=profile, runtime=runtime)
        udid = create_simulator(inventory, profile, runtime)
        summary["simulatorId"] = udid
        print(f"Booting disposable {profile} on {runtime}", flush=True)
        xcrun("simctl", "boot", udid)
        # The first boot migrates system data on a fresh hosted runner.
        # It must actually finish before we try to install or launch the app.
        started = time.monotonic()
        xcrun("simctl", "bootstatus", udid, timeout=600)
        summary["bootWaitSeconds"] = round(time.monotonic() - started, 1)
        print(f"Booted after {summary['bootWaitSeconds']}s. Installing the release build.", flush=True)
        started = time.monotonic()
        xcrun("simctl", "install", udid, str(app), timeout=120)
        summary["installSeconds"] = round(time.monotonic() - started, 1)
        print(f"Installed after {summary['installSeconds']}s. Launching {BUNDLE_ID}.", flush=True)
        started = time.monotonic()
        # First launch can take more than a minute on a cold, virtualized host.
        # Launch once. A second launch could hide a first-run crash.
        launch = xcrun("simctl", "launch", udid, BUNDLE_ID, timeout=180)
        summary["launchSeconds"] = round(time.monotonic() - started, 1)
        match = re.fullmatch(re.escape(BUNDLE_ID) + r":\s*([1-9][0-9]*)", launch)
        if not match or int(match[1]) <= 1:
            raise SmokeError("simctl launch did not report a ClearSign process ID")
        summary["launchPid"] = int(match[1])
        observe(udid, summary["launchPid"], evidence, summary["frames"])
        if journey:
            summary["ui"] = exercise_ui(udid, app, evidence, digests)
        summary["status"] = "passed"
    except (Exception, KeyboardInterrupt) as error:
        summary["errors"].append(str(error) or type(error).__name__)
    finally:
        if udid:
            for action in ("shutdown", "delete"):
                try:
                    xcrun("simctl", action, udid)
                except (SmokeError, OSError, KeyboardInterrupt) as error:
                    summary["status"] = "failed"
                    summary["errors"].append(f"Cleanup {action} failed: {error}")
        (evidence / "result.json").write_text(json.dumps(summary, indent=2) + "\n",
                                              encoding="utf-8")
    for message in summary["errors"]:
        print(f"Simulator smoke failed: {message}", file=sys.stderr)
    print(f"iOS Simulator smoke {summary['status']}. Evidence in {evidence}")
    return 0 if summary["status"] == "passed" else 1


def interrupted(signum, _frame):
    raise KeyboardInterrupt(f"Received signal {signum}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--derived-data", type=Path, required=True, help="Xcode -derivedDataPath")
    parser.add_argument("--evidence", type=Path, required=True, help="new directory for this run")
    parser.add_argument("--journey", action="store_true",
                        help="require the public examples to pass on this hosted simulator")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, interrupted)
    try:
        sys.exit(smoke(args.derived_data, args.evidence, journey=args.journey))
    except OSError as error:
        parser.exit(1, f"Cannot write simulator evidence: {error}\n")
