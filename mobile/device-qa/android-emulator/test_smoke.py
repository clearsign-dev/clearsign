"""Host-only tests. SDK processes, signals and the clock are replaced by fakes."""

import hashlib
from itertools import cycle, repeat
import json
from pathlib import Path
import signal
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET
import zipfile

import smoke
from review_ui import BelowFold, PhoneScreen
from review_ui import (EMPTY, ENGINE, FINDINGS, HASH, LIST_RECIPIENT, PACKAGE, PAYMENT_FINDING,
                       PAYMENT_HASH, PROPOSED_RECIPIENT, Pending, Screen, public_record)

MOBILE = smoke.HERE.parents[1]
FIXTURES = MOBILE / "assets/fixtures"
EXAMPLE = (FIXTURES / "bybit-safe-tx.json").read_text()
PLAN = (FIXTURES / "payments.json").read_text()
RECORD = (FIXTURES / "safe-250.json").read_text()
FIRST = json.loads(PLAN)["payments"][0]["recipient"]
CHANGED = PLAN.replace(FIRST, FIRST[:-1] + "7")
PNG = (b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 1080, 2160)
       + b"fake image bytes\x00\x00\x00\x00IEND\xaeB\x60\x82")
BYBIT = ("ready", "example", "reviewed", "cleared", "refused", "reset")
PAYMENTS = ("payments-ready", "payments-changed", "payments-matched", "payments-cleared")
STATES = BYBIT + PAYMENTS
LIBRARY = "lib/x86_64/libclearsign_native.so"
OFFLINE = (b"enabled", b"Active default network: none\n")
ONLINE = (b"enabled", b"Active default network: 101\n")


def new_tree():
    root = ET.Element("hierarchy", rotation="0")

    def node(text="", desc="", kind="TextView", bounds="[10,20][40,60]", **attrs):
        return ET.SubElement(root, "node", package=PACKAGE, enabled="true", text=text,
                             bounds=bounds, **{"class": "android.widget." + kind,
                                              "content-desc": desc, **attrs})

    return root, node


def hierarchy(state, *, editor=EXAMPLE, digest=HASH, extra=()):
    root, node = new_tree()
    node(desc="Payments", bounds="[360,2050][720,2130]", clickable="true")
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


def payment_hierarchy(state, *, plan=None, record=None, digest=PAYMENT_HASH, extra=()):
    root, node = new_tree()
    changed = state == "payments-changed"
    empty = state in ("payments-ready", "payments-cleared")
    node("Compare payments")
    node(desc="Clear payments", bounds="[950,80][1050,130]", clickable="true")
    node(desc="Use matching list" if changed else "Load payment example",
         bounds="[80,200][300,260]", clickable="true")
    if plan is None:
        plan = "Paste list JSON · 32 KiB max" if empty else (CHANGED if changed else PLAN)
    if record is None:
        record = "Paste Safe JSON · 1 MiB max" if empty else RECORD
    node(plan, "Payment list JSON", "EditText")
    node(record, "Proposed Safe JSON", "EditText")
    if empty:
        node("No comparison yet")
    else:
        node(kind="View", **{"resource-id": "payment-result"})
        if changed:
            for text in ("1 difference found", "Payment 1 · recipient", "Payment list",
                         LIST_RECIPIENT, "Safe proposal", PROPOSED_RECIPIENT):
                node(text)
        else:
            node("No payment differences")
        node(kind="View", **{"resource-id": PACKAGE + ":id/review-result"})
        for text in ("BLIND", "SIGNING HASH", "Matches record", digest, "#1 SELECTOR_IS_NOT_BEHAVIOUR"):
            node(text)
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


