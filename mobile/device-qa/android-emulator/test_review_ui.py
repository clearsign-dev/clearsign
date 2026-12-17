"""Host-only Bybit editor checks using synthetic UIAutomator frames."""

import json
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

from review_ui import EMPTY, ENGINE, PACKAGE, Pending, Screen, public_record

EXAMPLE = (Path(__file__).resolve().parents[2] / "assets/fixtures/bybit-safe-tx.json").read_text()


def review_screen(editor):
    root = ET.Element("hierarchy")
    attrs = {"package": PACKAGE, "enabled": "true", "bounds": "[10,20][100,60]"}
    for text in (ENGINE, "Review the signed fields", "Auto", "v1.3+", EMPTY):
        ET.SubElement(root, "node", attrs, text=text)
    ET.SubElement(root, "node", attrs, **{"content-desc": "Load attack example", "clickable": "true"})
    for name, value in (("Safe transaction JSON", editor), ("Chain ID", "1")):
        ET.SubElement(root, "node", attrs, text=value, editable="true", **{"content-desc": name})
    return Screen(ET.tostring(root))


class EditorDiagnostics(unittest.TestCase):
    def assert_mismatch(self, screen, category):
        with self.assertRaises(Pending) as caught:
            screen.check("example")
        # Check the entire diagnostic, including absence of input or parser details.
        self.assertEqual(str(caught.exception),
                         f"editor does not match the bundled public Bybit record ({category})")
        self.assertIsNone(caught.exception.__context__)

    def test_swallowed_tap_leaves_a_ready_frame(self):
        for editor, category in (("", "empty"), ("Paste Safe transaction JSON", "placeholder")):
            screen = review_screen(editor)
            screen.check("ready")
            screen.button("Load attack example")
            self.assert_mismatch(screen, category)

    def test_malformed_and_duplicate_keys_fail_without_disclosing_input(self):
        # A last-key-wins parser would silently restore the exact fixture.
        duplicate = '{"nonce":0,' + EXAMPLE.lstrip()[1:]
        self.assertEqual(json.loads(duplicate), json.loads(EXAMPLE))
        for editor in ('{"synthetic":', "NaN", duplicate):
            self.assert_mismatch(review_screen(editor), "malformed or ambiguous JSON")

    def test_different_valid_json_fails_even_with_original_claimed_hash(self):
        different = json.loads(EXAMPLE)
        different["nonce"] += 1
        self.assert_mismatch(review_screen(json.dumps(different)), "different valid JSON")

    def test_public_record_still_passes_regardless_of_formatting(self):
        editor = json.dumps(json.loads(EXAMPLE), sort_keys=True, indent=2)
        self.assertTrue(public_record(editor))
        review_screen(editor).check("example")


if __name__ == "__main__":
    unittest.main()
