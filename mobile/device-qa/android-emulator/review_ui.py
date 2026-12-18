"""Assertions on a single Taldoko UIAutomator hierarchy. No device I/O."""

import hashlib
import json
import re
import xml.etree.ElementTree as ET

PACKAGE = "dev.clearsign.mobile"
ENGINE = "Rust engine loaded. Reviews stay on this device."
EMPTY = "The exact review appears here"
BYBIT_HINT = "Paste Safe transaction JSON"
HASH = "0xb3476d061aeb8fc1d605a873c483a2402d88a68a9cdd1a8b47655dd55ba004f8"
# SHA-256 of the bundled public JSON with sorted keys and compact separators.
# This guards screenshot content. It is independent of the Safe signing hash.
PUBLIC_JSON = "81bf24fe2374b9cb9b38cfbd0e6320776bbec13b7bb243bb9566d610d5d7f77e"
FINDINGS = ("#1 SAFE_DELEGATECALL", "#2 SIGNATURE_NOT_CHAIN_BOUND", "#3 COMPARE_SAFE_TX_HASH")
# ENS nonce 250. Only the first recipient in the *list* changes.
PAYMENT_RECORD_JSON = "7ac40d70fc85d9f5a11e50f5ce64b43fe12e0585d62c94998063edc41e3152cc"
CHANGED_LIST_JSON = "722ffb69612ae8bcc9ae5ac91ba14634fc2035d2fde174baf144e2dd7b9287a3"
MATCHING_LIST_JSON = "e2dbe025bdd13c11ed4d3cf0eebe09df02a8f8b1d42ac2259f45e90df7b73c04"
PAYMENT_HASH = "0xa2fd32d2dc43d5d94e48be271926631f70b7065cd778c6a5fe91af47684b9beb"
# Exact before/after strings returned by the compiled cs_payments example.
LIST_RECIPIENT = "0x75d91395Cd36F24f990BBDe69993CB20B96eCfa7"
PROPOSED_RECIPIENT = "0x75d91395CD36f24f990bbdE69993cB20B96EcFa6"
PAYMENT_FINDING = "#1 SELECTOR_IS_NOT_BEHAVIOUR"
BLIND_TITLE = "Taldoko cannot fully interpret this"
PAYMENT_EMPTY = "No comparison yet"
PAYMENT_FIELDS = {"Payment list JSON": "Paste list JSON · 32 KiB max",
                  "Proposed Safe JSON": "Paste Safe JSON · 1 MiB max"}
SIZE = (1080, 2160)


class Pending(Exception):
    """The current frame cannot yet satisfy the requested assertion."""


def public_record(text, expected=PUBLIC_JSON):
    return _record_mismatch(text, expected) is None


def _record_mismatch(text, expected):
    # Pending reaches result.json. Return only fixed categories, never input
    # or exception details. Only a match against the pinned record passes.
    def unique_keys(pairs):
        # A duplicate key could hide non-fixture text in the captured editor.
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate key")
        return obj

    try:
        record = json.loads(text, object_pairs_hook=unique_keys)
        compact = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (ValueError, RecursionError):
        return "malformed or ambiguous JSON"
    if hashlib.sha256(compact.encode()).hexdigest() != expected:
        return "different valid JSON"
    return None


def center(node):
    match = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    if match:
        left, top, right, bottom = map(int, match.groups())
        if 0 <= left < right <= SIZE[0] and 0 <= top < bottom <= SIZE[1]:
            return (left + right) // 2, (top + bottom) // 2
    return None


