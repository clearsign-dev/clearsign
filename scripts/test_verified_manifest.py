#!/usr/bin/env python3
"""Offline tests for the pinned GrapheneOS manifest. All Git objects and keys are disposable."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "platform/lib/verify_manifest.py"
RELEASE = "2026091000"
PRINCIPAL = "contact@grapheneos.org"
ALLOC = "0123456789abcdef" * 2 + "01234567"
OTHER = "a" * 40
PROJECT = (f'<project name="hardened_malloc" path="external/hardened_malloc" '
           f'remote="grapheneos" revision="{ALLOC}" />')
EXTRA = f'<project name="other" path="external/other" remote="grapheneos" revision="{OTHER}" />'


class VerifiedManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="manifest-test-")
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name).resolve()
        # No inherited Git configuration, signing agent, remotes or permitted transports.
        cls.env = dict(PATH=os.environ["PATH"], HOME=str(cls.base), TMPDIR=str(cls.base),
                       LC_ALL="C", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1",
                       GIT_CEILING_DIRECTORIES=str(cls.base), GIT_AUTHOR_NAME="Fixture",
                       GIT_AUTHOR_DATE="1767225600 +0000", GIT_COMMITTER_DATE="1767225600 +0000",
                       GIT_COMMITTER_NAME="Fixture", GIT_AUTHOR_EMAIL="test@example.invalid",
                       GIT_COMMITTER_EMAIL="test@example.invalid")
        cls.keys, cls.pins = {}, {}
        for name, kind in (("pinned", "ed25519"), ("other", "ed25519"), ("extra", "ecdsa")):
            key = cls.base / name
            bits = ["-b", "521"] if kind == "ecdsa" else []
            subprocess.run(["ssh-keygen", "-q", "-t", kind, *bits, "-N", "", "-C", "", "-f", key],
                           cwd=cls.base, env=cls.env, check=True, timeout=10)
            pub = key.with_suffix(".pub")
            cls.keys[name] = PRINCIPAL + " " + pub.read_text().strip() + "\n"
            cls.pins[name] = subprocess.check_output(
                ["ssh-keygen", "-E", "sha256", "-lf", pub], cwd=cls.base,
                env=cls.env, text=True, timeout=10).split()[1]

    def setUp(self):
        self.repo = self.base / self._testMethodName
        self.repo.mkdir()
        self.git("init", "-q", "--object-format=sha1", "-b", "main")
        self.xml = self.repo / "default.xml"
        self.allowed = self.base / "allowed_signers"
        self.allowed.write_text(self.keys["pinned"])

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env,
                                       stderr=subprocess.PIPE, text=True, timeout=10).strip()

    def tag(self, projects=PROJECT + "\n" + EXTRA, *, key="pinned", name=RELEASE, kind="signed"):
        self.xml.write_text('<manifest>\n<remote name="grapheneos" fetch=".." />\n'
                            + projects + "\n</manifest>\n")
        self.git("add", "default.xml")
        tree = self.git("write-tree")
        self.git("update-ref", "HEAD", self.git("commit-tree", tree, "-m", "Fixture"))
        options = {"signed": ["-s", "-m", "Fixture"], "unsigned": ["-a", "-m", "Fixture"],
                   "lightweight": []}[kind]
        self.git("-c", "gpg.format=ssh", "-c", f"user.signingkey={self.base / key}",
                 "tag", "-f", *options, name)
        oid = self.git("rev-parse", "refs/tags/" + name)
        if kind == "signed":
            # Prove even negative XML cases have a genuine signature from their fixture key.
            signer = self.base / "fixture_signer"
            signer.write_text(self.keys[key])
            self.git("-c", f"gpg.ssh.allowedSignersFile={signer}", "verify-tag", oid)
        return oid

    def check(self, oid, *, accept=False, pin="pinned"):
        self.assertTrue(HELPER.is_file(), "Missing platform/lib/verify_manifest.py")
        result = subprocess.run(
            [sys.executable, "-IB", HELPER, "--repo", self.repo, "--key", self.allowed,
             "--fingerprint", self.pins[pin], "--release", RELEASE, "--tag-object", oid],
            cwd=self.base, env=self.env, capture_output=True, timeout=10)
        if accept:
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, (ALLOC + "\n").encode("ascii"))
        else:
            self.assertNotEqual(result.returncode, 0, "unexpectedly accepted manifest")

    def test_valid_and_repeat(self):
        oid = self.tag()
        self.check(oid, accept=True)
        self.check(oid, accept=True)

    def test_signer_policy(self):
        oid = self.tag()
        self.check(oid, pin="other")
        for label, text in (("principal", self.keys["pinned"].replace(PRINCIPAL, "test@example.invalid")),
                            ("two keys", self.keys["extra"] + self.keys["pinned"])):
            with self.subTest(label=label):
                self.allowed.write_text(text)
                self.check(oid)
        self.allowed.write_text(self.keys["pinned"])
        self.check(self.tag(key="other"))
        self.allowed.write_text(self.keys["extra"])
        self.check(self.tag(key="extra"), pin="extra")

    def test_signed_annotated_tag_required(self):
        for kind in ("unsigned", "lightweight"):
            with self.subTest(kind=kind):
                self.check(self.tag(kind=kind))

    def test_exact_tag_object_and_internal_name(self):
        oid = self.tag()
        self.check(self.git("rev-parse", "HEAD"))  # peeled commit is not the tag
        other = self.tag(name="2026091001")
        self.git("update-ref", "refs/tags/" + RELEASE, other)
        self.check(oid)    # expected object no longer at the release ref
        self.check(other)  # ref and pin agree, internal tag name differs

    def test_wrong_head_identical_tree(self):
        oid = self.tag()
        tree = self.git("rev-parse", "HEAD^{tree}")
        self.git("update-ref", "HEAD", self.git("commit-tree", tree, "-m", "Different commit"))
        self.check(oid)

    def test_actual_file_bytes_and_type(self):
        oid = self.tag()
        data = self.xml.read_bytes()
        self.xml.write_bytes(data.replace(OTHER.encode(), b"b" * 40))
        self.check(oid)  # HEAD, index and allocator pin unchanged, all revisions still valid
        self.xml.write_bytes(data)
        saved = self.repo / "saved.xml"
        self.xml.rename(saved)
        self.check(oid)
        self.xml.symlink_to(saved.name)
        self.check(oid)  # same bytes through a symlink

    def test_signed_project_rules(self):
        for label, projects in {
            "missing allocator": EXTRA,
            "duplicate allocator": PROJECT + "\n" + PROJECT,
            "duplicate path": PROJECT + EXTRA.replace("external/other", "external/hardened_malloc"),
            "extra include": PROJECT + '<include name="other.xml"/>',
            "branch override": PROJECT + '<extend-project name="hardened_malloc" revision="main"/>',
            "wrong remote": PROJECT.replace('remote="grapheneos"', 'remote="other"'),
            "wrong path": PROJECT.replace("external/", "other/"),
            "wrong name": PROJECT.replace('name="hardened_malloc"', 'name="other"'),
            "uppercase": PROJECT.replace(ALLOC, ALLOC.upper()),
            "short": PROJECT.replace(ALLOC, ALLOC[:-1]),
            "long": PROJECT.replace(ALLOC, ALLOC + "0"),
            "nonhex": PROJECT.replace(ALLOC, "z" * 40),
            "unversioned sibling": PROJECT + "\n" + EXTRA.replace(f' revision="{OTHER}"', ""),
            "branch sibling": PROJECT + "\n" + EXTRA.replace(OTHER, "main"),
        }.items():
            with self.subTest(label=label):
                self.check(self.tag(projects))

    def stage_script(self, name):
        dest = self.repo / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
        return dest

    def test_android_sync_checks_selector_and_rechecks_exact_release(self):
        # Model only repo's local metadata. Running a real Android sync would
        # require downloading the full source tree.
        target = self.repo / "sync directory"
        metadata = target / ".repo"
        metadata.mkdir(parents=True)
        script = self.stage_script("platform/android/build-host/02-sync-verified.sh")
        self.stage_script("platform/lib/verify_manifest.py")
        key = self.repo / "config/keys/grapheneos_allowed_signers"
        key.parent.mkdir(parents=True)
        key.write_text(self.keys["pinned"])
        pins = self.repo / "config/pins.env"
        binary = self.repo / "repo"
        binary.write_text(
            "#!/bin/sh\nset -eu\n"
            'if [ "$1" = init ]; then touch init-started; exit 0; fi\n'
            'test "$*" = "sync --no-manifest-update --no-use-superproject -j8"\n'
            'touch sync-started\n'
            'if [ -f change-during-sync ]; then echo changed >> .repo/manifests/default.xml; fi\n')
        binary.chmod(0o700)
        env = dict(self.env, PATH=str(self.repo) + os.pathsep + self.env["PATH"])
        selector = metadata / "manifest.xml"
        marker = target / "sync-started"
        self.repo = metadata / "manifests"
        self.repo.mkdir()
        self.git("init", "-q", "--object-format=sha1", "-b", "main")
        self.xml = self.repo / "default.xml"
        oid = self.tag()
        pins.write_text(f"GRAPHENEOS_RELEASE={RELEASE}\nGRAPHENEOS_TAG_OBJECT={oid}\n"
                        f"GRAPHENEOS_SSH_KEY_FP={self.pins['pinned']}\n")

        parent = target.parent
        bad = parent / "regular file"
        bad.touch()
        run = subprocess.run(["bash", script, bad], env=env, cwd=parent,
                             capture_output=True, timeout=10)
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse((parent / "init-started").exists())

        def check_sync(*, success=False, started=False):
            marker.unlink(missing_ok=True)
            run = subprocess.run(["bash", script, target], env=env, cwd=parent,
                                 capture_output=True, timeout=10)
            self.assertEqual(run.returncode == 0, success, run.stderr)
            self.assertTrue((target / "init-started").is_file())
            self.assertEqual(marker.exists(), started, run.stderr)

        selector.write_text('<manifest><include name="other.xml"/></manifest>')
        check_sync()
        selector.write_text('<manifest><include name="default.xml"/></manifest>')
        check_sync(success=True, started=True)
        (metadata / "local_manifests").mkdir()
        check_sync()
        (metadata / "local_manifests").rmdir()
        selector.unlink()
        selector.symlink_to("manifests/default.xml")
        check_sync(success=True, started=True)
        alias = parent / "linked checkout"
        alias.symlink_to(target, target_is_directory=True)
        run = subprocess.run(
            [sys.executable, "-IB", HELPER, "--repo", alias / ".repo/manifests",
             "--key", key, "--fingerprint", self.pins["pinned"], "--release", RELEASE,
             "--tag-object", oid, "--check-layout"],
            cwd=parent, env=env, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, (ALLOC + "\n").encode("ascii"))
        other = parent / "same bytes.xml"
        other.write_bytes(self.xml.read_bytes())
        selector.unlink()
        selector.symlink_to(other)
        check_sync()
        selector.unlink()
        selector.symlink_to("manifests/default.xml")
        (target / "change-during-sync").touch()
        check_sync(started=True)
        check_sync()

    def test_platform_stops_on_failed_dependency_check(self):
        script = self.stage_script("platform/run-all.sh")
        script.with_name("fetch-deps.sh").write_text("exit 1\n")
        # The test harness must not run a real build, even on regression.
        (self.repo / "signing-core").mkdir()
        cargo = self.repo / "cargo"
        cargo.write_text("#!/bin/sh\nexit 1\n")
        cargo.chmod(0o700)
        env = dict(self.env, PATH=str(self.repo) + os.pathsep + self.env["PATH"])
        run = subprocess.run(["bash", script], env=env, capture_output=True, timeout=10)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn(b"1 fetch and verify dependencies", run.stdout)
        self.assertNotIn(b"2 Rust tests", run.stdout)

    def test_allocator_build_uses_fresh_archive_and_publishes_only_after_tests(self):
        project = self.repo / "build with spaces"
        self.repo = project
        script = self.stage_script("platform/grapheneos/build-hardened-malloc.sh")
        self.stage_script("platform/grapheneos/demo/write_after_free.c")
        self.stage_script("platform/grapheneos/check-deployment-tests.py")
        self.stage_script("signing-core/scripts/debian-build-deps.sh")
        (project / "config").mkdir()
        (project / "config/pins.env").write_text("DEBIAN_BUILD_IMAGE=test\n")
        self.repo = script.parent / "vendor/hardened_malloc"
        self.repo.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")
        (self.repo / "Makefile").write_text("original\n")
        self.git("add", "Makefile")
        self.git("commit", "-qm", "source")
        oid = self.git("rev-parse", "HEAD")
        # Untracked files and a different working copy must stay out.
        (self.repo / "stale").touch()
        (self.repo / "Makefile").write_text("changed\n")
        self.git("commit", "-qam", "different checkout")
        helper = project / "platform/lib/verify-manifest.sh"
        helper.parent.mkdir()
        helper.write_text(f"echo {oid}\n")
        fake = project / "docker"
        fake.write_text("""#!/bin/sh
set -eu
while [ "$1" != -v ]; do shift; done
cd "${2%:/work}"
test "$(cat vendor/hardened_malloc/Makefile)" = original
test ! -e vendor/hardened_malloc/stale
test -s debian-build-deps.sh
test ! -e vendor/hardened_malloc/.git
test -s demo/write_after_free.c && test -s check-deployment-tests.py
for output in libhardened_malloc.so write_after_free write_after_free_static; do
  echo "$OUTCOME" > "out/$output"
done
test "$OUTCOME" = passed
""")
        fake.chmod(0o700)
        for outcome in ("passed", "failed"):
            env = dict(self.env, PATH=str(project) + os.pathsep + self.env["PATH"], OUTCOME=outcome)
            result = subprocess.run(["bash", script], env=env, capture_output=True, timeout=10)
            self.assertEqual(result.returncode == 0, outcome == "passed", result.stderr)
            self.assertEqual((script.parent / "out/libhardened_malloc.so").read_text(), "passed\n")
            self.assertFalse(list(self.repo.parent.glob("allocator.*")))
        self.assertEqual((self.repo / "Makefile").read_text(), "changed\n")


if __name__ == "__main__":
    unittest.main()
