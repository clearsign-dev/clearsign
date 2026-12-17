"""Offline tests for the public signer console vector and image pins."""
import hashlib
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import MagicMock, Mock, mock_open
import zlib


RUN = Path(__file__).resolve().parents[1] / "platform/signer-image/run.py"
spec = importlib.util.spec_from_file_location("signer_console", RUN)
console = importlib.util.module_from_spec(spec)
spec.loader.exec_module(console)

# Public host capture, kept independent of the harness's expected values.
FINDING = "[BLIND] 1:SELECTOR_IS_NOT_BEHAVIOUR - The call matches a recognised selector."
REVIEW = f"""Requested by ..................... "metamask"
Expected signer .................. 0xf39F d6e5 1aad 88F6 F4ce 6aB8 8272 79cf fFb9 2266
Action ........................... Matches ERC-20 transfer(address,uint256)
Amount (raw integer units) ....... 1_000_000
{FINDING}
-- Must be acknowledged, one by one --
  1:SELECTOR_IS_NOT_BEHAVIOUR
Transaction signing hash ......... 0x2f128c7140e99f9c0880913191b070a078fdf92e216d1df89ff7f7b65e4a45da
"""
REPLY = (
    "ur:eth-signature/otadtpdagdnd"
    "cawmgtfrkigrpmndutdnbtkgfssbjnaohdfpjzfppeptwfladejyndrleeplischsehd"
    "pldtleiajzytsgiafyiygecfihdkldhhaemdamhpkpdklnyttdlfyabeoxpysghkjkrhfy"
    "todtpeykzscmgsvssnbyhlnbrycwaxiniajzihhsjpjkiniojthggrhhns"
)


class ReviewTests(unittest.TestCase):
    def test_captured_review(self):
        self.assertTrue(all(console.check_review(REVIEW).values()))

    def test_requires_exactly_one_blind_finding(self):
        for count in (0, 2):
            with self.subTest(count=count):
                text = REVIEW.replace(FINDING + "\n", (FINDING + "\n") * count)
                self.assertFalse(console.check_review(text)["requires the expected blind finding"])

    def assert_unique_field(self, label, check):
        row = next(line for line in REVIEW.splitlines() if line.startswith(label))
        wrong = row[:-1] + "0"
        cases = {
            "missing": "",
            "repeated": row + "\n" + row,
            "wrong first": wrong + "\n" + row,
            "wrong last": row + "\n" + wrong,
            "extra value": row.replace("0x", "0xbad 0x"),
        }
        for case, replacement in cases.items():
            with self.subTest(case=case):
                self.assertFalse(console.check_review(REVIEW.replace(row, replacement))[check])

    def test_requires_one_complete_signer(self):
        self.assert_unique_field("Expected signer", "names the expected signer")

    def test_requires_one_complete_digest(self):
        self.assert_unique_field("Transaction signing hash", "displays the expected digest")

    def test_truncated_signer(self):
        text = REVIEW.replace("fFb9 2266", "fFb9 226")
        self.assertFalse(console.check_review(text)["names the expected signer"])

    def test_wrong_displayed_digest(self):
        text = REVIEW.replace("e4a45da", "e4a45db")
        self.assertFalse(console.check_review(text)["displays the expected digest"])


class ReplyTests(unittest.TestCase):
    def test_captured_reply(self):
        self.assertTrue(console.check_reply("Show this to the wallet:\r\n" + REPLY + "\r\n"))

    def test_wrong_crc(self):
        # Replace only the final checksum byte with a valid Bytewords pair.
        self.assertFalse(console.check_reply(REPLY[:-2] + "ae"))

    def test_other_request_with_valid_crc(self):
        # Flip one bit in the request UUID, keeping the signature unchanged.
        other = REPLY.replace("gdndca", "gdnyca")[:-8] + "ehdthldy"
        data = bytes.fromhex(console.decode_ur_hex(other.split("/")[1]))
        self.assertEqual(data[-4:], zlib.crc32(data[:-4]).to_bytes(4, "big"))
        self.assertFalse(console.check_reply(other))

    def test_duplicate_reply(self):
        self.assertFalse(console.check_reply(REPLY + "\n" + REPLY))


class ImagePinTests(unittest.TestCase):
    def setUp(self):
        images = {"Image": b"mock kernel", "initramfs.cpio.gz": b"mock initramfs"}
        files = {name: Mock(open=mock_open(read_data=data)) for name, data in images.items()}
        self.folder = MagicMock()
        self.folder.__truediv__.side_effect = files.__getitem__
        self.pins = Mock()
        self.rows = [f"{hashlib.sha256(data).hexdigest()}  {name}" for name, data in images.items()]

    def verify(self, rows):
        self.pins.read_text.return_value = "\n".join(rows)
        console.verify_images(self.folder, self.pins)

    def test_complete_pins(self):
        self.verify(["# Fixture", "", *self.rows])

    def test_missing_pin(self):
        for row in self.rows:
            with self.assertRaisesRegex(ValueError, "Missing"):
                self.verify([row])

    def test_stale_pin(self):
        for row in self.rows:
            stale = "0" * 64 + row[64:]
            with self.assertRaisesRegex(ValueError, "differs"):
                self.verify([stale if item == row else item for item in self.rows])

    def test_duplicate_pin(self):
        for row in self.rows:
            with self.assertRaisesRegex(ValueError, "duplicate"):
                self.verify([*self.rows, row])


if __name__ == "__main__":
    unittest.main()
