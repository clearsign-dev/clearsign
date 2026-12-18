"""Audit the four Rust lockfiles. The one allowed dormant crate must stay dormant."""

from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
WORKSPACES = ("signing-core", "signing-core/bench", "signing-core/fuzz", "desktop/src-tauri")
OPTIONAL = {"signing-core", "signing-core/bench"}
ADVISORY = "RUSTSEC-2026-0387"
REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"


def audit_options(workspace, packages):
    """Allow only Alloy's locked 0.5.5, after checking both active graphs."""
    versions = set()
    for package in packages:
        if package["name"] != "crypto-bigint":
            continue
        version = package["version"]
        if package.get("source") != REGISTRY:
            raise ValueError("unexpected crypto-bigint source")
        if workspace in OPTIONAL and version == "0.5.5":
            versions.add(version)
            continue
        # RustSec recommends 0.7.9 or later. Review any new minor line.
        match = re.fullmatch(r"0\.7\.([0-9]+)", version)
        if not match or int(match[1]) < 9:
            raise ValueError(f"unreviewed crypto-bigint version {version}")
        versions.add(version)
    if "0.5.5" not in versions:
        return []
    supported = versions - {"0.5.5"}
    if not supported:
        raise ValueError("missing supported crypto-bigint dependency")

    # Cargo.lock and cargo metadata can include optional dependency packages.
    # Read the forward tree so an empty or failed invocation can never pass.
    for flags in ([], ["--all-features"]):
        tree = subprocess.run(
            ["cargo", "tree", "--workspace", "--locked", "--target", "all",
             "--edges", "normal,build,dev", "--prefix", "none", "--format", "{p}",
             "--color", "never", *flags],
            cwd=ROOT / workspace, text=True, stdout=subprocess.PIPE, check=True,
        ).stdout
        active = set()
        for line in tree.splitlines():
            if line.split()[:1] != ["crypto-bigint"]:
                continue
            match = re.fullmatch(r"crypto-bigint v([0-9.]+)(?: \(\*\))?", line)
            if not match:
                raise ValueError(f"unexpected Cargo output: {line}")
            active.add(match[1])
        if not active or not active <= supported:
            raise ValueError(f"{workspace}: unexpected active crypto-bigint versions {sorted(active)}")
        print(workspace, "all features" if flags else "default features",
              "active crypto-bigint", sorted(active), flush=True)
    return ["--ignore", ADVISORY]


def audit(workspace):
    path = ROOT / workspace / "Cargo.lock"
    packages = tomllib.loads(path.read_text(encoding="utf-8"))["package"]
    options = audit_options(workspace, packages)
    command = ["cargo", "audit", "--file", str(path),
               "--deny", "unsound", "--deny", "yanked", *options]
    try:
        result = subprocess.run(command, cwd=ROOT, check=True, text=True, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as error:
        sys.stderr.write(error.stderr or "")
        raise
    sys.stderr.write(result.stderr)
    # cargo-audit 0.22.2 can exit zero when it could not check for yanks.
    if any(message in result.stderr for message in (
        "couldn't update crates.io index:",
        "couldn't open crates.io index:",
        "couldn't check if the package is yanked:",
    )):
        raise ValueError(f"{workspace}: incomplete yanked-crate check")


if __name__ == "__main__":
    for directory in WORKSPACES:
        audit(directory)
