import struct
import tempfile
import unittest
from pathlib import Path
import zipfile

from check_android_package import compare

PLATFORMS = {"arm64-v8a": (2, 183), "x86_64": (2, 62), "armeabi-v7a": (1, 40), "x86": (1, 3)}


def fixture(bundle=False):
    files = {"assets/index.android.bundle": b"fixture",
             "manifest/AndroidManifest.xml" if bundle else "AndroidManifest.xml": b"manifest",
             "dex/classes.dex" if bundle else "classes.dex": b"dex"}
    for abi, (bits, processor) in PLATFORMS.items():
        for lib in ("clearsign_native", "expo-modules-core", "reactnative"):
            files[f"lib/{abi}/lib{lib}.so"] = struct.pack(
                "<4sBBB9xHH", b"\x7fELF", bits, 1, 1, 3, processor) + lib.encode()
    if bundle:
        return {"BundleConfig.pb": b"test", **{"base/" + k: v for k, v in files.items()}}
    return files


def encode(path, items):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for name, body in items.items():
            out.writestr(name, body)
    return path


class AndroidPackageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.apk = encode(Path(folder.name) / "app.apk", fixture())
        self.aab = Path(folder.name) / "app.aab"

    def test_agree(self):
        self.assertEqual(compare(self.apk), 12)
        self.assertEqual(compare(self.apk, encode(self.aab, fixture(True))), 12)

    def test_missing_32_bit_engine(self):
        files = fixture()
        del files["lib/x86/libclearsign_native.so"]
        with self.assertRaisesRegex(ValueError, "missing lib/x86/"):
            compare(encode(self.apk, files))

    def test_wrong_machine(self):
        files = fixture()
        files["lib/x86/libclearsign_native.so"] = files["lib/arm64-v8a/libclearsign_native.so"]
        with self.assertRaisesRegex(ValueError, "wrong native architecture"):
            compare(encode(self.apk, files))

    def test_bundle_must_agree_with_apk(self):
        for key in ("base/assets/index.android.bundle", "base/lib/arm64-v8a/libclearsign_native.so"):
            files = fixture(True)
            files[key] += b"drift"
            with self.assertRaisesRegex(ValueError, "payloads differ"):
                compare(self.apk, encode(self.aab, files))

    def test_missing_components(self):
        for key in ("BundleConfig.pb", "base/manifest/AndroidManifest.xml",
                    "base/dex/classes.dex", "base/assets/index.android.bundle"):
            files = fixture(True)
            del files[key]
            with self.assertRaisesRegex(ValueError, "missing|expected one"):
                compare(self.apk, encode(self.aab, files))

    def test_no_extra_native_module(self):
        files = fixture(True)
        files["custom/lib/arm64-v8a/libother.so"] = b"test"
        with self.assertRaisesRegex(ValueError, "outside base"):
            compare(self.apk, encode(self.aab, files))


if __name__ == "__main__":
    unittest.main()
