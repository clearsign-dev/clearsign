"""Build the standalone reviewer without embedding the builder's home directory."""
import hashlib
import os
from pathlib import Path
import subprocess


def mappings(source, cargo):
    # rustc applies the last matching rule. Keep arguments containing spaces
    # intact and cover both logical and resolved paths of linked caches.
    roots = {}
    for directory, alias in ((cargo, "/cargo"), (source, "/source")):
        for path in (directory.absolute(), directory.resolve()):
            name = str(path)
            if any(c in name for c in "\x1f\r\n"):
                raise ValueError("Unsupported build path")
            roots[name] = alias
    return sorted(roots.items(), key=lambda item: len(item[0]))


def check_paths(data, roots):
    for prefix in roots:
        for name in {str(prefix), Path(prefix).as_posix()}:
            if any((name + sep).encode() in data for sep in ("/", "\\")):
                raise ValueError("The reviewer still contains a local build path")


def main():
    source = Path(__file__).resolve().parent.parent / "signing-core"
    home = Path.home()
    cargo = Path(os.environ.get("CARGO_HOME") or home / ".cargo")
    roots = mappings(source, source / cargo)
    target = "wasm32-unknown-unknown"
    args = [f"--remap-path-prefix={path}={alias}" for path, alias in roots]
    args.append("-Cstrip=symbols")
    dest = source / "target"
    env = dict(os.environ, CARGO_TARGET_DIR=str(dest), SOURCE_DATE_EPOCH="0",
               CARGO_ENCODED_RUSTFLAGS="\x1f".join(args))
    subprocess.run(["cargo", "build", "--release", "--locked", "-p", "clearsign-wasm",
                    "--target", target], cwd=source, env=env, check=True)
    data = (dest / target / "release/clearsign_wasm.wasm").read_bytes()
    check_paths(data, [str(home), *(path for path, _ in roots)])
    print("Reviewer SHA-256", hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    main()
