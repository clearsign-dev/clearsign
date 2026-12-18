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
from review_ui import (CHANGED_PAYMENT_HASH, EMPTY, ENGINE, FINDINGS, HASH, LIST_RECIPIENT,
                       PACKAGE, PAYMENT_FINDING, PAYMENT_HASH, PROPOSED_RECIPIENT, BelowFold,
                       Pending, PhoneScreen, Screen, public_record)

MOBILE = smoke.HERE.parents[1]
FIXTURES = MOBILE / "assets/fixtures"
EXAMPLE = (FIXTURES / "bybit-safe-tx.json").read_text()
PLAN = json.dumps(json.loads((FIXTURES / "payments.json").read_text()), indent=2)
RECORD = json.dumps(json.loads((FIXTURES / "safe-250.json").read_text()), indent=2)
FIRST = json.loads(PLAN)["payments"][0]["recipient"]


def edited_proposal():
    # Match JSON.stringify(copiedProposal, null, 2). Keep the original record
    # and list available for the switch back and the wrong-direction tests.
    copy = json.loads(RECORD)
    copy["data"] = copy["data"].replace(FIRST[2:], FIRST[2:-1] + "7", 1)
    del copy["safeTxHash"]
    return json.dumps(copy, indent=2)


CHANGED_RECORD = edited_proposal()
EDITED_LIST = PLAN.replace(FIRST, FIRST[:-1] + "7", 1)
PNG = (b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 1080, 2160)
       + b"fake image bytes\x00\x00\x00\x00IEND\xaeB\x60\x82")
BYBIT = ("ready", "example", "reviewed", "cleared", "refused", "reset")
PAYMENTS = ("payments-ready", "payments-changed", "payments-matched", "payments-cleared")
STATES = BYBIT + PAYMENTS
# Fake seconds for post-install isolation, a truncated dump and a stable target.
STARTUP = 3
LIBRARY = "lib/x86_64/libclearsign_native.so"
OFFLINE = (b"enabled", b"Active default network: none\n")
ONLINE = (b"enabled", b"Active default network: 101\n")


