#!/usr/bin/env python3
"""Verify the release and print only its hardened_malloc revision on stdout."""

import argparse
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET


OID = re.compile(r"[0-9a-f]{40}")
ALLOCATOR = "hardened_malloc"
ALLOCATOR_PATH = "external/hardened_malloc"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_key(key, fingerprint):
    # SSH allowed_signers supports multiple principals, options and keys.
    # Only the single release identity recorded in this repository is trusted.
    line = key.read_bytes()
    require(re.fullmatch(rb"contact@grapheneos\.org ssh-ed25519 [A-Za-z0-9+/=]+\n?", line),
            "expected a single GrapheneOS Ed25519 release key")
    info = subprocess.check_output(
        ["ssh-keygen", "-E", "sha256", "-lf", "-"], input=line.split(b" ", 1)[1])
    require(info.split()[1] == fingerprint.encode("ascii"), "release key fingerprint mismatch")


def allocator_revision(blob):
    manifest = ET.fromstring(blob)
    require(manifest.tag == "manifest", "expected manifest root")
    require(all(child.tag in {"remote", "default", "project", "superproject", "contactinfo"}
                for child in manifest), "unsupported manifest directive")
    projects = manifest.findall("project")
    require(len(list(manifest.iter("project"))) == len(projects), "unexpected nested project")
    require(all(OID.fullmatch(p.get("revision", "")) for p in projects),
            "every project must specify an exact commit")
    alloc = [p for p in projects if p.get("name") == ALLOCATOR or p.get("path") == ALLOCATOR_PATH]
    require(len(alloc) == 1 and alloc[0].get("name") == ALLOCATOR
            and alloc[0].get("remote") == "grapheneos" and alloc[0].get("path") == ALLOCATOR_PATH,
            "expected one GrapheneOS hardened_malloc project at its release path")
    print(f"Verified {len(projects)} pinned projects", file=sys.stderr)
    return alloc[0].get("revision")


def check_repo_layout(repo):
    """Check the manifest selector used by Android's repo tool before sync."""
    metadata = repo.parent
    for override in ("local_manifest.xml", "local_manifests"):
        path = metadata / override
        require(not path.exists() and not path.is_symlink(), "local manifest overrides present")
    selector = metadata / "manifest.xml"
    if selector.is_symlink():
        require(selector.resolve(strict=True) == repo.resolve(strict=True) / "default.xml",
                "wrong manifest symlink")
        return
    root = ET.parse(selector).getroot()
    require(root.tag == "manifest" and not root.attrib and len(root) == 1
            and root[0].tag == "include" and root[0].attrib == {"name": "default.xml"}
            and not len(root[0]), "expected only the default.xml manifest")


def verify(args):
    repo = args.repo.absolute()
    key = args.key.resolve()
    verify_key(key, args.fingerprint)
    require(re.fullmatch(r"[0-9]{10}", args.release), "invalid release number")

    def git(*parts):
        return subprocess.check_output(["git", "--no-replace-objects", "-C", repo, *parts])

    ref = "refs/tags/" + args.release
    oid = git("rev-parse", "--verify", ref).decode("ascii").strip()
    require(OID.fullmatch(oid) and args.tag_object == oid,
            "release tag object does not match pin")
    require(git("cat-file", "-t", oid) == b"tag\n", "expected annotated release tag")
    tag = git("cat-file", "tag", oid)
    require(tag.count(b"-----BEGIN SSH SIGNATURE-----") == 1
            and tag.rstrip(b"\n").endswith(b"\n-----END SSH SIGNATURE-----"),
            "expected SSH-signed tag")
    git("-c", f"gpg.ssh.allowedSignersFile={key}", "-c", "gpg.ssh.program=ssh-keygen",
        "verify-tag", oid)
    commit = git("rev-parse", "--verify", oid + "^{commit}").strip()
    require(tag.startswith(b"object " + commit + b"\ntype commit\ntag " + args.release.encode() + b"\n"),
            "wrong signed release name or target")
    require(git("rev-parse", "--verify", "HEAD").strip() == commit, "checkout is not at signed release")
    blob = git("cat-file", "blob", commit.decode("ascii") + ":default.xml")
    path = repo / "default.xml"
    require(not path.is_symlink() and path.is_file() and path.read_bytes() == blob,
            "default.xml differs from the signed release or is not a regular file")
    if args.check_layout:
        check_repo_layout(repo)
    return allocator_revision(blob)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--fingerprint", required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--tag-object", required=True, help="pinned annotated tag object ID")
    parser.add_argument("--check-layout", action="store_true", help="verify Android repo selector")
    try:
        print(verify(parser.parse_args()))
    except (OSError, ValueError, ET.ParseError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Manifest verification failed: {exc}")
