#!/usr/bin/env bash
# Download the development ISO and its detached signature into a private folder.
# Check the file and signer against the checkout before replacing any cached ISO.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
source "$ROOT/config/pins.env"
ISO="alpine-virt-${ALPINE_VERSION}-aarch64.iso"
BASE="https://dl-cdn.alpinelinux.org/alpine/v${ALPINE_VERSION%.*}/releases/aarch64"
KEY="$ROOT/config/keys/alpine-ncopa-$ALPINE_SIGNING_KEY_FPR.asc"
IMAGES="$HERE/images"
mkdir -p "$IMAGES"
WORK="$(mktemp -d "$IMAGES/.fetch.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"

echo "Fetching $ISO"
for file in "$ISO" "$ISO.asc" "$ISO.sha256"; do
  curl --proto '=https' --retry 3 -fsSL -o "$file" "$BASE/$file"
done
printf '%s  %s\n' "$ALPINE_ISO_SHA256" "$ISO" | diff -u "$ISO.sha256" -
printf '%s  %s\n' "$ALPINE_ISO_SHA256" "$ISO" | shasum -a 256 -c -

export GNUPGHOME="$WORK/keyring"
mkdir -m 700 "$GNUPGHOME"
gpg --batch --quiet --import "$KEY"
if ! gpg --batch --no-auto-key-retrieve --status-fd 1 --verify "$ISO.asc" "$ISO" |
  awk -v key="$ALPINE_SIGNING_KEY_FPR" '
    $1 == "[GNUPG:]" && $2 == "VALIDSIG" { count++; if ($3 == key) matched++ }
    END { exit !(count == 1 && matched == 1) }
  '; then
  echo "Expected exactly one valid signature from the pinned Alpine signer" >&2
  exit 1
fi

mv -f "$ISO.sha256" "$ISO.asc" "$ISO" "$IMAGES/"
echo "Verified $IMAGES/$ISO"
