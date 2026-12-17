"""Assertions on a single ClearSign UIAutomator hierarchy. No device I/O."""

import hashlib
import json
import re
import xml.etree.ElementTree as ET

PACKAGE = "dev.clearsign.mobile"
ENGINE = "Rust engine loaded. Reviews stay on this device."
EMPTY = "The exact review appears here"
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
PAYMENT_EMPTY = "No comparison yet"
PAYMENT_FIELDS = {"Payment list JSON": "Paste list JSON · 32 KiB max",
                  "Proposed Safe JSON": "Paste Safe JSON · 1 MiB max"}
SIZE = (1080, 2160)


class Pending(Exception):
    """The current frame cannot yet satisfy the requested assertion."""


def public_record(text, expected=PUBLIC_JSON):
    def unique_keys(pairs):
        # A duplicate key could hide non-fixture text in the captured editor.
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate key")
        return obj

    try:
        record = json.loads(text, object_pairs_hook=unique_keys)
    except (ValueError, RecursionError):
        return False
    compact = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(compact.encode()).hexdigest() == expected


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
            raise Pending("ClearSign is not the only foreground package")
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
            if editor not in ("", "Paste Safe transaction JSON"):
                raise Pending("expected a fresh empty editor")
        elif not public_record(editor):
            raise Pending("editor does not match the bundled public Bybit record")

        if {"BLIND", "CLEAR", "WARNING", "Not supplied in record", "Chain-bound domain",
            "Native engine unavailable in this preview build."} & self.labels.keys():
            raise Pending("unexpected verdict, domain or engine status")
        if state == "reviewed":
            self.require("CRITICAL", "Do not approve this transaction", "SIGNING HASH",
                         "Matches record", "Safe v1.1.x", "Domain is not chain-bound",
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

    def check_payments(self, state):
        self.require("Compare payments")
        if self.fields.keys() != PAYMENT_FIELDS.keys():
            raise Pending("expected only the payment list and proposed Safe editors")
        labels = self.labels.keys()
        if {"CLEAR", "WARNING", "CRITICAL", "REFUSED", "Review refused", "Comparison stopped",
            "Checking locally…", "Not supplied in record", "Domain is not chain-bound",
            "Payment review requires the native engine in a compatible build."} & labels:
            raise Pending("unexpected payment verdict or engine status")
        differences = {s for s in labels if re.fullmatch(r"\d+ differences? found|Payment \d+ · .+", s)}
        if state in ("payments-ready", "payments-cleared"):
            if any(self.fields[k] not in ("", hint) for k, hint in PAYMENT_FIELDS.items()):
                raise Pending("expected two empty payment editors")
            self.require(PAYMENT_EMPTY)
            if (self.result or self.payment_result or differences
                    or any(re.search(r"0x[0-9a-fA-F]{64}|^#\d+ ", s) for s in labels)
                    or {"BLIND", "SIGNING HASH", "Matches record", PAYMENT_FINDING, "No payment differences",
                        LIST_RECIPIENT, PROPOSED_RECIPIENT, "Use matching list"} & labels):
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
        self.require("BLIND", "SIGNING HASH", "Matches record", PAYMENT_FINDING)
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