def new_tree():
    root = ET.Element("hierarchy", rotation="0")

    def node(text="", desc="", kind="TextView", bounds="[10,20][40,60]", **attrs):
        return ET.SubElement(root, "node", package=PACKAGE, text=text,
                             bounds=bounds, **{"enabled": "true", "class": "android.widget." + kind,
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
                      digest, "Safe v1.1.x or v1.2.0", "Domain is not chain-bound", *FINDINGS,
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


def payment_hierarchy(state, *, plan=None, record=None, digest=None, extra=(), draft=None):
    root, node = new_tree()
    changed = state == "payments-changed"
    empty = state in ("payments-ready", "payments-cleared")
    node("Compare payments")
    kind = "Button" if draft else "TextView"
    node(desc="Clear payments", kind=kind, bounds="[950,80][1050,130]", clickable="true")
    if draft in (None, "start", "example", "cleared"):
        node(desc="Original batch" if changed else "Load payment example",
             kind=kind, bounds="[80,200][300,260]", clickable="true")
    if draft:
        node(desc="Import 01   Payment list", kind="Button", bounds="[290,300][390,350]", clickable="true")
        node(desc="Import 02   Safe proposal", kind="Button", bounds="[290,600][390,650]", clickable="true")
        if draft in ("blocked", "still-blocked"):
            node("Payment list. File selection canceled. Previous text kept. Retry, edit or confirm it below.")
            node(desc="Use previous text for Payment list", kind="Button",
                 bounds="[75,415][285,465]", clickable="true")
        if draft in ("blocked", "still-blocked", "kept"):
            plan, record = PLAN, CHANGED_RECORD
        node(desc="Compare files", kind="Button", bounds="[50,850][400,900]", clickable="true",
             enabled="false" if draft in ("start", "blocked", "still-blocked", "cleared") else "true")
        node("Compare files")  # Enabled child text is never evidence of button state.
    if plan is None:
        plan = "Paste list JSON · 32 KiB max" if empty else PLAN
    if record is None:
        record = "Paste Safe JSON · 1 MiB max" if empty else (CHANGED_RECORD if changed else RECORD)
    node(plan, "Payment list JSON", "EditText")
    node(record, "Proposed Safe JSON", "EditText")
    if empty:
        node("No comparison yet")
    else:
        node(kind="View", **{"resource-id": "payment-result"})
        node("Do not sign. An unresolved finding remains.")
        node("1 difference found" if changed else "No payment differences")
        node("Chain 1 · 4 proposed transfers · Raw units")
        if changed:
            for text in ("Payment 1 · recipient", "Payment list",
                         LIST_RECIPIENT, "Safe proposal", PROPOSED_RECIPIENT):
                node(text)
        if digest is None:
            digest = CHANGED_PAYMENT_HASH if changed else PAYMENT_HASH
        node(kind="View", **{"resource-id": PACKAGE + ":id/review-result"})
        for text in ("BLIND", "Taldoko cannot fully interpret this", "SIGNING HASH",
                     "Not supplied in record" if changed else "Matches record",
                     digest, "#1 SELECTOR_IS_NOT_BEHAVIOUR"):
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
        for stale in (HASH, "SIGNING HASH", "CRITICAL", FINDINGS[0], "Review refused",
                      "Taldoko cannot fully interpret this"):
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
    def test_mobile_fixtures_and_two_proposals(self):
        examples = MOBILE.parent / "signing-core/crates/clearsign-api/examples"
        for name in ("payments.json", "safe-250.json"):
            self.assertEqual((FIXTURES / name).read_bytes(), (examples / name).read_bytes())
        self.assertEqual(LIST_RECIPIENT, "0x75d91395CD36f24f990bbdE69993cB20B96EcFa6")
        self.assertEqual(PROPOSED_RECIPIENT, "0x75d91395Cd36F24f990BBDe69993CB20B96eCfa7")
        self.assertEqual(FIRST, LIST_RECIPIENT.lower())
        self.assertEqual(CHANGED_PAYMENT_HASH, "0x9e7bee87533b96f73e98d156bc8c4a0c9a9c7164358069de7d2ea664b400e694")
        original, changed = json.loads(RECORD), json.loads(CHANGED_RECORD)
        self.assertEqual(original.pop("safeTxHash"), PAYMENT_HASH)
        before, after = original.pop("data"), changed.pop("data")
        self.assertEqual(changed, original)
        start = before.index(FIRST[2:])
        self.assertEqual(after, before[:start] + PROPOSED_RECIPIENT[2:].lower() + before[start + 40:])
        self.assertEqual(hashlib.sha256(CHANGED_RECORD.encode()).hexdigest(),
                         "37ad067ae7684f803db4c1b5eb51d94245b1e03e0c20f89009226861a5a88cd7")
        for state in PAYMENTS:
            Screen(payment_hierarchy(state)).check(state)
        for state, record in (("payments-changed", CHANGED_RECORD), ("payments-matched", RECORD)):
            self.assertEqual(Screen(payment_hierarchy(state)).fields,
                             {"Payment list JSON": PLAN, "Proposed Safe JSON": record})
        Screen(payment_hierarchy("payments-cleared", plan="", record="")).check("payments-cleared")

    def test_warning_cannot_follow_payment_result(self):
        warning = b"Do not sign. An unresolved finding remains."
        for state, title in (("payments-changed", b"1 difference found"),
                             ("payments-matched", b"No payment differences")):
            xml = payment_hierarchy(state)
            late = xml.replace(warning, b"SWAP").replace(title, warning).replace(b"SWAP", title)
            with self.subTest(state=state), self.assertRaisesRegex(Pending, "warning must precede"):
                Screen(late).check(state)

    def test_missing_payment_evidence_or_editor_values_only(self):
        for state in ("payments-changed", "payments-matched"):
            xml = payment_hierarchy(state)
            required = ("Compare payments", "payment-result", "review-result", "BLIND",
                        "Taldoko cannot fully interpret this", "SIGNING HASH", PAYMENT_FINDING,
                        "Do not sign. An unresolved finding remains.", "Chain 1 · 4 proposed transfers · Raw units")
            if state == "payments-changed":
                required += ("1 difference found", "Payment 1 · recipient", "Payment list", "Safe proposal",
                             LIST_RECIPIENT, PROPOSED_RECIPIENT, "Not supplied in record")
                expected, other = CHANGED_PAYMENT_HASH, PAYMENT_HASH
            else:
                required += ("No payment differences", "Matches record")
                expected, other = PAYMENT_HASH, CHANGED_PAYMENT_HASH
            for label in required:
                self.assertIn(label.encode(), xml)
                with self.subTest(state=state, missing=label), self.assertRaises(Pending):
                    Screen(xml.replace(label.encode() + b'"', b'"')).check(state)
            for digest in ("", HASH, other, expected[:-1], "hash " + expected, expected.upper()):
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

    def test_only_the_difference_card_can_supply_the_proposed_value(self):
        root = ET.fromstring(payment_hierarchy("payments-changed"))
        after = root.find(f".//node[@text='{PROPOSED_RECIPIENT}']")
        root.remove(after)
        root.append(after)  # A later transfer can repeat the same address.
        with self.assertRaisesRegex(Pending, "misplaced"):
            Screen(ET.tostring(root)).check("payments-changed")
        # The restored proposal may show its original recipient below the review.
        Screen(payment_hierarchy("payments-matched", extra=("Proposed transfers", "Payment 1",
                                                           "Recipient", LIST_RECIPIENT))).check("payments-matched")

    def test_payment_actions_require_a_single_enabled_accessibility_target(self):
        for state, name in (("payments-ready", "Load payment example"), ("payments-changed", "Original batch")):
            frame = payment_hierarchy(state)
            self.assertEqual(Screen(frame).button(name), (190, 230))
            prefixed = frame.replace(name.encode(), ("\uf123, " + name).encode())
            self.assertEqual(Screen(prefixed).button(name), (190, 230))
            for flaw in ("caption only", "disabled", "duplicate", "old label"):
                root = ET.fromstring(frame)
                action = root.find(f".//node[@content-desc='{name}']")
                if flaw == "caption only":
                    action.set("content-desc", "")
                    action.set("text", name)
                elif flaw == "disabled":
                    action.set("enabled", "false")
                elif flaw == "duplicate":
                    root.append(ET.fromstring(ET.tostring(action)))
                else:
                    action.set("content-desc", "Use matching list")
                with self.subTest(state=state, flaw=flaw), self.assertRaises(Pending):
                    Screen(ET.tostring(root)).button(name)

    def test_disabled_control_cannot_be_tapped_through_its_visible_label(self):
        xml = payment_hierarchy("payments-changed", extra=["Original batch"])
        root = ET.fromstring(xml)
        root.find(".//node[@content-desc='Original batch']").set("enabled", "false")
        with self.assertRaisesRegex(Pending, "no enabled button"):
            Screen(ET.tostring(root)).button("Original batch")

    def test_editor_cannot_supply_result_marker(self):
        root = ET.fromstring(payment_hierarchy("payments-changed"))
        marker = root.find(f".//node[@resource-id='{PACKAGE}:id/review-result']")
        root.remove(marker)
        root.find(".//node[@content-desc='Payment list JSON']").set("resource-id", "review-result")
        with self.assertRaisesRegex(Pending, "review-result"):
            Screen(ET.tostring(root)).check("payments-changed")

    def test_only_pinned_input_pairs_can_be_captured(self):
        unclaimed = json.loads(RECORD)
        del unclaimed["safeTxHash"]
        for state, kwargs in (
            ("payments-ready", {"plan": PLAN}),
            ("payments-changed", {"plan": EDITED_LIST, "record": RECORD}),
            ("payments-changed", {"plan": EDITED_LIST}),
            ("payments-matched", {"plan": EDITED_LIST}),
            ("payments-changed", {"plan": PLAN.replace("5500000000", "5500000001")}),
            ("payments-changed", {"record": RECORD}),
            ("payments-changed", {"record": json.dumps(unclaimed)}),
            ("payments-changed", {"record": json.dumps(dict(json.loads(CHANGED_RECORD), safeTxHash=PAYMENT_HASH))}),
            ("payments-changed", {"record": json.dumps(dict(json.loads(CHANGED_RECORD), safeTxHash=CHANGED_PAYMENT_HASH))}),
            ("payments-changed", {"record": CHANGED_RECORD.replace('"nonce": 250', '"nonce": 251')}),
            ("payments-changed", {"record": '{"nonce":0,' + CHANGED_RECORD[1:]}),
            ("payments-matched", {"record": CHANGED_RECORD}),
            ("payments-matched", {"record": json.dumps(unclaimed)}),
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
        ET.SubElement(field, "node", package=PACKAGE, text=CHANGED_PAYMENT_HASH, bounds="[1,1][2,2]")
        with self.assertRaises(Pending):
            Screen(ET.tostring(root)).check("payments-changed")
        xml = xml.replace(b"Proposed Safe JSON", b"Other editor")
        with self.assertRaisesRegex(Pending, "editors"):
            Screen(xml).check("payments-changed")

    def test_contradictory_or_stale_results(self):
        for state, unwanted in (
            ("payments-changed", ("No comparison yet", "No payment differences", "2 differences found",
                                  "Payment 3 · amount", HASH, PAYMENT_HASH, "Stale " + PAYMENT_HASH,
                                  "REFUSED", "Matches record",
                                  "Load payment example", "Use matching list", "Comparison stopped")),
            ("payments-matched", ("1 difference found", "Payment 1 · recipient", PROPOSED_RECIPIENT,
                                  CHANGED_PAYMENT_HASH, "Stale " + CHANGED_PAYMENT_HASH,
                                  PROPOSED_RECIPIENT.lower(), "Not supplied in record", "Original batch",
                                  "CRITICAL", "Checking locally…", "Comparison stopped")),
            ("payments-cleared", ("BLIND", "Taldoko cannot fully interpret this", "CRITICAL", "REFUSED",
                                  "CLEAR", "WARNING", "Matches record", "SIGNING HASH", HASH, PAYMENT_HASH,
                                  "Not supplied in record", CHANGED_PAYMENT_HASH, "Original batch",
                                  "Do not sign. An unresolved finding remains.", LIST_RECIPIENT,
                                  "Hash " + PAYMENT_HASH, "No payment differences",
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
        self.focus = lambda: APP_WINDOW
        self.ready_frame = lambda: hierarchy("ready")
        self.drop_first_tap = False
        self.booted = True
        self.phone_service = iter(())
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
            elif cmd == ("shell", "service", "check", "phone"):
                output = next(self.phone_service, b"Service phone: found\n")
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
            elif cmd == FOCUS:
                output = self.focus()
            elif cmd[:3] == ("shell", "uiautomator", "dump"):
                self.dumps.append(cmd[-1])
            elif cmd[:2] == ("exec-out", "cat"):
                self.assertEqual(cmd[-1], self.dumps[-1])
                # Exercise the retry path for a truncated first dump.
                state = STATES[self.index]
                if len(self.dumps) == 1:
                    output = b"<hierarchy"
                elif state == "ready":
                    output = self.ready_frame()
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
                if self.drop_first_tap:
                    self.drop_first_tap = False
                else:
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
        self.assertEqual(report["changedPaymentSigningHash"], CHANGED_PAYMENT_HASH)
        self.assertIs(report["changedPaymentHashConfirmed"], False)
        self.assertEqual(report["paymentSigningHash"], PAYMENT_HASH)
        self.assertIs(report["paymentHashConfirmed"], True)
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

    def test_ready_waits_for_stable_bounds_even_when_centres_match(self):
        normal = hierarchy("ready")
        moving = normal.replace(b"[60,70][110,110]", b"[50,60][120,120]")
        self.assertNotEqual(normal, moving)
        frames = iter((normal, moving, normal, normal))
        self.ready_frame = lambda: next(frames)
        self.run_smoke()
        self.assertIsNone(next(frames, None))
        self.assertEqual(self.clock, STARTUP + 2)
        self.assertEqual(self.calls.count(("shell", "input", "tap", "85", "90")), 1)

    def test_no_tap_if_activity_loses_focus_before_input(self):
        self.focus = iter([APP_WINDOW] * 6 + [PICKER_WINDOW]).__next__
        with self.assertRaisesRegex(Pending, "foreground activity"):
            self.run_smoke()
        self.assertFalse(any("tap" in cmd for cmd in self.calls))
        self.assertFalse(self.captures)

    def test_offline_loss_between_ready_dumps_is_terminal(self):
        self.samples["post-launch"] = iter([OFFLINE, OFFLINE, OFFLINE, ONLINE, OFFLINE])
        with self.assertRaisesRegex(Pending, "ready.*numeric"):
            self.run_smoke()
        self.assertEqual(next(self.samples["post-launch"]), OFFLINE)
        self.assertFalse(any("tap" in cmd for cmd in self.calls))

    def test_ignored_example_tap_times_out_without_retry_or_screenshot(self):
        self.drop_first_tap = True
        with self.assertRaisesRegex(smoke.Failure, "example: .*placeholder"):
            self.run_smoke()
        self.assertEqual(self.clock, STARTUP + 30)
        self.assertEqual(sum("tap" in cmd for cmd in self.calls), 1)
        self.assertFalse(self.captures)
        self.assertFalse(list(self.root.glob("*.xml")))

    def test_example_requires_one_enabled_clickable_control(self):
        root = ET.fromstring(hierarchy("ready"))
        target = root.find("./node[@content-desc='Load attack example']")
        for attr in ("enabled", "clickable"):
            target.set(attr, "false")
            with self.assertRaisesRegex(Pending, "not interactive"):
                Screen(ET.tostring(root)).example_target()
            target.set(attr, "true")
        root.append(target)
        with self.assertRaisesRegex(Pending, "one example"):
            Screen(ET.tostring(root)).example_target()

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
        self.assertEqual(self.clock, STARTUP + 2)  # Two pending results.
        self.assertEqual(self.captures, list(STATES[1:]))

    def test_matching_result_has_its_own_deadline(self):
        def stuck(state):
            return payment_hierarchy("payments-changed" if state == "payments-matched" else state)

        self.payment_frame = stuck
        with self.assertRaisesRegex(smoke.Failure, "timed out waiting for payments-matched"):
            self.run_smoke()
        self.assertEqual(self.clock, STARTUP + 30)
        self.assertEqual(self.captures, list(STATES[1:-2]))
        report = json.loads((self.root / "result.json").read_text())
        self.assertEqual(report["passed"], list(STATES[:-2]))
        self.assertEqual(report["changedPaymentSigningHash"], CHANGED_PAYMENT_HASH)
        self.assertIs(report["changedPaymentHashConfirmed"], False)
        self.assertNotIn("paymentSigningHash", report)
        self.assertNotIn("paymentHashConfirmed", report)
        self.kill.assert_called_once()

    def test_payment_refusal_cannot_be_polled_away_by_a_later_success(self):
        def refuse_once(state):
            if state == "payments-changed":
                self.payment_frame = payment_hierarchy
                return payment_hierarchy(state, extra=["Comparison stopped"])
            return payment_hierarchy(state)

        self.payment_frame = refuse_once
        with self.assertRaisesRegex(smoke.UnexpectedVerdict, "unexpected payment refusal"):
            self.run_smoke()
        self.assertEqual(self.clock, STARTUP)
        self.assertEqual(self.captures[-1], "payments-ready")
        report = json.loads((self.root / "result.json").read_text())
        self.assertEqual(report["status"], "failed")
        self.assertNotIn("changedPaymentSigningHash", report)
        self.assertNotIn("paymentSigningHash", report)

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

    def test_changed_capture_cannot_revert_to_original_proposal_between_dumps(self):
        def restore():
            if self.captures[-1] == "payments-changed":
                self.payment_frame = lambda state: payment_hierarchy(state, record=RECORD)

        self.after_capture = restore
        with self.assertRaisesRegex(smoke.Failure, "edited ENS proposal"):
            self.run_smoke()
        report = json.loads((self.root / "result.json").read_text())
        self.assertEqual(report["passed"], list(BYBIT) + ["payments-ready"])
        self.assertFalse(any("payment" in k.lower() for k in report))
        self.assertFalse(list(self.root.glob("payments-changed.*")))
        self.assertEqual(self.captures[-1], "payments-changed")

    def test_restored_list_must_still_match_during_confirmation(self):
        def switch_to_old_demo():
            if self.captures[-1] == "payments-matched":
                self.payment_frame = lambda state: payment_hierarchy(state, plan=EDITED_LIST)

        self.after_capture = switch_to_old_demo
        with self.assertRaisesRegex(smoke.Failure, "public ENS payment list"):
            self.run_smoke()
        report = json.loads((self.root / "result.json").read_text())
        self.assertIs(report["changedPaymentHashConfirmed"], False)
        self.assertNotIn("paymentHashConfirmed", report)
        self.assertNotIn("paymentSigningHash", report)
        self.assertFalse(list(self.root.glob("payments-matched.*")))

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

    def test_boot_waits_for_phone_service_before_disabling_data(self):
        self.phone_service = iter([b"Service phone: not found\n", b"", b"Service phone: found\n"])
        self.run_smoke()
        check = ("shell", "service", "check", "phone")
        self.assertEqual(self.calls.count(check), 3)
        self.assertEqual(self.calls[:self.calls.index(("shell", "svc", "data", "disable"))].count(check), 3)
        self.assertEqual(self.probes[0], ("pre-install", 2))

    def test_missing_or_unexpected_phone_service_prevents_installation(self):
        self.phone_service = cycle([b"Service phone: not found\n", b"Service wifi: found\n",
                                    b"Service phone: found\nunexpected\n"])
        with self.assertRaisesRegex(smoke.Failure, "phone service unavailable"):
            self.run_smoke()
        self.assertEqual(self.clock, 240)
        self.assertFalse(any("input" in cmd or "svc" in cmd or "install" in cmd for cmd in self.calls))
        self.assertFalse(self.captures)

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


    def run_with_phone(self, intercept=None, *, draft=None):
        """Run the workflow entry point with the existing tablet fake, then a narrow viewport."""
        self.phone_index = None

        def command(args, **kwargs):
            cmd = args[3:]
            if cmd == ("shell", "am", "force-stop", PACKAGE):
                self.assertEqual(self.captures, list(STATES[1:]))
                self.phone_index = 0
                self.phase = "phone"
            if self.phone_index is None:
                if draft and args[0].name == "adb":
                    reply = draft(cmd)
                    if reply is not None:
                        self.calls.append(cmd)
                        return subprocess.CompletedProcess(args, 0, stdout=reply, stderr=b"")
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

        argv = ["smoke.py", "--apk", str(self.apk)]
        if draft:
            argv.append("--draft-recovery")
        with patch("smoke.subprocess.run", side_effect=command), \
                patch("smoke.check_runner", return_value=self.root), \
                patch("sys.argv", argv):
            try:
                smoke.main()
            finally:
                self.out, = (self.root / "runs").glob("smoke-*")
                self.report = json.loads((self.out / "result.json").read_text())

    def test_cli_reuses_one_guest_and_install_for_three_distinct_phone_views(self):
        self.run_with_phone()
        self.assertNotIn("draftRecovery", self.report)
        self.assertNotIn(FOCUS, self.calls[self.calls.index(("shell", "input", "tap", "85", "90")):])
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
        self.assertEqual(self.clock, STARTUP + 15)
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
        self.assertEqual(self.clock, STARTUP + 1)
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
        self.assertEqual(self.clock, STARTUP)
        self.assertFalse(any("swipe" in cmd for cmd in self.calls))
        self.assertEqual(self.report["status"], "failed")
        self.assertEqual(self.captures[-1], "phone-payments")

    def test_phone_must_not_swipe_past_the_original_hash_claim(self):
        bad = iter([phone_hierarchy("inputs", extra=["Matches record", PAYMENT_HASH])])

        def original(cmd, state):
            if state == PHONE[-1] and cmd[:2] == ("exec-out", "cat"):
                return next(bad, None)

        with self.assertRaisesRegex(smoke.Failure, "unexpected phone verdict"):
            self.run_with_phone(original)
        self.assertFalse(any("swipe" in cmd for cmd in self.calls))
        self.assertNotIn(PHONE[-1], self.report["phone"]["screenshotSha256"])
        self.assertEqual(self.clock, STARTUP)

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
        self.assertEqual(self.clock, STARTUP + 1)
        self.assertFalse(any("swipe" in cmd for cmd in self.calls))

    def test_phone_drag_only_after_two_stable_inputs_then_recheck_result(self):
        def below_fold(cmd, state):
            if state == PHONE[-1] and cmd[:2] == ("exec-out", "cat") and not any("swipe" in c for c in self.calls):
                return phone_hierarchy("inputs")

        self.run_with_phone(below_fold)
        self.assertEqual(self.clock, STARTUP + 2)
        self.assertEqual([cmd[3:] for cmd in self.calls if "swipe" in cmd],
                         [("72", "1650", "72", "570", "800")])
        self.assertEqual(self.report["passed"][-1], PHONE[-1])

    def test_phone_stuck_example_never_counts_as_mismatch(self):
        def stuck(cmd, state):
            if state == PHONE[-1] and cmd[:2] == ("exec-out", "cat"):
                return phone_hierarchy("inputs")

        with self.assertRaisesRegex(smoke.Failure, "timed out waiting for phone-payments-changed"):
            self.run_with_phone(stuck)
        self.assertEqual(self.clock, STARTUP + 45)
        self.assertEqual(sum("swipe" in cmd for cmd in self.calls), 3)
        self.assertEqual(self.report["status"], "failed")
        self.assertEqual(self.captures[-1], "phone-payments")


    def run_draft(self, intercept=None):
        stages = iter(("start", "example", "picker", "blocked", "still-blocked", "kept", "rechecked", "cleared"))
        self.stage = None
        self.draft_frames = []
        self.draft_actions = []

        def command(cmd):
            if not self.stage:
                if cmd != FOCUS or not self.captures:
                    return
                self.assertEqual(self.captures, list(STATES[1:]))
                self.stage = next(stages)
            reply = intercept(cmd, self.stage) if intercept else None
            if reply is not None:
                return reply
            if cmd == FOCUS:
                return PICKER_WINDOW if self.stage == "picker" else APP_WINDOW
            if cmd in (("shell", "cmd", "connectivity", "airplane-mode"),
                       ("shell", "dumpsys", "connectivity")):
                return
            if self.stage == "picker":
                self.assertEqual(cmd, BACK)  # No dumps, taps or screenshots in DocumentsUI.
            elif cmd[:3] == ("shell", "uiautomator", "dump"):
                return
            elif cmd[:2] == ("exec-out", "cat"):
                self.assertEqual(cmd[-1], self.dumps[-1])
                self.draft_frames.append(self.stage)
                return draft_xml(self.stage)
            else:
                self.assertEqual(cmd[:3], ("shell", "input", "tap"))
            self.draft_actions.append(cmd[2:])
            self.stage = next(stages)
            return b""

        self.run_with_phone(draft=command)

    def test_optional_draft_reuses_the_tablet_without_extra_artifacts(self):
        self.run_draft()
        self.assertEqual(self.draft_actions, [
            ("tap", "190", "230"), ("tap", "340", "325"), ("keyevent", "KEYCODE_BACK"),
            ("tap", "225", "875"), ("tap", "180", "440"), ("tap", "225", "875"), ("tap", "1000", "105")])
        self.assertEqual(self.draft_frames, [
            state for state in ("start", "example", "blocked", "still-blocked", "kept", "rechecked", "cleared")
            for _ in range(2)])
        self.assertEqual(self.report["status"], "passed")
        self.assertIn("draftRecovery", self.report)
        self.assertEqual(self.report["passed"], list(STATES + PHONE))
        self.assertEqual(self.captures, list(STATES[1:] + PHONE))
        self.assertEqual(len(list(self.out.iterdir())), 12 + 9 + 1)
        self.assertEqual(len(set(self.dumps)), len(self.dumps))

    def test_draft_requires_stable_picker_focus_before_one_back(self):
        responses = iter([APP_WINDOW, PICKER_WINDOW, b"mCurrentFocus=null",
                          PICKER_WINDOW, PICKER_WINDOW, PICKER_WINDOW])
        seen = []

        def settling(cmd, stage):
            if cmd == FOCUS and stage == "picker":
                seen.append(next(responses))
                return seen[-1]
            if cmd == BACK:
                self.assertEqual(len(seen), 6)

        self.run_draft(settling)
        self.assertEqual(self.calls.count(BACK), 1)

    def test_draft_allows_a_pending_read_and_delayed_keep_without_extra_input(self):
        settling = {"blocked", "kept"}

        def delayed(cmd, stage):
            if cmd[:2] == ("exec-out", "cat") and stage in settling:
                settling.remove(stage)
                if stage == "blocked":
                    return draft_xml("kept", extra=("Reading input…", "Original batch")).replace(
                        b"Compare files", b"")
                return draft_xml("blocked")

        self.run_draft(delayed)
        self.assertFalse(settling)
        self.assertEqual(len(self.draft_actions), 7)
        self.assertEqual(self.report["status"], "passed")

    def test_draft_loading_cannot_coexist_with_confirmation_or_comparison(self):
        frames = iter([draft_xml("blocked", extra=("Reading input…",)).replace(
            b'enabled="false"', b'enabled="true"')])

        def contradictory(cmd, stage):
            if stage == "blocked" and cmd[:2] == ("exec-out", "cat"):
                return next(frames, None)

        with self.assertRaisesRegex(smoke.UnexpectedVerdict, "conflicting state"):
            self.run_draft(contradictory)
        self.assertEqual(self.draft_actions[-1], ("keyevent", "KEYCODE_BACK"))

    def test_draft_waits_for_matching_button_bounds_before_challenge_and_keep(self):
        counts = {"blocked": 0, "still-blocked": 0, "kept": 0}

        def shifted(cmd, stage):
            if stage in counts and cmd[:2] == ("exec-out", "cat"):
                counts[stage] += 1
                if counts[stage] == 1:
                    # Even an identical centre can have different hit bounds.
                    return draft_xml(stage).replace(b"[50,850][400,900]", b"[55,850][395,900]")

        self.run_draft(shifted)
        self.assertEqual(list(counts.values()), [3, 3, 3])
        self.assertEqual(len(self.draft_actions), 7)

    def test_draft_lost_focus_after_dump_aborts_before_reading(self):
        dumped = False

        def switched(cmd, stage):
            nonlocal dumped
            if stage == "blocked":
                if cmd[:3] == ("shell", "uiautomator", "dump"):
                    dumped = True
                elif dumped and cmd == FOCUS:
                    return PICKER_WINDOW
                elif dumped and cmd[:2] == ("exec-out", "cat"):
                    self.fail("read after focus loss")

        with self.assertRaisesRegex(smoke.Failure, "lost focus"):
            self.run_draft(switched)
        self.assertEqual(self.draft_actions[-1], ("keyevent", "KEYCODE_BACK"))

    def test_draft_mixed_tree_is_fatal_on_first_frame(self):
        mixed = iter([draft_xml("blocked").replace(b'dev.clearsign.mobile', b'com.android.documentsui', 1)])

        def swapped(cmd, stage):
            if stage == "blocked" and cmd[:2] == ("exec-out", "cat"):
                return next(mixed, None)

        with self.assertRaisesRegex(smoke.UnexpectedVerdict, "only foreground"):
            self.run_draft(swapped)
        self.assertEqual(self.draft_actions[-1], ("keyevent", "KEYCODE_BACK"))

    def test_draft_unexpected_picker_stops_without_dump_or_back(self):
        def unexpected(cmd, stage):
            if cmd == FOCUS and stage == "picker":
                return PICKER_WINDOW.replace(b"PickActivity", b"OtherActivity")

        with self.assertRaisesRegex(smoke.Failure, "foreground window"):
            self.run_draft(unexpected)
        self.assertNotIn(BACK, self.calls)
        self.assertNotIn("OtherActivity", str(self.report))
        self.assertEqual(self.report["status"], "failed")
        self.assertNotIn("draftRecovery", self.report)
        self.kill.assert_called_once()

    def test_draft_no_second_back_or_dump_if_picker_stays_open(self):
        def stuck(cmd, stage):
            if cmd == FOCUS and stage == "blocked":
                return PICKER_WINDOW

        with self.assertRaisesRegex(smoke.Failure, "timed out waiting for draft-return"):
            self.run_draft(stuck)
        self.assertEqual(self.calls.count(BACK), 1)
        self.assertEqual(self.draft_frames, ["start", "start", "example", "example"])
        self.assertLessEqual(self.clock, STARTUP + 2 + 1 + 12)

    def test_draft_missing_focus_times_out_without_a_back_or_saved_picker(self):
        def missing(cmd, stage):
            if cmd == FOCUS and stage == "picker":
                return b""

        with self.assertRaisesRegex(smoke.Failure, "timed out waiting for draft-picker"):
            self.run_draft(missing)
        self.assertNotIn(BACK, self.calls)
        self.assertEqual(self.clock, STARTUP + 2 + 12)
        self.assertEqual(self.captures, list(STATES[1:]))

    def test_draft_network_loss_while_waiting_for_picker_aborts_without_retry(self):
        def lose_network(cmd, stage):
            if cmd == FOCUS and stage == "picker":
                self.samples["post-launch"] = iter([ONLINE, OFFLINE])

        with self.assertRaisesRegex(Pending, "draft-picker.*numeric"):
            self.run_draft(lose_network)
        self.assertEqual(next(self.samples["post-launch"]), OFFLINE)
        self.assertNotIn(BACK, self.calls)
        self.assertNotIn("draftRecovery", self.report)

    def test_draft_does_not_poll_away_an_automatic_comparison_after_keep(self):
        def spontaneous(cmd, stage):
            if stage == "kept" and self.draft_frames[-1] == "kept" and cmd[:2] == ("exec-out", "cat"):
                return draft_xml("rechecked")

        with self.assertRaisesRegex(smoke.UnexpectedVerdict, "No comparison yet"):
            self.run_draft(spontaneous)
        self.assertEqual(self.draft_actions[-1], ("tap", "180", "440"))
        self.assertNotIn("draftRecovery", self.report)
        self.assertEqual(self.report["status"], "failed")

    def test_draft_disabled_tap_must_leave_the_issue_and_result_unchanged(self):
        def bypass(cmd, stage):
            if stage == "still-blocked" and cmd[:2] == ("exec-out", "cat"):
                return draft_xml("rechecked")

        with self.assertRaises(smoke.UnexpectedVerdict):
            self.run_draft(bypass)
        self.assertEqual(self.draft_actions[-1], ("tap", "225", "875"))
        self.assertNotIn(("tap", "180", "440"), self.draft_actions)
        self.assertNotIn("draftRecovery", self.report)

    def test_draft_aborts_on_lost_isolation_before_keep(self):
        def missing(cmd, stage):
            if stage == "still-blocked" and cmd[:2] == ("exec-out", "cat"):
                self.samples["post-launch"] = iter([(b"enabled", b""), OFFLINE])

        with self.assertRaisesRegex(Pending, "draft-still-blocked.*missing"):
            self.run_draft(missing)
        self.assertEqual(next(self.samples["post-launch"]), OFFLINE)
        self.assertNotIn(("tap", "180", "440"), self.draft_actions)
        self.assertNotIn("draftRecovery", self.report)


FOCUS = ("shell", "dumpsys window | sed -n '/mCurrentFocus=/p'")
BACK = ("shell", "input", "keyevent", "KEYCODE_BACK")
APP_WINDOW = b"mCurrentFocus=Window{e01 u0 dev.clearsign.mobile/.MainActivity}"
PICKER_WINDOW = (b"mCurrentFocus=Window{b1a0 u0 com.android.documentsui/"
                 b"com.android.documentsui.picker.PickActivity}")


def draft_xml(stage, **kwargs):
    state = "payments-changed" if stage in ("example", "rechecked") else "payments-cleared"
    return payment_hierarchy(state, draft=stage, **kwargs)


class DraftScreenTests(unittest.TestCase):
    def setUp(self):
        self.original = Screen(draft_xml("example")).fields

    def test_draft_clear_requires_disabled_compare_and_clean_example_state(self):
        xml = draft_xml("cleared")
        for frame in (
            xml.replace(b'enabled="false"', b'enabled="true"'),
            xml.replace(b'Load payment example', b''),
            draft_xml("cleared", extra=("Reading input…",)),
            draft_xml("cleared", extra=("Do not sign. An unresolved finding remains.",)),
            draft_xml("cleared", extra=("Payment list. File selection canceled.",)),
        ):
            with self.subTest(), self.assertRaises(Pending):
                smoke.DraftScreen(frame).step("cleared", self.original)

    def test_draft_clear_cannot_poll_away_a_lingering_stop_warning(self):
        for stage in ("start", "cleared"):
            frame = draft_xml(stage, extra=("Do not sign. An unresolved finding remains.",))
            with self.subTest(stage=stage), self.assertRaises(smoke.UnexpectedVerdict):
                smoke.DraftScreen(frame).step(stage, self.original)

    def test_draft_rejects_lost_or_reformatted_text_in_either_input(self):
        for stage in ("blocked", "kept", "rechecked"):
            for field in self.original:
                for value in ("", self.original[field] + " "):
                    root = ET.fromstring(draft_xml(stage))
                    root.find(f".//node[@content-desc='{field}']").set("text", value)
                    with self.subTest(stage=stage, field=field), self.assertRaises(smoke.UnexpectedVerdict):
                        smoke.DraftScreen(ET.tostring(root)).step(stage, self.original)

    def test_draft_requires_correct_issue_action_and_disabled_native_button(self):
        xml = draft_xml("blocked")
        for old, new in (
            (b"Payment list. File selection", b"Safe proposal. File selection"),
            (b"File selection canceled.", b"Could not read the file."),
            (b"Use previous text for Payment list", b"Use previous text for Safe proposal"),
            (b'content-desc="Compare files"', b'content-desc=""'),
            (b'enabled="false"', b'enabled="true"'),
        ):
            with self.subTest(removed=old), self.assertRaises(smoke.UnexpectedVerdict):
                smoke.DraftScreen(xml.replace(old, new)).step("blocked", self.original)

    def test_draft_cannot_retain_a_warning_result_hash_or_findings(self):
        for stage in ("blocked", "kept"):
            for label in ("BLIND", "Taldoko cannot fully interpret this", "Checking locally…",
                          "Comparison stopped", "SIGNING HASH",
                          "Do not sign. An unresolved finding remains.", "Original batch",
                          "Matches record", "No payment differences", "Payment 1 · recipient",
                          "Not supplied in record", "old " + CHANGED_PAYMENT_HASH,
                          "old " + PAYMENT_HASH, PAYMENT_FINDING):
                with self.subTest(stage=stage, label=label), self.assertRaises(smoke.UnexpectedVerdict):
                    smoke.DraftScreen(draft_xml(stage, extra=(label,))).step(stage, self.original)
            for tag in (b"review-result", b"payment-result"):
                xml = draft_xml(stage).replace(b"<node ", b'<node resource-id="' + tag + b'" ', 1)
                with self.subTest(stage=stage, tag=tag), self.assertRaises(smoke.UnexpectedVerdict):
                    smoke.DraftScreen(xml).step(stage, self.original)

    def test_draft_kept_must_unlock_compare_and_require_full_original_difference_on_submit(self):
        root = ET.fromstring(draft_xml("kept"))
        root.find(".//node[@content-desc='Compare files']").set("enabled", "false")
        with self.assertRaises(smoke.UnexpectedVerdict):
            smoke.DraftScreen(ET.tostring(root)).step("kept", self.original)
        xml = draft_xml("rechecked")
        for value in (CHANGED_PAYMENT_HASH, "Not supplied in record", LIST_RECIPIENT, PROPOSED_RECIPIENT,
                      PAYMENT_FINDING, "BLIND", "Do not sign. An unresolved finding remains."):
            with self.subTest(missing=value), self.assertRaises(smoke.UnexpectedVerdict):
                smoke.DraftScreen(xml.replace(value.encode(), b"")).step("rechecked", self.original)


PHONE = ("phone-review", "phone-payments", "phone-payments-changed")


def phone_hierarchy(state, *, extra=(), fields=()):
    root, node = new_tree()

    def row(y, text="", control=""):
        node(text, control, bounds=f"[120,{y - 50}][960,{y + 50}]",
             clickable="true" if control else "false")

    if state == "phone-review":
        row(150, "Taldoko")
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
        row(840, control="Original batch")
        node(PLAN, "Payment list JSON", "EditText")
    elif state == "phone-payments-changed":
        node(kind="View", **{"resource-id": PACKAGE + ":id/payment-result"})
        for i, label in enumerate(("Do not sign. An unresolved finding remains.", "1 difference found",
                                   "Chain 1 · 4 proposed transfers · Raw units", "Payment 1 · recipient",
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
                                         ("Proposed Safe JSON", CHANGED_RECORD))):
            with self.subTest(state=state):
                PhoneScreen(phone_hierarchy(state)).check(state)
                PhoneScreen(phone_hierarchy(state, fields=[field])).check(state)
                with self.assertRaises(Pending):
                    Screen(phone_hierarchy(state)).check(tablet)

    def test_phone_requires_banner_stacked_controls_and_exact_target(self):
        for state, labels in (
            ("phone-review", ("Taldoko", ENGINE, "Review the signed fields", "Load attack example", "Clear transaction", "Payments")),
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
            for field in (("Other", ""), ("Payment list JSON", EDITED_LIST), ("Proposed Safe JSON", RECORD),
                          ("Proposed Safe JSON", "{}"),
                          ("Safe transaction JSON", EXAMPLE)):
                with self.subTest(state=state, key=field[0]), self.assertRaises(Pending):
                    PhoneScreen(phone_hierarchy(state, fields=[field])).check(state)
            forbidden = ("No payment differences", "Comparison stopped", "Checking locally…", "REFUSED",
                         "WARNING", "CRITICAL", "CLEAR", HASH, "2 differences found", "Payment 2 · amount",
                         PAYMENT_HASH, "Hash " + PAYMENT_HASH, "Matches record", "Use matching list")
            forbidden += ("No comparison yet",) if state == PHONE[-1] else (
                "BLIND", "Taldoko cannot fully interpret this", "SIGNING HASH", "Not supplied in record",
                "Do not sign. An unresolved finding remains.", "Original batch", CHANGED_PAYMENT_HASH)
            for label in forbidden:
                with self.subTest(state=state, label=label), self.assertRaises(Pending):
                    PhoneScreen(phone_hierarchy(state, extra=[label])).check(state)

    def test_phone_mismatch_must_stand_alone_in_one_view(self):
        state = PHONE[-1]
        xml = phone_hierarchy(state, fields=[("Payment list JSON", PLAN), ("Proposed Safe JSON", CHANGED_RECORD)])
        PhoneScreen(xml).check(state)
        for label in ("payment-result", "1 difference found", "Payment 1 · recipient", "Do not sign.",
                      "4 proposed transfers", LIST_RECIPIENT, PROPOSED_RECIPIENT):
            with self.subTest(label=label), self.assertRaises(Pending):
                PhoneScreen(xml.replace(label.encode(), b"")).check(state)
        late = xml.replace(b"Do not sign. An unresolved finding remains.", b"SWAP").replace(b"1 difference found", b"Do not sign. An unresolved finding remains.")
        with self.assertRaisesRegex(Pending, "stacked"):
            PhoneScreen(late.replace(b"SWAP", b"1 difference found")).check(state)
        swapped = xml.replace(LIST_RECIPIENT.encode(), b"SWAP").replace(PROPOSED_RECIPIENT.encode(), LIST_RECIPIENT.encode())
        with self.assertRaisesRegex(Pending, "stacked"):
            PhoneScreen(swapped.replace(b"SWAP", PROPOSED_RECIPIENT.encode())).check(state)
        with self.assertRaises(Pending):
            PhoneScreen(xml.replace(LIST_RECIPIENT.encode(), LIST_RECIPIENT.lower().encode())).check(state)

    def test_phone_only_accepts_evidence_for_unclaimed_edited_proposal(self):
        state = PHONE[-1]
        PhoneScreen(phone_hierarchy(state, extra=("BLIND", "SIGNING HASH", CHANGED_PAYMENT_HASH,
                                                 "Not supplied in record"))).check(state)
        for fields in ((("Payment list JSON", EDITED_LIST), ("Proposed Safe JSON", RECORD)),
                       (("Payment list JSON", PLAN), ("Proposed Safe JSON", RECORD)),
                       (("Payment list JSON", EDITED_LIST), ("Proposed Safe JSON", CHANGED_RECORD))):
            with self.subTest(keys=[k for k, _ in fields]), self.assertRaises(smoke.UnexpectedVerdict):
                PhoneScreen(phone_hierarchy(state, fields=fields)).check(state)

    def test_phone_scroll_requires_evidence_specific_to_the_edited_proposal(self):
        state = PHONE[-1]
        inputs = phone_hierarchy("inputs").replace(b"Original batch", b"Compare files")
        # A list shared by both examples cannot distinguish them.
        for frame in (inputs, phone_hierarchy("inputs", extra=["Not supplied in record"]),
                      phone_hierarchy("inputs", fields=[("Proposed Safe JSON", RECORD)]),
                      phone_hierarchy("inputs", extra=[PAYMENT_HASH])):
            with self.assertRaises(Pending) as error:
                PhoneScreen(frame).check(state)
            self.assertNotIsInstance(error.exception, BelowFold)
        changed = phone_hierarchy("inputs", fields=[("Proposed Safe JSON", CHANGED_RECORD)])
        with self.assertRaises(BelowFold):
            PhoneScreen(changed.replace(b"Original batch", b"Compare files")).check(state)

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
