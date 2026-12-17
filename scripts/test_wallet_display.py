"""The serial output and QEMU exception logs are separate pieces of evidence."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch


runner = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "platform/sel4/signer-system/run.py")
)
DISPLAY = (b"DISPLAY|REVIEW|Safe transaction hash ............. " + runner["EXPECTED_HASH"]
           + b"\r\nDISPLAY|highest severity: CRITICAL\r\n" + runner["PROBE"] + b"\r\n")
TRACE = """Taking exception 4 [Data Abort] on CPU 0
...from EL0 to EL2
...with ESR 0x24/0x931f004f
...with FAR 0x4100001
...with SPSR 0x60000140
...with ELR 0x2000ec
...to EL2 PC 0x8060010400 PSTATE 0x3c9
"""
STORE = """00000000002000ec <notified+0x24>:
  2000ec:   3900043f    strb    wzr, [x1, #1]
"""


class WalletDisplayTests(unittest.TestCase):
    def test_display_needs_one_complete_ordered_review(self):
        displayed = runner["displayed"]
        self.assertTrue(displayed(DISPLAY))
        for case in (
            DISPLAY[:-2],
            DISPLAY.replace(b"CRITICAL", b"INFO"),
            DISPLAY.replace(runner["EXPECTED_HASH"], b"0x00"),
            DISPLAY.replace(runner["PROBE"], b""),
            DISPLAY + b"DISPLAY|ISOLATION FAILURE: wallet continued\n",
            b"GUEST|" + DISPLAY,
            DISPLAY + DISPLAY,
        ):
            with self.subTest(case=case):
                self.assertFalse(displayed(case))

    def test_unrelated_faults_are_not_evidence(self):
        pc = runner["fault_pc"]
        self.assertEqual(pc(TRACE), 0x2000ec)
        self.assertIsNone(pc(""))
        self.assertIsNone(pc(TRACE + TRACE))
        for original, wrong in (
            ("0x4100001", "0x4100000"),   # different byte
            ("0x931f004f", "0x931f000f"),  # read
            ("0x931f004f", "0x931f0047"),  # translation
            ("0x931f004f", "0x931f00cf"),  # stage 1 table walk
            ("0x931f004f", "0x931f044f"),  # invalid FAR
            ("0x931f004f", "0x971f004f"),  # current exception level
            ("EL0", "EL1"),
            ("ELR 0x2000ec", "ELR"),
            ("...with ELR", "Taking exception 5 [IRQ] on CPU 0\n...with ELR"),
            ("...with FAR", "...with FAR 0x4100001\n...with FAR"),
        ):
            with self.subTest(wrong=wrong):
                self.assertIsNone(pc(TRACE.replace(original, wrong)))

    def test_pc_must_identify_only_the_wallet_store(self):
        for wallet, display, expected in (
            (STORE, "other", True),
            (STORE, STORE, False),
            ("other", STORE, False),
            (STORE.replace("strb", "ldrb"), "other", False),
            (STORE.replace("#1", "#2"), "other", False),
            (STORE.replace("notified", "init"), "other", False),
            (STORE.replace("2000ec:", "2000f0:"), "other", False),
        ):
            with self.subTest(wallet=wallet, display=display):
                with patch("subprocess.check_output", side_effect=[wallet, display, "other"]):
                    self.assertEqual(runner["wallet_store"](0x2000ec), expected)
