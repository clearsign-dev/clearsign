# config

[pins.env](pins.env) identifies the platform releases, selected signing keys,
source hashes and Debian base image. The image digest covers the starting
filesystem. Package indexes, Debian package updates and rustup setup still
need the network. The canonical Cargo build itself uses a frozen cache offline.

Other build inputs live with their tools.

| File | Configures |
|---|---|
| `signing-core/rust-toolchain.toml` | Rust compiler version, pinned for reproducible builds |
| `signing-core/Cargo.toml`, `Cargo.lock` | Rust workspace and exact dependency versions |
| `platform/sel4/*/…system` | seL4 compartment layout: every memory region, permission and channel |
| `.gitignore` | Keeps downloaded upstream code and build output out of version control |

## Trust levels

Each pin in `pins.env` states how far it was verified:

- **pinned-independent**: the signing key was confirmed through a second, independent channel.
- **pinned-tofu**: the key was pinned the first time it was seen. A change later is detected, but the first download was not independently confirmed.
- **hash-only** means the project checks the file’s SHA-256 without verifying a signature.

Current weakest links: the seL4 SDK signing key and the GrapheneOS signing key (both pinned-tofu), and trust in Debian's archive signing for the build container's packages. The full platform sequence builds its own Linux guest.

## Changing a pin

1. Download the new version and verify it as strongly as possible.
2. Update the value and its dated note in `pins.env`.
3. Use the check that consumes the updated pin. Run [the platform sequence](../platform/README.md)
   after a platform change. It builds each image once and selects `GUEST=built`.
   It does not exercise the Alpine development machine.
4. For Alpine, run [the ISO fetch and guest review](../vm/README.md).
   For Linux changes run `platform/guest/check-reproducible.sh` to compare
   two fresh guest builds. The [release checks](../docs/15-release-signing.md#which-comparisons-block-a-release)
   compare two canonical builds and two signer images with their original
   records. Preserve those records when verifying.

## keys/

Public signing keys stored in the repository, so verification never depends on a keyserver being reachable. Scripts still check each stored key's fingerprint against `pins.env`.

| File | Verifies |
|---|---|
| `microkit-release-FE91…FDCA.asc` | seL4 Microkit SDK releases |
| `alpine-ncopa-0482…495A.asc` | Alpine Linux images |
| `grapheneos_allowed_signers` | GrapheneOS release tags (SSH signatures) |
| `kernel-gregkh-647F…693E.asc` | Linux stable and long-term kernel tarballs from kernel.org |

The GrapheneOS tag object and its signing key are separate pins. Check the
new release and the upstream key record independently before updating either.
The selected key is scoped to this release. The local build never expands
trust to other keys in the current upstream list. See the
[Android build notes](../platform/android/build-host/README.md).
