"""Exercise the image build wrappers with isolated files and no Docker or network."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
KERNEL = b"kernel fixture\n"
DEVICE = b"public test binary\n"


def digest(content):
    return hashlib.sha256(content).hexdigest()


class CleanImages(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="kernel builds ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        for path in (
            "signing-core/scripts/debian-build-deps.sh",
            "platform/guest/build-guest.sh", "platform/guest/check-reproducible.sh",
            "platform/lib/verify-kernel.sh", "platform/signer-image/build.sh",
            "platform/signer-image/check-reproducible.sh",
        ):
            dst = self.root / path
            dst.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(ROOT / path, dst)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = dict(PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        HOME=str(self.root), TMPDIR=str(self.root), LC_ALL="C",
                        CARGO_HOME=str(self.root / "cargo"))
        (self.root / "cargo/registry").mkdir(parents=True)
        (self.root / "config").mkdir()
        (self.root / "config/pins.env").write_text(
            "GUEST_KERNEL_VERSION=1\nGUEST_KERNEL_URL=https://test.invalid\n"
            f"GUEST_KERNEL_TARBALL_SHA256={digest(KERNEL)}\n"
            "GUEST_KERNEL_SIGNING_KEY_FPR=fixture\nDEBIAN_BUILD_IMAGE=fixture\n"
        )
        core = self.root / "signing-core"
        (core / "scripts").mkdir(parents=True, exist_ok=True)
        (core / "scripts/in-canonical-container.sh").write_text("exit 1\n")
        (core / "rust-toolchain.toml").write_text('channel = "fixture"\n')
        (core / "EXPECTED-HASHES.txt").write_text(digest(DEVICE) + "  clearsign-device\n")
        self.cache = self.root / ".cache/osproject"
        self.src = self.cache / "guest-src"
        self.src.mkdir(parents=True)
        (self.src / "canonical").mkdir()
        (self.src / "canonical/image-clearsign-device").write_bytes(DEVICE)
        (self.src / "in-container.sh").write_text("exit 1\n")
        self.archive = self.src / "linux-1.tar.xz"
        self.archive.write_bytes(KERNEL)
        self.log = self.root / "builds"
        self.expected = self.root / "platform/signer-image/EXPECTED-HASHES.txt"
        self.expected.write_text("old pin\n")
        self.stub("curl", """
while [ "$1" != -o ]; do shift; done
case "$2" in
  *.tar.sign) echo signature > "$2" ;;
  *.tar.xz) echo 'kernel fixture' > "$2" ;;
  *) exit 1 ;;
esac
""")
        self.stub("xz", 'cat "$2"\n')
        self.stub("gpg", """
if [ "$1" = -q ]; then exit 0; fi
cat > /dev/null
echo "[GNUPG:] VALIDSIG ${SIGNER:-fixture}"
""")
        self.stub("docker", """
test "$1" = run && test "$2" = --rm || exit 1
mount=none
while [ "$#" -gt 0 ]; do
  case "$1" in
    -v)
      shift
      case "$1" in
        *:/src:ro) src=${1%:/src:ro} ;;
        *:/artifacts) artifacts=${1%:/artifacts} ;;
        *:/out) out=${1%:/out} ;;
        *) exit 1 ;;
      esac ;;
    --mount) shift; mount="$1" ;;
  esac
  shift
done
test "$src" != "$HOME/.cache/osproject/guest-src"
if [ -n "${artifacts:-}" ]; then
  test -z "$(ls -A "$artifacts")"
  if [ "${MODE:-}" != no-device ]; then echo 'public test binary' > "$artifacts/image-clearsign-device"; fi
  exit 0
fi
test "$mount" = type=volume,dst=/build,volume-nocopy
test -z "$(ls -A "$out")"
test -s "$src/linux-1.tar.xz"
if [ -f "$src/clearsign-device" ]; then
  cmp "$src/clearsign-device" "$HOME/.cache/osproject/guest-src/canonical/image-clearsign-device"
  driver="$src/build-signer-image.sh"
  archive=initramfs.cpio.gz
  echo config > "$out/kernel.config"
else
  driver="$src/in-container.sh"
  archive=rootfs.cpio.gz
