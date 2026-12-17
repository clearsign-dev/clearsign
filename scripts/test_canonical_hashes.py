"""Offline canonical-build gates. Only the helper's post-build report loop runs."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
NAMES = ("clearsign", "clearsign-device")
ROWS = [f"{hashlib.sha256(b.encode()).hexdigest()}  {b}\n" for b in NAMES]

# Produce tiny synthetic binaries in place of the two Cargo builds. Run the real
# export loop, then inject failures on either side of the host/container boundary.
DOCKER = r"""#!/bin/bash
set -euo pipefail
for arg do
  case "$arg" in
    LABEL=*) export "$arg" ;;
    BUILD_UMASK=*) umask "${arg#*=}" ;;
    *:/artifacts) export EXPORT_DIR="${arg%:/artifacts}" ;;
  esac
done
echo "$LABEL" >> "$HOME/calls"
cd "$HOME"
bin=target/$TARGET/release
mkdir -p "$bin"
printf clearsign > "$bin/clearsign"
printf clearsign-device > "$bin/clearsign-device"
if [[ "$FAULT-$LABEL" == different-two ]]; then echo x >> "$bin/clearsign"; fi
/bin/bash report.sh clearsign-cli clearsign-device > rows
file="$EXPORT_DIR/$LABEL-clearsign-device"
case "$FAULT-$LABEL" in
  missing-two) rm "$file" ;;
  corrupt-one) echo wrong > "$EXPORT_DIR/one-clearsign" ;;
  bad-device-two) echo wrong > "$file" ;;
  link-two) rm "$file"; ln -s "$HOME/$bin/clearsign-device" "$file" ;;
  empty-one) : > "$file" ;;
  directory-two) rm "$file"; mkdir "$file" ;;
  fail-one|second-two) cat rows; exit 7 ;;
esac
case "$FAULT" in
  extra) echo extra; cat rows ;;
  empty-report) exit 0 ;;
  duplicate) head -n 1 rows; head -n 1 rows ;;
  short) head -n 1 rows ;;
  *) cat rows ;;
