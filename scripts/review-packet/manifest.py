"""Emit the frozen ClearSign source inventory and December diff as JSON."""

import argparse
import hashlib
import io
import json
import subprocess
import sys

BASE = "0b73438390532f473404cdca4a7a71fd02ff2214"
TARGET = "409f90d0b57532261d801e8926664e46e20193a7"


def git(*args, data=b""):
    return subprocess.check_output(
        ["git", "--no-optional-locks", "--no-lazy-fetch", "--no-replace-objects", *args],
        input=data,
    )


def inventory(commit):
    files = {}
    for entry in git("ls-tree", "-rz", "--full-tree", commit).split(b"\0"):
        if not entry:
            continue
        meta, path = entry.split(b"\t", 1)
        mode, kind, oid = meta.decode("ascii").split()
        if kind != "blob":
            raise ValueError(f"unexpected {kind} at {path!r}")
        files[path.decode("utf-8")] = {"mode": mode, "blob": oid}
    return files


def manifest():
    old, files = inventory(BASE), inventory(TARGET)
    changes = {
        "added": sorted(files.keys() - old.keys()),
        "modified": sorted(p for p in files.keys() & old.keys() if files[p] != old[p]),
        "deleted": sorted(old.keys() - files.keys()),
    }
    # Read raw blobs in one Git process. No checkout filters or untracked inputs.
    request = "".join(f["blob"] + "\n" for f in files.values()).encode("ascii")
    stream = io.BytesIO(git("cat-file", "--batch", data=request))
    for path, info in files.items():
        oid, kind, size = stream.readline().decode("ascii").split()
        content = stream.read(int(size))
        if oid != info["blob"] or kind != "blob" or stream.read(1) != b"\n":
            raise ValueError(f"incomplete or unexpected blob for {path}")
        info["sha256"] = hashlib.sha256(content).hexdigest()
    return {
        "base": BASE,
        "target": TARGET,
        "tree": git("rev-parse", TARGET + "^{tree}").decode("ascii").strip(),
        "changes": changes,
        "files": files,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", metavar="SHA256", help="verify the regenerated JSON digest")
    args = parser.parse_args()
    try:
        packet = manifest()
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.exit(1, f"Cannot read both pinned revisions locally. {error}\n")
    body = (json.dumps(packet, sort_keys=True, indent=2) + "\n").encode("ascii")
    if args.check is None:
        sys.stdout.buffer.write(body)
        return
    digest = hashlib.sha256(body).hexdigest()
    if digest != args.check:
        parser.exit(1, f"Manifest mismatch. Computed SHA-256 {digest}\n")
    count = sum(map(len, packet["changes"].values()))
    print(f"Verified {digest} ({len(packet['files'])} files, {count} changed paths)")


if __name__ == "__main__":
    main()
