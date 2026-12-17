"""Check the packaged CLI bytes in a trusted source checkout. Never extract or run them."""
import gzip
import hashlib
import io
from pathlib import Path
import re
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = "aarch64-unknown-linux-musl"
TARGETS = ("aarch64-apple-darwin", "x86_64-apple-darwin", "x86_64-unknown-linux-musl", CANONICAL)
# Current archives are under 1 MiB and unpack to less than 2 MiB.
LIMIT = 16 * 1024 * 1024


def read_file(path, limit=LIMIT):
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError(f"missing, linked, empty or oversized file: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if not 0 < len(data) <= limit:
        raise ValueError(f"empty or oversized file: {path.name}")
    return data


def contents(archive, name):
    with gzip.GzipFile(fileobj=io.BytesIO(archive), mode="rb") as compressed:
        raw = compressed.read(LIMIT + 1)
    if len(raw) > LIMIT or len(raw) % tarfile.BLOCKSIZE:
        raise ValueError(f"unexpected tar size: {name}")
    expected = {f"{name}/{item}" for item in ("README.md", "LICENSE-MIT", "LICENSE-APACHE", "clearsign")}
    files = {}
    end = 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as stream:
        for member in stream:
            # Packaging uses plain short names. No extension records or sparse members.
            if member.offset != end or member.offset_data != end + tarfile.BLOCKSIZE:
                raise ValueError(f"unexpected tar header: {name}")
            end = member.offset_data + (member.size + 511) // 512 * 512
            if (member.mode & 0o7022 or not member.mode & 0o400
                    or member.linkname or member.pax_headers):
                raise ValueError(f"unexpected permissions: {name}")
            if member.isdir() and member.offset == 0 and member.name == name and member.size == 0:
                continue
            if (member.offset == 0 or member.type not in (tarfile.REGTYPE, tarfile.AREGTYPE)
                    or member.name not in expected or member.size <= 0 or end > len(raw)):
                raise ValueError(f"unexpected, repeated or incomplete member: {name}")
            expected.remove(member.name)
            if member.name == f"{name}/clearsign" and not member.mode & 0o100:
                raise ValueError(f"CLI is not executable: {name}")
            with stream.extractfile(member) as source:
                files[member.name.split("/")[1]] = source.read()
    if expected or len(raw) < end + 1024 or any(raw[end:]):
        raise ValueError(f"missing members or bad tar ending: {name}")
    return files


def check_target(binary, target):
    # Match the 64-bit little-endian file header to the label. This is not
    # a signature or a test of the executable's behaviour.
    arm = target.startswith("aarch64-")
    if target.endswith("-apple-darwin"):
        cpu = 0x0100000C if arm else 0x01000007
        valid = (binary[:4] == b"\xcf\xfa\xed\xfe"
                 and int.from_bytes(binary[4:8], "little") == cpu
                 and int.from_bytes(binary[12:16], "little") == 2)
    else:
        valid = (binary[:7] == b"\x7fELF\x02\x01\x01"
                 and int.from_bytes(binary[16:18], "little") in (2, 3)
                 and int.from_bytes(binary[18:20], "little") == (183 if arm else 62))
    if len(binary) < 64 or not valid:
        raise ValueError(f"wrong binary format or architecture: {target}")


def verify(directory, root=ROOT):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("expected a local directory of release files")
    expected = read_file(root / "signing-core/EXPECTED-HASHES.txt")
    pins = re.findall(rb"^([0-9a-f]{64})  clearsign$", expected, re.MULTILINE)
    if len(pins) != 1:
        raise ValueError("expected exactly one canonical CLI pin")
    if read_file(directory / "BINARY-SHA256", 256) != pins[0] + b"  clearsign (canonical binary hash)\n":
        raise ValueError("canonical digest file disagrees with the source pin")
    documents = {name: read_file(root / name) for name in ("LICENSE-MIT", "LICENSE-APACHE")}
    documents["README.md"] = read_file(root / "docs/06-using-it-before-you-sign.md")
    digests = {}
    for target in TARGETS:
        name = f"clearsign-{target}"
        archive = directory / f"{name}.tar.gz"
        data = read_file(archive)
        # Build intermediates use the CI job's relative path. Published releases
        # omit these sidecars and cover the archives with SHA256SUMS instead.
        sidecar = directory / (archive.name + ".sha256")
        if sidecar.exists() or sidecar.is_symlink():
            prefix = "signing-core/dist/" if target == CANONICAL else "dist/"
            line = f"{hashlib.sha256(data).hexdigest()}  {prefix}{archive.name}\n"
            if read_file(sidecar, 256) != line.encode():
                raise ValueError(f"archive checksum disagrees: {target}")
        files = contents(data, name)
        binary = files.pop("clearsign")
        if files != documents:
            raise ValueError(f"README or license differs from source: {target}")
        check_target(binary, target)
        digests[target] = hashlib.sha256(binary).hexdigest()
        if target == CANONICAL and digests[target].encode() != pins[0]:
            raise ValueError("packaged canonical CLI differs from its source pin")
    return digests


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: verify_cli_archives.py DIST")
    for target, digest in verify(Path(sys.argv[1])).items():
        print(f"{digest}  clearsign-{target}/clearsign")