fi
grep -q '^tar xJf ' "$driver"
echo "$src" >> "$HOME/builds"
cd "$out"
echo kernel > Image
echo filesystem > "$archive"
if [ "$(wc -l < "$HOME/builds")" -eq 2 ]; then
  case "${MODE:-}" in
    second-fails) exit 17 ;;
    kernel) echo drift > Image ;;
    archive) echo drift > "$archive" ;;
  esac
fi
shasum -a 256 Image "$archive" > SHA256SUMS
case "${MODE:-}" in
  missing) rm Image ;;
  empty) : > "$archive" ;;
  link) mv Image other; ln -s other Image ;;
  duplicate) shasum -a 256 Image >> SHA256SUMS ;;
  truncated) shasum -a 256 Image > SHA256SUMS ;;
  wrong) echo bad >> Image ;;
esac
""")

    def stub(self, name, contents):
        path = self.bin / name
        path.write_text("#!/bin/bash\nset -eu\n" + contents)
        path.chmod(0o700)

    def run_check(self, script, *args, accept=False, **flags):
        self.log.unlink(missing_ok=True)
        result = subprocess.run(
            ["bash", self.root / "platform" / script, *args], cwd=self.root,
            env={**self.env, **flags}, capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(result.returncode == 0, accept, result.stdout + result.stderr)
        self.assertFalse(list(self.root.glob(".*-build-work.*")))
        self.assertFalse(list(self.expected.parent.glob(".image-record.*")))
        if self.log.exists():
            staged = self.log.read_text().splitlines()
            self.assertEqual(len(staged), len(set(staged)))
            self.assertTrue(all(not Path(name).exists() for name in staged))
        if accept:
            self.assertEqual(len(self.log.read_text().splitlines()), 2)
            self.assertIn("REPRODUCIBLE:", result.stdout)
        return result

    def test_guest_checks_both_new_files_without_touching_existing_build(self):
        self.archive.unlink()
        saved = self.cache / "guest-built"
        saved.mkdir()
        for name in ("Image", "SHA256SUMS", "rootfs.cpio.gz"):
            (saved / name).write_text("previous\n")
        self.run_check("guest/check-reproducible.sh", accept=True)
        self.assertEqual(self.archive.read_bytes(), KERNEL)
        for mode in ("kernel", "archive", "second-fails"):
            with self.subTest(mode=mode):
                self.run_check("guest/check-reproducible.sh", MODE=mode)
        self.assertTrue(all(p.read_text() == "previous\n" for p in saved.iterdir()))

    def test_invalid_output_rejected_before_comparison(self):
        for mode in ("missing", "empty", "link", "duplicate", "truncated", "wrong"):
            with self.subTest(mode=mode):
                self.run_check("guest/check-reproducible.sh", MODE=mode)
                self.assertEqual(len(self.log.read_text().splitlines()), 1)

    def test_guest_handoff_cannot_skip_the_root_filesystem(self):
        src = self.cache / "guest-built"
        dst = self.root / "seL4 build"
        src.mkdir()
        dst.mkdir()
        kernel, archive = b"kernel", b"root filesystem"
        (src / "Image").write_bytes(kernel)
        (src / "rootfs.cpio.gz").write_bytes(archive)
        rows = [digest(kernel) + "  Image\n", digest(archive) + "  rootfs.cpio.gz\n"]

        def copy_images(expected, success=False):
            (src / "SHA256SUMS").write_text(expected)
            result = subprocess.run(
                ["bash", "-c", 'source platform/lib/verify-kernel.sh && copy_guest_images "$1" "$2"',
                 "test", src, dst], cwd=self.root, env=self.env,
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode == 0, success, result.stderr + result.stdout)

        for bad in ("", rows[0], rows[1], rows[0] * 2, "".join(reversed(rows))):
            with self.subTest(rows=bad):
                copy_images(bad)
                self.assertFalse(list(dst.iterdir()))
        manifest = "".join(rows)
        copy_images(manifest, True)
        self.assertEqual((dst / "guest-Image").read_bytes(), kernel)
        self.assertEqual((dst / "guest-rootfs.cpio.gz").read_bytes(), archive)
        self.stub("cp", 'echo different > "$3"\n')
        copy_images(manifest)

    def test_changed_output_after_move_is_refused(self):
        self.stub("mv", """
