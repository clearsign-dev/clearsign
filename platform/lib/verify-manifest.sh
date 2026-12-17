#!/usr/bin/env bash
# Print the allocator revision for this checkout after checking the pinned release.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "$ROOT/config/pins.env"
exec python3 -IB "$ROOT/platform/lib/verify_manifest.py" \
  --repo "$ROOT/platform/android/manifest" \
  --key "$ROOT/config/keys/grapheneos_allowed_signers" \
  --fingerprint "$GRAPHENEOS_SSH_KEY_FP" \
  --release "$GRAPHENEOS_RELEASE" --tag-object "$GRAPHENEOS_TAG_OBJECT"
