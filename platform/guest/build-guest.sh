#!/usr/bin/env bash
# Build the Linux compartment's guest from verified sources, replacing the unsigned prebuilt:
#   kernel    kernel.org tarball, signature checked against the pinned kernel.org key
#   userland  BusyBox and glibc from Debian packages (apt-verified) in the digest-pinned image
# Output: ~/.cache/osproject/guest-built/{Image,rootfs.cpio.gz,SHA256SUMS}
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "$ROOT/config/pins.env"
source "$ROOT/platform/lib/verify-kernel.sh"
OUT="$HOME/.cache/osproject/guest-built"
KV="$GUEST_KERNEL_VERSION"
if [[ $# == 2 && $1 == --output ]]; then
  OUT="$2"
  mkdir -- "$OUT"  # the comparison run must start with no previous output
elif [[ $# != 0 ]]; then
  echo "Usage: $0 [--output NEW_DIRECTORY]" >&2
  exit 2
else
  mkdir -p "$OUT"
fi
WORK="$(mktemp -d "$ROOT/.guest-build-work.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
SRC="$WORK/kernel"
BUILT="$WORK/output"
mkdir "$BUILT"
verify_kernel_tarball "$SRC" "$ROOT"

cat > "$SRC/in-container.sh" <<'IN'
#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=5 update -qq >/dev/null
apt-get -o Acquire::Retries=5 install -y -qq --no-install-recommends build-essential bc bison flex libssl-dev libelf-dev \
  xz-utils cpio kmod python3 busybox libc6 >/dev/null
KV="$1"
# Reproducibility: fixed build identity and timestamp.
export KBUILD_BUILD_TIMESTAMP="1970-01-01" KBUILD_BUILD_USER="builder" KBUILD_BUILD_HOST="osproject"
export SOURCE_DATE_EPOCH=0
cd /build
tar xJf "/src/linux-$KV.tar.xz"
cd "linux-$KV"
make -s ARCH=arm64 defconfig
# Security-relevant settings for this compartment, applied on top of defconfig.
./scripts/config \
  -e DEVMEM -e STRICT_DEVMEM -d IO_STRICT_DEVMEM \
  -e BLK_DEV_INITRD -e DEVTMPFS -e DEVTMPFS_MOUNT \
  -e SERIAL_AMBA_PL011 -e SERIAL_AMBA_PL011_CONSOLE \
  -d MODULES \
  -e RANDOMIZE_BASE -e HARDENED_USERCOPY -e INIT_ON_ALLOC_DEFAULT_ON -e INIT_ON_FREE_DEFAULT_ON \
  -e STACKPROTECTOR_STRONG -e SLAB_FREELIST_RANDOM -e SLAB_FREELIST_HARDENED
make -s ARCH=arm64 olddefconfig
make -s ARCH=arm64 -j"$(nproc)" Image
cp arch/arm64/boot/Image /out/Image

# ---- root filesystem ----
R=/build/rootfs; rm -rf "$R"; mkdir -p "$R"/{bin,sbin,etc,proc,sys,dev,tmp,root,lib,usr/bin,usr/lib}
cp /bin/busybox "$R/bin/busybox"
# glibc runtime needed by the dynamically linked BusyBox (dynamic, so hardened_malloc can be preloaded).
for lib in $(ldd /bin/busybox | grep -oE '/[^ ]+'); do
  mkdir -p "$R$(dirname "$lib")"; cp -L "$lib" "$R$lib"
done
# The loop above copies the dynamic loader to the exact interpreter path BusyBox requests.
# Fail the build rather than ship a rootfs whose programs cannot start.
interp=$(readelf -l /bin/busybox | sed -n 's/.*Requesting program interpreter: \(.*\)\]/\1/p')
[[ -f "$R$interp" && ! -L "$R$interp" ]] || { echo "rootfs is missing a real file at interpreter path $interp" >&2; exit 1; }
ln -s busybox "$R/bin/sh"
cat > "$R/init" <<'INIT'
#!/bin/sh
/bin/busybox --install -s
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev 2>/dev/null
mount -t tmpfs tmpfs /tmp
hostname compartment
echo "Linux compartment ready (kernel $(uname -r), userland: Debian BusyBox)"
exec /sbin/init
INIT
chmod 0755 "$R/init"
# The console used to run a root shell here. It no longer does: the guest has no
# serial device, its output is relayed by the VMM, and there is no input path.
# No interactive shell on the console. The compartment runs whatever demo script
# was added to the image and then stops; there is nothing to type into, which is
# what the audit asked for — the console is for reading, not for driving.
cat > "$R/etc/inittab" <<'TAB'
::sysinit:/bin/sh -c '[ -x /usr/bin/compartment-demo ] && /usr/bin/compartment-demo'
::ctrlaltdel:/sbin/reboot
TAB
# The prompt ends with a newline on purpose. The guest has no serial device: its
# output is relayed line by line by the VMM, behind a prefix it cannot forge, and
# a prompt with no newline would sit in that buffer forever.
printf 'export PS1="compartment#\\n"\n' > "$R/etc/profile"
printf 'root::0:0:root:/root:/bin/sh\n' > "$R/etc/passwd"
printf 'root:x:0:\n' > "$R/etc/group"
echo compartment > "$R/etc/hostname"
# cpio --reproducible still records mtimes in this version, which would make the
# rootfs differ between builds of identical content. Zero them first.
find "$R" -exec touch -h -d @0 {} +
( cd "$R" && find . -mindepth 1 | LC_ALL=C sort | cpio -o -H newc --reproducible -R 0:0 2>/dev/null | gzip -9n > /out/rootfs.cpio.gz )
cd /out && sha256sum Image rootfs.cpio.gz > SHA256SUMS
echo "busybox: $(dpkg -s busybox | grep ^Version)"
echo "glibc:   $(dpkg -s libc6 | grep ^Version)"
IN
chmod +x "$SRC/in-container.sh"

docker run --rm --platform linux/arm64 -v "$SRC:/src:ro" -v "$BUILT:/out" \
  --mount type=volume,dst=/build,volume-nocopy \
  "$DEBIAN_BUILD_IMAGE" /src/in-container.sh "$KV"
check_image_pair "$BUILT" rootfs.cpio.gz
mv -f "$BUILT"/{Image,rootfs.cpio.gz,SHA256SUMS} "$OUT/"
check_image_pair "$OUT" rootfs.cpio.gz
cat "$OUT/SHA256SUMS"
