# Fetch the pinned Linux tarball and verify it two ways before anything is built:
#   1. SHA-256 against config/pins.env
#   2. the kernel.org signature, against the key stored in config/keys
# Sourced by the image builds. $1 must be a new private staging directory.
verify_kernel_tarball() {
  local src="$1" root="$2" kv="$GUEST_KERNEL_VERSION"
  local cache="$HOME/.cache/osproject/guest-src" archive="linux-$kv.tar.xz"
  mkdir -p "$cache" "$src"
  # The cache is only a source of bytes. Verify the actual staged copy and
  # keep cached scripts, extracted trees and previous binaries out of /src.
  if [[ -f "$cache/$archive" && ! -L "$cache/$archive" ]]; then
    cp "$cache/$archive" "$src/$archive"
  else
    curl --retry 3 -fsSL -o "$src/$archive" "$GUEST_KERNEL_URL/$archive"
  fi
  curl --retry 3 -fsSL -o "$src/linux-$kv.tar.sign" "$GUEST_KERNEL_URL/linux-$kv.tar.sign"
  [[ "$(shasum -a 256 "$src/linux-$kv.tar.xz" | cut -d' ' -f1)" == "$GUEST_KERNEL_TARBALL_SHA256" ]] \
    || { echo "kernel tarball SHA-256 mismatch" >&2; return 1; }
  local gnupghome; gnupghome="$(mktemp -d)"
  GNUPGHOME="$gnupghome" gpg -q --import "$root/config/keys/kernel-gregkh-$GUEST_KERNEL_SIGNING_KEY_FPR.asc"
  if ! xz -dc "$src/linux-$kv.tar.xz" \
      | GNUPGHOME="$gnupghome" gpg --status-fd 1 --verify "$src/linux-$kv.tar.sign" - 2>/dev/null \
      | grep -q "VALIDSIG $GUEST_KERNEL_SIGNING_KEY_FPR"; then
    rm -rf "$gnupghome"
    echo "kernel signature not from the pinned key" >&2
    return 1
  fi
  rm -rf "$gnupghome"
  if [[ ! -e "$cache/$archive" && ! -L "$cache/$archive" ]]; then
    local tmp
    tmp="$(mktemp "$cache/$archive.XXXXXX")"
    cp "$src/$archive" "$tmp" && mv -f "$tmp" "$cache/$archive" || {
      rm -f "$tmp"
      return 1
    }
  fi
  echo "kernel $kv: tarball hash and kernel.org signature verified"
}

# Hash the real files under fixed names. An empty or incomplete checksum file
# must never count as a successful build, even if both builds failed alike.
check_image_pair() (
  set -euo pipefail
  cd "$1" || exit 1
  local archive="$2" file
  for file in Image "$archive" SHA256SUMS; do
    [[ -f "$file" && -s "$file" && ! -L "$file" ]] || {
      echo "Missing or invalid build output: $file" >&2
      exit 1
    }
  done
  shasum -a 256 Image "$archive" | diff -u SHA256SUMS -
)

# Require both guest files and compare the copies used by the seL4 builder.
# The local checksum file detects stale or partial output, not its publisher.
copy_guest_images() (
  set -euo pipefail
  local src dst="$2" name
  src="$(cd "$1" && pwd)" || exit 1
  check_image_pair "$src" rootfs.cpio.gz || exit 1
  for name in Image rootfs.cpio.gz; do
    if [[ -L "$dst/guest-$name" || -d "$dst/guest-$name" ]]; then
      echo "Invalid guest image destination: $dst/guest-$name" >&2
      exit 1
    fi
    cp -f "$src/$name" "$dst/guest-$name" || exit 1
  done
  cd "$dst" || exit 1
  shasum -a 256 guest-Image guest-rootfs.cpio.gz | sed 's/  guest-/  /' | diff -u "$src/SHA256SUMS" -
)
