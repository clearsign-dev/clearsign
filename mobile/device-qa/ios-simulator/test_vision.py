"""Exercise real host OCR on generated text samples. Never invoke simctl."""

from pathlib import Path
import sys
import tempfile
import unittest

import smoke


@unittest.skipUnless(sys.platform == "darwin", "requires macOS Vision and Swift")
class VisionTests(unittest.TestCase):
    def test_synthetic_images(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "modules"
            sample = Path(__file__).resolve().with_name("test-images.swift")
            smoke.xcrun("--sdk", "macosx", "swift", "-module-cache-path", str(cache),
                        str(sample), directory, timeout=180)
            for name, expected in [
                ("ready", "ready"), ("wrapped", "ready"),
                ("preview", "unavailable"), ("incomplete", "waiting"),
            ]:
                with self.subTest(image=name):
                    transcript = smoke.recognize(root / (name + ".png"), cache, timeout=120)
                    self.assertEqual(smoke.screen_state(transcript), expected, transcript)
                    self.assertNotIn("Example", transcript, "OCR should cover only the upper half")

            invalid = root / "truncated.png"
            invalid.write_bytes(b"\x89PNG\r\n\x1a\n")
            with self.assertRaisesRegex(smoke.SmokeError, "Expected a portrait Simulator PNG"):
                smoke.recognize(invalid, cache, timeout=60)