class Screen:
    def __init__(self, xml):
        root = ET.fromstring(xml)
        nodes = list(root.iter("node"))
        if not nodes or any(n.get("package") != PACKAGE for n in nodes):
            raise Pending("Taldoko is not the only foreground package")
        if root.get("rotation", "0") not in ("0", "2"):
            raise Pending("expected portrait rotation")

        self.labels = {}
        self.fields = {}
        self.result = False
        self.payment_result = False
        for node in nodes:
            visible = node.get("visible-to-user") != "false" and center(node) is not None
            if node.get("class", "").endswith("EditText") or node.get("editable") == "true":
                # The entire XML is saved. Never ignore an extra editor or use
                # its contents, descendants or testID as result evidence.
                if not visible or len(node):
                    raise Pending("unexpected hidden or nested input")
                key = node.get("content-desc")
                if key in self.fields:
                    raise Pending("duplicate input")
                self.fields[key] = node.get("text", "")
                continue
            if not visible:
                continue
            marker = node.get("resource-id", "").split("/")[-1]
            if marker == "review-result":
                self.result = True
            if marker == "payment-result":
                self.payment_result = True
            for attribute in ("text", "content-desc"):
                label = " ".join(node.get(attribute, "").split())
                # A Pressable can expose its Ionicon before the button label.
                label = re.sub(r"^[\ue000-\uf8ff\ufffc\ufffd,\s]+", "", label)
                if label:
                    self.labels.setdefault(label, []).append(node)
        self.hashes = {label for label in self.labels if re.fullmatch(r"0x[0-9a-fA-F]{64}", label)}

    def require(self, *labels):
        missing = [label for label in labels if label not in self.labels]
        if missing:
            raise Pending("missing " + ", ".join(missing))

    def example_target(self):
        # A text child or a second label is not an unambiguous touch target.
        nodes = set(self.labels.get("Load attack example", ()))
        if len(nodes) != 1:
            raise Pending("expected one example button")
        node, = nodes
        if node.get("clickable") != "true" or node.get("enabled") != "true":
            raise Pending("example button is not interactive")
        return center(node), node.get("bounds")

    def button(self, *names):
        # An enabled child Text must not bypass a disabled Pressable.
        for name in names:
            nodes = self.labels.get(name, [])
            controls = [n for n in nodes if n.get("clickable") == "true"]
            for node in controls or nodes:
                if node.get("enabled") == "true":
                    return center(node)
            if controls:
                break
        raise Pending("no enabled button for " + names[0])

    def check(self, state):
        if state.startswith("payments-"):
            return self.check_payments(state)

        self.require(ENGINE, "Review the signed fields", "Auto", "v1.3+")
        if set(self.fields) != {"Safe transaction JSON", "Chain ID"} or self.fields["Chain ID"] != "1":
            raise Pending("expected the JSON editor and chain 1")
        editor = self.fields["Safe transaction JSON"]
        if state == "ready":
            if editor not in ("", BYBIT_HINT):
                raise Pending("expected a fresh empty editor")
        else:
            if editor in ("", BYBIT_HINT):
                mismatch = "placeholder" if editor else "empty"
            else:
                mismatch = _record_mismatch(editor, PUBLIC_JSON)
            if mismatch is not None:
                raise Pending(f"editor does not match the bundled public Bybit record ({mismatch})")

        if {"BLIND", BLIND_TITLE, "CLEAR", "WARNING", "Not supplied in record", "Chain-bound domain",
            "Native engine unavailable in this preview build."} & self.labels.keys():
            raise Pending("unexpected verdict, domain or engine status")
        if state == "reviewed":
            self.require("CRITICAL", "Do not approve this transaction", "SIGNING HASH",
                         "Matches record", "Safe v1.1.x or v1.2.0", "Domain is not chain-bound",
                         *FINDINGS, "Network chain ID", "1 — NOT part of this signature",
                         "Safe nonce", "71", "Operation", "DELEGATECALL", "Calldata selector", "0xa9059cbb")
            if self.hashes != {HASH}:
                raise Pending("missing or incorrect standalone Bybit signing hash")
            if {"REFUSED", "Review refused", EMPTY} & self.labels.keys():
                raise Pending("contradictory result")
            return

        if self.hashes or {"SIGNING HASH", "Matches record", "CRITICAL", "Do not approve this transaction",
                           *FINDINGS, "DELEGATECALL"} & self.labels.keys():
            raise Pending("stale verdict, hash or findings")
        if state == "refused":
            self.require("REFUSED", "Review refused")
            if EMPTY in self.labels:
                raise Pending("empty and refused states visible together")
            if not any(label.startswith("the hash in this file does not match the fields in it "
                                        "under the version given.") for label in self.labels):
                raise Pending("missing wrong-domain refusal explanation")
        elif state in ("ready", "example", "cleared", "reset"):
            self.require(EMPTY)
            if self.result or {"REFUSED", "Review refused", "Reviewing locally"} & self.labels.keys():
                raise Pending("review has not cleared")
        else:
            raise ValueError("unknown UI state")

    def check_payments(self, state, *, retained=None):
        self.require("Compare payments")
        if self.fields.keys() != PAYMENT_FIELDS.keys():
            raise Pending("expected only the payment list and proposed Safe editors")
        labels = self.labels.keys()
        if {"CLEAR", "WARNING", "CRITICAL", "REFUSED", "Review refused", "Comparison stopped",
            "Checking locally…", "Not supplied in record", "Domain is not chain-bound",
            "Payment review requires the native engine in a compatible build."} & labels:
            raise Pending("unexpected payment verdict or engine status")
        differences = {s for s in labels if re.fullmatch(r"\d+ differences? found|Payment \d+ · .+", s)}
        if state in ("payments-ready", "payments-cleared", "payments-draft"):
            if state == "payments-draft":
                if self.fields != retained:
                    raise Pending("expected both original ENS editor strings")
            elif any(self.fields[k] not in ("", hint) for k, hint in PAYMENT_FIELDS.items()):
                raise Pending("expected two empty payment editors")
            self.require(PAYMENT_EMPTY)
            if (self.result or self.payment_result or differences
                    or any(re.search(r"0x[0-9a-fA-F]{64}|^#\d+ ", s) for s in labels)
                    or {"BLIND", BLIND_TITLE, "SIGNING HASH", "Matches record", PAYMENT_FINDING, "No payment differences",
                        LIST_RECIPIENT, PROPOSED_RECIPIENT} & labels
                    or (state != "payments-draft" and "Use matching list" in labels)):
                raise Pending("stale payment result")
            return

        if state not in ("payments-changed", "payments-matched"):
            raise ValueError("unknown payment UI state")
        changed = state == "payments-changed"
        expected = CHANGED_LIST_JSON if changed else MATCHING_LIST_JSON
        if not public_record(self.fields["Payment list JSON"], expected):
            raise Pending("expected the public ENS payment list for this step")
        if not public_record(self.fields["Proposed Safe JSON"], PAYMENT_RECORD_JSON):
            raise Pending("expected the unchanged public ENS proposal")
        if not self.result or PAYMENT_EMPTY in labels:
            raise Pending("expected the payment review-result without the empty state")
        self.require("BLIND", BLIND_TITLE, "SIGNING HASH", "Matches record", PAYMENT_FINDING)
        if self.hashes != {PAYMENT_HASH}:
            raise Pending("missing or incorrect standalone ENS signing hash")
        if changed:
            if differences != {"1 difference found", "Payment 1 · recipient"} or "No payment differences" in labels:
                raise Pending("expected exactly one payment 1 recipient difference")
            self.require(LIST_RECIPIENT, PROPOSED_RECIPIENT)
            # The difference card renders the list first, then the proposal.
            order = list(labels)
            if order.index(LIST_RECIPIENT) > order.index(PROPOSED_RECIPIENT):
                raise Pending("payment recipient values are reversed")
        else:
            self.require("No payment differences")
            if differences or LIST_RECIPIENT in labels:
                raise Pending("stale recipient difference after matching")


