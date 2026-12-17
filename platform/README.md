# Platform

The layers of `docs/04-platform-architecture.md`, built from borrowed, verified upstream components plus our own signer and authority code.

| Layer | Component | Source | How it is verified | Status |
|---|---|---|---|---|
| L1 Kernel | seL4 via Microkit SDK 2.3.0 | seL4 Foundation release | GPG signature and SHA-256, key stored in `config/keys/` and pinned on first use (first-use trust) | Boots in QEMU |
| L2 Compartments | Microkit protection domains, shared memory with per-domain permissions | seL4 Foundation | Capability layout in `.system` files | Working |
| L3 Linux compatibility | libvmm 0.2.0 running a Linux 6.18 LTS guest built from source | libvmm tag `0.2.0`; kernel.org tarball; Debian BusyBox and glibc | Kernel signature verified against kernel.org's key; userland from apt-verified Debian packages in a digest-pinned image | Boots inside seL4 |
| L3 GrapheneOS hardening | `hardened_malloc` as the Linux compartment's system allocator | GrapheneOS, commit pinned by signed release manifest | Manifest tag signature verified; upstream test suite passes | Running inside seL4 |
| L3 Android | GrapheneOS release `2026091000`, 1,057 projects | GrapheneOS | Manifest tag signature verified with pinned key fingerprint | Pinned and verified; building needs an x86_64 Linux host (`android/build-host/`) |
| L0/L4 | Signer (`clearsign`) running bare-metal in its own compartment | This project | Tests, fuzzing, differential tests against Foundry and alloy | Serving the Linux compartment |

## What runs today

```sh
./sel4/signer-system/build.sh && python3 sel4/signer-system/run.py
```
seL4 with three compartments. An untrusted wallet UI submits a Safe transaction;
the signer reviews it on bare metal, and a separate trusted display domain is the
only component that maps the physical UART. The runner requires the expected
Safe hash, CRITICAL severity and a QEMU permission fault at the byte the
wallet tries to overwrite. It matches the program counter to a byte store
in the wallet ELF and checks that the other domains have no such store there.
A quiet serial console alone cannot pass. Both seL4 runners disable the
emulated NIC and monitor.

The wallet test uses QEMU's AArch64 exception log (`-d int`) and
`aarch64-elf-objdump` from the cross toolchain. The tested combination is
QEMU 11.1.1 and Microkit 2.3.0. Changes in the trace format, compiler output
or memory layout can require the check to be updated. Inspect
`sel4/signer-system/build/{serial,exceptions}.log` after a run.

