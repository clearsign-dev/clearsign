"""Check actual CPU coverage and compare APK and App Bundle runtime payloads."""

import argparse
import hashlib
from pathlib import Path
import struct
import sys
import zipfile

# ELF class (1 = 32 bit, 2 = 64 bit) and e_machine.
ABIS = {"armeabi-v7a": (1, 40), "arm64-v8a": (2, 183), "x86": (1, 3), "x86_64": (2, 62)}
REQUIRED = ("libclearsign_native.so", "libexpo-modules-core.so", "libreactnative.so")
BUNDLE = "assets/index.android.bundle"


def inspect(file, *, bundle=False):
    prefix = "base/" if bundle else ""
    manifest = "manifest/AndroidManifest.xml" if bundle else "AndroidManifest.xml"
    expected = {manifest, "classes.dex" if not bundle else "dex/classes.dex", BUNDLE}
    expected.update(f"lib/{abi}/{name}" for abi in ABIS for name in REQUIRED)
    config = 0
    seen = set()
    payload = {}
    with zipfile.ZipFile(file) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            path = entry.filename
            if path.startswith("/") or set(path.split("/")) & {"", ".", ".."}:
                raise ValueError("invalid archive path")
            if bundle and path == "BundleConfig.pb":
                if not entry.file_size:
                    raise ValueError("empty BundleConfig.pb")
                config += 1
                continue
            elif path.startswith(prefix):
                name = path[len(prefix):]
            else:
                if path.endswith(".so") or path.endswith("/" + BUNDLE):
                    raise ValueError("unexpected runtime payload outside base module")
                continue
            if name in seen:
                raise ValueError(f"duplicate member {name}")
            seen.add(name)
            if name in expected and not entry.file_size:
                raise ValueError(f"empty {name}")
            if not name.startswith("lib/") and name != BUNDLE:
                continue
            with archive.open(entry) as source:
                stamp = source.read(20)
                if name != BUNDLE:
                    parts = name.split("/")
                    if len(parts) != 3 or parts[1] not in ABIS or not name.endswith(".so"):
                        raise ValueError(f"unexpected native entry {name}")
                    cls, machine = ABIS[parts[1]]
                    if (len(stamp) < 20 or stamp[:7] != b"\x7fELF" + bytes([cls, 1, 1])
                            or struct.unpack_from("<HH", stamp, 16) != (3, machine)):
                        raise ValueError(f"wrong native architecture or library type for {name}")
                digest = hashlib.sha256(stamp)
                for chunk in iter(lambda: source.read(256 * 1024), b""):
                    digest.update(chunk)
                payload[name] = digest.hexdigest()
    if bundle and config != 1:
        raise ValueError("expected one BundleConfig.pb")
    if expected - seen:
        raise ValueError("missing " + ", ".join(sorted(expected - seen)))
    return payload


def compare(apk, aab=None):
    payload = inspect(apk)
    if aab is not None:
        other = inspect(aab, bundle=True)
        if payload != other:
            names = sorted(k for k in set(payload) | set(other) if payload.get(k) != other.get(k))
            raise ValueError("APK and bundle payloads differ for " + ", ".join(names))
    return len(payload) - 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("--bundle", type=Path)
    args = parser.parse_args()
    try:
        count = compare(args.apk, args.bundle)
    except (OSError, EOFError, RuntimeError, ValueError, zipfile.BadZipFile) as error:
        sys.exit(f"Android package verification failed — {error}")
    print(f"Found {count} native libraries across {len(ABIS)} target architectures and the JS bundle")
    if args.bundle:
        print("APK and AAB base native libraries and JS bundle match byte for byte")
