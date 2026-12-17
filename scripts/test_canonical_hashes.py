"""Offline canonical-build gates with a relocated container filesystem."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
NAMES = ("clearsign", "clearsign-device")
ROWS = [f"{hashlib.sha256(b.encode()).hexdigest()}  {b}\n" for b in NAMES]
TARGET = "aarch64-unknown-linux-musl"
IMAGE = "fixture-image"
TOOLCHAIN = "fixture-toolchain"
HEADER = f"""# The signer binaries, as built in the canonical environment.
# Reproduce with signing-core/scripts/reproducible-cross-check.sh.
# Environment: {IMAGE}, Rust {TOOLCHAIN}, target {TARGET}.
# The compile is offline, from a frozen registry-cache snapshot. The container's
# own bootstrap is not: it installs bootstrap packages with apt and downloads
# rustup. Those are not pinned by digest, so the environment is named and
# reproducible in practice rather than sealed.
# Anything built elsewhere, including on the maintainer's own machine, may
# differ: rustc does not promise identical output across compiler hosts.
"""

# Forward the real mounts, build settings and positional arguments. Each invocation
# starts with an empty toolchain and gets the exact report from the entrypoint.
DOCKER = r"""
while [[ "$1" != "$IMAGE" ]]; do
  case "$1" in
    *:/src:ro) export SRC="${1%:/src:ro}" ;;
    *:/cargo-registry:ro) export CACHE="${1%:/cargo-registry:ro}" ;;
    *:/artifacts) export EXPORT_DIR="${1%:/artifacts}" ;;
    -e) shift; export "$1" ;;
  esac
  shift
done
[[ "$2" == /src/in-container.sh ]]
shift 2
echo "$LABEL" >> "$HOME/calls"
box="$(mktemp -d "$HOME/box.XXXXXX")"
export OPT="$box/opt" BUILD_PATH="$box$BUILD_PATH" TMPDIR="$box"
cd "$box"
/bin/bash "$SRC/in-container.sh" "$@" > rows || { status=$?; cat rows; exit "$status"; }
file="$EXPORT_DIR/$LABEL-clearsign-device"
case "$FAULT-$LABEL" in
  missing-two) rm "$file" ;;
  corrupt-one) echo wrong > "$EXPORT_DIR/one-clearsign" ;;
  bad-device-two) echo wrong > "$file" ;;
  link-two) rm "$file"; ln -s "$BUILD_PATH/target/$ARCH/release/clearsign-device" "$file" ;;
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

# BASH_ENV provides only local stand-ins. The real dependency script still runs
# in a separate shell, including its own retry loop and stdout redirections.
MOCKS = r"""
sleep() { :; }
sha256sum() { shasum -a 256 "$@"; }

apt-get() {
  echo 'noisy apt stdout'
  [[ "$DEBIAN_FRONTEND" == noninteractive ]] || return 90
  case "$*" in
    *" update")
      if [[ "$FAULT" == cold && ! -f "$OPT/retried" ]]; then
        mkdir -p "$OPT"; : > "$OPT/retried"; return 100
      fi ;;
    *--no-download*)
      if [[ "$FAULT" == install ]]; then return 73; fi
      mkdir -p "$OPT"; : > "$OPT/installed" ;;
  esac
}

curl() {
  [[ -f "$OPT/installed" && "${!#}" == "$TMPDIR/"* && "$*" == *" -o "* ]]
  echo 'cold downloader' >&2
  if [[ "$FAULT" == download ]]; then return 76; fi
  cat > "${!#}" <<'INSTALLER'
set -eu
echo 'noisy rustup stdout'
case "$*" in *"--default-toolchain $PIN --target $ARCH") ;; *) exit 91 ;; esac
if [ "$FAULT" = rustup ]; then exit 75; fi
mkdir -p "$CARGO_HOME/bin"
INSTALLER
}

cargo() {
  local name
  [[ -d "$CARGO_HOME/bin" && "$PATH" == "$CARGO_HOME/bin:"* ]]
  [[ "$*" == "build -q -p $4 --release --locked --offline --target $ARCH" ]]
  [[ -f "$CARGO_HOME/registry/frozen" ]]
  echo "cargo stdout $4"
  echo "cargo stderr $4" >&2
  case "$4" in
    clearsign-cli) name=clearsign ;;
    clearsign-device) name=clearsign-device ;;
    *) return 92 ;;
  esac
  if [[ "$FAULT" == cargo && "$name" == clearsign-device ]]; then return 74; fi
  mkdir -p "target/$ARCH/release"
  printf %s "$name" > "target/$ARCH/release/$name"
  if [[ "$FAULT-$LABEL-$name" == different-two-clearsign ]]; then
    echo x >> "target/$ARCH/release/$name"
  fi
}
"""