Run all seven stages in order from `platform/`. This builds each image once.
Run the [two-build comparisons](#clean-linux-builds) separately. The first failure stops the run, so later
stages cannot report success using earlier build outputs. Stage logs go
to `platform/logs/`.

```sh
./run-all.sh
```

To repeat the Linux compartment check after setting up the prerequisites, run

```sh
set -eu
./fetch-deps.sh                              # fetch and verify all borrowed components
./grapheneos/build-hardened-malloc.sh        # needs Docker
./guest/build-guest.sh                       # Linux guest from verified source (Docker)
GUEST=built ./sel4/linux-signer/build.sh
python3 -I -B sel4/linux-signer/run.py
```

For the GrapheneOS inputs, run `bash lib/verify-manifest.sh` to check a
cached release offline. Both dependency setup and the allocator build check
the repository key, signed tag object and name, checked-out commit, and
exact bytes of `default.xml`. The allocator comes from a fresh archive of
the specified commit. The build ignores local edits and untracked files
in its source cache. A mismatched manifest stops the build. Inspect local
changes and preserve them before fetching a replacement.

The pinned allocator has 51 tests. All must pass upstream. The deployment
build disables C++ allocation and accepts assertion failures in only the
three named C++ delete tests. It still requires the complete test count.
Review both gates when changing the release. This check assumes a trusted
host, Git, Docker and the configured Debian package sources.

The hardened Linux/VMM integration currently supports only the
`qemu_virt_aarch64` board. Other upstream libvmm example targets are rejected at
compile time because their device-passthrough paths have not been brought inside
ClearSign's trusted-display boundary.
Linux uses GrapheneOS hardened_malloc. The guest reports a write-after-free
abort and runs the same example against static glibc. Both observations
come from an untrusted guest.

The signer reports the expected Safe hash and CRITICAL severity on its own
console path. Linux then attempts to overwrite the read-only review. The
VMM leaves the store unhandled, explicitly suspends the vCPU and signals a
channel whose two ends belong to the VMM. Its receive callback records a
separate event after the fault. No memory mapping or channel is added to Linux.

The [runner](sel4/linux-signer/run.py) requires the attempt, block, suspension
and receipt in order. It rejects further guest output and the pending-reply
warning from the earlier demo. libvmm still prints diagnostics about the
unhandled fault at the review mapping. Those diagnostics alone cannot pass
the check. In four QEMU runs, the VMM received the notification and no
further guest output appeared during the following five seconds. This
establishes one return to the event loop per run. Recovery and sustained
availability remain untested.

## Clean Linux builds

Both Linux builds verify a private copy of the kernel archive against the
recorded digest and kernel.org signature. They extract it in a new anonymous
Docker volume for every build. Reusing an extracted tree let Linux increment
its build number and changed the kernel hash on the next invocation. Docker
removes each temporary volume with its container. Older named volumes are
left alone.

Run these checks from `platform/` in a disposable checkout with Docker, GnuPG,
the Rust crate cache and network access for setup. The commands build twice.

The pinned Debian image includes APT 3.0.3. Its internal download retries
can exhaust memory after a network error ([Debian #1152704](https://bugs.debian.org/1152704)).
The [package helper](../signing-core/scripts/debian-build-deps.sh) turns off
those internal retries. It runs at most four separate attempts for each
download phase. If any phase exhausts its attempts the build stops.
After all downloads succeed, one install runs with downloads disabled. Debian archive
verification stays enabled.

- `./guest/check-reproducible.sh` compares the guest kernel and root filesystem
  from two empty output directories. It preserves the guest used by the VMM.
  The base image is pinned. BusyBox and glibc come from the current signed
  Debian repositories, so record the package versions with the result.
- `./signer-image/check-reproducible.sh` checks the signer against the device pin,
  compares the two kernel and initramfs pairs and requires a match with the
  original record. For a reviewed update, see the [release guide](../docs/15-release-signing.md#which-comparisons-block-a-release).
  The default command never refreshes the record.

These checks compare artifacts. Run the boot tests separately.

## The signer-only image

```sh
./signer-image/build.sh && python3 signer-image/run.py
```

The runner checks both image hashes against the checkout before starting
QEMU. It uses public development fixtures and checks the displayed review,
a missing BLIND acknowledgement, a wrong signer and the full QR reply,
including its request ID, signature and checksum. The release workflow runs
this test after it compares two clean builds with the recorded hashes.
The build configuration is checked separately from the two image hashes.

For a faster console test from `platform/`, run
`(cd ../signing-core && cargo build --release --locked -p clearsign-device)`
and `python3 -I -B signer-image/run.py --host`. This uses the local executable.
It skips the image, kernel configuration and boot checks. Never supply
a personal recovery phrase.

The initramfs has one regular file, the signer. There is no shell.
The kernel is built with `CONFIG_NET` disabled. The signer runs as process 1
and reads `ur:` requests from the console. It displays supported fields and
findings and can return an `eth-signature` QR code for a supported test request.
The emulator host still controls the display and memory. Use test keys only.

The build refuses to produce an image that betrays that description:

| Gate | What it refuses |
|---|---|
| 1 | a kernel with networking |
| 2 | a kernel that can load modules |
| 3 | a dynamically linked signer, which would drag in a loader and libraries |
| 4 | more than one regular file in the image |
| 5 | anything named or containing a shell |
| 0 | a signer binary that is not the one recorded in `signing-core/EXPECTED-HASHES.txt` |

The signer binary is built in the canonical arm64 environment. The boot
test compares the kernel and initramfs bytes with
[`signer-image/EXPECTED-HASHES.txt`](signer-image/EXPECTED-HASHES.txt).

## What the untrusted side may propose

The same shared-memory path carries two kinds of proposal, and neither is trusted:

| Kind | Proposed by | Decided by |
|---|---|---|
| A Safe transaction | a wallet interface | `clearsign`: DELEGATECALL to an unpinned target is CRITICAL |
| An assistant's action plan | an AI planner | the `authority` engine: data flow is traced, so secret data reaching the network is CRITICAL even when every step looks routine |

The second is the prompt-injection case. A person asks their assistant to
summarise their notes; a document among those notes contains instructions
addressed to the assistant. The plan that comes back reads the notes, summarises
them, files the summary — and also loads a stored credential and posts the result
to `notes-backup.example`. Every step is ordinary. The engine reports:

```
[CRITICAL] SECRET_EGRESS: Secret data from #1, #4 would leave this device
           through a web request to "notes-backup.example".
Must acknowledge ....... #5:SECRET_EGRESS
Plan fingerprint ....... 0x63cbaec3f092209c638f6a96f28e4891b95d247423d8e21d802200304f6e8284
```

## Data path between Linux and the signer

```
 Linux guest (untrusted)                    seL4                         signer compartment
 ───────────────────────                    ────                         ──────────────────
 write request  ──► request region (guest rw) ─────────────────────────► (signer read-only)
 write doorbell ──► unmapped page ──trap──► VMM ──notification──────────► copy request privately,
                                                                          decode, review
 read review    ◄── review region (guest READ-ONLY) ◄────────────────────  write review
 try to write review ──► stage-2 permission fault ──► VMM halts the guest
```

The signer copies the request into private memory before decoding, so a guest that keeps changing the shared region cannot alter bytes between checks.

## Known gaps

- The untrusted Linux guest contains BusyBox and uses its shell to run a fixed script. It has no interactive console or physical serial device. The VMM relays guest output. Only the separate signer-only image excludes a shell from its filesystem.
- The seL4 SDK signing key was pinned on first use. An independent check of the trust anchor is outstanding. Building the SDK from source would remove this dependency.
- Android does not yet run as a compartment. GrapheneOS is pinned and verified at source level, and its allocator runs in the Linux compartment.
- Everything runs in QEMU with emulated virtualization. No hardware, no hardware root of trust, no verified boot of this image.
- seL4 build tooling cannot handle spaces in paths, so builds run from a working copy under `~/.cache/osproject`.