class UnexpectedVerdict(Pending):
    """A contradictory terminal result must never be polled away."""


class DraftScreen(Screen):
    """Wide Payments layout. Only the built-in, changed ENS pair may be retained."""

    NOTICE = ("Payment list. File selection canceled. Previous text kept. "
              "Retry, edit or confirm it below.")
    KEEP = "Use previous text for Payment list"

    def __init__(self, xml):
        try:
            super().__init__(xml)
        except Pending as error:
            raise UnexpectedVerdict(str(error)) from error
        self.bounds = {}

    def control(self, name, *, enabled=True):
        # A disabled Pressable can have an enabled Text child. Require its
        # native button and explicit state, never just a caption or absence.
        controls = {n for n in self.labels.get(name, [])
                    if n.get("class") == "android.widget.Button" or n.get("clickable") == "true"}
        if len(controls) != 1:
            raise Pending("expected one native button for " + name)
        node = controls.pop()
        if (node.get("class") != "android.widget.Button"
                or node.get("enabled") != str(enabled).lower()
                or (enabled and node.get("clickable") != "true")):
            raise Pending("wrong button state for " + name)
        self.bounds[name] = node.get("bounds")
        return center(node)

    def retained_control(self, stage, original, issues):
        self.check_payments("payments-draft", retained=original)
        if "Stop. An unresolved finding remains. Do not sign." in self.labels:
            raise Pending("stale payment warning")
        # The example action can remain mounted until the picker reply is
        # processed. A pending read must already have dropped the result.
        if stage == "blocked" and "Reading input…" in self.labels:
            if issues or "Compare files" in self.labels or "Load payment example" in self.labels:
                raise Pending("conflicting state during replacement")
            return None
        if {"Reading input…", "Use matching list", "Load payment example"} & self.labels.keys():
            raise Pending("unexpected replacement or example action")
        if stage == "kept" and not issues:
            return self.control("Compare files")
        self.require(self.NOTICE)
        if issues - {self.NOTICE, self.KEEP, "Use previous text"}:
            raise Pending("unexpected draft issue")
        disabled = self.control("Compare files", enabled=False)
        keep = self.control(self.KEEP)
        if stage == "kept":
            return None  # The last fully blocked frame can precede confirmation.
        return disabled if stage == "blocked" else keep

    def step(self, stage, original):
        issues = {s for s in self.labels if s.startswith(("Payment list. ", "Safe proposal. ",
                                                         "Use previous text"))}
        if stage in ("start", "cleared"):
            self.check("payments-cleared")
            if {"Reading input…", "Stop. An unresolved finding remains. Do not sign."} & self.labels.keys():
                raise UnexpectedVerdict("stale payment state after clearing")
            self.control("Compare files", enabled=False)
            return_to = self.control("Load payment example")
            if issues:
                raise UnexpectedVerdict("unexpected draft issue")
            return return_to if stage == "start" else None
        elif stage in ("example", "rechecked"):
            try:
                self.check("payments-changed")
            except Pending as error:
                if (self.result or self.payment_result or self.hashes
                        or {"No payment differences", "Comparison stopped", "BLIND",
                            "CLEAR", "WARNING", "CRITICAL", "REFUSED"} & self.labels.keys()):
                    raise UnexpectedVerdict(str(error)) from error
                raise
            if stage == "rechecked" and self.fields != original:
                raise UnexpectedVerdict("editor text changed at resubmission")
        elif stage in ("blocked", "still-blocked", "kept"):
            try:
                point = self.retained_control(stage, original, issues)
            except Pending as error:
                # Never poll away stale reports, a live Compare after cancel,
                # or a comparison started by Keep.
                raise UnexpectedVerdict(str(error)) from error
            if point is None:
                raise Pending("waiting for draft transition")
            return point
        else:
            raise ValueError("unknown draft stage")
        if issues:
            raise UnexpectedVerdict("unexpected draft issue")
        return self.control("Import 01 Payment list" if stage == "example" else "Clear payments")


