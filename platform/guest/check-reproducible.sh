#!/usr/bin/env bash
# Compare complete, independent builds. Leave the normal guest output intact.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "$ROOT/platform/lib/verify-kernel.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

for run in first second; do
  echo "Building the $run guest"
  "$ROOT/platform/guest/build-guest.sh" --output "$WORK/$run"
  check_image_pair "$WORK/$run" rootfs.cpio.gz
  (cd "$WORK/$run" && shasum -a 256 Image rootfs.cpio.gz) > "$WORK/$run.sha256"
done

diff -u "$WORK/first.sha256" "$WORK/second.sha256"
echo "REPRODUCIBLE: both guest kernel and root filesystem match"
