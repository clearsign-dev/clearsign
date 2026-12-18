#!/usr/bin/env bash
# Build the window, in both the forms it takes.
#
#   dist/taldoko.html   one file, nothing to install, opens from a folder
#   ../desktop/src/index.html   the front end of the desktop application
#
# Both are generated from one template, so the two cannot drift apart. They
# differ in exactly one place: where the review comes from. The standalone page
# carries the reviewer with it, compiled to WebAssembly; the application asks the
# Rust it is built from. Neither decodes anything in JavaScript.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
OUT="$HERE/dist"
DESKTOP_SRC="$ROOT/desktop/src"
WASM_TARGET=wasm32-unknown-unknown
EXAMPLE="$ROOT/signing-core/crates/clearsign-cli/tests/fixtures/bybit-safe-tx.json"
PAYMENTS="$ROOT/signing-core/crates/clearsign-api/examples"

# Windows has Python but not always under the name `python3`.
PY=python3
command -v "$PY" >/dev/null 2>&1 || PY=python
command -v "$PY" >/dev/null 2>&1 || { echo "no python found" >&2; exit 1; }

cd "$ROOT/signing-core"
rustup target add "$WASM_TARGET" >/dev/null 2>&1 || true
"$PY" -ISB "$HERE/build_reviewer.py"
WASM="$ROOT/signing-core/target/$WASM_TARGET/release/clearsign_wasm.wasm"
[[ -f "$WASM" ]] || { echo "the WebAssembly module was not built" >&2; exit 1; }

mkdir -p "$OUT" "$DESKTOP_SRC"
"$PY" -I -B -S - "$HERE" "$WASM" "$EXAMPLE" "$PAYMENTS" "$OUT/taldoko.html" "$DESKTOP_SRC/index.html" <<'PY'
import base64, json, pathlib, sys

here, wasm, example, payments, standalone_out, desktop_out = map(pathlib.Path, sys.argv[1:])
sys.path.insert(0, str(here))
from build_reviewer import embedded_module

def once(text, name, value):
    if text.count(name) != 1:
        raise ValueError(f"Expected one {name} placeholder")
    return text.replace(name, value)

template = (here / "index.template.html").read_text(encoding="utf-8")
template = once(template, "__PAYMENT_UI__", (here / "payments.js").read_text(encoding="utf-8"))

def literal(value):
    # A fixture string must never terminate the inline module.
    return json.dumps(value).replace("<", r"\u003c")

plan = (payments / "payments.json").read_bytes().decode("utf-8")
record = (payments / "safe-250.json").read_bytes().decode("utf-8")
recipient = json.loads(plan)["payments"][0]["recipient"]
copy = json.loads(record)
# Only the bundled public fixture is edited. Never reserialize imported data.
word = recipient[2:]
if not recipient.endswith("6") or len(word) != 40 or copy["data"].count(word) != 1:
    raise ValueError("unexpected ENS example recipient")
copy["data"] = copy["data"].replace(word, word[:-1] + "7", 1)
del copy["safeTxHash"]  # The public hash describes a different proposal.
demo = {"plan": plan, "changed": json.dumps(copy, indent=2), "record": record}
template = once(template, "__EXAMPLE_JSON__", literal(example.read_bytes().decode("utf-8")))
template = once(template, "__PAYMENT_EXAMPLE__", literal(demo))

def build(backend_js, out, title_suffix=""):
    page = once(template, "__REVIEW_BACKEND__", backend_js)
    if out == standalone_out:
        embedded_module(page, wasm.read_bytes())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"{out}  ({out.stat().st_size // 1024} KB){title_suffix}")

wasm_backend = once((here / "backend-wasm.js").read_text(encoding="utf-8"),
                    "__WASM_BASE64__", base64.b64encode(wasm.read_bytes()).decode())
build(wasm_backend, standalone_out, "  — one file, opens anywhere")
build((here / "backend-desktop.js").read_text(encoding="utf-8"), desktop_out, "  — front end of the application")
PY

# Parsing is not working. A constant referenced in three places and declared in
# none passed every check this build had, and shipped.
if [[ "${SKIP_SMOKE:-0}" != "1" ]] && command -v node >/dev/null 2>&1; then
  echo
  node --test "$HERE/backend-desktop.test.mjs"
  node --test "$HERE/browser-test-paths.test.mjs"
  node "$HERE/smoke-test.mjs" || {
    echo "the built page failed its own smoke test" >&2
    exit 1
  }
fi

echo
echo "The single file:   open $OUT/taldoko.html"
echo "The application:   cd $ROOT/desktop && npm run build"
