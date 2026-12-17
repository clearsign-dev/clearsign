"""Exercise the real download and verification script offline with a tiny ISO stand-in."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ISO = "alpine-virt-3.24.1-aarch64.iso"
KEY = "AC" * 20
DATA = b"example Alpine image\n"
DIGEST = hashlib.sha256(DATA).hexdigest()


class AlpineDownload(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.images = self.root / "vm" / "images"
        self.images.mkdir(parents=True)
        self.fetch = self.images.parent / "fetch-alpine.sh"
        shutil.copyfile(ROOT / "vm/fetch-alpine.sh", self.fetch)
        (self.root / "config/keys").mkdir(parents=True)
        (self.root / f"config/keys/alpine-ncopa-{KEY}.asc").touch()
        (self.root / "config/pins.env").write_text(
            f"ALPINE_VERSION=3.24.1\nALPINE_SIGNING_KEY_FPR={KEY}\nALPINE_ISO_SHA256={DIGEST}\n"
        )
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.stub("curl", """
test "$1 $2" = '--proto =https'
while [ "$1" != -o ]; do shift; done
test "$3" = "https://dl-cdn.alpinelinux.org/alpine/v3.24/releases/aarch64/$2"
case "$2" in
  "$ISO") printf 'example Alpine image\\n' > "$2"
    if [ "$CASE" = "bytes" ]; then printf 'x' >> "$2"; fi ;;
  "$ISO.asc") echo signature > "$2" ;;
  "$ISO.sha256")
    if [ "$CASE" = "network" ]; then exit 22; fi
    if [ "$CASE" = "checksum" ]; then SHA=wrong; fi
    printf '%s  %s\\n' "$SHA" "$ISO" > "$2" ;;
  *) exit 1 ;;
esac
""")
        self.stub("gpg", """
test -d "$GNUPGHOME"
test "$1" = --batch
if [ "$3" = --import ]; then
  test -f "$4"
  if [ "$CASE" = "key" ]; then exit 1; fi
  exit 0
fi
test "$2 $3 $4 $5 $6 $7" = "--no-auto-key-retrieve --status-fd 1 --verify $ISO.asc $ISO"
test -s "$6" && test -s "$7"
case "$CASE" in
  missing) exit 0 ;;
  other) TEST_KEY=unknown ;;
  double) echo "[GNUPG:] VALIDSIG $TEST_KEY" ;;
esac
echo "[GNUPG:] VALIDSIG $TEST_KEY"
if [ "$CASE" = "signature" ]; then exit 1; fi
""")

    def stub(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\nset -eu\n" + body)
        path.chmod(0o755)

    def run_fetch(self, case):
        return subprocess.run(
            ["bash", self.fetch],
            cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
            env=dict(HOME=str(self.root), LC_ALL="C", ISO=ISO, TEST_KEY=KEY, CASE=case,
                     SHA=DIGEST, PATH=str(self.bin) + os.pathsep + os.environ["PATH"]),
        )

    def test_valid_pair_installed_and_staging_removed(self):
        result = self.run_fetch("ok")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.images / ISO).read_bytes(), DATA)
        self.assertEqual({p.name for p in self.images.iterdir()}, {ISO, ISO + ".sha256", ISO + ".asc"})

    def test_reject_and_leave_prior_cache_intact(self):
        for case in ("bytes", "checksum", "network", "key", "missing", "other", "double", "signature"):
            with self.subTest(case=case):
                cached = self.images / ISO
                cached.write_bytes(b"previous version")
                self.assertNotEqual(self.run_fetch(case).returncode, 0)
                self.assertEqual(list(self.images.iterdir()), [cached])
                self.assertEqual(cached.read_bytes(), b"previous version")


if __name__ == "__main__":
    unittest.main()
