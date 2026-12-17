#!/usr/bin/env bash
# INV-9: anyone must be able to rebuild the signer and get the same bytes.
#
# Reproducibility is always relative to a stated build environment. Rust does
# not promise that a compiler hosted on macOS and the same compiler hosted on
# Linux emit identical machine code for the same target — and measurably they do
# not: building the same source both ways produces identical `.rodata`, `.data`
# and `.got`, and a different `.text`. So, like GrapheneOS, Tor Browser and
# Debian, this project names one canonical environment and reproduces inside it.
#
#   Canonical environment: DEBIAN_BUILD_IMAGE from config/pins.env, pinned by
#   digest, with the Rust toolchain from rust-toolchain.toml, building the
#   aarch64-unknown-linux-musl target, offline.
#
# The two builds below differ in everything that must not matter: build path,
# locale, timezone, umask, hostname and container instance. They must agree.
# The developer's own macOS build is also printed, for information only: it is
# not the artifact anyone is asked to verify.
set -euo pipefail
record=0
if [[ $# == 1 && ${1:-} == --record ]]; then
  record=1
elif [[ $# != 0 ]]; then
  echo "usage: $0 [--record]" >&2
  exit 2
fi
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPO="$(cd "$ROOT/.." && pwd)"
source "$REPO/config/pins.env"
TARGET="${TARGET:-aarch64-unknown-linux-musl}"
CARGO_HOME_DIR="${CARGO_HOME:-$HOME/.cargo}"
TOOLCHAIN="$(sed -n 's/^channel = "\(.*\)"/\1/p' "$ROOT/rust-toolchain.toml")"
EXPECTED="$ROOT/EXPECTED-HASHES.txt"
PACKAGES=(clearsign-cli clearsign-device)
BINARIES=(clearsign clearsign-device)

# Never open an existing destination for writing, including dangling links.
check_destination() {
  if [[ -L "$1" || ( -e "$1" && ! -f "$1" ) ]]; then
    echo "unsafe destination: $(basename "$1")" >&2
    exit 1
  fi
}
check_destination "$EXPECTED"
if [[ $record == 0 && ! -f "$EXPECTED" ]]; then
  echo "missing signing-core/EXPECTED-HASHES.txt" >&2; exit 1
fi

prepare() { # source tree; the caller mounts one frozen crate-cache snapshot
  local work="$1"
  # bench/ is its own workspace with large corpora and is not part of any build.
  (cd "$ROOT" && tar --exclude ./target --exclude ./fuzz --exclude ./vendor --exclude ./bench -cf - .) | (cd "$work" && tar -xf -)
  cp "$ROOT/scripts/in-canonical-container.sh" "$work/in-container.sh"
  chmod +x "$work/in-container.sh"
}

canonical_build() { # $1 work dir, $2 label, $3 build path, $4 locale, $5 timezone, $6 umask
  local work="$1" label="$2" b file digest
  local out="$EXPORTS/$label" report="$WORK_PARENT/$label.hashes"
  mkdir "$out"
  docker run --rm --platform linux/arm64 \
    --hostname "builder-$label" \
    -v "$work:/src:ro" -v "$CACHE_SNAPSHOT:/cargo-registry:ro" -v "$out:/artifacts" \
    -e BUILD_PATH="$3" -e BUILD_LOCALE="$4" -e BUILD_TZ="$5" -e BUILD_UMASK="$6" -e LABEL="$label" \
    "$DEBIAN_BUILD_IMAGE" /src/in-container.sh "$TOOLCHAIN" "$TARGET" "${PACKAGES[@]}" > "$report"

  # Compare the entire ordered report with the two actual host-side files.
  for b in "${BINARIES[@]}"; do
    file="$out/$label-$b"
    [[ -f "$file" && -r "$file" && -s "$file" && ! -L "$file" ]] || {
      echo "missing or invalid export: $label-$b" >&2; exit 1;
    }
    digest="$(shasum -a 256 < "$file")"
    digest="${digest%% *}"
    [[ $digest =~ ^[0-9a-f]{64}$ ]] || { echo "invalid host digest" >&2; exit 1; }
    printf '%s  %s\n' "$digest" "$b"
  done > "$WORK_PARENT/$label.actual"
  cmp -s "$report" "$WORK_PARENT/$label.actual" || {
    echo "canonical report does not match $label exports" >&2; exit 1;
  }
  cat "$report"
}

host_build() { # informational: the developer's own machine and toolchain
  local work="$1"
  (
    cd "$work"
    export CARGO_ENCODED_RUSTFLAGS=$'--remap-path-prefix='"$work"$'=/build\x1f--remap-path-prefix='"$CARGO_HOME_DIR"$'=/cargo\x1f-C\x1fstrip=symbols'
    export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld
    export SOURCE_DATE_EPOCH=0
    for p in "${PACKAGES[@]}"; do cargo build -q -p "$p" --release --locked --offline --target "$TARGET"; done
    for b in "${BINARIES[@]}"; do shasum -a 256 "target/$TARGET/release/$b" | awk -v b="$b" '{print $1"  "b}'; done
  )
}

WORK_PARENT="$(mktemp -d "$REPO/.repro-work.XXXXXX")"
WORK_A="$WORK_PARENT/one"; WORK_B="$WORK_PARENT/two"
CACHE_SNAPSHOT="$WORK_PARENT/cargo-registry"
EXPORTS=
NEW_RECORD=
cleanup() {
  if [[ -n "$NEW_RECORD" ]]; then rm -f "$NEW_RECORD"; fi
  if [[ -n "$EXPORTS" ]]; then rm -rf "$EXPORTS"; fi
  rm -rf "$WORK_PARENT"
}
trap cleanup EXIT
mkdir -p "$WORK_A" "$WORK_B"
# Keep the original outside either build. Verification never rewrites it.
if [[ $record == 0 ]]; then cp "$EXPECTED" "$WORK_PARENT/original"; fi
echo "canonical environment: $DEBIAN_BUILD_IMAGE"
echo "toolchain $TOOLCHAIN, target $TARGET"
echo "snapshotting the Cargo registry once for both offline builds"
cp -R "$CARGO_HOME_DIR/registry" "$CACHE_SNAPSHOT"
echo "preparing two identical source trees"
prepare "$WORK_A"
prepare "$WORK_B"

# Stage on the destination filesystem. Neither build can see prior exports or
# the other build's files. Without an explicit ARTIFACTS, all four are temporary.
ARTIFACTS="${ARTIFACTS:-$WORK_PARENT}"
while [[ "$ARTIFACTS" != / && "$ARTIFACTS" == */ ]]; do ARTIFACTS="${ARTIFACTS%/}"; done
[[ ! -L "$ARTIFACTS" ]] || { echo "unsafe artifacts directory" >&2; exit 1; }
mkdir -p "$ARTIFACTS"
ARTIFACTS="$(cd "$ARTIFACTS" && pwd -P)"
EXPORTS="$(mktemp -d "$ARTIFACTS/.repro-exports.XXXXXX")"

echo
echo "--- canonical build 1: /build-one, C.UTF-8, UTC, umask 022"
canonical_build "$WORK_A" one /build-one C.UTF-8 UTC 022
echo "--- canonical build 2: /a/much/longer/build/path/two, C, Pacific/Kiritimati, umask 077"
canonical_build "$WORK_B" two /a/much/longer/build/path/two C Pacific/Kiritimati 077
if ! diff -u "$WORK_PARENT/one.hashes" "$WORK_PARENT/two.hashes"; then
  echo "NOT REPRODUCIBLE" >&2
  exit 1
fi

if [[ "${SKIP_HOST_BUILD:-0}" != "1" ]]; then
  echo
  echo "--- for information: this machine's own toolchain, outside the canonical environment"
  host_build "$WORK_A" || echo "(host build unavailable)"
fi

echo
candidate="$WORK_PARENT/candidate"
{
  echo "# The signer binaries, as built in the canonical environment."
  echo "# Reproduce with signing-core/scripts/reproducible-cross-check.sh."
  echo "# Environment: $DEBIAN_BUILD_IMAGE, Rust $TOOLCHAIN, target $TARGET."
  echo "# The compile is offline, from a frozen registry-cache snapshot. The container's"
  echo "# own bootstrap is not: it installs bootstrap packages with apt and downloads"
  echo "# rustup. Those are not pinned by digest, so the environment is named and"
  echo "# reproducible in practice rather than sealed."
  echo "# Anything built elsewhere, including on the maintainer's own machine, may"
  echo "# differ: rustc does not promise identical output across compiler hosts."
  cat "$WORK_PARENT/one.hashes"
} > "$candidate"

if [[ $record == 0 ]]; then
  if ! diff -u "$WORK_PARENT/original" "$candidate"; then
    echo "Canonical hashes drifted. Review the changes before using --record." >&2
    exit 1
  fi
  cmp "$WORK_PARENT/original" "$EXPECTED"
fi

# Check every destination before publishing any of the four verified files.
for label in one two; do
  for b in "${BINARIES[@]}"; do check_destination "$ARTIFACTS/$label-$b"; done
done
for label in one two; do
  for b in "${BINARIES[@]}"; do mv -f "$EXPORTS/$label/$label-$b" "$ARTIFACTS/"; done
done

if [[ $record == 1 ]]; then
  NEW_RECORD="$(mktemp "$ROOT/.EXPECTED-HASHES.XXXXXX")"
  cp "$candidate" "$NEW_RECORD"
  chmod 0644 "$NEW_RECORD"
  check_destination "$EXPECTED"
  mv -f "$NEW_RECORD" "$EXPECTED"
  NEW_RECORD=
  echo "REPRODUCIBLE in the canonical environment. Recorded signing-core/EXPECTED-HASHES.txt"
else
  echo "REPRODUCIBLE in the canonical environment. Verified signing-core/EXPECTED-HASHES.txt"
fi