/bin/mv "$@"
case "$2" in
  */Image) echo changed >> "${!#}/Image" ;;
esac
""")
        for path in ("guest/build-guest.sh", "signer-image/build.sh"):
            with self.subTest(script=path):
                result = self.run_check(path)
                self.assertEqual(len(self.log.read_text().splitlines()), 1)
                self.assertIn("Image", result.stdout)

    def test_kernel_refusal_precedes_docker(self):
        for script in ("guest/build-guest.sh", "signer-image/build.sh"):
            with self.subTest(script=script):
                self.archive.write_bytes(KERNEL)
                self.run_check(script, SIGNER="different")
                self.assertFalse(self.log.exists())
                self.archive.write_bytes(b"wrong")
                self.run_check(script)
                self.assertFalse(self.log.exists())

    def test_signer_never_uses_cached_binary_or_records_a_failed_build(self):
        for mode in ("no-device", "wrong", "second-fails", "kernel", "archive"):
            with self.subTest(mode=mode):
                self.run_check("signer-image/check-reproducible.sh", "--record", MODE=mode)
                self.assertEqual(self.expected.read_text(), "old pin\n")
                if mode == "no-device":
                    self.assertFalse(self.log.exists())

    def test_signer_rejects_linked_pin_file_before_build(self):
        saved = self.expected.with_name("old")
        self.expected.rename(saved)
        self.expected.symlink_to(saved)
        for args in ((), ("--record",)):
            self.run_check("signer-image/check-reproducible.sh", *args)
            self.assertTrue(self.expected.is_symlink())
            self.assertFalse(self.log.exists())
            self.assertEqual(saved.read_bytes(), b"old pin\n")

    def test_signer_verifies_the_full_record_and_only_replaces_it_on_request(self):
        script = "signer-image/check-reproducible.sh"
        result = self.run_check(script)
        self.assertEqual(len(self.log.read_text().splitlines()), 2)
        self.assertIn(f"platform/{script} --record", result.stderr)
        self.assertNotIn("REPRODUCIBLE:", result.stdout)
        self.assertEqual(self.expected.read_bytes(), b"old pin\n")

        with self.expected.open("rb") as old:
            self.run_check(script, "--record", accept=True)
            self.assertEqual(old.read(), b"old pin\n")  # replaced, never truncated
        original = (ROOT / "platform/signer-image/EXPECTED-HASHES.txt").read_bytes()
        header = original.split(b"# Embedded clearsign-device SHA-256: ")[0]
        self.assertIn(b"Only --record updates it.", header)
        record = header + (
            "# Embedded clearsign-device SHA-256: " + digest(DEVICE) + "\n"
            + digest(b"kernel\n") + "  Image\n"
            + digest(b"filesystem\n") + "  initramfs.cpio.gz\n"
        ).encode("ascii")
        self.assertEqual(self.expected.read_bytes(), record)
        before = self.expected.stat()
        self.run_check(script, accept=True)
        self.assertEqual(self.expected.stat().st_ino, before.st_ino)
        self.assertEqual(self.expected.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(self.expected.read_bytes(), record)
        for stale in (b"# changed header\n" + record, record[:-1]):
            self.expected.write_bytes(stale)
            self.run_check(script)
            self.assertEqual(self.expected.read_bytes(), stale)

    def test_record_requires_exact_arguments_and_successful_rename(self):
        script = "signer-image/check-reproducible.sh"
        for args in (("--write",), ("--record", "extra")):
            result = self.run_check(script, *args)
            self.assertEqual(result.returncode, 2)
            self.assertFalse(self.log.exists())
        self.stub("mv", """
case "${!#}" in */EXPECTED-HASHES.txt) exit 23 ;; esac
exec /bin/mv "$@"
""")
        result = self.run_check(script, "--record")
        self.assertEqual(result.returncode, 23)
        self.assertEqual(self.expected.read_bytes(), b"old pin\n")


if __name__ == "__main__":
    unittest.main()