class PaymentsTests(unittest.TestCase):
    def test_mobile_fixtures_and_two_lists(self):
        examples = MOBILE.parent / "signing-core/crates/clearsign-api/examples"
        for name in ("payments.json", "safe-250.json"):
            self.assertEqual((FIXTURES / name).read_bytes(), (examples / name).read_bytes())
        self.assertEqual(json.loads(RECORD)["safeTxHash"], PAYMENT_HASH)
        self.assertEqual(FIRST, PROPOSED_RECIPIENT.lower())
        self.assertTrue(FIRST.endswith("6"))
        self.assertEqual(json.loads(CHANGED)["payments"][0]["recipient"], LIST_RECIPIENT.lower())
        for state in PAYMENTS:
            Screen(payment_hierarchy(state)).check(state)
        Screen(payment_hierarchy("payments-cleared", plan="", record="")).check("payments-cleared")

    def test_missing_payment_evidence_or_editor_values_only(self):
        for state in ("payments-changed", "payments-matched"):
            xml = payment_hierarchy(state)
            required = ("Compare payments", "review-result", "BLIND", "SIGNING HASH",
                        "Matches record", PAYMENT_FINDING)
            if state == "payments-changed":
                required += ("1 difference found", "Payment 1 · recipient", LIST_RECIPIENT, PROPOSED_RECIPIENT)
            else:
                required += ("No payment differences",)
            for label in required:
                self.assertIn(label.encode(), xml)
                with self.subTest(state=state, missing=label), self.assertRaises(Pending):
                    Screen(xml.replace(label.encode(), b"")).check(state)
            for digest in ("", HASH, PAYMENT_HASH[:-1], "hash " + PAYMENT_HASH, PAYMENT_HASH.upper()):
                with self.subTest(state=state, digest=digest), self.assertRaises(Pending):
                    Screen(payment_hierarchy(state, digest=digest)).check(state)

    def test_exact_checksum_addresses(self):
        xml = payment_hierarchy("payments-changed")
        for address in (LIST_RECIPIENT, PROPOSED_RECIPIENT):
            for incorrect in (address.lower(), address[-3:], address[:-1], "Address " + address):
                with self.subTest(incorrect=incorrect), self.assertRaises(Pending):
                    Screen(xml.replace(address.encode(), incorrect.encode())).check("payments-changed")
        swapped = xml.replace(LIST_RECIPIENT.encode(), b"SWAP")
        swapped = swapped.replace(PROPOSED_RECIPIENT.encode(), LIST_RECIPIENT.encode())
        with self.assertRaisesRegex(Pending, "reversed"):
            Screen(swapped.replace(b"SWAP", PROPOSED_RECIPIENT.encode())).check("payments-changed")

    def test_disabled_control_cannot_be_tapped_through_its_visible_label(self):
        xml = payment_hierarchy("payments-changed", extra=["Use matching list"])
        root = ET.fromstring(xml)
        root.find(".//node[@content-desc='Use matching list']").set("enabled", "false")
        with self.assertRaisesRegex(Pending, "no enabled button"):
            Screen(ET.tostring(root)).button("Use matching list")

    def test_editor_cannot_supply_result_marker(self):
        root = ET.fromstring(payment_hierarchy("payments-changed"))
        marker = root.find(f".//node[@resource-id='{PACKAGE}:id/review-result']")
        root.remove(marker)
        root.find(".//node[@content-desc='Payment list JSON']").set("resource-id", "review-result")
        with self.assertRaisesRegex(Pending, "review-result"):
            Screen(ET.tostring(root)).check("payments-changed")

    def test_only_pinned_input_pairs_can_be_captured(self):
        for state, kwargs in (
            ("payments-ready", {"plan": PLAN}),
            ("payments-changed", {"plan": PLAN}),
            ("payments-matched", {"plan": CHANGED}),
            ("payments-changed", {"plan": CHANGED.replace("5500000000", "5500000001")}),
            ("payments-changed", {"record": RECORD.replace('"nonce": 250', '"nonce": 251')}),
            ("payments-matched", {"record": '{"nonce":0,' + RECORD[1:]}),
            ("payments-cleared", {"record": RECORD}),
        ):
            with self.subTest(state=state, field=list(kwargs)), self.assertRaises(Pending):
                Screen(payment_hierarchy(state, **kwargs)).check(state)

    def test_unexpected_editors_and_editor_descendants(self):
        for desc, attrs in (("Payment list JSON", {}), ("Unrelated", {}),
                            ("Hidden", {"visible-to-user": "false"})):
            root = ET.fromstring(payment_hierarchy("payments-ready"))
            ET.SubElement(root, "node", package=PACKAGE, bounds="[1,1][2,2]", editable="true",
                          **{"content-desc": desc, **attrs})
            with self.subTest(desc=desc), self.assertRaises(Pending):
                Screen(ET.tostring(root)).check("payments-ready")
        xml = payment_hierarchy("payments-changed", digest="")
        root = ET.fromstring(xml)
        field = root.find(".//node[@content-desc='Proposed Safe JSON']")
        ET.SubElement(field, "node", package=PACKAGE, text=PAYMENT_HASH, bounds="[1,1][2,2]")
        with self.assertRaises(Pending):
            Screen(ET.tostring(root)).check("payments-changed")
        xml = xml.replace(b"Proposed Safe JSON", b"Other editor")
        with self.assertRaisesRegex(Pending, "editors"):
            Screen(xml).check("payments-changed")

    def test_contradictory_or_stale_results(self):
        for state, unwanted in (
            ("payments-changed", ("No comparison yet", "No payment differences", "2 differences found",
                                  "Payment 3 · amount", HASH, "REFUSED", "Not supplied in record")),
            ("payments-matched", ("1 difference found", "Payment 1 · recipient", LIST_RECIPIENT,
                                  "CRITICAL", "Checking locally…", "Comparison stopped")),
            ("payments-cleared", ("BLIND", "CRITICAL", "REFUSED", "CLEAR", "WARNING", "Matches record",
                                  "SIGNING HASH", HASH, PAYMENT_HASH, "Hash " + PAYMENT_HASH, "No payment differences",
                                  "1 difference found", PAYMENT_FINDING, PROPOSED_RECIPIENT)),
        ):
            for label in unwanted:
                with self.subTest(state=state, label=label), self.assertRaises(Pending):
                    Screen(payment_hierarchy(state, extra=[label])).check(state)
        xml = payment_hierarchy("payments-cleared")
        for marker in (b"review-result", b"payment-result"):
            with self.subTest(marker=marker), self.assertRaises(Pending):
                Screen(xml.replace(b"<node ", b'<node resource-id="' + marker + b'" ', 1)).check("payments-cleared")


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # The CLI resolves --apk. macOS spells its temp path via /var or /private/var.
        self.root = Path(temp.name).resolve()
        # Keep the mock SDK, AVD and all generated artifacts outside the checkout.
        here = patch.object(smoke, "HERE", self.root)
        here.start()
        self.addCleanup(here.stop)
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
        self.phase = "pre-install"
        self.samples = {}
        self.probes = []
        self.bad_identity = False
        self.edit = EXAMPLE
        self.display = {"size": b"Physical size: 1080x2400\nOverride size: 1080x2160\n",
                        "density": b"Physical density: 420\nOverride density: 160\n"}
        self.payment_frame = payment_hierarchy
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
            elif cmd[:2] == ("shell", "wm") and len(cmd) == 3 and cmd[2] in self.display:
                output = self.display[cmd[2]]
            elif cmd == ("shell", "cmd", "connectivity", "airplane-mode"):
                self.probes.append((self.phase, self.clock))
                samples = self.samples.get(self.phase, iter(()))
                output, self.connectivity = next(samples, ONLINE if self.online else OFFLINE)
            elif cmd == ("shell", "dumpsys", "connectivity"):
                if self.connectivity is None:
                    return subprocess.CompletedProcess(args, 1, stdout=b"unfiltered diagnostic", stderr=b"")
                output = self.connectivity
            elif cmd[0] == "install":
                self.assertEqual(cmd[-1], str(self.apk))
                self.phase = "post-install"
                output = b"Success\n"
            elif cmd[:3] == ("shell", "am", "start"):
                self.assertIn(PACKAGE + "/.MainActivity", cmd)
                self.phase = "post-launch"
                output = b"Status: ok\n"
            elif cmd[:3] == ("shell", "uiautomator", "dump"):
                self.dumps.append(cmd[-1])
            elif cmd[:2] == ("exec-out", "cat"):
                self.assertEqual(cmd[-1], self.dumps[-1])
                # Exercise the retry path for a truncated first dump.
                state = STATES[self.index]
                if len(self.dumps) == 1:
                    output = b"<hierarchy"
                elif state in PAYMENTS:
                    output = self.payment_frame(state)
                else:
                    output = hierarchy(state, editor=self.edit)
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
        self.assertEqual(report["paymentSigningHash"], PAYMENT_HASH)
        self.assertEqual(self.captures, list(STATES[1:]))
        self.assertEqual(len(self.dumps), len(set(self.dumps)))
        for state in self.captures:
            self.assertEqual((self.root / f"{state}.png").read_bytes(), PNG)
            Screen((self.root / f"{state}.xml").read_bytes()).check(state)
        taps = [cmd[3:] for cmd in self.calls if cmd[:3] == ("shell", "input", "tap")]
        self.assertEqual(taps, [("85", "90"), ("170", "690"), ("240", "620"),
                                ("170", "690"), ("130", "620"), ("540", "2090"),
                                ("190", "230"), ("190", "230"), ("1000", "105")])
        self.assertIn(("shell", "wm", "size", "1080x2160"), self.calls)
        self.assertIn(("shell", "wm", "density", "160"), self.calls)
        self.assertEqual(sum(cmd[0] == "install" for cmd in self.calls), 1)
        self.assertFalse(any(cmd[:3] == ("shell", "input", "swipe") for cmd in self.calls))
        self.assertTrue(self.popen.call_args.kwargs["start_new_session"])
        self.kill.assert_called_once_with(self.proc.pid, signal.SIGTERM)

    def test_wrong_display_stops_before_install(self):
        self.display["density"] = b"Physical density: 160\nOverride density: 420\n"
        with self.assertRaisesRegex(smoke.Failure, "expected display density 160"):
            self.run_smoke()
        self.assertEqual(self.clock, 15)
        self.assertFalse(any(cmd[0] == "install" for cmd in self.calls))

    def test_landscape_screenshot_is_never_saved(self):
        with self.assertRaisesRegex(Pending, "portrait rotation"):
            Screen(hierarchy("ready").replace(b'rotation="0"', b'rotation="1"'))
        self.png = PNG[:16] + struct.pack(">II", 2160, 1080) + PNG[24:]
        with self.assertRaisesRegex(smoke.Failure, "portrait size"):
            self.run_smoke()
        self.assertFalse(list(self.root.glob("*.png")))

    def test_payments_wait_for_both_auto_runs_without_extra_input(self):
        waiting = {"payments-changed", "payments-matched"}

        def delayed(state):
            if state in waiting:
                waiting.remove(state)
                return payment_hierarchy(state, extra=["Checking locally…"])
            return payment_hierarchy(state)

        self.payment_frame = delayed
        self.run_smoke()
        self.assertFalse(waiting)
        self.assertEqual(self.clock, 4)  # offline confirmation, truncated dump, two pending results
        self.assertEqual(self.captures, list(STATES[1:]))

    def test_matching_result_has_its_own_deadline(self):
        def stuck(state):
            return payment_hierarchy("payments-changed" if state == "payments-matched" else state)

        self.payment_frame = stuck
        with self.assertRaisesRegex(smoke.Failure, "timed out waiting for payments-matched"):
            self.run_smoke()
        self.assertEqual(self.clock, 32)
        self.assertEqual(self.captures, list(STATES[1:-2]))
        report = json.loads((self.root / "result.json").read_text())
        self.assertEqual(report["passed"], list(STATES[:-2]))
        self.assertNotIn("paymentSigningHash", report)
        self.kill.assert_called_once()

    def test_changed_list_rejected_before_payment_capture(self):
        def unexpected(state):
            if state == "payments-changed":
                return payment_hierarchy(state, plan='{"unexpected":true}')
            return payment_hierarchy(state)

        self.payment_frame = unexpected
        with self.assertRaisesRegex(smoke.Failure, "public ENS payment list"):
            self.run_smoke()
        self.assertEqual(self.captures[-1], "payments-ready")
        self.assertFalse(list(self.root.glob("payments-changed.*")))
        self.assertNotIn("unexpected", (self.root / "result.json").read_text())

    def test_proposal_changed_during_capture_discards_evidence(self):
        def change_proposal():
            if self.captures[-1] == "payments-matched":
                self.payment_frame = lambda state: payment_hierarchy(state, record="{}")

        self.after_capture = change_proposal
        with self.assertRaisesRegex(smoke.Failure, "unchanged public ENS proposal"):
            self.run_smoke()
        self.assertEqual(self.captures[-1], "payments-matched")
        self.assertFalse(list(self.root.glob("payments-matched.*")))

    def test_reappearing_result_after_clear_discards_evidence(self):
        def late_report():
            if self.captures[-1] == "payments-cleared":
                self.payment_frame = lambda state: payment_hierarchy(state, extra=["BLIND"])

        self.after_capture = late_report
        with self.assertRaisesRegex(smoke.Failure, "payments-cleared: stale payment result"):
            self.run_smoke()
        self.assertFalse(list(self.root.glob("payments-cleared.*")))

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
        self.assertEqual(self.clock, 30)
        self.assertFalse(any(cmd[0] == "install" for cmd in self.calls))
        self.assertFalse(self.captures)

    def test_postinstall_reasserts_radios_and_requires_consecutive_confirmations(self):
        self.samples["post-install"] = iter([
            ONLINE, OFFLINE, (b"disabled", OFFLINE[1]), OFFLINE,
            (b"enabled", b"unfiltered diagnostic"), OFFLINE, (b"enabled", None),
            OFFLINE, ONLINE, OFFLINE, OFFLINE,
        ])
        with patch("builtins.print") as log:
            self.run_smoke()
        self.assertEqual(self.probes[:12], [("pre-install", 0)]
                         + [("post-install", second) for second in range(11)])
        self.assertEqual(self.probes[12], ("post-launch", 10))
        install = next(i for i, cmd in enumerate(self.calls) if cmd[0] == "install")
        launch = next(i for i, cmd in enumerate(self.calls) if cmd[:3] == ("shell", "am", "start"))
        radios = [("shell", "cmd", "connectivity", "airplane-mode", "enable"),
                  ("shell", "svc", "wifi", "disable"), ("shell", "svc", "data", "disable")]
        self.assertEqual(self.calls[install + 1:install + 4], radios)
        for cmd in radios:
            self.assertIn(cmd, self.calls[:install])
            self.assertNotIn(cmd, self.calls[launch:])
        diagnostics = str(log.call_args_list)
        for status in ("numeric", "none", "missing"):
            self.assertIn("post-install: airplane mode=enabled, active default network=" + status, diagnostics)
        self.assertNotIn("unfiltered diagnostic", diagnostics)

    def test_postinstall_never_launches_on_flapping_network(self):
        self.samples["post-install"] = cycle([OFFLINE, ONLINE])
        with self.assertRaisesRegex(smoke.Failure, "post-install offline guest.*default network=numeric"):
            self.run_smoke()
        self.assertEqual(self.clock, 30)
        self.assertEqual(self.phase, "post-install")
        self.assertFalse(self.dumps)
        self.assertFalse(self.captures)
        self.kill.assert_called_once()

    def test_missing_postinstall_network_line_fails_closed(self):
        self.samples["post-install"] = repeat((b"enabled", b"unfiltered diagnostic"))
        with self.assertRaisesRegex(smoke.Failure, "post-install.*default network=missing"):
            self.run_smoke()
        self.assertEqual(self.clock, 30)
        self.assertEqual(self.phase, "post-install")
        report = (self.root / "result.json").read_text()
        self.assertNotIn("unfiltered diagnostic", report)
        self.assertEqual(json.loads(report)["passed"], [])

    def test_network_status_is_strict_and_redacted(self):
        for output, category in (
            ("  Active default network: NONE\r\n", "none"),
            ("Active default network: 104", "numeric"),
            ("Default network: none", "missing"),
            ("Active default network: none\nActive default network: none", "multiple"),
            ("Active default network: none\nActive default network: 104", "multiple"),
            ("Active default network: none? device details", "unrecognized"),
            ("Active default network:", "unrecognized"),
        ):
            with self.subTest(category=category):
                self.assertEqual(smoke.default_network(output), category)

    def test_postlaunch_network_is_fatal_even_if_next_read_would_pass(self):
        self.samples["post-launch"] = iter([ONLINE, OFFLINE])
        with self.assertRaisesRegex(Pending, "post-launch.*default network=numeric"):
            self.run_smoke()
        self.assertEqual(self.probes.count(("post-launch", 1)), 1)
        self.assertEqual(self.clock, 1)
        self.assertFalse(self.dumps)
        self.assertFalse(self.captures)

    def test_network_reappears_before_saving(self):
        self.after_capture = lambda: setattr(self, "online", True)
        with self.assertRaisesRegex(Pending, "default network"):
            self.run_smoke()
        self.assertFalse(list(self.root.glob("*.png")))

    def test_missing_network_status_during_payment_capture_is_terminal(self):
        def lose_status():
            if self.captures[-1] == "payments-changed":
                self.samples["post-launch"] = iter([(b"enabled", b"no status line"), OFFLINE])

        self.after_capture = lose_status
        with self.assertRaisesRegex(Pending, "payments-changed.*default network=missing"):
            self.run_smoke()
        self.assertFalse(list(self.root.glob("payments-changed.*")))
        self.assertEqual(next(self.samples["post-launch"]), OFFLINE)
        report = json.loads((self.root / "result.json").read_text())
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["passed"], list(BYBIT) + ["payments-ready"])

    def test_failed_connectivity_command_redacts_diagnostics(self):
        self.samples["post-launch"] = iter([(b"enabled", None), OFFLINE])
        with self.assertRaisesRegex(smoke.Failure, "post-launch: connectivity probe failed"):
            self.run_smoke()
        self.assertNotIn("unfiltered diagnostic", (self.root / "result.json").read_text())
        self.assertFalse(self.dumps)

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


    def run_with_phone(self, intercept=None):
        """Run the workflow entry point with the existing tablet fake, then a narrow viewport."""
        self.phone_index = None

        def command(args, **kwargs):
            cmd = args[3:]
            if cmd == ("shell", "am", "force-stop", PACKAGE):
                self.assertEqual(self.captures, list(STATES[1:]))
                self.phone_index = 0
                self.phase = "phone"
            if self.phone_index is None:
                return self.command(args, **kwargs)

            self.assertEqual(args[1:3], ("-s", "emulator-5554"))
            state = PHONE[self.phone_index]
            if cmd == ("shell", "wm", "density", "480"):
                self.display["density"] = b"Physical density: 420\nOverride density: 480\n"
            if cmd == ("exec-out", "screencap", "-p"):
                self.captures.append(state)
            output = intercept(cmd, state) if intercept else None
            if output is None:
                if cmd[:3] == ("shell", "am", "start"):
                    output = b"Status: ok\nLaunchState: COLD\n"
                elif cmd[:2] == ("exec-out", "cat"):
                    self.assertEqual(cmd[-1], self.dumps[-1])
                    output = phone_hierarchy(state)
                elif cmd == ("exec-out", "screencap", "-p"):
                    output = PNG.replace(b"fake", state.encode())
                elif cmd[:3] == ("shell", "input", "tap"):
                    self.phone_index += 1
                    output = b""
                else:
                    return self.command(args, **kwargs)
            self.calls.append(cmd)
            return subprocess.CompletedProcess(args, 0, stdout=output, stderr=b"")

        with patch("smoke.subprocess.run", side_effect=command), \
                patch("smoke.check_runner", return_value=self.root), \
                patch("sys.argv", ["smoke.py", "--apk", str(self.apk)]):
            try:
                smoke.main()
            finally:
                self.out, = (self.root / "runs").glob("smoke-*")
                self.report = json.loads((self.out / "result.json").read_text())

    def test_cli_reuses_one_guest_and_install_for_three_distinct_phone_views(self):
        self.run_with_phone()
        self.popen.assert_called_once()
        self.kill.assert_called_once()
        self.assertEqual(sum(cmd[0] == "install" for cmd in self.calls), 1)
        start = ("shell", "am", "start", "-W", "-n", PACKAGE + "/.MainActivity")
        self.assertEqual(self.calls.count(start), 2)
        stop = ("shell", "am", "force-stop", PACKAGE)
        self.assertEqual(self.calls.count(stop), 1)
        phone = self.calls[self.calls.index(stop):]
        density = phone.index(("shell", "wm", "density", "480"))
        self.assertIn(("shell", "wm", "density"), phone[density + 1:phone.index(start)])
        self.assertIn(("shell", "wm", "size"), phone[density + 1:phone.index(start)])
        self.assertFalse(any("svc" in cmd or "enable" in cmd or "install" in cmd
                             for cmd in self.calls[self.calls.index(start):]))
        self.assertEqual([cmd[2:] for cmd in phone if cmd[:2] == ("shell", "input")],
                         [("tap", "540", "1920"), ("tap", "540", "840")])
        self.assertEqual(self.report["status"], "passed")
        self.assertEqual(self.report["passed"], list(STATES + PHONE))
        self.assertEqual(self.report["phone"]["sizePx"], [1080, 2160])
        self.assertEqual(self.report["phone"]["densityDpi"], 480)
        self.assertEqual(self.captures, list(STATES[1:] + PHONE))
        self.assertEqual(len(set(self.dumps)), len(self.dumps))
        self.assertEqual(len(list(self.out.glob("*.png"))), 12)
        self.assertEqual(len(list(self.out.glob("*.xml"))), 9)
        for state in PHONE:
            png = (self.out / f"{state}.png").read_bytes()
            self.assertEqual(png, PNG.replace(b"fake", state.encode()))
            self.assertEqual(hashlib.sha256(png).hexdigest(), self.report["phone"]["screenshotSha256"][state])

    def test_stale_tablet_density_times_out_before_second_launch(self):
        def stale(cmd, state):
            if cmd == ("shell", "wm", "density"):
                return b"Physical density: 480\nOverride density: 160\n"

        with self.assertRaisesRegex(smoke.Failure, "phone-display.*density 480"):
            self.run_with_phone(stale)
        self.assertEqual(self.clock, 2 + 15)
        self.assertEqual(sum(cmd[:3] == ("shell", "am", "start") for cmd in self.calls), 1)
        self.assertEqual(self.report["status"], "failed")
        self.assertEqual(self.report["passed"], list(STATES))
        self.kill.assert_called_once()

    def test_phone_requires_a_new_activity(self):
        def warm(cmd, state):
            if cmd[:3] == ("shell", "am", "start"):
                return b"Status: ok\nLaunchState: WARM\n"

        with self.assertRaisesRegex(smoke.Failure, "cold start"):
            self.run_with_phone(warm)
        self.assertFalse(list(self.out.glob("phone-*")))

    def test_phone_network_loss_while_density_settles_aborts_immediately(self):
        def disconnect(cmd, state):
            if cmd == ("shell", "wm", "density"):
                self.samples["phone"] = iter([ONLINE, OFFLINE])
                return b"Physical density: 160"

        with self.assertRaisesRegex(Pending, "phone-display.*numeric"):
            self.run_with_phone(disconnect)
        self.assertEqual(self.clock, 3)
        self.assertEqual(next(self.samples["phone"]), OFFLINE)
        self.assertEqual(sum(cmd[:3] == ("shell", "am", "start") for cmd in self.calls), 1)

    def test_phone_network_probe_failure_in_ui_wait_is_fatal(self):
        def fail_probe(cmd, state):
            if cmd[:2] == ("exec-out", "cat"):
                self.samples["phone"] = iter([(b"enabled", None), OFFLINE])
                return b"<hierarchy"

        with self.assertRaisesRegex(smoke.Failure, "phone-review: connectivity probe failed"):
            self.run_with_phone(fail_probe)
        self.assertEqual(next(self.samples["phone"]), OFFLINE)
        self.assertNotIn("unfiltered diagnostic", str(self.report))
        self.assertFalse(list(self.out.glob("phone-*")))

    def test_phone_network_loss_during_capture_discards_image_and_stops_taps(self):
        def disconnect(cmd, state):
            if cmd == ("exec-out", "screencap", "-p"):
                self.samples["phone"] = iter([(b"disabled", OFFLINE[1]), OFFLINE])

        with self.assertRaisesRegex(Pending, "phone-review.*disabled"):
            self.run_with_phone(disconnect)
        self.assertEqual(next(self.samples["phone"]), OFFLINE)
        self.assertFalse(list(self.out.glob("phone-*")))
        self.assertEqual(self.phone_index, 0)

    def test_phone_changed_after_capture_does_not_retry_or_save(self):
        def changed(cmd, state):
            if cmd[:2] == ("exec-out", "cat") and self.captures[-1] == PHONE[-1]:
                return phone_hierarchy(state).replace(PROPOSED_RECIPIENT.encode(), b"")

        with self.assertRaisesRegex(smoke.Failure, "phone-payments-changed changed during capture"):
            self.run_with_phone(changed)
        self.assertEqual(self.report["status"], "failed")
        self.assertEqual(self.report["passed"], list(STATES + PHONE[:-1]))
        self.assertFalse((self.out / "phone-payments-changed.png").exists())

    def test_tablet_capture_cannot_be_relabelled_as_a_phone(self):
        def tablet(cmd, state):
            if cmd == ("exec-out", "screencap", "-p"):
                return PNG

        with self.assertRaisesRegex(smoke.Failure, "phone-review repeated an earlier screenshot"):
            self.run_with_phone(tablet)
        self.assertFalse(list(self.out.glob("phone-*")))
        self.assertEqual(self.phone_index, 0)

    def test_phone_rejects_repeat_capture(self):
        def repeated(cmd, state):
            if cmd == ("exec-out", "screencap", "-p"):
                return PNG.replace(b"fake", b"repeated")

        with self.assertRaisesRegex(smoke.Failure, "repeated an earlier screenshot"):
            self.run_with_phone(repeated)
        self.assertFalse((self.out / "phone-payments.png").exists())
        self.assertEqual(self.phone_index, 1)

    def test_phone_unexpected_verdict_is_not_retried_or_scrolled_away(self):
        frames = iter([phone_hierarchy("inputs", extra=["Comparison stopped"])])

        def stopped(cmd, state):
            if state == PHONE[-1] and cmd[:2] == ("exec-out", "cat"):
                return next(frames, None)

        with self.assertRaisesRegex(smoke.Failure, "phone-payments-changed: unexpected phone verdict"):
            self.run_with_phone(stopped)
        self.assertEqual(self.clock, 2)
        self.assertFalse(any("swipe" in cmd for cmd in self.calls))
        self.assertEqual(self.report["status"], "failed")
        self.assertEqual(self.captures[-1], "phone-payments")

    def test_phone_density_change_during_capture_discards_image(self):
        def drift(cmd, state):
            if cmd == ("exec-out", "screencap", "-p"):
                self.display["density"] = b"Physical density: 480\nOverride density: 160\n"

        with self.assertRaisesRegex(Pending, "density 480"):
            self.run_with_phone(drift)
        self.assertFalse(list(self.out.glob("phone-*")))
        self.assertEqual(self.report["passed"], list(STATES))

    def test_phone_delayed_auto_scroll_does_not_trigger_a_swipe(self):
        frames = iter([phone_hierarchy("inputs")])

        def delayed(cmd, state):
            if state == PHONE[-1] and cmd[:2] == ("exec-out", "cat"):
                return next(frames, None)

        self.run_with_phone(delayed)
        self.assertEqual(self.clock, 3)
        self.assertFalse(any("swipe" in cmd for cmd in self.calls))

    def test_phone_drag_only_after_two_stable_inputs_then_recheck_result(self):
        def below_fold(cmd, state):
            if state == PHONE[-1] and cmd[:2] == ("exec-out", "cat") and not any("swipe" in c for c in self.calls):
                return phone_hierarchy("inputs")

        self.run_with_phone(below_fold)
        self.assertEqual(self.clock, 4)
        self.assertEqual([cmd[3:] for cmd in self.calls if "swipe" in cmd],
                         [("72", "1650", "72", "570", "800")])
        self.assertEqual(self.report["passed"][-1], PHONE[-1])

    def test_phone_stuck_example_never_counts_as_mismatch(self):
        def stuck(cmd, state):
            if state == PHONE[-1] and cmd[:2] == ("exec-out", "cat"):
                return phone_hierarchy("inputs")

        with self.assertRaisesRegex(smoke.Failure, "timed out waiting for phone-payments-changed"):
            self.run_with_phone(stuck)
        self.assertEqual(self.clock, 2 + 45)
        self.assertEqual(sum("swipe" in cmd for cmd in self.calls), 3)
        self.assertEqual(self.report["status"], "failed")
        self.assertEqual(self.captures[-1], "phone-payments")


