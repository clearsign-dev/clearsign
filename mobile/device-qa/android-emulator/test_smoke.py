"""Host-only tests. SDK processes, signals and the clock are replaced by fakes."""

import json
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET
import zipfile

import smoke
from review_ui import EMPTY, ENGINE, FINDINGS, HASH, PACKAGE, Pending, Screen, public_record

MOBILE = smoke.HERE.parents[1]
EXAMPLE = (MOBILE / "assets/fixtures/bybit-safe-tx.json").read_text()
PNG = b"\x89PNG\r\n\x1a\nfake image bytes\x00\x00\x00\x00IEND\xaeB\x60\x82"
STATES = ("ready", "example", "reviewed", "cleared", "refused", "reset")
LIBRARY = "lib/x86_64/libclearsign_native.so"


def hierarchy(state, *, editor=EXAMPLE, digest=HASH, extra=()):
    root = ET.Element("hierarchy", rotation="0")

    def node(text="", desc="", kind="TextView", bounds="[10,20][40,60]", **attrs):
        return ET.SubElement(root, "node", package=PACKAGE, enabled="true", text=text,
                             bounds=bounds, **{"class": "android.widget." + kind,
                                              "content-desc": desc, **attrs})

    node(ENGINE)
    node("Review the signed fields")
    node(desc="Load attack example", bounds="[60,70][110,110]", clickable="true")
    node("Paste Safe transaction JSON" if state == "ready" else editor, "Safe transaction JSON", "EditText")
    node("1", "Chain ID", "EditText")
    node("v1.3+", bounds="[200,600][280,640]")
    node("Auto", bounds="[100,600][160,640]")
    node(desc="\uf123, Review transaction", bounds="[40,660][300,720]", clickable="true")
    if state == "reviewed":
        for label in ("CRITICAL", "Do not approve this transaction", "SIGNING HASH", "Matches record",
                      digest, "Safe v1.1.x", "Domain is not chain-bound", *FINDINGS,
                      "Network chain ID", "1 — NOT part of this signature", "Safe nonce",
                      "71", "Operation", "DELEGATECALL", "Calldata selector", "0xa9059cbb"):
            node(label)
    elif state == "refused":
        node("REFUSED")
        node("Review refused")
        node("the hash in this file does not match the fields in it under the version given. Check the version.")
    else:
        node(EMPTY)
    for text in extra:
        node(text)
    return ET.tostring(root, encoding="utf-8")


