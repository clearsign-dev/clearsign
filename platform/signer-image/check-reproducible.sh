#!/usr/bin/env bash
# Verify two clean builds against the complete recorded file. Only --record
# replaces it, after both builds agree and the signer pin is unchanged.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HOME/.cache/osproject/signer-image"
EXPECTED="$HERE/EXPECTED-HASHES.txt"

check_record() {
  if [[ -L "$EXPECTED" || ( -e "$EXPECTED" && ! -f "$EXPECTED" ) ]]; then
    echo "Expected a regular image record" >&2
    exit 1
  fi
}
check_record
if [[ $# == 0 ]]; then
  mode=verify
  work="$(mktemp -d)"
elif [[ $# == 1 && $1 == --record ]]; then
  mode=record
  # Keep the final rename on the same filesystem as the destination.
  work="$(mktemp -d "$HERE/.image-record.XXXXXX")"
else
  echo "Usage: platform/signer-image/check-reproducible.sh [--record]" >&2
  exit 2
fi
trap 'rm -rf "$work"' EXIT
if [[ "$mode" == verify ]]; then
  cp "$EXPECTED" "$work/original"
fi

# build.sh checks the signer bytes against this pin during each build.
device_pin() {
  awk '/clearsign-device$/ {print $1}' "$HERE/../../signing-core/EXPECTED-HASHES.txt"
}
device="$(device_pin)"
[[ "$device" =~ ^[0-9a-f]{64}$ ]] || { echo "Expected a single signer hash" >&2; exit 1; }

run() {
  # Command substitutions do not reliably inherit `errexit`. Remove previous
  # output and check the build explicitly so a failed build cannot make stale
  # artifacts look reproducible.
  rm -f "$OUT/Image" "$OUT/initramfs.cpio.gz" "$OUT/kernel.config" "$OUT/SHA256SUMS" || return
  "$HERE/build.sh" >/dev/null || return
  (cd "$OUT" && shasum -a 256 Image initramfs.cpio.gz)
}

echo "build 1 (clean volume)"; first="$(run)"; echo "$first"
echo "build 2 (clean volume)"; second="$(run)"; echo "$second"
if [[ "$first" != "$second" ]]; then
  echo "NOT REPRODUCIBLE" >&2
  diff <(echo "$first") <(echo "$second") >&2 || true
  exit 1
fi

[[ "$device" == "$(device_pin)" ]] || { echo "Signer pin changed during build" >&2; exit 1; }

{
  cat <<'HEADER'
# The signer-only image, as built by platform/signer-image/build.sh in the
# canonical environment (config/pins.env: DEBIAN_BUILD_IMAGE, Rust pinned by
# signing-core/rust-toolchain.toml, kernel pinned in config/pins.env).
#
# Reproduce with platform/signer-image/check-reproducible.sh, which builds twice
# in clean volumes and records the agreeing hashes. The signer inside is the
# binary recorded in signing-core/EXPECTED-HASHES.txt, and the build refuses to
# package any other.
HEADER
  printf '# Embedded clearsign-device SHA-256: %s\n' "$device"
  printf '%s\n' "$second"
} > "$work/candidate"

if [[ "$mode" == verify ]]; then
  cmp -s "$work/original" "$EXPECTED" || { echo "Image pins changed during build" >&2; exit 1; }
  if ! (cd "$work" && diff -u original candidate); then
    echo "Image pins differ. For an intentional update, review the diff and run platform/signer-image/check-reproducible.sh --record" >&2
    exit 1
  fi
  echo "REPRODUCIBLE: both builds match the recorded signer image"
else
  check_record
  mv -f "$work/candidate" "$EXPECTED"
  echo "REPRODUCIBLE: recorded both matching builds in platform/signer-image/EXPECTED-HASHES.txt"
fi