PHONE = ("phone-review", "phone-payments", "phone-payments-changed")


def phone_hierarchy(state, *, extra=(), fields=()):
    root, node = new_tree()

    def row(y, text="", control=""):
        node(text, control, bounds=f"[120,{y - 50}][960,{y + 50}]",
             clickable="true" if control else "false")

    if state == "phone-review":
        row(300, ENGINE)
        row(490, "Review the signed fields")
        row(630, control="Load attack example")
        row(1250, control="Clear transaction")
        row(1920, control="Payments")
    elif state == "phone-payments":
        row(420, "Compare payments")
        row(420, control="Clear payments")
        row(840, control="Load payment example")
    elif state == "inputs":
        row(840, control="Use matching list")
        node(CHANGED, "Payment list JSON", "EditText")
    elif state == "phone-payments-changed":
        node(kind="View", **{"resource-id": PACKAGE + ":id/payment-result"})
        for i, label in enumerate(("1 difference found", "Chain 1 · 4 proposed transfers · Raw units",
                                   "Stop. An unresolved finding remains. Do not sign.", "Payment 1 · recipient",
                                   "Payment list", LIST_RECIPIENT, "Safe proposal", PROPOSED_RECIPIENT)):
            row(200 + i * 155, label)
    else:
        raise ValueError(state)
    for label in extra:
        node(label)
    for key, value in fields:
        node(value, key, "EditText")
    return ET.tostring(root, encoding="utf-8")


