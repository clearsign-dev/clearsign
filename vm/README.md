# Review a public Safe example in Alpine

This is a development check for an Apple Silicon Mac. The guest has a root shell.
Its host controls the keyboard, memory and display. Never enter keys, recovery
phrases or private transactions.

Two stages check different parts of the example.

- [fetch-alpine.sh](fetch-alpine.sh) checks the ARM64 Alpine virt ISO against
  the pinned SHA-256, the upstream checksum and a detached signature from
  the pinned release key. A failed check leaves the cached ISO in place.
- [dev_signer_demo.py](dev_signer_demo.py) rechecks the file at boot, starts
  QEMU with no NIC, mounts a read-only copy of the ARM64 CLI, runs a synthetic
  Safe review and powers off. The public log goes to `vm/run/serial.log`.

## Host checks

The Alpine helper never signs. The [CLI tests](../signing-core/crates/clearsign-cli/tests/cli.rs) cover refusal and the reference signature for this same Safe vector. The [signer console](../platform/signer-image/run.py) has a separate public QR fixture.

```sh
(cd signing-core && cargo build --locked --release -p clearsign-cli) &&
python3 -I -B -S vm/test_dev_signer_demo.py
```

The host test feeds real CLI output through simulated serial replies. The guest check requires only loopback, ARM64, a successful mount, review exit 3, the complete pinned display and a clean shutdown. Only CRLF is normalized to LF. If the display changes, inspect the entire review against the public fixture before updating its SHA-256. A host pass provides no evidence of a guest boot.

## Optional guest run

```sh
# Homebrew on Apple Silicon. Run from the repository root.
(
set -eu
brew install qemu gnupg
./vm/fetch-alpine.sh

# build the static ARM64 Linux binary
cd signing-core
rustup target add aarch64-unknown-linux-musl
CARGO_TARGET_AARCH64_UNKNOWN_LINUX_MUSL_LINKER=rust-lld \
  cargo build -p clearsign-cli --release --locked --target aarch64-unknown-linux-musl
cd ..

# boot, run, power off
python3 -I -B -S vm/dev_signer_demo.py
)
```

The driver exits 0 only after checking the guest transcript and shutdown.
It tests the CLI built at the path above. It does not compare that file
against a canonical hash. See [release verification](../docs/15-release-signing.md)
for the separate canonical build.

## What ran

On 17 December 2026 the public review passed on Apple Silicon with QEMU 11.1.1
and Alpine 3.24.1. The firmware path used here is
`/opt/homebrew/share/qemu/edk2-aarch64-code.fd`. The synthetic call triggers
a critical finding, so the CLI must exit with 3. The driver checks that status
directly. The old pipeline reported the exit code of `tail`, which could
succeed when the command before it failed. Disregard the old signing result.

The [signer-only image](../platform/signer-image/) and the
[seL4 experiments](../platform/) are separate builds. Neither runs in this demo.