class ScreenTests(unittest.TestCase):
    def test_public_fixture_and_app_id(self):
        self.assertEqual(json.loads((MOBILE / "app.json").read_text())["expo"]["android"]["package"], PACKAGE)
        self.assertEqual(json.loads(EXAMPLE)["safeTxHash"], HASH)
        self.assertTrue(public_record(json.dumps(json.loads(EXAMPLE), indent=2)))
        self.assertFalse(public_record(EXAMPLE.replace('"nonce": 71', '"nonce": 72')))

    def test_result_cannot_match_editor_or_partial_hash(self):
        for digest in ("", HASH[:20], HASH[:-1] + "0", HASH + "…"):
            with self.subTest(digest=digest), self.assertRaises(Pending):
                Screen(hierarchy("reviewed", digest=digest)).check("reviewed")

    def test_missing_or_contradictory_evidence(self):
        xml = hierarchy("reviewed")
        for text in (ENGINE, "CRITICAL", "Matches record", *FINDINGS, "Domain is not chain-bound"):
            with self.subTest(text=text), self.assertRaises(Pending):
                Screen(xml.replace(text.encode(), b"")).check("reviewed")
        with self.assertRaises(Pending):
            Screen(hierarchy("reviewed", extra=["REFUSED"])).check("reviewed")
        with self.assertRaises(Pending):
            Screen(hierarchy("refused").replace(b"the hash in this file", b"wrong error")).check("refused")

    def test_empty_message_alone_cannot_hide_old_result(self):
        for stale in (HASH, "SIGNING HASH", "CRITICAL", FINDINGS[0], "Review refused"):
            with self.subTest(stale=stale), self.assertRaises(Pending):
                Screen(hierarchy("cleared", extra=[stale])).check("cleared")

    def test_wrong_package_and_offscreen_button(self):
        with self.assertRaises(Pending):
            Screen(hierarchy("ready").replace(PACKAGE.encode(), b"other.app", 1))
        for bounds in (b"[0,0][0,0]", b"[900,100][1200,200]", b"bad"):
            xml = hierarchy("ready").replace(b"[60,70][110,110]", bounds)
            with self.assertRaises(Pending):
                Screen(xml).button("Load attack example")


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=smoke.HERE)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.apk = self.root / "dummy release.apk"
        self.write_apk()
        self.clock = 0
        self.index = 0
        self.avd = None
        self.calls = []
        self.captures = []
        self.dumps = []
        self.booted = True
        self.online = False
        self.bad_identity = False
        self.edit = EXAMPLE
        self.after_capture = None
        self.png = PNG
        self.proc = Mock(pid=123456, **{"poll.return_value": None})
        self.popen = self.replace("smoke.subprocess.Popen", return_value=self.proc)
        self.kill = self.replace("smoke.os.killpg")
        self.replace("smoke.subprocess.run", side_effect=self.command)
        self.replace("smoke.time.monotonic", side_effect=lambda: self.clock)
        self.replace("smoke.time.sleep", side_effect=self.advance)

    def replace(self, name, **kwargs):
        mock = patch(name, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def advance(self, seconds):
        self.clock += seconds

    def write_apk(self, missing=None):
        with zipfile.ZipFile(self.apk, "w") as archive:
            for name in ("AndroidManifest.xml", LIBRARY, "assets/index.android.bundle"):
                if name != missing:
                    archive.writestr(name, b"dummy")

    def command(self, args, **kwargs):
        self.assertGreater(kwargs["timeout"], 0)
        self.assertLessEqual(kwargs["timeout"], 90)
        program = args[0].name
        output = b""
        if program == "avdmanager":
            self.avd = args[args.index("-n") + 1]
            self.assertIn(smoke.IMAGE, args)
        elif program == "adb":
            self.assertEqual(args[1:3], ("-s", "emulator-5554"))
            cmd = args[3:]
            self.calls.append(cmd)
            if cmd == ("emu", "avd", "name"):
                output = b"another\nOK\n" if self.bad_identity else (self.avd + "\nOK\n").encode()
            elif cmd[:2] == ("shell", "getprop"):
                output = {"sys.boot_completed": b"1" if self.booted else b"",
                          "ro.boot.qemu": b"1", "ro.product.cpu.abi": b"x86_64"}[cmd[2]]
            elif cmd == ("shell", "pm", "path", "android"):
                output = b"package:/system/framework/framework-res.apk\n"
            elif cmd == ("shell", "cmd", "connectivity", "airplane-mode"):
                output = b"enabled"
            elif cmd == ("shell", "dumpsys", "connectivity"):
                output = b"Active default network: " + (b"101" if self.online else b"none\n")
            elif cmd[0] == "install":
                self.assertEqual(cmd[-1], str(self.apk))
                output = b"Success\n"
            elif cmd[:3] == ("shell", "am", "start"):
                self.assertIn(PACKAGE + "/.MainActivity", cmd)
                output = b"Status: ok\n"
            elif cmd[:3] == ("shell", "uiautomator", "dump"):
                self.dumps.append(cmd[-1])
            elif cmd[:2] == ("exec-out", "cat"):
                self.assertEqual(cmd[-1], self.dumps[-1])
                # Exercise the retry path for a truncated first dump.
                output = b"<hierarchy" if len(self.dumps) == 1 else hierarchy(STATES[self.index], editor=self.edit)
            elif cmd == ("exec-out", "screencap", "-p"):
                self.captures.append(STATES[self.index])
                if self.after_capture:
                    self.after_capture()
                output = self.png
            elif cmd[:3] == ("shell", "input", "tap"):
                self.index += 1
        else:
            self.assertEqual((program, args[1]), ("emulator", "-accel-check"))
        return subprocess.CompletedProcess(args, 0, stdout=output, stderr=b"")

    def run_smoke(self):
        smoke.smoke(self.root, self.apk, self.root)

    def test_full_flow_and_cleanup(self):
        self.run_smoke()
        report = json.loads((self.root / "result.json").read_text())
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["passed"], list(STATES))
        self.assertEqual(report["signingHash"], HASH)
        self.assertEqual(self.captures, list(STATES[1:]))
        self.assertEqual(len(self.dumps), len(set(self.dumps)))
        for state in self.captures:
            self.assertEqual((self.root / f"{state}.png").read_bytes(), PNG)
            Screen((self.root / f"{state}.xml").read_bytes()).check(state)
        taps = [cmd[3:] for cmd in self.calls if cmd[:3] == ("shell", "input", "tap")]
        self.assertEqual(taps, [("85", "90"), ("170", "690"), ("240", "620"),
                                ("170", "690"), ("130", "620")])
        self.assertTrue(self.popen.call_args.kwargs["start_new_session"])
        self.kill.assert_called_once_with(self.proc.pid, signal.SIGTERM)

    def test_missing_abi_or_bundle_never_starts_emulator(self):
        for entry in (LIBRARY, "assets/index.android.bundle"):
            self.write_apk(missing=entry)
            with self.assertRaisesRegex(smoke.Failure, "missing"):
                self.run_smoke()
        self.popen.assert_not_called()
        self.assertFalse(self.calls)

    def test_wrong_guest_rejected_before_mutations(self):
        self.bad_identity = True
        with self.assertRaisesRegex(smoke.Failure, "wrong AVD"):
            self.run_smoke()
        self.assertFalse(any(cmd[0] == "install" or cmd[:2] == ("shell", "input")
                             or "airplane-mode" in cmd for cmd in self.calls))
        self.kill.assert_called_once()

    def test_boot_timeout_and_forced_cleanup(self):
        self.booted = False
        self.proc.wait.side_effect = [subprocess.TimeoutExpired("emulator", 8), 0]
        with self.assertRaisesRegex(smoke.Failure, "Android boot"):
            self.run_smoke()
        self.assertEqual(self.clock, 240)
        self.kill.assert_called_with(self.proc.pid, signal.SIGKILL)

    def test_no_review_with_active_network(self):
        self.online = True
        with self.assertRaisesRegex(smoke.Failure, "offline guest"):
            self.run_smoke()
        self.assertFalse(any(cmd[0] == "install" for cmd in self.calls))
        self.assertFalse(self.captures)

    def test_network_reappears_before_saving(self):
        self.after_capture = lambda: setattr(self, "online", True)
        with self.assertRaisesRegex(Pending, "default network"):
            self.run_smoke()
        self.assertFalse(list(self.root.glob("*.png")))

    def test_changed_input_while_capturing_discards_frame(self):
        self.after_capture = lambda: setattr(self, "edit", '{"dummy":true}')
        with self.assertRaisesRegex(smoke.Failure, "public Bybit"):
            self.run_smoke()
        self.assertEqual(self.captures, ["example"])
        self.assertFalse(list(self.root.glob("*.png")))
        self.assertFalse(list(self.root.glob("*.xml")))

    def test_exit_during_boot_stops_polling(self):
        self.proc.poll.return_value = 3
        self.proc.returncode = 3
        with self.assertRaisesRegex(smoke.Failure, "exited early"):
            self.run_smoke()
        self.assertEqual(self.clock, 0)
        self.kill.assert_not_called()

    def test_cancellation_stops_only_owned_group(self):
        with patch.object(smoke.Emulator, "launch", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.run_smoke()
        self.kill.assert_called_once_with(self.proc.pid, signal.SIGTERM)
        self.assertEqual(json.loads((self.root / "result.json").read_text())["status"], "failed")

    def test_poll_command_limited_to_remaining_budget(self):
        guest = smoke.Emulator(self.root, self.root)
        with patch("smoke.subprocess.run", side_effect=subprocess.TimeoutExpired("adb", 1)) as call:
            with self.assertRaisesRegex(smoke.Failure, "command timed out"):
                guest.wait("probe", 1, lambda: guest.adb("get-state"))
            self.assertEqual(call.call_args.kwargs["timeout"], 1)
        self.assertEqual(guest.command_deadline, guest.deadline)

    def test_no_screenshot_of_unrecognized_input(self):
        self.edit = '{"dummy":true}'
        with self.assertRaisesRegex(smoke.Failure, "public Bybit"):
            self.run_smoke()
        self.assertFalse(self.captures)
        self.assertFalse(list(self.root.glob("*.xml")))
        self.assertEqual(json.loads((self.root / "result.json").read_text())["status"], "failed")

    def test_truncated_screenshot_fails(self):
        self.png = PNG[:10]
        with self.assertRaisesRegex(smoke.Failure, "truncated"):
            self.run_smoke()
        self.assertFalse(list(self.root.glob("*.png")))

    def test_local_or_self_hosted_run_rejected(self):
        with patch.dict("os.environ", {"RUNNER_ENVIRONMENT": "self-hosted"}):
            with self.assertRaisesRegex(smoke.Failure, "GitHub-hosted"):
                smoke.check_runner()


if __name__ == "__main__":
    unittest.main(buffer=True)
