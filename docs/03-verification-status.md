# 03 — Verification status

**Recorded checks, their scope and remaining limitations.** Updated 17 Dec 2026.
The rows below include historical runs and counts, not a fresh certification of
the current release. See the generated [support matrix](10-what-is-supported.md)
and CI for current workspace results. Reproduction requirements vary by check.

## Summary

| Area | Evidence | Status |
|---|---|---|
| Decoder correctness | [Invariant tests](../signing-core/crates/clearsign/tests/invariants.rs) exercise the decoder alongside [reference vectors](../signing-core/crates/clearsign/tests/vectors.rs) generated with Foundry `cast`. | See the [workspace checks](#how-to-reproduce) below. |
| How many times this has been reviewed, and by what | **One external security review**, by a person, 17 Sep 2026: ten findings, all closed. Since then, five **AI-assisted review passes** through 26 Oct 2026 found further parser, acknowledgement, release-pipeline, display-trust and resource-boundary defects. The latest standard pass reported seven findings: two high, two medium and three low. A separate post-fix pass found three residual paths in exact-tag validation, undecoded-call signing authority and an inherited x86 console passthrough; the 26 Oct change closes them. These passes are not a substitute for an independent human security review and are not a professional attestation. **The second human review remains unmet**, and nine of the first review's ten fixes — plus everything found since — are still unread by a human outside this project | One human review; the second is a v1 exit criterion and is still open |
| What is supported | The [generated matrix](10-what-is-supported.md) lists 2,089 MultiSend address and chain pairs across 561 chain IDs. Only a subset has fixtures. The counts do not establish end-to-end support for those networks. | Local release-profile workspace run on 17 Dec 2026 — 343 passed, one ignored sample printer. |
| Safe MultiSend batches | The [two-call fixture](../signing-core/crates/clearsign/tests/multisend.rs) shows both calls and reaches BLIND. An inner delegatecall remains CRITICAL. The tests also cover unpinned addresses, wrong chains and truncated batches. | The [decoder](../signing-core/crates/clearsign/src/multisend.rs) displays up to 32 calls and parses up to 1,024 to detect delegatecalls beyond the display limit. |
| The batch tests can actually fail | Three bugs planted deliberately: decode any delegatecall target, ignore each element's operation byte, ignore the chain ID. Each was caught by a different test, then reverted | Demonstrated |
| Agreement with a second implementation | Property tests against alloy: EIP-1559, legacy, Safe EIP-712 hashes, ERC-20 and `execTransaction` calldata | 6 properties × 3,000 random cases, passing |
| Never more permissive than a strict decoder | Mutated `execTransaction` calldata: whenever `clearsign` accepts it, alloy's validating decoder must accept and re-encode it identically | Passing |
| The differential tests can actually fail | Two bugs planted deliberately: fields swapped in the Safe hash, trailing bytes tolerated. Both caught with minimal failing inputs, then reverted | Demonstrated |
| Real transactions from many chains (5 Oct 2026) | 10,493 transactions from blocks sampled on 31 chains (`bench/corpus/evm`). alloy rebuilt each unsigned payload, and it was used only if its on-chain signature recovers to the sender over it. clearsign then committed to that digest. Chain-specific system types and Kaia's native format, which cannot be proven this way, were excluded and counted | **9,998 of 9,998 exact.** All accepted; 98.0% were before EIP-2930, EIP-4844 and EIP-7702 support |
| Safe records (5 Oct 2026) | 227 addresses across 248 address and network pairs on 27 networks. Recoverable confirmations selected the signing domain for 8,693 records. For the other 2,158, the comparison with Safe’s service depends on the service hash used to select the domain. Alloy recomputed the digest under the same domain. | **10,851 of 10,851** matched both. 13,467 confirmations and 13,141 packed signatures matched supplied addresses. These counts can overlap. 4,252 other confirmations were excluded. Historical ownership was not checked. |
| Historical replay (5 Oct 2026) | 26 submitted payloads under 20 incident labels. Safe calls were matched to their logged hashes. For other calls, recovery had to match the recorded sender. KlaySwap could not be reviewed. The [report](11-benchmarks.md#3-real-attacks-replayed) distinguishes specific findings, general stops and misses. | **25 reviewed.** 11 specific findings, eight general stops, six without findings. Within the 16 signer-deception payloads, nine of 13 labels had a specific finding, counting the strongest result per label. This is a selected sample, with no measure of losses prevented. |
| Real typed-data signatures (5 Oct 2026) | 258 permits submitted on Ethereum (`bench/corpus/permits`): ERC-2612 on USDC and Permit2 single and batch. Typed data rebuilt from the calldata (ERC-2612's nonce found by search) and hashed by clearsign | **258 of 258** signatures recover to their owner over clearsign's EIP-712 hash |
| EIP-712 against alloy (5 Oct 2026) | 5,000 random documents — nested structs, dynamic and fixed arrays, every atomic type — hashed by clearsign and by alloy-dyn-abi. Also the example in EIP-712 itself, Permit2's deployed mainnet domain separator, and Bybit's Safe transaction expressed as typed data, which must equal its Safe hash | Passing. Two bugs planted (dependent types dropped from the type hash; negative integers not sign-extended) were each caught at once |
| The new transaction types and calls against alloy (5 Oct 2026) | EIP-2930, EIP-4844 and EIP-7702 transactions; administration, permission and multicall calldata; never more permissive than alloy on mutated carrying calls | 7 properties × 2,000 random cases, passing |
| Mutation testing (5 Oct 2026) | `cargo mutants` with every test in the workspace. Against the v0.1.2 decoder: 223 mutants caught, 42 missed, 55 unviable and 12 timed out (84.2% of those that compiled and ran). Against the decoder as extended in this round, after tests for every survivor a test can kill: 718 mutants, 617 caught, 12 missed, 87 unviable, 2 timed out (98.1%). The JSON readers (`clearsign-safe-json`), run for the first time: 63 mutants, 43 caught, 5 missed, 15 unviable (89.6%). Every remaining survivor is equivalent — no input distinguishes it from the original — and is listed with the reason in `crates/clearsign/tests/mutation_gaps.rs` or `crates/clearsign-safe-json/tests/strict_input.rs` | The survivors that a test could kill all have one. Among the gaps found: nothing tested that a listing of several Safe transactions is refused rather than read as its first, and limits on arrays, nesting, blob hashes and authorizations had never been tested at their exact boundary |
| Robustness | Coverage-guided fuzzing with `cargo-fuzz`, with security properties asserted on every input: digest equals keccak of input, deterministic rendering, delegatecall never decoded, BLIND or CRITICAL always yields DO NOT SIGN | About 92 million executions, zero failures; a further 47.5 million on the batch decoder, asserting that an accepted batch accounts for every byte of its argument, and 103.8 million on the QR reader, asserting that anything it reports as a complete message really was reassembled and checked. **5 Oct 2026, 45 minutes per target on the code this round added or changed:** `tx_bytes` 104.3 million, `typed_data` 71.7 million, `calldata` 22.8 million, `safe_tx` 16.8 million — 215.6 million executions, zero failures. **Again on the final code, after five fixes from a review:** 74.0 million more in 8 minutes per target, and 20.7 million on `typed_data` with inputs up to 256 KiB — zero failures |
| QR regression (17 Dec 2026) | A later [CI run](https://github.com/clearsign-dev/clearsign/actions/runs/50022154199/job/154198078435) failed the nonempty message assertion in `ur_decode`. Single-part parsing now rejects an empty payload and checks the encoded size before allocation. | [Two regression tests](../signing-core/crates/clearsign-qr/tests/single_part.rs) failed before the change and passed afterward. Earlier fuzzing totals describe those runs only. |
| Key handling | All 24 official BIP-39 English vectors. Addresses, signatures, dice-roll phrases and a signed EIP-1559 transaction compared with `cast` | 14 tests passing |
| Approval binding | Tests that signing is refused without acknowledgements, with extra or duplicate acknowledgements, and for display-only reviews | Passing |
| QR transport against the specifications | Bytewords, CRC-32, Xoshiro256**, the Walker-Vose sampler, the degree chooser, the Fisher-Yates shuffle, fragment lengths, message partitioning and part CBOR, each checked against the test vectors published in BCR-2020-012 and BCR-2024-001. A message is reassembled from the spec's own 20 published parts with two plain fragments withheld, so the fountain mixing is exercised | 14 tests passing |
| QR transport against another implementation | Requests produced by Keystone's `@keystonehq/bc-ur-registry-eth` 0.22.1 (the library MetaMask's air-gapped flow uses) are read single-part, animated, and animated with frames missed and out of order. The `eth-signature` reply this signer emits is decoded back by that same library, and the signature equals `cast wallet sign --no-hash` | 6 tests passing |
| The QR tests can actually fail | Three bugs planted: skip the Bytewords CRC-32, accept parts from a different message, ignore the address the request names. The second and third were caught; the first was **not**, which exposed a test that was passing for the wrong reason. The test was rewritten to corrupt a payload byte into a different valid word, and then it caught the bug | Demonstrated, including one test fixed because of it |
| What a wallet claims about a request | The chain ID it states is compared with the one in the signed bytes; the wallet it names, by BIP-32 master fingerprint, is compared with this one; the address it expects is compared with the key the path derives. Disagreements refuse. A claim the wallet omits is reported rather than passed over, because a check nobody can fail is not a check. The fingerprint of the test phrase was verified against BIP-32 in plain Python, independently of the crate | 6 tests passing |
| Command-line tool | Tests of the built binary: dev guard, refusals, signature equal to `cast` | 10 tests passing |
| Static checks in the decoder and key crates | Crate attributes forbid unsafe Rust. [Decoder lints](../signing-core/crates/clearsign/Cargo.toml) and [key lints](../signing-core/crates/clearsign-keys/Cargo.toml) deny indexing, `unwrap`, `expect`, explicit panic and arithmetic side effects. | Clippy passed. This does not establish that every execution is panic-free or cover all dependencies and native bridges. |
| Portability | Decoder and key crates build for `aarch64-unknown-none` and `thumbv7em-none-eabihf`, with no operating system | Demonstrated |
| Alpine development VM | The [review demo](../vm/README.md) rechecks the pinned ISO and runs a synthetic Safe review on ARM64. It requires loopback alone, exit 3, the expected full display and a clean shutdown. | Observed on Apple Silicon with QEMU 11.1.1 and Alpine 3.24.1 on 17 Dec 2026. It has a root shell and performs no signing. The old signing pipeline reported the final pipeline command’s status and provided no reliable signing result. |
| Authority engine | Tests for information-flow tracing, mislabelled steps, escape-sequence injection, transaction steps reviewed by `clearsign`, exact approval, tampering after approval and fail-closed execution; 20,000 random plans | 19 tests passing; one diagnostic sample ignored by default |
| Plan wire format | A plan proposed by an untrusted planner is decoded on the deciding side. 11 tests: round trip for every action, refusal of trailing bytes, every truncation, an unknown action tag, a four-gigabyte declared length, more steps than the engine accepts, and text that is not UTF-8. One test flips every bit of a real plan and requires each mutation to be refused or to change the fingerprint | 11 tests passing |
| Agent adapter | An agent's tool-call proposal becomes a typed plan or is refused. Tests cover unknown tools, nonsense arguments, undeclared dependencies, size limits before JSON parsing, path traversal, fingerprint binding, local sensitivity policy and refusal to read secret files | 13 tests passing |
| The planner cannot classify its own data | The example proposal claims the notes are `"sensitivity": "public"`. The adapter ignores the claim and classifies by local policy: the notes come out PERSONAL and `/home/user/.config/keys/...` comes out SECRET, which is what makes the egress finding fire | Test: `the_planner_does_not_get_to_say_how_sensitive_data_is` |
| Prompt injection blocked across compartments | The Linux compartment writes an assistant's plan into shared memory; the signer compartment decodes it, traces the flow and answers CRITICAL `SECRET_EGRESS`. The verdict is read from a line only the signer can write | Demonstrated (`platform/sel4/linux-signer/run.py`) |
| Console in the Linux/seL4 exercise | The guest has no assigned serial device or interactive receive path. Its writes trap to the VMM, which prefixes output with `GUEST\|` and filters control characters. The harness accepts review text and the hash only from `SIGNER\|REVIEW\|` lines. It checks the VMM fault record separately. | Tested in emulation. Trust in the host, VMM and harness remains necessary. This does not establish a trusted screen on a physical device. |
| Plan decoding robustness | `plan_wire` fuzz target with the canonical-encoding property asserted, seeded with valid plans so the fuzzer starts inside the format: coverage rose from 34 to 1,386 edges once seeded | About 56 million executions, zero failures |
| The plan tests can actually fail | Two bugs planted: ignore the step-count limit, and accept a non-canonical encoding. The first was caught. The second was **not** — and 30 million further fuzzing runs with that check disabled found no input where it would fire, because the format's fixed-width integers and length prefixes already make each plan's encoding unique. The check stays as a guard for future fields, and is documented as defensive rather than as something the tests cover | Demonstrated, with one honest gap named |
| Authority engine robustness | `cargo-fuzz` target building arbitrary plans; asserts deterministic review, no raw escape characters, exact acknowledgements accepted, approved plans run fully, and a changed plan is refused | About 6.5 million executions, zero failures |
| Image build gates can actually fail | Two violations planted in the image build: a shell copied into the root filesystem, and networking re-enabled in the kernel config. Gate 4 caught the first ("the image contains more than the signer: ./bin_sh"), gate 1 the second ("the kernel still has networking"). Both reverted | Demonstrated |
| Signer image hashes | [Release rehearsal](https://github.com/clearsign-dev/clearsign/actions/runs/50148280020/job/154643665999) rebuilt the signer-only image twice and booted it. The kernel `2aa6a4b8…`, initramfs `11ab2aa1…` and embedded device `ac73c5f9…` refer to the [current record](../platform/signer-image/EXPECTED-HASHES.txt). | Historical initramfs `ffc5f31c…` belongs to an older build. A change of the embedded signer changes the image. |
| Signer-only image | The build checks kernel options, linkage and filesystem contents. After checking both image hashes, the QEMU test checks the expected signer and digest, a missing BLIND acknowledgement, the wrong key and the complete QR signature response using public test data. | Demonstrated in emulation (`platform/signer-image/run.py`) |
| Shared-memory ordering and TOCTOU | Both compartments now fence on entry and before publishing a review, read shared regions through `volatile` pointers, and copy the request into private memory before decoding. Found by an adversarial pass, not by a failing test: on QEMU the missing barriers are invisible, and the wallet-UI demo had been decoding shared memory in place | Fixed 17 Sep 2026; both compartment runs still pass |
| Arena exhaustion | The bare-metal signer serves requests from a 4 MiB bump arena whose `dealloc` is a no-op, so a request costs the *sum* of its allocations. Measured on 26 Oct for the densest requests a guest can send: maximal malformed transaction 196,512 bytes, maximal plan 1,495,254 bytes, maximal MultiSend 201,287 bytes, maximal multicall 1,838,334 bytes. A budget test fails at half the arena, so a regression is caught here rather than by a protection domain that stops answering | 4 tests passing (`crates/clearsign-ffi/tests/arena_budget.rs`) |
| Hostile QR streams | The fountain decoder held mixed parts without limit; a stream of crafted codes could have reached tens of megabytes. Now bounded by the message's fragment count. The first version of the regression test passed against the unbounded code — it was building invalid parts — and was rewritten until it failed against it | 1 test passing, verified against the unfixed code |
| seL4 compartments | Microkit 2.3.0 in QEMU. Only the display maps the UART. The test checks the Safe hash, CRITICAL severity and a QEMU write-permission fault at the wallet’s store to the review byte. | Demonstrated in emulation (`platform/sel4/signer-system/run.py`) |
| Linux inside seL4 | The signer reports the expected Safe hash and CRITICAL severity. The VMM blocks the write to the review mapping and explicitly suspends the guest vCPU. A VMM-only notification checks that its event loop resumes. | [QEMU exercise](../platform/sel4/linux-signer/run.py). The earlier debug kernel reported a pending reply after the fault. The runner now rejects that diagnostic and any later guest output. Recovery is untested. |
| Linux guest inputs | The [builder](../platform/guest/build-guest.sh) checks Linux 6.18.52 against the pinned tarball hash and kernel.org signing key. The 17 Dec builds used BusyBox `1:1.37.0-6+b9` and glibc `2.41-12+deb13u6`. | Versions can change with the signed Debian repositories. The [prebuilt hashes](../config/pins.env) cover separate downloads. |
| Guest kernel and root filesystem | A shared extraction directory previously let the kernel build number change between runs. On 17 Dec the [guest checker](../platform/guest/check-reproducible.sh) built from verified source in two empty volumes and compared both outputs. | Same host, two clean builds. Both yielded kernel `d30fb888…f18f` and root filesystem `fa1dad87…1f16`. These observations are separate from the signer image pins. |
| Platform dependencies | `platform/fetch-deps.sh` checks the configured source pins. The [pin register](../config/README.md) distinguishes key provenance and hash-only checks. The toolchain, local build host and Debian package sources remain trusted. | Scoped checks |
| Platform run | [run-all.sh](../platform/run-all.sh) checks dependencies, Rust tests and lints, allocator builds and tests, guest construction, the two seL4 systems and the signer-only boot. | Seven stages with one build per image. A failure stops the run. Use the two-build checks below for reproducibility. |
| GrapheneOS manifest | Release `2026091000` has a signed tag and 1,057 project revisions pinned to commit hashes. The build checks the exact tag, key, checkout and manifest bytes before selecting the allocator. | Verified manifest only |
| GrapheneOS hardened_malloc | The [builder](../platform/grapheneos/build-hardened-malloc.sh) extracts the tracked files at the manifest-pinned commit. [Both configurations](../platform/grapheneos/check-deployment-tests.py) must run all 51 tests. Upstream must pass all of them. Deployment disables C++ allocation and permits failures only in three named C++ delete tests. | In an earlier [guest demo](../platform/grapheneos/demo/write_after_free.c), hardened_malloc detected a write after free when it reused the memory and aborted. The static glibc control continued. |
| Canonical signer binaries | [Candidate run](https://github.com/clearsign-dev/clearsign/actions/runs/50153283003) built the ARM64 Linux binaries twice in the pinned Debian image. The build varies paths, locale, time zone, umask, hostname and container. | The [current record](../signing-core/EXPECTED-HASHES.txt) identifies CLI `54b27aa1…` and device `ac73c5f9…` for `aarch64-unknown-linux-musl` only. It excludes images, installers and the browser module. |
| Safe payment comparison | [Generated variations and public records](18-payment-benchmark.md) exercise the WebAssembly reviewer. Successful comparisons preserve the contract behaviour warning. | Test data only. No independent assessment or customer outcome measured. |
| Reproducibility across compiler hosts | **Not achieved, and measured rather than assumed.** The same source and the same Rust 1.98.1, hosted on macOS instead of Linux, produces identical `.rodata`, `.data`, `.got`, `.gcc_except_table` and `.init_array`, and a different `.text` and `.comment`. rustc makes no cross-host determinism promise, so, as GrapheneOS, Tor Browser and Debian do, the project names one canonical environment instead of claiming more | Documented, with the evidence |
| Reproducible on a second machine | On 28 Sep 2026, run `36451047609` used ARM64 emulation and reproduced the maintainer’s hashes at the time. | [Branch verification](../.github/workflows/verify.yml) requires agreement between builds and reports stale CLI or device hashes. [Release candidates](../.github/workflows/release.yml) must also match the recorded bytes and pass the separate signer boot before publication. |

## Fuzzing run, 16 Sep 2026

Five minutes per target, run in parallel on Apple Silicon.

| Target | Executions | Coverage edges | Failures |
|---|---|---|---|
| `rlp_decode` | 58,879,305 | 159 | 0 |
| `tx_bytes` | 28,741,121 | 916 | 0 |
| `safe_tx` | 4,431,584 | 743 | 0 |
| `plan` (authority engine, 4 minutes) | 6,481,563 | 2,092 | 0 |

## What has NOT been verified

- **Independent re-review is outstanding.** The reported September human review
  predates the subsequent fixes. AI-assisted checks are not a replacement for
  independent human assessment. Do not use development signing tools with real funds.
- **Android is not running as a compartment.** The GrapheneOS checks cover the signed manifest and the allocator used in the Linux guest. Building Android needs an x86_64 Linux host.
- **No hardware.** Every result is from software on a general-purpose computer. Side channels, fault injection and physical attacks are untested.
- **The code added on 5 Oct 2026 has had no human review.** The administration, permission and carried-call decoders, the EIP-2930/4844/7702 parsers and the EIP-712 reviewer were written and tested with AI assistance.
- **Long fuzzing campaigns.** Forty-five minutes per target is more than a baseline and still not assurance.
- **The Safe versions checked live are v1.3.0, v1.4.1 and v1.5.0 (and their L2 variants), with v1.1.x on Ethereum.** v1.2.0 shares v1.1.x's domain, which was confirmed from its source, not from a live record. Safe v1.0.0 uses a different struct and is unsupported.
- **Typed data is reviewed, not signed,** and the window does not read it yet.
- **The `bip39` crate's internal word indices are not zeroised.**

## How to reproduce

Start each block at the repository root. Use only public test data.
The [host checks](../.github/workflows/verify.yml) use the pinned Rust toolchain
and Python 3. The `--host` run exercises the console without booting an image.

```sh
set -eu
cd signing-core
cargo test --workspace --release --locked
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo build --release --locked -p clearsign-device -p clearsign-cli
cd ..
python3 -I -B platform/signer-image/run.py --host
python3 -I -B -S vm/test_dev_signer_demo.py
```

From `signing-core`, `./scripts/reproducible-build.sh` compares two CLI builds
on one host. With nightly Rust and `cargo-fuzz` installed, run
`cargo +nightly fuzz run safe_tx -- -max_total_time=300` for a five-minute sample.

Use a clean disposable checkout and an isolated Docker host with Linux arm64
support for the canonical binaries and [signer image](../.github/workflows/release.yml).
Bootstrap needs network access for apt and rustup. Compilation uses cached crates.
The canonical and signer-only checks compare both builds to the full original
records by default. Stop on any difference. The guest check compares two fresh
outputs with one another. It has no committed output record. The signer image
builder replaces its local cache, so do not run competing builds against it.
Run the integration stages separately using the [platform prerequisites](../platform/README.md).

```sh
set -eu
(cd signing-core && cargo fetch --locked)
SKIP_HOST_BUILD=1 signing-core/scripts/reproducible-cross-check.sh
git diff --exit-code HEAD -- signing-core/EXPECTED-HASHES.txt
platform/guest/check-reproducible.sh
platform/signer-image/check-reproducible.sh
git diff --exit-code HEAD -- platform/signer-image/EXPECTED-HASHES.txt
python3 -I -B platform/signer-image/run.py
```

The [boot test](../platform/signer-image/run.py) checks the kernel and initramfs
hashes before launch. It checks networking and module settings separately in
`kernel.config` from the same build. The image hashes do not cover that file.
