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
SIZE = (1080, 2160)


class Pending(Exception):
    """The current frame cannot yet satisfy the requested assertion."""


def public_record(text):
    try:
        record = json.loads(text)
    except ValueError:
        return False
    compact = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(compact.encode()).hexdigest() == PUBLIC_JSON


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

        self.labels = {}
        self.fields = {}
        self.result = False
        for node in nodes:
            if node.get("visible-to-user") == "false" or not center(node):
                continue
            if node.get("resource-id", "").split("/")[-1] == "review-result":
                self.result = True
            if node.get("class", "").endswith("EditText"):
                # Never let safeTxHash in the editor satisfy a result assertion.
                key = node.get("content-desc")
                if key in self.fields:
                    raise Pending("duplicate input")
                self.fields[key] = node.get("text", "")
                continue
            for attribute in ("text", "content-desc"):
                label = " ".join(node.get(attribute, "").split())
                # A Pressable can expose its Ionicon before the button label.
                label = re.sub(r"^[\ue000-\uf8ff\ufffc\ufffd,\s]+", "", label)
                if label:
                    self.labels.setdefault(label, []).append(node)

    def require(self, *labels):
        missing = [label for label in labels if label not in self.labels]
        if missing:
            raise Pending("missing " + ", ".join(missing))

    def button(self, *names):
        # Prefer the explicit accessibility label to a child Text view.
        for name in names:
            nodes = self.labels.get(name, [])
            for node in sorted(nodes, key=lambda n: n.get("clickable") != "true"):
                if node.get("enabled") == "true":
                    return center(node)
        raise Pending("no enabled button for " + names[0])

    def check(self, state):
        self.require(ENGINE, "Review the signed fields", "Auto", "v1.3+")
        if set(self.fields) != {"Safe transaction JSON", "Chain ID"} or self.fields["Chain ID"] != "1":
            raise Pending("expected the JSON editor and chain 1")
        editor = self.fields["Safe transaction JSON"]
        if state == "ready":
            if editor not in ("", "Paste Safe transaction JSON"):
                raise Pending("expected a fresh empty editor")
        elif not public_record(editor):
            raise Pending("editor does not match the bundled public Bybit record")

        hashes = {label for label in self.labels if re.fullmatch(r"0x[0-9a-fA-F]{64}", label)}
        if {"BLIND", "CLEAR", "WARNING", "Not supplied in record", "Chain-bound domain",
            "Native engine unavailable in this preview build."} & self.labels.keys():
            raise Pending("unexpected verdict, domain or engine status")
        if state == "reviewed":
            self.require("CRITICAL", "Do not approve this transaction", "SIGNING HASH",
                         "Matches record", "Safe v1.1.x", "Domain is not chain-bound",
                         *FINDINGS, "Network chain ID", "1 — NOT part of this signature",
                         "Safe nonce", "71", "Operation", "DELEGATECALL", "Calldata selector", "0xa9059cbb")
            if hashes != {HASH}:
                raise Pending("missing or incorrect standalone Bybit signing hash")
            if {"REFUSED", "Review refused", EMPTY} & self.labels.keys():
                raise Pending("contradictory result")
            return

        if hashes or {"SIGNING HASH", "Matches record", "CRITICAL", "Do not approve this transaction",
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