class PhoneScreenTests(unittest.TestCase):
    def test_phone_viewports_do_not_require_offscreen_fields(self):
        for state, tablet, field in zip(PHONE, ("ready", "payments-ready", "payments-changed"),
                                        (("Chain ID", "1"), ("Payment list JSON", ""),
                                         ("Proposed Safe JSON", RECORD))):
            with self.subTest(state=state):
                PhoneScreen(phone_hierarchy(state)).check(state)
                PhoneScreen(phone_hierarchy(state, fields=[field])).check(state)
                with self.assertRaises(Pending):
                    Screen(phone_hierarchy(state)).check(tablet)

    def test_phone_requires_banner_stacked_controls_and_exact_target(self):
        for state, labels in (
            ("phone-review", (ENGINE, "Review the signed fields", "Load attack example", "Clear transaction", "Payments")),
            ("phone-payments", ("Compare payments", "Clear payments", "Load payment example")),
        ):
            for label in labels:
                root = ET.fromstring(phone_hierarchy(state))
                for node in root:
                    if label in (node.get("text"), node.get("content-desc")):
                        node.set("enabled" if node.get("clickable") == "true" else "visible-to-user", "false")
                with self.subTest(label=label), self.assertRaises(Pending):
                    PhoneScreen(ET.tostring(root)).check(state)
        same_row = phone_hierarchy(PHONE[0]).replace(b"[120,580][960,680]", b"[750,440][960,540]")
        with self.assertRaisesRegex(Pending, "stacked"):
            PhoneScreen(same_row).check(PHONE[0])
        with self.assertRaisesRegex(Pending, "clickable"):
            PhoneScreen(phone_hierarchy(PHONE[1]).replace(b'clickable="true"', b'clickable="false"')).check(PHONE[1])

    def test_phone_rejects_foreign_inputs_verdict_leaks_and_invalid_examples(self):
        for state in PHONE:
            for field in (("Other", ""), ("Payment list JSON", PLAN), ("Proposed Safe JSON", "{}"),
                          ("Safe transaction JSON", EXAMPLE)):
                with self.subTest(state=state, key=field[0]), self.assertRaises(Pending):
                    PhoneScreen(phone_hierarchy(state, fields=[field])).check(state)
            forbidden = ("No payment differences", "Comparison stopped", "Checking locally…", "REFUSED",
                         "WARNING", "CRITICAL", "CLEAR", HASH, "2 differences found", "Payment 2 · amount")
            forbidden += ("No comparison yet",) if state == PHONE[-1] else ("BLIND", "SIGNING HASH", "Matches record")
            for label in forbidden:
                with self.subTest(state=state, label=label), self.assertRaises(Pending):
                    PhoneScreen(phone_hierarchy(state, extra=[label])).check(state)

    def test_phone_mismatch_must_stand_alone_in_one_view(self):
        state = PHONE[-1]
        xml = phone_hierarchy(state, fields=[("Payment list JSON", CHANGED), ("Proposed Safe JSON", RECORD)])
        PhoneScreen(xml).check(state)
        for label in ("payment-result", "1 difference found", "Payment 1 · recipient", "Stop.",
                      "4 proposed transfers", LIST_RECIPIENT, PROPOSED_RECIPIENT):
            with self.subTest(label=label), self.assertRaises(Pending):
                PhoneScreen(xml.replace(label.encode(), b"")).check(state)
        swapped = xml.replace(LIST_RECIPIENT.encode(), b"SWAP").replace(PROPOSED_RECIPIENT.encode(), LIST_RECIPIENT.encode())
        with self.assertRaisesRegex(Pending, "stacked"):
            PhoneScreen(swapped.replace(b"SWAP", PROPOSED_RECIPIENT.encode())).check(state)
        with self.assertRaises(Pending):
            PhoneScreen(xml.replace(LIST_RECIPIENT.encode(), LIST_RECIPIENT.lower().encode())).check(state)

    def test_low_summary_can_request_a_short_swipe_but_bad_inputs_cannot(self):
        state = PHONE[-1]
        low = phone_hierarchy(state).replace(b"[120,150][960,250]", b"[120,950][960,1050]")
        with self.assertRaises(BelowFold) as error:
            PhoneScreen(low.replace(PROPOSED_RECIPIENT.encode(), b"")).check(state)
        self.assertEqual(error.exception.distance, 640)
        for xml in (phone_hierarchy("inputs", extra=["Comparison stopped"]),
                    phone_hierarchy("inputs").replace(b"Payment list JSON", b"Other")):
            with self.assertRaises(Pending) as error:
                PhoneScreen(xml).check(state)
            self.assertNotIsInstance(error.exception, BelowFold)


if __name__ == "__main__":
    unittest.main(buffer=True)