esac
"""


class CanonicalHashes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.core = self.root / "signing-core"
        self.artifacts = self.root / "release output"
        self.expected = self.core / "EXPECTED-HASHES.txt"
        self.script = self.core / "scripts/reproducible-cross-check.sh"
        helper = self.script.with_name("in-canonical-container.sh")
        for path in (self.script, helper, self.expected, self.core / "rust-toolchain.toml",
                     self.root / "config/pins.env"):
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / path.relative_to(self.root), path)
        self.original = self.expected.read_text()
        self.good = "".join(self.original.splitlines(keepends=True)[:-2] + ROWS)
        (self.root / ".cargo/registry").mkdir(parents=True)
        (self.root / "bin").mkdir()
        fake = self.root / "bin/docker"
        fake.write_text(DOCKER)
        fake.chmod(0o755)
        # Exclude the canonical bootstrap and Cargo entirely. The mount is local.
        tail = helper.read_text().split("\nexports=/artifacts\n", 1)[1]
        (self.root / "report.sh").write_text(
            'set -euo pipefail\nexports="$EXPORT_DIR"\nsha256sum() { shasum -a 256 "$@"; }\n' + tail)
        self.env = dict(HOME=str(self.root), PATH=f"{self.root}/bin:/usr/bin:/bin",
                        TARGET="aarch64-unknown-linux-musl", SKIP_HOST_BUILD="1", TMPDIR=str(self.root),
                        ARTIFACTS=str(self.artifacts))

    def check(self, *args, fault="", success=False):
        before = self.expected.lstat() if self.expected.exists() else None
        result = subprocess.run(["/bin/bash", self.script, *args], cwd=self.root,
                                env=dict(self.env, FAULT=fault), capture_output=True, timeout=20)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        if before and not (success and args == ("--record",)):
            after = self.expected.lstat()
            self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))
        for parent, pattern in ((self.root, ".repro-*"), (self.artifacts, ".repro-*"),
                                (self.core, ".EXPECTED-HASHES.*")):
            self.assertFalse(list(parent.glob(pattern)))
        return result

    def test_record_then_verify_without_rewriting(self):
        old = self.root / "old"
        os.link(self.expected, old)
        self.artifacts.mkdir()
        (self.artifacts / "one-clearsign").write_text("stale")
        self.check("--record", success=True)
        self.assertEqual(old.read_text(), self.original)
        self.assertEqual(self.expected.read_text(), self.good)
        self.check(success=True)
        self.assertEqual((self.root / "calls").read_text().splitlines(), ["one", "two"] * 2)
        for label in ("one", "two"):
            for name in NAMES:
                path = self.artifacts / f"{label}-{name}"
                self.assertEqual(path.read_text(), name)
                self.assertEqual(path.stat().st_mode & 0o777, 0o755)

    def test_verify_rejects_drift_and_missing_manifest(self):
        self.env.pop("ARTIFACTS")
        self.assertIn(b"drift", self.check().stderr)
        self.assertEqual(self.expected.read_text(), self.original)
        self.expected.unlink()
        self.check()
        self.assertFalse(self.expected.exists())
        self.check("--record", success=True)
        self.check(success=True)

    def test_bad_arguments_and_manifest_link_fail_before_build(self):
        for args in (("--other",), ("--record", "extra")):
            self.assertEqual(self.check(*args).returncode, 2)
        saved = self.core / "saved"
        self.expected.rename(saved)
        self.expected.symlink_to(saved)
        self.check()
        self.check("--record")
        self.assertEqual(saved.read_text(), self.original)
        self.assertFalse((self.root / "calls").exists())

    def test_invalid_reports_or_exports_cannot_record(self):
        for fault in ("fail", "second", "different", "missing", "corrupt", "bad-device",
                      "empty", "link", "directory", "short", "duplicate", "extra", "empty-report"):
            with self.subTest(fault=fault):
                self.check("--record", fault=fault)
                self.assertEqual(self.expected.read_text(), self.original)
                self.assertFalse(list(self.artifacts.iterdir()))

    def test_stale_or_linked_destinations_never_supply_evidence(self):
        victim_dir = self.root / "unrelated"
        victim_dir.mkdir()
        self.artifacts.symlink_to(victim_dir, target_is_directory=True)
        self.env["ARTIFACTS"] += "//"
        self.check("--record")
        self.assertFalse(list(victim_dir.iterdir()))
        self.artifacts.unlink()
        self.artifacts.mkdir()
        stale = self.artifacts / "two-clearsign-device"
        stale.write_text("clearsign-device")
        self.check("--record", fault="missing")
        self.assertEqual(stale.read_text(), "clearsign-device")
        stale.unlink()
        victim = self.root / "victim"
        stale.symlink_to(victim)
        self.check("--record")
        self.assertFalse(victim.exists())
        victim.write_text("untouched")
        self.check("--record")
        self.assertEqual(victim.read_text(), "untouched")
        self.assertTrue(stale.is_symlink())
        self.assertFalse((self.artifacts / "one-clearsign").exists())

    def test_export_and_atomic_rename_errors_leave_record_intact(self):
        install = self.root / "bin/install"
        install.write_text("#!/bin/bash\nexit 71\n")
        install.chmod(0o755)
        self.assertEqual(self.check("--record").returncode, 71)
        install.unlink()
        rename = self.root / "bin/mv"
        rename.write_text("""#!/bin/bash
if [[ "$2" == "$HOME/signing-core/.EXPECTED-HASHES."* && "$3" == "$HOME/signing-core/EXPECTED-HASHES.txt" ]]; then
  exit 72
fi
exec /bin/mv "$@"
""")
        rename.chmod(0o755)
        self.assertEqual(self.check("--record").returncode, 72)
        self.assertEqual(self.expected.read_text(), self.original)

    def test_signer_export_and_report_only(self):
        binary = self.root / "target" / self.env["TARGET"] / "release/clearsign-device"
        binary.parent.mkdir(parents=True)
        binary.write_text("clearsign-device")
        env = dict(self.env, LABEL="image", EXPORT_DIR=str(self.artifacts))
        cmd = ["/bin/bash", "report.sh", "clearsign-device"]
        for mounted in (False, True):
            if mounted:
                self.artifacts.mkdir()
            result = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True, check=True)
            self.assertEqual(result.stdout.decode(), ROWS[1])
        exported = self.artifacts / "image-clearsign-device"
        self.assertEqual(exported.read_text(), "clearsign-device")
        exported.unlink()
        exported.symlink_to(binary)
        result = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(exported.is_symlink())


if __name__ == "__main__":
    unittest.main()