class CanonicalHashes(unittest.TestCase):
    def stub(self, name, body):
        path = self.root / "bin" / name
        path.write_text("#!/bin/bash\nset -euo pipefail\n" + body)
        path.chmod(0o755)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="canonical checks ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.core = self.root / "signing-core"
        self.artifacts = self.root / "release output"
        self.expected = self.core / "EXPECTED-HASHES.txt"
        self.script = self.core / "scripts/reproducible-cross-check.sh"
        self.helper = self.script.with_name("in-canonical-container.sh")
        self.script.parent.mkdir(parents=True)
        for path in (self.script, self.script.with_name("debian-build-deps.sh")):
            shutil.copy(ROOT / path.relative_to(self.root), path)
        # Relocate only absolute container mounts in the test copy. Keep every
        # command, redirection and argument, including the compiler remap flags.
        mounts = {"src": "SRC", "opt": "OPT", "artifacts": "EXPORT_DIR", "cargo-registry": "CACHE"}
        entry = (ROOT / self.helper.relative_to(self.root)).read_text()
        self.helper.write_text(re.sub(r"(?<!prefix=)/(src|opt|artifacts|cargo-registry)\b",
                                      lambda m: '"$' + mounts[m[1]] + '"', entry))
        (self.root / "config").mkdir()
        (self.root / "config/pins.env").write_text(f"DEBIAN_BUILD_IMAGE={IMAGE}\n")
        (self.core / "rust-toolchain.toml").write_text(f'channel = "{TOOLCHAIN}"\n')
        self.good = HEADER + "".join(ROWS)
        self.original = HEADER + "0" * 64 + "  clearsign\n" + ROWS[1]
        self.expected.write_text(self.original)
        registry = self.root / ".cargo/registry"
        registry.mkdir(parents=True)
        (registry / "frozen").touch()

        # A missing mock must never fall through to real build or network tools.
        tools = self.root / "tools"
        tools.mkdir()
        for name in ("awk basename bash cat chmod cmp cp diff dirname head install ln mkdir "
                     "mktemp mv rm sed sh shasum tar").split():
            (tools / name).symlink_to(shutil.which(name, path="/usr/bin:/bin"))
        (self.root / "bin").mkdir()
        self.stub("docker", DOCKER)
        mocks = self.root / "mocks.sh"
        mocks.write_text(MOCKS)
        self.env = dict(HOME=str(self.root), PATH=f"{self.root}/bin:{tools}",
                        ARCH=TARGET, PIN=TOOLCHAIN, IMAGE=IMAGE, BASH_ENV=str(mocks),
                        SKIP_HOST_BUILD="1", TMPDIR=str(self.root),
                        ARTIFACTS=str(self.artifacts), FAULT="")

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

    def test_failed_third_export_never_commits_a_record(self):
        # A destination may still run out of space after the preflight.
        # Callers must discard partial files after any failed run.
        self.stub("mv", """
if [[ "$2" == */two/two-clearsign ]]; then exit 73; fi
exec /bin/mv "$@"
""")
        result = self.check("--record")
        self.assertEqual(result.returncode, 73, result.stderr)
        self.assertEqual(self.expected.read_text(), self.original)
        self.assertNotIn(b"REPRODUCIBLE in", result.stdout)
        self.assertFalse((self.artifacts / "two-clearsign-device").exists())

    def test_stale_header_with_matching_binary_rows(self):
        stale = self.good.replace(TOOLCHAIN, "previous-toolchain")
        self.expected.write_text(stale)
        self.assertIn(b"drift", self.check().stderr)
        self.assertEqual(self.expected.read_text(), stale)
        self.check("--record", success=True)
        self.assertEqual(self.expected.read_text(), self.good)

    def entrypoint(self, *packages, fault="", mounted=False):
        # The signer-image caller embeds its cache rather than mounting it.
        registry = self.core / "cargo-cache/registry"
        registry.mkdir(parents=True, exist_ok=True)
        (registry / "frozen").touch()
        with tempfile.TemporaryDirectory(dir=self.root) as directory:
            box = Path(directory)
            env = dict(self.env, SRC=str(self.core), CACHE=str(box / "absent"),
                       OPT=str(box / "opt"), BUILD_PATH=str(box / "build"),
                       TMPDIR=directory, LABEL="image", BUILD_UMASK="077", FAULT=fault,
                       EXPORT_DIR=str(self.artifacts if mounted else box / "unmounted"))
            result = subprocess.run(["/bin/bash", self.helper, TOOLCHAIN, TARGET, *packages],
                                    cwd=box, env=env, capture_output=True, timeout=10)
            self.assertFalse(list(box.glob("tmp.*")))
            self.assertFalse((box / "unmounted").exists())
            return result

    def test_cold_noisy_entrypoint_has_only_ordered_hashes_on_stdout(self):
        result = self.entrypoint("clearsign-cli", "clearsign-device", fault="cold")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "".join(ROWS).encode())
        self.assertIn(b"APT fetch attempt 1 of 4 failed", result.stderr)
        self.assertIn(b"cold downloader", result.stderr)
        for package in (b"clearsign-cli", b"clearsign-device"):
            self.assertIn(b"cargo stdout " + package, result.stderr)
            self.assertIn(b"cargo stderr " + package, result.stderr)

    def test_cli_alone_and_reversed_order_follow_the_request(self):
        for packages, rows in ((("clearsign-cli",), ROWS[:1]),
                               (("clearsign-device", "clearsign-cli"), ROWS[::-1])):
            with self.subTest(packages=packages):
                result = self.entrypoint(*packages)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "".join(rows).encode())

    def test_bootstrap_or_second_compiler_failure_has_no_report(self):
        self.artifacts.mkdir()
        for fault, code in (("install", 73), ("download", 76), ("rustup", 75), ("cargo", 74)):
            with self.subTest(fault=fault):
                result = self.entrypoint("clearsign-cli", "clearsign-device", mounted=True, fault=fault)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(result.stdout, b"")
                self.assertEqual(result.stderr.count(b"cargo stdout "), 2 if fault == "cargo" else 0)
                self.assertFalse(list(self.artifacts.iterdir()))
        self.assertEqual(self.check("--record", fault="cargo").returncode, 74)
        self.assertEqual(self.expected.read_text(), self.original)

    def test_signer_export_and_report_only(self):
        for mounted in (False, True):
            if mounted:
                self.artifacts.mkdir()
            result = self.entrypoint("clearsign-device", mounted=mounted)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, ROWS[1].encode())
            self.assertNotIn(b"clearsign-cli", result.stderr)
        exported = self.artifacts / "image-clearsign-device"
        self.assertEqual(exported.read_text(), "clearsign-device")
        exported.unlink()
        exported.symlink_to(self.expected)
        result = self.entrypoint("clearsign-device", mounted=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(exported.is_symlink())
        self.assertEqual(self.expected.read_text(), self.original)


if __name__ == "__main__":
    unittest.main()