class BelowFold(Pending):
    """A verified ENS example needs a limited upward swipe to reveal the card."""

    def __init__(self, distance):
        super().__init__("payment difference below the fold")
        self.distance = distance


class PhoneScreen(Screen):
    """Check one compact viewport. Never assemble a result from several dumps."""

    def control(self, name):
        controls = {node for node in self.labels.get(name, []) if node.get("clickable") == "true"}
        if len(controls) != 1 or next(iter(controls)).get("enabled") != "true":
            raise Pending("expected one enabled, clickable " + name)
        return center(controls.pop())

    def vertical(self, *labels):
        self.require(*labels)
        previous = -1
        for label in labels:
            nodes = set(self.labels[label])
            if len(nodes) != 1:
                raise Pending("ambiguous phone label " + label)
            y = center(nodes.pop())[1]
            if y <= previous:
                raise Pending("expected stacked phone layout at " + label)
            previous = y

    def check(self, state):
        labels = self.labels.keys()
        if {"Native engine unavailable in this preview build.",
            "Payment review requires the native engine in a compatible build.",
            "Comparison stopped", "No payment differences",
            "CLEAR", "WARNING", "CRITICAL", "REFUSED", "Review refused", "Do not approve this transaction",
            "No blind or critical finding", "Review the warnings", "Not supplied in record",
            "Domain is not chain-bound", *FINDINGS} & labels:
            raise UnexpectedVerdict("unexpected phone verdict or unavailable engine")
        if {"Reviewing locally", "Checking locally…"} & labels:
            raise Pending("phone review still running")
        differences = {s for s in labels if re.fullmatch(r"\d+ differences? found|Payment \d+ · .+", s)}
        if state == "phone-payments-changed":
            return self.check_difference(differences)

        # The lower fields and empty result can be outside the viewport.
        # Every editor that Android does expose must still be known and pristine.
        if (self.result or self.payment_result or differences
                or {"BLIND", BLIND_TITLE, "SIGNING HASH", "Matches record",
                    LIST_RECIPIENT, PROPOSED_RECIPIENT, "Use matching list"} & labels
                or any(re.search(r"0x[0-9a-fA-F]{64}|^#\d+ ", s) for s in labels)):
            raise UnexpectedVerdict("stale result on phone entry screen")
        if state == "phone-review":
            empty = {"Safe transaction JSON": ("", "Paste Safe transaction JSON"), "Chain ID": ("1",)}
            if any(value not in empty.get(key, ()) for key, value in self.fields.items()):
                raise Pending("unexpected phone review input")
            self.vertical("Taldoko", ENGINE, "Review the signed fields", "Load attack example", "Clear transaction")
            self.control("Load attack example")
            self.control("Clear transaction")
            return self.control("Payments")
        if state == "phone-payments":
            if any(key not in PAYMENT_FIELDS or value not in ("", PAYMENT_FIELDS[key])
                   for key, value in self.fields.items()):
                raise Pending("unexpected phone payment input")
            self.vertical("Compare payments", "Load payment example")
            self.control("Clear payments")
            return self.control("Load payment example")
        raise ValueError("unknown phone UI state")

    def check_difference(self, differences):
        labels = self.labels.keys()
        summary, field = "1 difference found", "Payment 1 · recipient"
        if differences - {summary, field} or self.hashes - {PAYMENT_HASH}:
            raise UnexpectedVerdict("unexpected phone comparison result")
        if {PAYMENT_EMPTY, EMPTY, "Load payment example"} & labels:
            raise Pending("phone comparison has not replaced the entry screen")
        expected = {"Payment list JSON": CHANGED_LIST_JSON, "Proposed Safe JSON": PAYMENT_RECORD_JSON}
        if any(key not in expected or not public_record(value, expected[key])
               for key, value in self.fields.items()):
            raise Pending("unexpected phone ENS input")

        # The app normally scrolls here itself. Only suggest a swipe from
        # identifiable public inputs or a low result header, never a verdict.
        verdict = self.result or self.hashes or {"BLIND", BLIND_TITLE, "SIGNING HASH", "Matches record"} & labels
        if summary not in labels:
            if (self.fields and not (verdict or self.payment_result or differences)
                    and {"Use matching list", "Compare files"} & labels):
                raise BelowFold(1080)
            raise Pending("missing phone comparison summary")
        if not self.payment_result:
            raise Pending("missing payment-result")
        y = center(self.labels[summary][0])[1]
        if y > 720 and PROPOSED_RECIPIENT not in labels and not verdict:
            raise BelowFold(min(1080, y - 360))
        self.vertical(summary, "Chain 1 · 4 proposed transfers · Raw units",
                      "Stop. An unresolved finding remains. Do not sign.", field,
                      "Payment list", LIST_RECIPIENT, "Safe proposal", PROPOSED_RECIPIENT)
