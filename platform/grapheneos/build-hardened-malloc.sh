#!/usr/bin/env bash
# Build GrapheneOS hardened_malloc for the Linux compartment (aarch64 glibc), at the
# exact commit pinned by the signature-verified GrapheneOS release manifest, and run
# its upstream test suite. Requires Docker (Linux arm64).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
source "$HERE/../../config/pins.env"
COMMIT=$(bash "$HERE/../lib/verify-manifest.sh")
SRC="$HERE/vendor/hardened_malloc"
if [[ ! -e "$SRC" ]]; then
  git init -q "$SRC"
fi
[[ -d "$SRC/.git" ]] || { echo "unexpected allocator cache at $SRC" >&2; exit 1; }
if ! git --no-replace-objects -C "$SRC" cat-file -e "$COMMIT^{commit}" 2>/dev/null; then
  git -C "$SRC" fetch -q --depth 1 https://github.com/GrapheneOS/hardened_malloc.git "$COMMIT"
fi
[[ "$(git --no-replace-objects -C "$SRC" rev-parse --verify "$COMMIT^{commit}")" == "$COMMIT" ]] \
  || { echo "allocator commit mismatch" >&2; exit 1; }

# Start with just the tracked files at the verified commit. Never mount the
# mutable checkout or reuse its untracked test programs and build outputs.
stage=$(mktemp -d "$HERE/vendor/allocator.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/vendor/hardened_malloc" "$stage/demo" "$stage/out"
git --no-replace-objects -C "$SRC" archive --format=tar "$COMMIT" \
  | tar -xf - -C "$stage/vendor/hardened_malloc"
cp "$HERE/check-deployment-tests.py" "$stage/"
cp "$HERE/demo/write_after_free.c" "$stage/demo/"
docker run --rm --platform linux/arm64 -v "$stage:/work" -w /work "$DEBIAN_BUILD_IMAGE" bash -ec '
  export DEBIAN_FRONTEND=noninteractive
  # Leave stderr in the stage log so package failures are diagnosable.
  echo "Installing the allocator build dependencies"
  apt-get -o Acquire::Retries=5 -o APT::Update::Error-Mode=any update -qq >/dev/null
  apt-get -o Acquire::Retries=5 install -y -qq --no-install-recommends build-essential clang python3 >/dev/null
  dpkg-query -W build-essential clang python3
  HM=vendor/hardened_malloc
  # 1. Upstream configuration, unmodified: the full test suite must pass.
  make -s -C $HM -j8 VARIANT=default
  make -s -C $HM/test
  python3 check-deployment-tests.py "$HM" upstream
  echo "upstream default configuration: all tests passed"

  # 2. Deployment variant for the Linux compartment: CONFIG_CXX_ALLOCATOR=false, so the
  #    library does not depend on libstdc++, which the minimal guest does not ship
  #    (preloading a library with a missing dependency stops init: observed kernel panic).
  #    Only the three C++ delete tests may fail, because that code is compiled out.
  make -s -C $HM clean >/dev/null
  # CONFIG_NATIVE=false and baseline ARMv8.0: upstream defaults to -march=native, which on an
  # Apple Silicon build machine emits instructions a Cortex-A53 lacks (observed: SIGILL in init).
  CFLAGS="-march=armv8-a" make -s -C $HM -j8 VARIANT=default CONFIG_CXX_ALLOCATOR=false CONFIG_NATIVE=false
  CFLAGS="-march=armv8-a" make -s -C $HM/test
  python3 check-deployment-tests.py "$HM" deployment
  echo "deployment variant: all C allocator tests passed (C++ delete tests excluded by configuration)"
  dynamic=$(LC_ALL=C readelf -d $HM/out/libhardened_malloc.so)
  if ! grep -Fq "(NEEDED)" <<<"$dynamic" || \
     grep -F "(NEEDED)" <<<"$dynamic" | grep -qvE "\[(libc\.so\.6|ld-linux-aarch64\.so\.1)\]$"; then
    echo "Missing or unexpected deployment dependencies"; echo "$dynamic"; exit 1
  fi
  cp vendor/hardened_malloc/out/libhardened_malloc.so out/
  clang -O0 -march=armv8-a -o out/write_after_free demo/write_after_free.c
  clang -O0 -march=armv8-a -static -o out/write_after_free_static demo/write_after_free.c
'
artifacts=(libhardened_malloc.so write_after_free write_after_free_static)
mkdir -p "$HERE/out"
for file in "${artifacts[@]}"; do
  mv -f "$stage/out/$file" "$HERE/out/$file"
done
echo "hardened_malloc $COMMIT"
(cd "$HERE/out" && shasum -a 256 "${artifacts[@]}")
