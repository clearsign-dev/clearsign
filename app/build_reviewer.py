"""Build the standalone reviewer without embedding the builder's home directory."""
import base64
import hashlib
import os
import re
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
    folded = data.replace(b"\\", b"/").lower()
    for prefix in roots:
        name = str(prefix).replace("\\", "/").encode().lower()
        if name + b"/" in folded:
            raise ValueError("The reviewer still contains a local build path")


def embedded_module(page, expected):
    marker = 'const WASM_BASE64 = "'
    matches = re.findall(r'^const WASM_BASE64 = "([a-zA-Z0-9+/=]+)";$', page, re.M)
    if page.count(marker) != 1 or len(matches) != 1:
        raise ValueError("Expected one embedded reviewer")
    if base64.b64decode(matches[0], validate=True) != expected:
        raise ValueError("The embedded reviewer differs from this build")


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
