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

from review_ui import HASH, PACKAGE, PAYMENT_HASH, SIZE, Pending, Screen

HERE = Path(__file__).resolve().parent
APK = HERE.parents[1] / "android/app/build/outputs/apk/release/app-release.apk"
IMAGE = "system-images;android-35;default;x86_64"
PORT = 5554
SERIAL = f"emulator-{PORT}"
DISPLAY = {"size": f"{SIZE[0]}x{SIZE[1]}", "density": "160"}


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
            raise Failure("480 second smoke deadline reached")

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

    def wait(self, name, seconds, probe, *, confirmations=1):
        end = min(self.deadline, time.monotonic() + seconds)
        last = "not ready"
        consecutive = 0
        self.command_deadline = end
        try:
            while time.monotonic() < end:
                self.alive()
                try:
                    result = probe()
                except (Pending, ParseError, Failure) as error:
                    consecutive = 0
                    last = str(error)
                else:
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
        self.wait("Android boot and package manager", 240, self.booted)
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

    def check_display(self):
        for setting, expected in DISPLAY.items():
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
        status = self.shell("am", "start", "-W", "-n", PACKAGE + "/.MainActivity", timeout=40)
        if "Status: ok" not in status or "Error:" in status:
            raise Failure("MainActivity did not start successfully")
        self.offline("post-launch", announce=True)

    def frame(self, state, buttons):
        self.dumps += 1
        # A failed UIAutomator dump can exit zero. Never reuse an older XML file.
        path = f"/data/local/tmp/clearsign-{self.dumps}.xml"
        self.shell("uiautomator", "dump", path)
        xml = self.adb("exec-out", "cat", path)
        screen = Screen(xml)
        screen.check(state)
        return xml, screen.button(*buttons) if buttons else None

    def capture(self, state, buttons):
        xml, point = self.frame(state, buttons)
        if state == "ready":
            return point, None, None
        # Keep the image in memory until a second fresh dump confirms the same
        # public state. This also catches a result reappearing after reset.
        png = self.adb("exec-out", "screencap", "-p")
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or not png.endswith(b"IEND\xaeB\x60\x82"):
            raise Pending("invalid or truncated screenshot")
        if png[8:24] != struct.pack(">I4sII", 13, b"IHDR", *SIZE):
            raise Pending("screenshot is not the expected portrait size")
        xml, point = self.frame(state, buttons)
        return point, png, xml

    def exercise(self, out, report):
        for state, buttons in (
            ("ready", ("Load attack example", "Example")),
            ("example", ("Review transaction",)),
            ("reviewed", ("v1.3+",)),
            ("cleared", ("Review transaction",)),
            ("refused", ("Auto",)),
            ("reset", ("Payments",)),
            ("payments-ready", ("Load payment example",)),
            ("payments-changed", ("Use matching list",)),
            ("payments-matched", ("Clear payments",)),
            ("payments-cleared", ()),
        ):
            point, png, xml = self.wait(state, 60 if state == "ready" else 30,
                                        lambda: self.capture(state, buttons))
            # Outside wait: never retry or repair lost isolation after launch.
            self.offline(state)
            if png is not None:
                (out / f"{state}.png").write_bytes(png)
                (out / f"{state}.xml").write_bytes(xml)
            if state == "reviewed":
                report["signingHash"] = HASH
            if state == "payments-matched":
                report["paymentSigningHash"] = PAYMENT_HASH
            report["passed"].append(state)
            print(f"PASS {state} (airplane mode enabled, no active default network)", flush=True)
            if point:
                self.shell("input", "tap", *map(str, point))


def smoke(sdk, apk, out):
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
    args = parser.parse_args()
    sdk = check_runner()
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="smoke-", dir=runs))
    print(f"Local evidence at {out}", flush=True)
    smoke(sdk, args.apk.resolve(), out)


if __name__ == "__main__":
    def cancel(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, cancel)
    try:
        main()
    except (Failure, Pending, OSError, zipfile.BadZipFile) as error:
        sys.exit(f"ClearSign Android smoke failed: {error}")
    except KeyboardInterrupt:
        sys.exit("ClearSign Android smoke cancelled")
