"""Offline checks. No simulator, xcodebuild, signing or application needed."""

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import run_ui as ui


ROOT = Path(__file__).resolve().parent
UDID = "12345678-1234-1234-1234-0123456789AB"
PHONE = {"udid": UDID, "name": "ClearSign-smoke-000000000abc", "state": "Booted",
         "isAvailable": True, "deviceTypeIdentifier": "com.apple.CoreSimulator.SimDeviceType.iPhone-17"}
SUMMARY = {"result": "Passed", "totalTestCount": 1, "passedTests": 1, "failedTests": 0, "skippedTests": 0}


class ProjectTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "Apple plutil is required")
    def test_only_one_test_bundle_and_shared_scheme(self):
        data = subprocess.check_output(
            ["/usr/bin/plutil", "-convert", "json", "-o", "-", ui.PROJECT / "project.pbxproj"],
            timeout=10)
        project = json.loads(data)
        objs = project["objects"]
        target_id, = objs[project["rootObject"]]["targets"]
        target = objs[target_id]
        self.assertEqual(target["productType"], "com.apple.product-type.bundle.ui-testing")
        self.assertEqual(target["dependencies"], [])
        self.assertEqual(target["name"], ui.SCHEME)
        self.assertEqual(objs[target["productReference"]]["path"], ui.SCHEME + ".xctest")
        self.assertEqual([o["name"] for o in objs.values() if o["isa"] == "PBXNativeTarget"], [ui.SCHEME])
        for obj in objs.values():
            self.assertNotIn(obj["isa"], ["PBXShellScriptBuildPhase", "XCRemoteSwiftPackageReference"])
            settings = obj.get("buildSettings", {})
            self.assertFalse({"TEST_TARGET_NAME", "TEST_HOST", "BUNDLE_LOADER"} & settings.keys())
        sources = {objs[objs[ref]["fileRef"]]["path"] for phase in target["buildPhases"]
                   for ref in objs[phase]["files"]}
        self.assertEqual(sources, {"ReportChecks.swift", "ReleaseJourneyTests.swift"})
        self.assertTrue(all((ROOT / name).is_file() for name in sources))
        scheme = ET.parse(ui.PROJECT / f"xcshareddata/xcschemes/{ui.SCHEME}.xcscheme")
        refs = scheme.findall(".//BuildableReference")
        self.assertEqual([ref.get("BlueprintIdentifier") for ref in refs], [target_id, target_id])
        test, = scheme.findall(".//TestableReference")
        self.assertEqual((test.get("skipped"), test.get("parallelizable")), ("NO", "NO"))
        source = (ROOT / "ReleaseJourneyTests.swift").read_text()
        self.assertIn(f'XCUIApplication(bundleIdentifier: "{ui.BUNDLE}")', source)
        self.assertIn("func " + ui.TEST.split("/")[-1] + "()", source)
        for forbidden in ["XCUIApplication()", ".launch()", "launchArguments", "launchEnvironment"]:
            self.assertNotIn(forbidden, source)

    def test_timeout_targets_own_group_only(self):
        timeout = subprocess.TimeoutExpired("xcodebuild", 600)
        with patch.object(subprocess, "Popen") as popen, patch.object(os, "killpg") as kill:
            proc = popen.return_value
            proc.poll.return_value = None
            proc.wait.side_effect = [timeout, timeout, 1]
            with self.assertRaises(subprocess.TimeoutExpired):
                ui.test_once(["xcodebuild"])
            self.assertTrue(popen.call_args.kwargs["start_new_session"])
            self.assertEqual([item.args for item in kill.call_args_list],
                             [(proc.pid, signal.SIGTERM), (proc.pid, signal.SIGKILL)])

    def test_signature_classification_is_read_only(self):
        app = Path("/fixture/ClearSign.app")
        unsigned = f"{app}: code object is not signed at all"
        adhoc = "Signature=adhoc\nTeamIdentifier=not set"
        with patch.object(subprocess, "run") as tool:
            for code, output, state in [(1, unsigned, "unsigned"), (0, adhoc, "ad hoc")]:
                tool.return_value = subprocess.CompletedProcess([], code, output)
                self.assertEqual(ui.signing_state(app), state)
                self.assertEqual(tool.call_args.args[0], ["/usr/bin/codesign", "-d", "--verbose=4", app])
            for code, output in [(1, "unrelated failure"), (2, unsigned), (0, ""),
                                 (0, adhoc + "\nAuthority=Example"), (0, "TeamIdentifier=TEAM")]:
                tool.return_value = subprocess.CompletedProcess([], code, output)
                with self.assertRaises(ValueError):
                    ui.signing_state(app)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(work.cleanup)
        self.temp = Path(work.name)
        self.app = self.temp / "clearsign-ios" / ui.PRODUCT
        self.app.mkdir(parents=True)
        self.installed = self.temp / "container" / "ClearSign.app"
        self.evidence = self.temp / "clearsign-ios-evidence" / "ui"
        self.evidence.parent.mkdir()
        self.info = {"CFBundleIdentifier": ui.BUNDLE, "CFBundleExecutable": "ClearSign",
                     "CFBundleSupportedPlatforms": ["iPhoneSimulator"], "DTPlatformName": "iphonesimulator"}
        (self.app / "Info.plist").write_bytes(plistlib.dumps(self.info))
        (self.app / "ClearSign").write_bytes(b"fixture")
        (self.app / "main.jsbundle").write_bytes(b"fixture JS")
        (self.app / "Frameworks").mkdir()
        (self.app / "Frameworks/library").write_bytes(b"fixture library")
        shutil.copytree(self.app, self.installed)
        self.phone = dict(PHONE)
        self.summary = dict(SUMMARY)
        self.start(patch.dict(os.environ, GITHUB_ACTIONS="true", RUNNER_ENVIRONMENT="github-hosted",
                              RUNNER_TEMP=str(self.temp)))
        self.start(patch.object(sys, "platform", "darwin"))
        self.start(patch.object(ui, "signing_state", return_value="unsigned"))
        self.tool = self.start(patch.object(ui, "xcrun", side_effect=self.xcrun))
        self.build = self.start(patch.object(ui, "test_once"))

    def start(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def xcrun(self, *args):
        if args == ("simctl", "list", "devices", "--json"):
            return json.dumps({"devices": {"com.apple.CoreSimulator.SimRuntime.iOS-26-0": [self.phone]}})
        if args == ("simctl", "get_app_container", UDID, ui.BUNDLE, "app"):
            return str(self.installed)
        self.assertEqual(args, ("xcresulttool", "get", "test-results", "summary", "--path",
                                str(self.evidence / "PublicExamples.xcresult")))
        return json.dumps(self.summary)

    def execute(self):
        with redirect_stdout(io.StringIO()):
            ui.run(UDID, self.app, self.evidence)

    def status(self):
        return json.loads((self.evidence / "result.json").read_text())["status"]

    def test_targeted_once_and_isolated(self):
        self.execute()
        self.assertEqual(self.status(), "passed")
        self.build.assert_called_once()
        args, = self.build.call_args.args
        self.assertEqual(args[args.index("-destination") + 1], f"platform=iOS Simulator,id={UDID}")
        self.assertEqual(args[args.index("-parallel-testing-enabled") + 1], "NO")
        self.assertIn("-only-testing:" + ui.TEST, args)
        self.assertNotIn("-workspace", args)
        self.assertNotIn(str(self.app), args)
        derived = Path(args[args.index("-derivedDataPath") + 1])
        self.assertEqual(derived.parent, self.temp)
        self.assertFalse(derived.exists())
        self.assertEqual(sum(c.args[:2] == ("simctl", "get_app_container")
                             for c in self.tool.call_args_list), 2)
        with self.assertRaises(FileExistsError):
            self.execute()
        self.build.assert_called_once()

    def test_wrong_host_or_non_explicit_target(self):
        with patch.dict(os.environ, RUNNER_ENVIRONMENT="self-hosted"), self.assertRaises(ValueError):
            self.execute()
        for invalid in ("booted", "", "local", UDID + ",OS=latest"):
            with self.assertRaises(ValueError):
                ui.run(invalid, self.app, self.evidence)
        self.tool.assert_not_called()
        self.build.assert_not_called()

    def test_unrelated_or_unavailable_simulator(self):
        for key, wrong in [("name", "Personal"), ("state", "Shutdown"), ("udid", "elsewhere"),
                           ("isAvailable", False), ("deviceTypeIdentifier", "iPad")]:
            with self.subTest(key=key), patch.dict(self.phone, {key: wrong}), self.assertRaises(ValueError):
                self.execute()
        self.build.assert_not_called()

    def test_device_product_and_installed_mismatch(self):
        with self.assertRaises(ValueError):
            ui.run(UDID, self.installed, self.evidence)
        for file in ("main.jsbundle", "ClearSign", "Frameworks/library"):
            item = self.installed / file
            old = item.read_bytes()
            item.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                self.execute()
            item.write_bytes(old)
        for key, wrong in [("CFBundleIdentifier", "other"), ("DTPlatformName", "iphoneos"),
                           ("CFBundleSupportedPlatforms", ["iPhoneOS"]), ("CFBundleExecutable", "../other")]:
            (self.app / "Info.plist").write_bytes(plistlib.dumps({**self.info, key: wrong}))
            with self.assertRaises(ValueError):
                self.execute()
        self.build.assert_not_called()

    def test_replacement_during_ui_testing(self):
        self.build.side_effect = lambda _: (self.installed / "main.jsbundle").write_bytes(b"stale")
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(self.status(), "failed")

    def test_reinstalled_identical_bundle_still_fails(self):
        def reinstall(_):
            self.installed = self.temp / "replacement" / "ClearSign.app"
            shutil.copytree(self.app, self.installed)
        self.build.side_effect = reinstall
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(self.status(), "failed")

    def test_missing_skipped_or_failed_result(self):
        for field, bad in (("result", "Failed"), ("totalTestCount", 0), ("totalTestCount", 2),
                           ("passedTests", 0), ("skippedTests", 1), ("failedTests", 1)):
            with self.assertRaises(ValueError):
                ui.verify_summary({**self.summary, field: bad})
        self.summary.clear()
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(self.status(), "failed")

    def test_no_second_attempt(self):
        self.build.side_effect = subprocess.CalledProcessError(65, "xcodebuild")
        with self.assertRaises(subprocess.CalledProcessError):
            self.execute()
        self.build.assert_called_once()
        self.assertEqual(self.status(), "failed")
        self.assertTrue(self.installed.is_dir())


if __name__ == "__main__":
    unittest.main()
