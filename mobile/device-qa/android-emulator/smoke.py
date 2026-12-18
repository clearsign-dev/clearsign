"""Run the existing Release APK on a fresh GitHub-hosted Android emulator."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import secrets
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
from xml.etree.ElementTree import ParseError
import zipfile

from review_ui import (CHANGED_PAYMENT_HASH, HASH, ORIGINAL_BATCH, PACKAGE, PAYMENT_HASH, SIZE,
                       BelowFold, DraftScreen, Pending, PhoneScreen, Screen, UnexpectedVerdict)

HERE = Path(__file__).resolve().parent
APK = HERE.parents[1] / "android/app/build/outputs/apk/release/app-release.apk"
IMAGE = "system-images;android-35;default;x86_64"
PORT = 5554
SERIAL = f"emulator-{PORT}"
DISPLAY = {"size": f"{SIZE[0]}x{SIZE[1]}", "density": "160"}
PHONE_DISPLAY = {**DISPLAY, "density": "480"}
FOCUS = "dumpsys window | sed -n '/mCurrentFocus=/p'"
PICKER = "com.android.documentsui"


class Failure(Exception):
    pass


def default_network(details):
    """Summarize the single Android status line without logging the dump."""
    lines = re.findall(r"(?im)^[ \t]*Active default network:[ \t]*(.*)$", details)
    if not lines:
        return "missing"
    if len(lines) != 1:
        return "multiple"
    value = lines[0].strip().lower()
    if value == "none":
        return "none"
    if re.fullmatch(r"[0-9]+", value):
        return "numeric"
    return "unrecognized"


def check_runner():
    if (sys.platform != "linux" or platform.machine() != "x86_64"
            or os.getenv("GITHUB_ACTIONS") != "true"
            or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"):
        raise Failure("requires a GitHub-hosted x86_64 Linux runner")
    if not os.access("/dev/kvm", os.R_OK | os.W_OK):
        raise Failure("runner needs read/write access to /dev/kvm")
    if not os.getenv("ANDROID_HOME"):
        raise Failure("set ANDROID_HOME to the runner SDK")
    sdk = Path(os.environ["ANDROID_HOME"]).resolve()
    for tool in ("platform-tools/adb", "emulator/emulator", "cmdline-tools/latest/bin/avdmanager"):
        if not os.access(sdk / tool, os.X_OK):
            raise Failure(f"missing SDK tool {tool}")
    if not sdk.joinpath(*IMAGE.split(";"), "system.img").is_file():
        raise Failure(f"provision {IMAGE} using sdkmanager before the run")
    for port in (PORT, PORT + 1):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    return sdk


def check_apk(apk):
    with zipfile.ZipFile(apk) as bundle:
        for entry in ("AndroidManifest.xml", "assets/index.android.bundle",
                      "lib/x86_64/libclearsign_native.so"):
            if entry not in bundle.namelist() or not bundle.getinfo(entry).file_size:
                raise Failure(f"Release APK missing {entry}")
    with apk.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Emulator:
    def __init__(self, sdk, work):
        self.sdk = sdk
        self.work = work
        self.name = "cs_" + secrets.token_hex(6)
        self.process = None
        self.deadline = time.monotonic() + 480
        self.command_deadline = self.deadline
        self.dumps = 0
        self.env = os.environ.copy()
        for key in ("ANDROID_SERIAL", "ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_PORT",
                    "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_SDK_HOME"):
            self.env.pop(key, None)
        android = work / ".android"
        (android / "avd").mkdir(parents=True)
        self.env.update(HOME=str(work), ANDROID_USER_HOME=str(android),
                        ANDROID_EMULATOR_HOME=str(android), ANDROID_AVD_HOME=str(android / "avd"),
                        ANDROID_SDK_ROOT=str(sdk))

    def alive(self):
        if self.process is not None and self.process.poll() is not None:
            raise Failure(f"emulator exited early with status {self.process.returncode}")
        if time.monotonic() >= self.deadline:
            raise Failure("smoke deadline reached")

    def run(self, *args, timeout=15, data=b""):
        self.alive()
        limit = min(timeout, self.command_deadline - time.monotonic())
        if limit <= 0:
            raise Failure("checkpoint deadline reached")
        try:
            result = subprocess.run(args, env=self.env, cwd=self.work, input=data,
                                    capture_output=True, timeout=limit)
        except subprocess.TimeoutExpired as error:
            raise Failure(f"command timed out: {Path(args[0]).name} {args[1:5]}") from error
        if result.returncode:
            output = result.stderr or (b"" if "exec-out" in args else result.stdout)
            detail = output.decode(errors="replace").strip()[-500:]
            raise Failure(f"{Path(args[0]).name} {args[1:5]} failed: {detail}")
        return result.stdout

    def adb(self, *args, timeout=15):
        return self.run(self.sdk / "platform-tools/adb", "-s", SERIAL, *args, timeout=timeout)

    def shell(self, *args, timeout=15):
        return self.adb("shell", *args, timeout=timeout).decode(errors="replace").strip()

    def wait(self, name, seconds, probe, *, confirmations=1, isolated=False):
        end = min(self.deadline, time.monotonic() + seconds)
        last = "not ready"
        consecutive = 0
        previous = None
        self.command_deadline = end
        try:
            while time.monotonic() < end:
                self.alive()
                if isolated:
                    self.offline(name)
                try:
                    result = probe()
                except (Pending, ParseError, Failure) as error:
                    if isinstance(error, UnexpectedVerdict) or (isolated and isinstance(error, Failure)):
                        raise
                    consecutive = 0
                    last = str(error)
                else:
                    if isolated and consecutive and result != previous:
                        consecutive = 0
                    previous = result
                    consecutive += 1
                    if consecutive == confirmations:
                        return result
                    last = f"only {consecutive}/{confirmations} consecutive confirmations"
                time.sleep(max(0, min(1, end - time.monotonic())))
        finally:
            self.command_deadline = self.deadline
        raise Failure(f"timed out waiting for {name}: {last}")

    def start(self):
        binary = self.sdk / "emulator/emulator"
        self.run(binary, "-accel-check")
        self.run(self.sdk / "cmdline-tools/latest/bin/avdmanager", "create", "avd",
                 "-n", self.name, "-k", IMAGE, "--device", "pixel_6", data=b"no\n", timeout=60)
        self.adb("start-server")
        with (self.work / "emulator.log").open("wb") as log:
            self.process = subprocess.Popen(
                [binary, "-avd", self.name, "-port", str(PORT), "-accel", "on",
                 "-gpu", "software", "-no-window", "-no-audio", "-no-boot-anim",
                 "-no-snapshot", "-cores", "2", "-memory", "2048",
                 "-camera-front", "none", "-camera-back", "none"],
                env=self.env, cwd=self.work, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.wait("Android boot, package manager and phone service", 240, self.booted)
        # No input, installs or setting changes until this exact fresh AVD is identified.
        names = self.adb("emu", "avd", "name").decode().splitlines()
        qemu = self.shell("getprop", "ro.boot.qemu") or self.shell("getprop", "ro.kernel.qemu")
        if self.name not in names or qemu != "1" or self.shell("getprop", "ro.product.cpu.abi") != "x86_64":
            raise Failure("wrong AVD name, emulator flag or CPU ABI")

    def booted(self):
        if self.shell("getprop", "sys.boot_completed", timeout=5) != "1":
            raise Pending("sys.boot_completed is not 1")
        if "package:" not in self.shell("pm", "path", "android", timeout=8):
            raise Pending("package manager unavailable")
        # API 35 can report boot complete while svc data still has no phone service.
        # Probe readiness within the existing boot deadline, before changing radios.
        if self.shell("service", "check", "phone", timeout=5) != "Service phone: found":
            raise Pending("phone service unavailable")

    def stop(self):
        # Signal only the process group we launched, even on partial boot or cancellation.
        proc = self.process
        if proc is None or proc.poll() is not None:
            return
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(proc.pid, sig)
                proc.wait(timeout=8)
                return
            except ProcessLookupError:
                return
            except subprocess.TimeoutExpired:
                continue
        raise Failure("emulator did not exit after SIGKILL")

    def offline(self, phase, *, announce=False):
        try:
            mode = self.shell("cmd", "connectivity", "airplane-mode")
            network = default_network(self.shell("dumpsys", "connectivity"))
        except Failure:
            # A failed adb command may include raw connectivity output.
            raise Failure(f"{phase}: connectivity probe failed") from None
        if mode not in ("enabled", "disabled"):
            mode = "unrecognized"
        summary = f"{phase}: airplane mode={mode}, active default network={network}"
        if announce:
            print(summary, flush=True)
        if mode != "enabled" or network != "none":
            raise Pending(summary)

    def prepare_offline(self, phase, confirmations):
        # Boot/install can reconfigure radios. Only settle them before am start.
        self.shell("cmd", "connectivity", "airplane-mode", "enable")
        self.shell("svc", "wifi", "disable")
        self.shell("svc", "data", "disable")
        self.wait(f"{phase} offline guest", 30, lambda: self.offline(phase, announce=True),
                  confirmations=confirmations)

    def check_display(self, display=DISPLAY):
        for setting, expected in display.items():
            # wm reports the physical value first and the active override last.
            values = re.findall(rf"(?m)^(?:Physical|Override) {setting}: (\S+)",
                                self.shell("wm", setting))
            if not values or values[-1] != expected:
                raise Pending(f"expected display {setting} {expected}")

    def launch(self, apk):
        self.shell("input", "keyevent", "KEYCODE_WAKEUP")
        self.shell("wm", "dismiss-keyguard")
        self.shell("settings", "put", "system", "screen_off_timeout", "600000")
        # Both tabs keep the editors and report together on the wide layout.
        for setting, value in DISPLAY.items():
            self.shell("wm", setting, value)
        self.wait("portrait tablet layout", 15, self.check_display)
        self.prepare_offline("pre-install", confirmations=1)
        if b"Success" not in self.adb("install", "--no-incremental", str(apk), timeout=90):
            raise Failure("APK install did not report success")
        self.prepare_offline("post-install", confirmations=2)
        self.start_activity()
        self.offline("post-launch", announce=True)

    def start_activity(self, *, cold=False):
        status = self.shell("am", "start", "-W", "-n", PACKAGE + "/.MainActivity", timeout=40)
        if "Status: ok" not in status or "Error:" in status:
            raise Failure("MainActivity did not start successfully")
        if cold and ("LaunchState: COLD" not in status.splitlines() or "Activity not started" in status):
            raise Failure("phone MainActivity did not report a cold start")

    def hierarchy(self, *, check_focus=False):
        self.dumps += 1
        # A failed UIAutomator dump can exit zero. Never reuse an older XML file.
        path = f"/data/local/tmp/clearsign-{self.dumps}.xml"
        self.shell("uiautomator", "dump", path)
        if check_focus:
            try:
                self.require_focus(PACKAGE)
            except Pending:
                raise Failure("app lost focus during inspection") from None
        return self.adb("exec-out", "cat", path)

    def frame(self, state, buttons):
        xml = self.hierarchy()
        screen = Screen(xml)
        screen.check(state)
        return xml, screen.button(*buttons) if buttons else None

    def screenshot(self):
        png = self.adb("exec-out", "screencap", "-p")
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or not png.endswith(b"IEND\xaeB\x60\x82"):
            raise Pending("invalid or truncated screenshot")
        if png[8:24] != struct.pack(">I4sII", 13, b"IHDR", *SIZE):
            raise Pending("screenshot is not the expected portrait size")
        return png

    def startup_target(self):
        self.require_focus(PACKAGE)
        screen = Screen(self.hierarchy(check_focus=True))
        screen.check("ready")
        return screen.example_target()

    def capture(self, state, buttons):
        xml, point = self.frame(state, buttons)
        # Keep the image in memory until a second fresh dump confirms the same
        # public state. This also catches a result reappearing after reset.
        png = self.screenshot()
        xml, point = self.frame(state, buttons)
        return point, png, xml

    def exercise(self, out, report):
        for state, buttons in (
            ("ready", ()),
            ("example", ("Review transaction",)),
            ("reviewed", ("v1.3+",)),
            ("cleared", ("Review transaction",)),
            ("refused", ("Auto",)),
            ("reset", ("Payments",)),
            ("payments-ready", ("Load payment example",)),
            ("payments-changed", (ORIGINAL_BATCH,)),
            ("payments-matched", ("Clear payments",)),
            ("payments-cleared", ()),
        ):
            if state == "ready":
                # A launch can expose the editor while the window is moving.
                # Require two identical bounds, then send exactly one tap.
                point, _ = self.wait(state, 60, self.startup_target,
                                     confirmations=2, isolated=True)
                png = xml = None
            else:
                point, png, xml = self.wait(state, 30, lambda: self.capture(state, buttons))
            # Outside wait: never retry or repair lost isolation after launch.
            self.offline(state)
            if state == "ready":
                self.require_focus(PACKAGE)
            if png is not None:
                (out / f"{state}.png").write_bytes(png)
                (out / f"{state}.xml").write_bytes(xml)
            if state == "reviewed":
                report["signingHash"] = HASH
            if state == "payments-changed":
                report["changedPaymentSigningHash"] = CHANGED_PAYMENT_HASH
                report["changedPaymentHashConfirmed"] = False
            if state == "payments-matched":
                report["paymentSigningHash"] = PAYMENT_HASH
                report["paymentHashConfirmed"] = True
            report["passed"].append(state)
            print(f"PASS {state} (airplane mode enabled, no active default network)", flush=True)
            if point:
                self.shell("input", "tap", *map(str, point))

    def require_focus(self, expected):
        # Recognise the activity by component, independent of locale or timing.
        try:
            line = self.shell(FOCUS)
        except Failure:
            raise Failure("foreground activity probe failed") from None
        if not line or line == "mCurrentFocus=null":
            raise Pending("no focused window")
        for package, activity in ((PACKAGE, ".MainActivity"), (PICKER, ".picker.PickActivity")):
            component = rf"{re.escape(package)}/(?:{re.escape(package)})?{re.escape(activity)}"
            if re.fullmatch(r"mCurrentFocus=Window\{[0-9a-f]+ u0 " + component + r"\}", line):
                if expected != package:
                    raise Pending("waiting for foreground activity")
                return
        raise Failure("unexpected or ambiguous foreground window")

    def exercise_draft(self, report):
        # Optional wide pass after the original tablet evidence is complete.
        # No images or hierarchy files from this pass are exported.
        self.alive()
        self.deadline = self.command_deadline = time.monotonic() + 120
        self.check_display()
        original = None

        def frame():
            self.require_focus(PACKAGE)
            screen = DraftScreen(self.hierarchy(check_focus=True))
            point = screen.step(stage, original)
            return screen.fields, point, screen.bounds

        for stage in ("start", "example", "blocked", "still-blocked", "kept", "rechecked", "cleared"):
            name = "draft-" + stage
            fields, point, _ = self.wait(name, 24, frame, isolated=True, confirmations=2)
            self.offline(name)
            self.require_focus(PACKAGE)
            if stage == "example":
                original = fields  # Both strings were pinned by payments-changed.
            if point:
                # On "blocked", deliberately challenge the disabled Compare
                # button once. Require the same blocked state before Keep.
                self.shell("input", "tap", *map(str, point))
            if stage == "example":
                self.wait("draft-picker", 12, lambda: self.require_focus(PICKER),
                          confirmations=2, isolated=True)
                self.offline("draft-back")
                self.require_focus(PICKER)
                self.shell("input", "keyevent", "KEYCODE_BACK")
                self.wait("draft-return", 12, lambda: self.require_focus(PACKAGE),
                          confirmations=2, isolated=True)
        report["draftRecovery"] = "ENS list canceled, retained, confirmed, compared and cleared"
        print("PASS draft recovery (public ENS list)", flush=True)

    def wait_phone(self, name, seconds, probe):
        # Only a pending UI/display or an incomplete first dump can settle.
        # Connectivity failures and failed commands are never retryable here.
        end = min(self.deadline, time.monotonic() + seconds)
        self.command_deadline = end
        last = "not ready"
        previous = None
        swipes = 0
        try:
            while time.monotonic() < end:
                self.offline(name)
                try:
                    return probe()
                except UnexpectedVerdict as error:
                    raise Failure(f"{name}: {error}") from error
                except (Pending, ParseError) as error:
                    last = str(error)
                    distance = error.distance if isinstance(error, BelowFold) else None
                if distance and distance == previous and swipes < 3:
                    # Give the app's own scroll two dumps to settle. Drag in
                    # the panel gutter, outside both multiline JSON editors.
                    self.check_display(PHONE_DISPLAY)
                    self.offline(name)
                    self.shell("input", "swipe", "72", "1650", "72", str(1650 - distance), "800")
                    self.offline(name)
                    swipes += 1
                    distance = None
                previous = distance
                time.sleep(max(0, min(1, end - time.monotonic())))
        finally:
            self.command_deadline = self.deadline
        raise Failure(f"timed out waiting for {name}: {last}")

    def exercise_phone(self, out, report):
        # Keep the original 480 s tablet limit. Start a separate, bounded
        # allowance only after that entire pass succeeds on the same AVD.
        self.alive()
        self.deadline = self.command_deadline = time.monotonic() + 180
        self.offline("phone-pre-stop")
        if self.shell("am", "force-stop", PACKAGE):
            raise Failure("unexpected response to phone force-stop")
        self.offline("phone-post-stop")
        self.shell("wm", "density", PHONE_DISPLAY["density"])
        self.wait_phone("phone-display", 15, lambda: self.check_display(PHONE_DISPLAY))
        self.offline("phone-pre-launch")
        self.start_activity(cold=True)
        self.offline("phone-post-launch", announce=True)

        tablet = {hashlib.sha256((out / f"{state}.png").read_bytes()).hexdigest()
                  for state in report["passed"] if state != "ready"}
        images = {}
        report["phone"] = {"sizePx": list(SIZE), "densityDpi": int(PHONE_DISPLAY["density"]),
                           "screenshotSha256": images}
        for state, seconds in (("phone-review", 45), ("phone-payments", 30),
                               ("phone-payments-changed", 45)):
            def frame():
                return PhoneScreen(self.hierarchy()).check(state)

            point = self.wait_phone(state, seconds, frame)
            self.check_display(PHONE_DISPLAY)
            self.offline(state)
            png = self.screenshot()
            # No scrolling, retries or substitution on a failed confirmation.
            try:
                confirmed = frame()
            except (Pending, ParseError) as error:
                raise Failure(f"{state} changed during capture: {error}") from error
            if point != confirmed:
                raise Failure(f"{state} tap target moved during capture")
            self.check_display(PHONE_DISPLAY)
            self.offline(state)
            digest = hashlib.sha256(png).hexdigest()
            if digest in tablet or digest in images.values():
                raise Failure(f"{state} repeated an earlier screenshot")
            (out / f"{state}.png").write_bytes(png)
            images[state] = digest
            report["passed"].append(state)
            print(f"PASS {state} (480 dpi, airplane mode enabled, no active default network)", flush=True)
            if point:
                self.shell("input", "tap", *map(str, point))


def smoke(sdk, apk, out, *, include_phone=False, draft_recovery=False):
    report = {"package": PACKAGE, "systemImage": IMAGE, "passed": [], "status": "failed"}
    try:
        report["apkSha256"] = check_apk(apk)
        with tempfile.TemporaryDirectory(prefix=".avd-", dir=HERE) as tmp:
            guest = Emulator(sdk, Path(tmp))
            try:
                print("Starting isolated x86_64 emulator", flush=True)
                guest.start()
                print("Launching Release APK offline", flush=True)
                guest.launch(apk)
                guest.exercise(out, report)
                if draft_recovery:
                    guest.exercise_draft(report)
                if include_phone:
                    guest.exercise_phone(out, report)
            except Exception:
                log = Path(tmp) / "emulator.log"
                if log.exists() and log.stat().st_size and not report["passed"]:
                    print(log.read_text(errors="replace")[-1500:], file=sys.stderr)
                raise
            finally:
                guest.stop()
        report["status"] = "passed"
    except (Failure, Pending, OSError, zipfile.BadZipFile) as error:
        report["error"] = str(error)
        raise
    finally:
        (out / "result.json").write_text(json.dumps(report, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", type=Path, default=APK, help="existing app-release.apk")
    parser.add_argument("--draft-recovery", action="store_true",
                        help="also cancel a public ENS list import on the disposable AOSP tablet")
    args = parser.parse_args()
    sdk = check_runner()
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="smoke-", dir=runs))
    print(f"Local evidence at {out}", flush=True)
    smoke(sdk, args.apk.resolve(), out, include_phone=True, draft_recovery=args.draft_recovery)


if __name__ == "__main__":
    def cancel(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, cancel)
    try:
        main()
    except (Failure, Pending, OSError, zipfile.BadZipFile) as error:
        sys.exit(f"Taldoko Android smoke failed: {error}")
    except KeyboardInterrupt:
        sys.exit("Taldoko Android smoke cancelled")
