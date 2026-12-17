"""Offline CLI tests with synthetic ELF libraries and a recording zipalign stub."""

from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import warnings
import zipfile

CHECK = Path(__file__).with_name("check_native_alignment.py").resolve()
ARM = "lib/arm64-v8a/libclearsign_native.so"
X86 = "lib/x86_64/libexpo-modules-core.so"


def elf(machine=183, align=16384, addr=0x4200, relro=0):
    # Two LOADs. The second has a nonzero page offset and includes zero-filled data.
    headers = [(1, 5, 0, 0, 0, 512, 512, 16384),
               (1, 6, 512, addr, 0, 32, 0x5000, align)]
    if relro:
        headers.append((0x6474E552, 4, 512, addr, 0, 32, relro, 1))
    data = bytearray(544)
    struct.pack_into("<16sHHIQQQIHHHHHH", data, 0, b"\x7fELF\x02\x01\x01", 3, machine, 1,
                     0, 64, 0, 0, 64, 56, len(headers), 0, 0, 0)
    for index, header in enumerate(headers):
        struct.pack_into("<IIQQQQQQ", data, 64 + index * 56, *header)
    return data


class AlignmentTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.apk = self.root / "app release.apk"
        self.tool = self.root / "build-tools/35.0.0/zipalign"
        self.tool.parent.mkdir(parents=True)
        self.tool.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > args\n')
        self.tool.chmod(0o755)
        self.entries = {"AndroidManifest.xml": b"fixture"}
        for abi, machine in (("arm64-v8a", 183), ("x86_64", 62)):
            for lib in ("clearsign_native", "expo-modules-core", "expo-modules-jsi", "reactnative"):
                self.entries[f"lib/{abi}/lib{lib}.so"] = elf(machine)

    def pack(self, duplicate=False):
        with zipfile.ZipFile(self.apk, "w") as apk:
            for name, data in self.entries.items():
                apk.writestr(name, data, zipfile.ZIP_DEFLATED if name == X86 else zipfile.ZIP_STORED)
            if duplicate:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    apk.writestr(ARM, self.entries[ARM])

    def run_check(self, success=False):
        result = subprocess.run(
            [sys.executable, "-IB", CHECK, self.apk], cwd=self.root,
            env={"ANDROID_HOME": str(self.root), "PATH": ""}, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0 if success else 1, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result.stdout if success else result.stderr

    def test_read_only_and_exact_sdk_arguments(self):
        self.entries[ARM] = elf(align=65536, addr=0x10200, relro=0x3E00)
        self.entries[X86] = elf(62, relro=0x5000)  # RELRO ends at the end of its LOAD.
        self.entries["lib/armeabi-v7a/libclearsign_native.so"] = b"32-bit fixture"
        self.pack()
        before = self.apk.read_bytes()
        self.assertIn("8 arm64-v8a and x86_64", self.run_check(success=True))
        self.assertEqual((self.root / "args").read_text().splitlines(),
                         ["-c", "-P", "16", "-v", "4", str(self.apk)])
        self.assertEqual(before, self.apk.read_bytes())

    def test_all_libraries_and_loads(self):
        for name, data in ((ARM, elf(align=4096)), (X86, elf(62, align=8192)),
                           ("lib/arm64-v8a/libreactnative.so", elf(align=24576)),
                           (ARM, elf(addr=0x4300)), (X86, elf(62, relro=0x1000))):
            with self.subTest(name=name):
                original = self.entries[name]
                self.entries[name] = data
                self.pack()
                self.assertIn(name, self.run_check())
                self.entries[name] = original

    def test_malformed_elf(self):
        for offset, fmt, bad in ((0, "B", 0), (4, "B", 1), (5, "B", 2), (18, "H", 62),
                                 (32, "Q", 1234), (54, "H", 0), (56, "H", 0), (96, "Q", 1024)):
            data = elf()
            struct.pack_into("<" + fmt, data, offset, bad)
            self.entries[ARM] = data
            self.pack()
            self.assertIn(ARM, self.run_check())
        self.entries[ARM] = b"short"
        self.pack()
        self.assertIn("truncated", self.run_check())
        data = elf()
        for offset in (64, 64 + 56):
            struct.pack_into("<I", data, offset, 0)  # PT_NULL
        self.entries[ARM] = data
        self.pack()
        self.assertIn("no nonempty PT_LOAD", self.run_check())

    def test_missing_duplicate_and_invalid_apk(self):
        self.run_check()
        self.apk.write_bytes(b"invalid ZIP")
        self.run_check()
        self.pack(duplicate=True)
        self.assertIn("duplicate", self.run_check())
        for name in (ARM, "lib/x86_64/libclearsign_native.so", X86, "AndroidManifest.xml"):
            original = self.entries.pop(name)
            self.pack()
            self.assertIn(name, self.run_check())
            self.entries[name] = original

    def test_zipalign_denial_and_missing_tool(self):
        self.pack()
        self.tool.write_text("#!/bin/sh\nexit 7\n")
        self.assertIn("exit status 7", self.run_check())
        self.tool.unlink()
        self.assertIn("zipalign missing", self.run_check())


if __name__ == "__main__":
    unittest.main()
