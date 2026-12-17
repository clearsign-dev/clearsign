"""Inert 64-byte examples, no native execution, filesystem extraction or network."""
import gzip
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import verify_cli_archives as check


def header(target):
    arm = target.startswith("aarch64-")
    if "apple" in target:
        cpu = 0x0100000C if arm else 0x01000007
        data = b"\xcf\xfa\xed\xfe" + cpu.to_bytes(4, "little") + bytes(4) + b"\x02"
    else:
        data = b"\x7fELF\x02\x01\x01" + bytes(9) + b"\x02\x00" + bytes([183 if arm else 62])
    return data.ljust(64, b"\0")


def pack(target, files, *, extra=None, mode=0o755, directory=True):
    name = "clearsign-" + target
    out = io.BytesIO()
    with tarfile.open(mode="w", fileobj=out, format=tarfile.USTAR_FORMAT) as tar:
        if directory:
            root = tarfile.TarInfo(name)
            root.type = tarfile.DIRTYPE
            root.mode = 0o755
            tar.addfile(root)
        for file, data in files.items():
            item = tarfile.TarInfo(f"{name}/{file}")
            if file == "clearsign":
                item.mode = mode
            item.size = len(data)
            tar.addfile(item, io.BytesIO(data))
        if extra:
            tar.addfile(extra)
    return gzip.compress(out.getvalue())


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dist = self.root / "release files"
        for folder in (self.dist, self.root / "docs", self.root / "signing-core"):
            folder.mkdir()
        self.files = {"README.md": b"how to review", "LICENSE-MIT": b"one", "LICENSE-APACHE": b"two"}
        for name, data in self.files.items():
            path = "docs/06-using-it-before-you-sign.md" if name == "README.md" else name
            (self.root / path).write_bytes(data)
        self.expected = self.root / "signing-core/EXPECTED-HASHES.txt"
        self.record = self.dist / "BINARY-SHA256"
        self.pin = hashlib.sha256(header(check.CANONICAL)).hexdigest()
        self.expected.write_bytes(f"# Linux\n{self.pin}  clearsign\n{'b' * 64}  clearsign-device\n".encode())
        self.record.write_bytes(f"{self.pin}  clearsign (canonical binary hash)\n".encode())
        for target in check.TARGETS:
            self.write(target)

    def write(self, target, **options):
        files = self.files | {"clearsign": header(target)}
        data = pack(target, files, **options)
        archive = self.dist / f"clearsign-{target}.tar.gz"
        archive.write_bytes(data)
        return archive

    def verify(self):
        return check.verify(self.dist, self.root)

    def test_dist_and_sidecars(self):
        original = {f.name: f.read_bytes() for f in self.dist.iterdir()}
        self.assertEqual(self.verify(), {t: hashlib.sha256(header(t)).hexdigest() for t in check.TARGETS})
        self.assertEqual(original, {f.name: f.read_bytes() for f in self.dist.iterdir()})
        for archive in self.dist.glob("*.tar.gz"):
            folder = "signing-core/dist" if check.CANONICAL in archive.name else "dist"
            sidecar = self.dist / (archive.name + ".sha256")
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            sidecar.write_bytes(f"{digest}  {folder}/{archive.name}\n".encode())
        self.verify()
        sidecar.write_bytes(b"incorrect\n")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.verify()

    def test_mismatching_binary_even_after_repackaging(self):
        t = check.CANONICAL
        f = self.dist / f"clearsign-{t}.tar.gz"
        modified = header(t) + b"changed"
        f.write_bytes(pack(t, self.files | {"clearsign": modified}))
        with self.assertRaisesRegex(ValueError, "source pin"):
            self.verify()
        self.record.write_bytes(f"{hashlib.sha256(modified).hexdigest()}  clearsign (canonical binary hash)\n".encode())
        with self.assertRaisesRegex(ValueError, "digest file"):
            self.verify()

    def test_pin_must_be_unambiguous(self):
        self.expected.write_bytes(self.expected.read_bytes() * 2)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            self.verify()
        self.expected.write_bytes(b"bad\n")
        with self.assertRaisesRegex(ValueError, "exactly one"):
            self.verify()

    def test_wrong_architecture_and_os(self):
        for target in check.TARGETS:
            for other in check.TARGETS:
                if target != other:
                    with self.subTest(target=target, other=other), self.assertRaises(ValueError):
                        check.check_target(header(other), target)
            with self.assertRaises(ValueError):
                check.check_target(header(target)[:20], target)

    def test_require_source_documents_and_executable(self):
        target = check.CANONICAL
        archive = self.dist / f"clearsign-{target}.tar.gz"
        for item in self.files:
            wrong = self.files | {item: b"other", "clearsign": header(target)}
            archive.write_bytes(pack(target, wrong))
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, "differs from source"):
                self.verify()
            del wrong[item]
            archive.write_bytes(pack(target, wrong))
            with self.subTest(missing=item), self.assertRaises(ValueError):
                self.verify()
        for mode in (0o644, 0o777, 0o4755):
            self.write(target, mode=mode)
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.verify()
        self.write(target, directory=False)
        with self.assertRaises(ValueError):
            self.verify()

    def test_unexpected_member_link_and_duplicate(self):
        target = check.TARGETS[0]
        for kind, path in ((tarfile.REGTYPE, "extra"), (tarfile.REGTYPE, "clearsign"),
                           (tarfile.SYMTYPE, "link"), (tarfile.LNKTYPE, "link")):
            entry = tarfile.TarInfo(f"clearsign-{target}/{path}")
            entry.type = kind
            if kind in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                entry.linkname = "README.md"
            self.write(target, extra=entry)
            with self.subTest(kind=kind, path=path), self.assertRaises(ValueError):
                self.verify()

    def test_corrupt_truncated_and_appended_tar(self):
        target = check.TARGETS[0]
        archive = self.write(target)
        data = archive.read_bytes()
        raw = gzip.decompress(data)
        for changed in (data[:-4], gzip.compress(raw[:4608]), data + data, gzip.compress(raw + b"x")):
            archive.write_bytes(changed)
            with self.assertRaises((ValueError, EOFError, OSError, tarfile.TarError)):
                self.verify()
        with patch.object(check, "LIMIT", len(raw) - 1), self.assertRaisesRegex(ValueError, "tar size"):
            check.contents(data, "clearsign-" + target)

    def test_refuse_archive_symlink(self):
        archive = self.write(check.TARGETS[0])
        saved = archive.rename(self.root / "other.tar.gz")
        try:
            archive.symlink_to(saved)
        except OSError as err:
            self.skipTest(f"cannot create a link on this host: {err}")
        with self.assertRaisesRegex(ValueError, "linked"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
