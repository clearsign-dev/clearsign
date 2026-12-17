#!/usr/bin/env bash
# Verify the signed GrapheneOS project list before the large source download.
set -euo pipefail
unset CDPATH
ROOT="$(cd "$(dirname "$0")/../../.." && pwd)"
source "$ROOT/config/pins.env"
TAG="${TAG:-$GRAPHENEOS_RELEASE}"
[[ "$TAG" =~ ^[0-9]{10}$ ]] || { echo "Expected a numeric GrapheneOS release tag" >&2; exit 1; }
DIR="${1:-$HOME/grapheneos-$TAG}"
mkdir -p -- "$DIR"
cd -- "$DIR"

repo init -u https://github.com/GrapheneOS/platform_manifest.git -b "refs/tags/$TAG" -m default.xml
oid="$GRAPHENEOS_TAG_OBJECT"
if [[ "$TAG" != "$GRAPHENEOS_RELEASE" ]]; then
  # Explicit research override. Still require the same key, exact signed name
  # and checkout, but this is not the release recorded in config/pins.env.
  oid=$(git --no-replace-objects -C .repo/manifests rev-parse --verify "refs/tags/$TAG")
  echo "Using unpinned release override $TAG, tag object $oid" >&2
fi
check_manifest() {
  python3 -IB "$ROOT/platform/lib/verify_manifest.py" \
    --repo .repo/manifests --key "$ROOT/config/keys/grapheneos_allowed_signers" \
    --fingerprint "$GRAPHENEOS_SSH_KEY_FP" --release "$TAG" --tag-object "$oid" \
    --check-layout >/dev/null
}
check_manifest
echo "Verified release $TAG. Syncing its pinned projects."
repo sync --no-manifest-update --no-use-superproject -j8
check_manifest
