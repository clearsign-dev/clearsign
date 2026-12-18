"""Run the lifecycle with simulated xcrun output and no Simulator access."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import smoke


HERE = Path(__file__).resolve().parent
IOS = "com.apple.CoreSimulator.SimRuntime.iOS-26-5"
PHONE = "com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro-Max"
OLD = "D1F44E97-ADDC-447F-ADE9-2539A6403142"
NEW = "8E411DCB-B824-406A-8ABB-F8AFE3EC9F90"
READY = [smoke.BANNER, smoke.HEADING]


def inventory():
    return {
        "runtimes": [{"identifier": IOS, "version": "26.5", "isAvailable": True}],
        "devices": {IOS: [{"udid": OLD, "deviceTypeIdentifier": PHONE,
                           "isAvailable": True, "state": "Booted"}]},
    }


class SelectionTests(unittest.TestCase):
    def test_only_a_compatible_available_ios_iphone(self):
        data = inventory()
        data["devices"][IOS][0]["isAvailable"] = False
        data["devices"][IOS].append({"deviceTypeIdentifier": PHONE.replace("iPhone", "iPad"),
                                     "isAvailable": True})
        for name, available in [("watchOS-27", True), ("iOS-27", False), ("tvOS-27", True)]:
            data["runtimes"].append({
                "identifier": IOS.replace("iOS-26-5", name), "version": "27.0",
                "isAvailable": available, "supportedDeviceTypes": [{"identifier": PHONE}],
            })
        for fixture, minimum in [(data, "16.4"), (inventory(), "26.5.1")]:
            with self.assertRaisesRegex(smoke.SmokeError, "No installed"):
                smoke.choose_profile(fixture, minimum)

    def test_numeric_runtime_order_and_supported_types_without_existing_devices(self):
        data = inventory()
        latest = IOS.replace("26-5", "26-10")
        data["runtimes"].append({
            "identifier": latest, "version": "26.10", "isAvailable": True,
            "supportedDeviceTypes": [{"identifier": PHONE}, PHONE.replace("-Pro-Max", "")],
        })
        self.assertEqual(smoke.choose_profile(data, "26.5.0"), (PHONE, latest))

    def test_screen_checks_follow_the_existing_mobile_app(self):
        mobile = HERE.parents[1]
        app = json.loads((mobile / "app.json").read_text())["expo"]
        self.assertEqual(smoke.BUNDLE_ID, app["ios"]["bundleIdentifier"])
        screen = (mobile / "src/app/index.tsx").read_text()
        for marker in (*READY, smoke.UNAVAILABLE):
            self.assertIn(marker, screen)
        self.assertIn("engineAvailable", screen)

    def test_screen_must_contain_both_complete_phrases_and_no_error(self):
        wrapped = "• RUST engine loaded\nReviews stay on this device.\nReview the signed ﬁelds"
        self.assertEqual(smoke.screen_state(wrapped), "ready")
        for text in ("", "Taldoko", *READY, "Rust engine loaded. " + smoke.HEADING,
                     wrapped.replace("RUST", "TRUST"), wrapped.replace("loaded", "not loaded")):
            self.assertEqual(smoke.screen_state(text), "waiting")
        for text in (smoke.UNAVAILABLE, "Native engine\nunavailable", "No bundle URL present"):
            self.assertEqual(smoke.screen_state(wrapped + "\n" + text), "unavailable")


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.derived = self.root / "Derived Data"
        self.evidence = self.root / "test result"
        self.app = self.derived / smoke.PRODUCT
        self.app.mkdir(parents=True)
        self.info = {"CFBundleIdentifier": smoke.BUNDLE_ID, "MinimumOSVersion": "16.4",
                     "CFBundleDisplayName": "Taldoko",
                     "CFBundleSupportedPlatforms": ["iPhoneSimulator"],
                     "DTPlatformName": "iphonesimulator", "CFBundleExecutable": "ClearSign",
                     "CFBundleShortVersionString": "1.2.3", "CFBundleVersion": "7"}
        self.write_info()
        (self.app / "ClearSign").write_bytes(b"inert fixture")
        (self.app / "main.jsbundle").write_bytes(b"inert JS fixture")
        self.calls = []
        self.create_result = NEW
        self.launch_result = "dev.clearsign.mobile: 4242"
        self.lines = iter([READY, READY])
        self.errors = {}
        self.started = self.mock(smoke.subprocess, "run", side_effect=self.invoke)
        self.mock(smoke.time, "sleep")
        self.alive = self.mock(smoke.os, "kill")

    def mock(self, owner, name, **options):
        target = patch.object(owner, name, **options)
        self.addCleanup(target.stop)
        return target.start()

    def write_info(self):
        (self.app / "Info.plist").write_bytes(plistlib.dumps(self.info))

    def invoke(self, argv, **kwargs):
        self.assertEqual(argv[0], "/usr/bin/xcrun")
        self.assertGreater(kwargs["timeout"], 0)
        self.assertNotIn("SIMCTL_CHILD_TEST", kwargs["env"])
        if argv[1] == "simctl":
            action, *args = argv[2:]
            self.calls.append(action)
            value = ""
            if action == "list":
                self.assertEqual(args, ["--json"])
                value = json.dumps(inventory())
            elif action == "create":
                self.assertTrue(args[0].startswith("ClearSign-smoke-"))
                self.assertEqual(args[1:], [PHONE, IOS])
                value = self.create_result
            else:
                self.assertEqual(args[0], NEW)
                if action == "install":
                    self.assertEqual(args[1:], [str(self.app.resolve())])
                elif action == "launch":
                    self.assertEqual(kwargs["timeout"], 180)
                    self.assertEqual(args[1:], [smoke.BUNDLE_ID])
                    value = self.launch_result
                elif action == "io":
                    self.assertEqual(args[1], "screenshot")
                    self.assertEqual(kwargs["timeout"], 120)
                    path = Path(args[2])
                    self.assertEqual(path.parent, self.evidence)
                    self.assertFalse(path.exists())
                    path.write_bytes(b"mocked PNG")
                else:
                    self.assertIn(action, ("boot", "bootstatus", "shutdown", "delete"))
                    self.assertEqual(len(args), 1)
        else:
            self.assertEqual(argv[1:4], ["--sdk", "macosx", "swift"])
            self.assertEqual(Path(argv[-2]), HERE / "recognize.swift")
            self.assertEqual(Path(argv[-1]).read_bytes(), b"mocked PNG")
            action = "vision"
            value = json.dumps(next(self.lines))
        if action in self.errors:
            error = self.errors[action]
            if isinstance(error, BaseException):
                raise error
            return subprocess.CompletedProcess(argv, 1, "", error)
        return subprocess.CompletedProcess(argv, 0, value, "")

    def execute(self, error=None, *, journey=False):
        stderr = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(stderr):
            code = smoke.smoke(self.derived, self.evidence, journey=journey)
        report = json.loads((self.evidence / "result.json").read_text())
        self.assertEqual(report["target"], "iOS Simulator")
        self.assertEqual(code, int(error is not None), report)
        self.assertEqual(report["status"], "failed" if error else "passed")
        if error:
            self.assertIn(error, stderr.getvalue())
        else:
            self.assertEqual(report["errors"], [])
        if report.get("simulatorId"):
            self.assertEqual(self.calls[-2:], ["shutdown", "delete"])
        return report

    def test_only_fresh_device_used_and_evidence_retained(self):
        with patch.dict(smoke.os.environ, {"SIMCTL_CHILD_TEST": "ignored"}):
            report = self.execute()
        self.assertEqual(self.calls, ["list", "create", "boot", "bootstatus", "install",
                                     "launch", "io", "io", "shutdown", "delete"])
        self.assertEqual(report["fileSha256"]["ClearSign"], hashlib.sha256(b"inert fixture").hexdigest())
        self.assertEqual(report["launchPid"], 4242)
        for key in ("bootWaitSeconds", "installSeconds", "launchSeconds"):
            self.assertGreaterEqual(report[key], 0)
        self.assertEqual(self.calls.count("launch"), 1)
        self.assertEqual(len(report["frames"]), 2)
        for frame in report["frames"]:
            self.assertEqual(frame["state"], "ready")
            self.assertTrue((self.evidence / frame["screenshot"]).is_file())
            self.assertEqual((self.evidence / frame["transcript"]).read_text().splitlines(), READY)
        self.alive.assert_called_with(4242, 0)

    def test_missing_or_old_display_name_fails_before_simulator_access(self):
        for name in (None, "ClearSign"):
            self.info.pop("CFBundleDisplayName", None)
            if name is not None:
                self.info["CFBundleDisplayName"] = name
            self.write_info()
            with self.subTest(name=name), self.assertRaisesRegex(smoke.SmokeError, "CFBundleDisplayName"):
                smoke.product(self.derived)
        self.started.assert_not_called()

    def test_bad_product_never_starts_simulator(self):
        for key, value in [("CFBundleIdentifier", "other"), ("DTPlatformName", "iphoneos"),
                           ("CFBundleSupportedPlatforms", ["iPhoneOS"]),
                           ("CFBundleExecutable", "../outside")]:
            old = self.info[key]
            self.info[key] = value
            self.write_info()
            with self.assertRaises(smoke.SmokeError):
                smoke.product(self.derived)
            self.info[key] = old
        self.write_info()
        (self.app / "main.jsbundle").write_bytes(b"")
        self.execute("main.jsbundle")
        self.started.assert_not_called()

    def test_stale_evidence_refused(self):
        self.evidence.mkdir()
        with self.assertRaises(FileExistsError):
            smoke.smoke(self.derived, self.evidence)
        self.started.assert_not_called()

    def test_refuse_aliases_and_preexisting_uuid_without_cleanup(self):
        for udid in ["booted", "all", "unavailable", OLD.lower(), NEW + "\n" + OLD]:
            with self.assertRaisesRegex(smoke.SmokeError, "fresh"):
                self.create_result = udid
                smoke.create_simulator(inventory(), PHONE, IOS)
        self.assertEqual(self.calls, ["create"] * 5)

    def test_wait_for_two_consecutive_matching_frames(self):
        self.lines = iter([[], READY, [smoke.HEADING], READY, READY])
        self.assertEqual(len(self.execute()["frames"]), 5)

    def test_never_combine_evidence_from_separate_frames(self):
        self.lines = iter([[smoke.BANNER], [smoke.HEADING]] * 6)
        self.assertEqual(len(self.execute("Two consecutive")["frames"]), 12)

    def test_unavailable_engine_aborts_with_screenshot(self):
        self.lines = iter([[smoke.UNAVAILABLE, smoke.HEADING]])
        frame, = self.execute("missing native engine")["frames"]
        self.assertEqual(frame["state"], "unavailable")
        self.assertTrue((self.evidence / frame["screenshot"]).is_file())

    def test_timed_out_capture_never_trusts_a_partial_png(self):
        self.errors["io"] = subprocess.TimeoutExpired(["simctl", "io"], 120)
        report = self.execute("io timed out after 120s")
        self.assertEqual(report["frames"], [])
        self.assertTrue((self.evidence / "screen-01.png").is_file())
        self.assertEqual(self.calls.count("launch"), 1)

    def test_journey_runs_on_the_checked_simulator_before_cleanup(self):
        receipt = {"status": "passed", "passedTests": 1}
        with patch.object(smoke, "exercise_ui", return_value=receipt) as ui:
            report = self.execute(journey=True)
        ui.assert_called_once_with(NEW, self.app.resolve(), self.evidence, report["fileSha256"])
        self.assertEqual(report["ui"], receipt)

    def test_failed_journey_cannot_pass_or_prevent_cleanup(self):
        with patch.object(smoke, "exercise_ui", side_effect=smoke.SmokeError("no UI pass")):
            report = self.execute("no UI pass", journey=True)
        self.assertEqual(len(report["frames"]), 2)
        self.assertEqual(self.calls[-2:], ["shutdown", "delete"])

    def test_receipt_must_match_device_and_release_files(self):
        ui = self.evidence / "ui"
        ui.mkdir(parents=True)
        digests = {"main.jsbundle": "js", "ClearSign": "binary"}
        expected = {"simulatorId": NEW, "status": "passed", "passedTests": 1,
                    "fileSha256": digests}
        with patch.object(smoke.subprocess, "run"):
            for changes in ({"simulatorId": OLD}, {"status": "failed"}, {"passedTests": 0},
                            {"fileSha256": {**digests, "ClearSign": "wrong"}}):
                (ui / "result.json").write_text(json.dumps({**expected, **changes}))
                with self.assertRaisesRegex(smoke.SmokeError, "evidence"):
                    smoke.exercise_ui(NEW, self.app, self.evidence, digests)
            (ui / "result.json").write_text(json.dumps(expected))
            self.assertEqual(smoke.exercise_ui(NEW, self.app, self.evidence, digests), expected)

    def test_boot_timeout(self):
        self.errors["bootstatus"] = subprocess.TimeoutExpired(
            ["simctl"], 600, output=b"Waiting for data migration\n")
        self.execute("bootstatus timed out after 600s Waiting for data migration")
        self.assertNotIn("install", self.calls)
        self.assertNotIn("install", self.calls)

    def test_interrupt_during_install(self):
        self.errors["install"] = KeyboardInterrupt()
        self.execute("KeyboardInterrupt")
        self.assertNotIn("launch", self.calls)

    def test_launch_output_must_name_the_app_and_pid(self):
        self.launch_result = "other.bundle: 4242"
        self.execute("process ID")
        self.assertNotIn("io", self.calls)

    def test_crash_even_with_matching_images_fails(self):
        self.alive.side_effect = [None, ProcessLookupError()]
        self.execute("exited after launch")

    def test_ocr_failure_keeps_png_and_fails(self):
        self.errors["vision"] = "Vision unavailable"
        report = self.execute("Vision unavailable")
        self.assertTrue((self.evidence / report["frames"][0]["screenshot"]).is_file())

    def test_cleanup_failure_cannot_pass(self):
        self.errors["shutdown"] = "cannot shut down"
        self.execute("Cleanup shutdown failed")

    def test_preserve_launch_and_cleanup_errors(self):
        self.errors.update(launch="cannot launch", delete="cannot delete")
        self.assertEqual(len(self.execute("cannot launch")["errors"]), 2)
