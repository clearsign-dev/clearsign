"""Run the device packaging checks on inert fixtures with stubbed Apple tools."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import plistlib
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import inspect_device_build as device


class DeviceBuildTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve() / "Derived Data"
        self.app = self.root / "Build/Products/Release-iphoneos/ClearSign.app"
        self.app.mkdir(parents=True)
        self.config = self.root / "app.json"
        self.config.write_text('{"expo":{"version":"1.2.3"}}', encoding="utf-8")
        self.info = {
            "CFBundleIdentifier": "dev.clearsign.mobile", "CFBundlePackageType": "APPL",
            "CFBundleDisplayName": "Taldoko",
            "CFBundleSupportedPlatforms": ["iPhoneOS"], "DTPlatformName": "iphoneos",
            "CFBundleShortVersionString": "1.2.3", "CFBundleExecutable": "ClearSign",
        }
        self.plist = self.app / "Info.plist"
        self.plist.write_bytes(plistlib.dumps(self.info, fmt=plistlib.FMT_BINARY))
        self.exe = self.app / "ClearSign"
        self.exe.write_bytes(b"inert executable")
        self.exe.chmod(0o755)
        self.bundle = self.app / "main.jsbundle"
        self.bundle.write_bytes(b"x" * (1024 * 1024 + 1))
        self.unsigned = f"{self.app}: code object is not signed at all\n"
        self.results = {
            "lipo": (0, "arm64\n"),
            "vtool": (0, "Load command 1\n      cmd LC_BUILD_VERSION\n platform IOS\n"),
            "codesign": (1, self.unsigned),
        }
        config = patch.object(device, "APP_JSON", self.config)
        config.start()
        self.addCleanup(config.stop)
        tools = patch.object(subprocess, "run", side_effect=self.run_tool)
        self.tools = tools.start()
        self.addCleanup(tools.stop)

    def run_tool(self, args, **kwargs):
        name = Path(args[0]).name
        expected = {"lipo": ("-archs", self.exe), "vtool": ("-show-build", self.exe),
                    "codesign": ("-d", "--verbose=4", self.app)}
        self.assertEqual(args[1:], expected[name])
        self.assertGreater(kwargs["timeout"], 0)
        code, output = self.results[name]
        return subprocess.CompletedProcess(args, code, output)

    def reject(self, message, args=None):
        out, err = io.StringIO(), io.StringIO()
        if args is None:
            args = ["--derived-data", str(self.root)]
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            device.main(args)
        self.assertNotEqual(caught.exception.code, 0)
        self.assertEqual(out.getvalue(), "")
        self.assertIn(message, err.getvalue())

    def test_cli_reports_exact_hashes_for_the_unsigned_product(self):
        with redirect_stdout(io.StringIO()) as output:
            device.main(["--derived-data", str(self.root)])
        report = json.loads(output.getvalue())
        self.assertEqual(report["appSignature"], "unsigned")
        self.assertEqual(report["version"], "1.2.3")
        self.assertEqual(report["fileSha256"], {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.exe, self.bundle)
        })
        self.assertEqual(self.tools.call_count, 3)

    def test_requires_explicit_device_product_without_redirects(self):
        self.reject("--derived-data", [])
        self.reject("--derived-data", ["--derived-data", ""])
        self.reject("missing", ["--derived-data", str(self.root / "missing")])
        products = self.app.parent
        simulator = products.with_name("Release-iphonesimulator")
        products.rename(simulator)
        self.reject("Release-iphoneos")
        products.symlink_to(simulator, target_is_directory=True)
        self.reject("symlinks")
        self.tools.assert_not_called()

    def test_missing_or_wrong_metadata(self):
        for key, wrong in [
            ("CFBundleIdentifier", "another.app"), ("CFBundlePackageType", "FMWK"),
            ("CFBundleDisplayName", "ClearSign"),
            ("CFBundleSupportedPlatforms", ["iPhoneSimulator"]), ("DTPlatformName", "iphonesimulator"),
            ("CFBundleShortVersionString", "1.2.4"), ("CFBundleExecutable", "../outside"),
        ]:
            for value in (None, wrong):
                with self.subTest(key=key, value=value):
                    info = dict(self.info)
                    if value is None:
                        del info[key]
                    else:
                        info[key] = value
                    self.plist.write_bytes(plistlib.dumps(info))
                    self.reject(key)
        self.plist.write_bytes(b"<?xml version='1.0'?><plist>")
        self.reject("inspection failed")

    def test_config_is_required(self):
        for content in ["{}", '{"expo":{"version":""}}', "not json"]:
            self.config.write_text(content, encoding="utf-8")
            self.reject("inspection failed")
        self.config.unlink()
        self.reject("app.json")

    def test_required_files_and_permissions(self):
        self.exe.chmod(0o644)
        self.reject("execute permission")
        self.exe.chmod(0o755)
        for path in (self.plist, self.exe, self.bundle):
            with self.subTest(path=path.name):
                saved = path.rename(self.root / path.name)
                self.reject(path.name)
                path.touch()
                self.reject(path.name)
                path.unlink()
                path.symlink_to(saved)
                self.reject(path.name)
                path.unlink()
                saved.rename(path)
        self.tools.assert_not_called()

    def test_provisioning_profile(self):
        profile = self.app / "embedded.mobileprovision"
        profile.touch()
        self.reject("provisioning")
        profile.unlink()
        profile.symlink_to(self.root / "absent")
        self.reject("provisioning")

    def test_architecture_and_binary_platform(self):
        for archs in ("", "arm64e", "x86_64", "arm64 x86_64"):
            self.results["lipo"] = (0, archs)
            self.reject("arm64")
        self.results["lipo"] = (0, "arm64")
        for output in ("", "platform IOSSIMULATOR", "platform IOS\nplatform MACOS"):
            self.results["vtool"] = (0, output)
            self.reject("Mach-O")

    def test_only_explicit_unsigned_or_identity_free_ad_hoc(self):
        adhoc = "Signature=adhoc\nTeamIdentifier=not set\n"
        self.results["codesign"] = (0, adhoc)
        self.assertEqual(device.inspect_build(self.root)["appSignature"], "ad hoc")
        for code, text in [
            (0, ""), (1, ""), (1, "permission denied"), (2, self.unsigned),
            (1, self.unsigned + "another error"), (0, "Signature=adhoc\n"),
            (0, "Signature size=123\nAuthority=Apple Distribution"),
            (0, adhoc + "Authority=Example"), (0, adhoc + "TeamIdentifier=TEAM"),
            (0, adhoc.replace("not set", "TEAM")),
        ]:
            with self.subTest(code=code, text=text):
                self.results["codesign"] = (code, text)
                self.reject("codesign")

    def test_tool_failures_are_fatal(self):
        for tool in ("lipo", "vtool"):
            with patch.dict(self.results, {tool: (1, self.results[tool][1])}):
                self.reject(tool)
        for error in (FileNotFoundError("tool missing"), subprocess.TimeoutExpired("lipo", 30)):
            self.tools.side_effect = error
            self.reject("inspection failed")


if __name__ == "__main__":
    unittest.main()
