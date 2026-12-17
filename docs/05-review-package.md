# 05 — Review package

Start with the [independent review request](19-independent-review.md) for the
frozen comparison and its exact commits. Use this page for the broader project.
Identify the commit and deployment in any report. The [verification record](03-verification-status.md)
separates measured results from open questions. The September review in
[section 6a](#6a-the-first-external-review) predates substantial changes.

## 1. What to check

The reviewer describes supported fields and recomputes a digest from the
proposal. A matching digest cannot establish who intended the payment,
which code will run or how balances will change. The desktop, mobile and web
reviewers cannot require another wallet to sign the same digest.

| ID | Scope | Question for the reviewer |
|---|---|---|
| C1 | Review and comparison | Do the visible fields, findings, digest and comparison all belong to the current inputs? Does editing either input invalidate an old result? |
| C2 | Experimental signing | Is a signing target present only on supported paths? Are all required acknowledgements bound to the correct finding and target? |
| C3 | Experimental plan approval | Does the approved fingerprint cover the exact plan the executor receives? |
| C4 | Plan policy | Does local classification override untrusted labels and trace sensitive inputs through dependent steps? |
| C5 | Parsers and renderers | Are memory, recursion, input and display limits enforced without losing warnings or presenting a partial review as complete? |
| C6 | Signer image | Do the pinned bytes, kernel configuration and boot transcript agree with the claimed absence of a shell, alternate executable and network stack? |

## 2. Trust boundaries

- **Proposal.** The wallet interface, transaction service, files and QR
  transport supply untrusted data. Treat origin labels, chain metadata and
  descriptions separately from fields actually bound by the digest.
- **Payment list.** Obtain the approved rows through an independent channel.
  If the same compromised service supplies both inputs it can make them agree.
  A row match leaves warnings in force. It cannot verify token behaviour.
- **Display.** The desktop and mobile apps rely on their host and installed
  software. The browser also relies on the delivered page and module. Running
  locally cannot repair a compromised display or a substituted build.
- **External signer.** Compare the entire digest, with the same signing
  scheme and domain, on an independent trusted display. If that comparison
  is unavailable, the link between review and signature is unverified.
- **Experiments.** The seL4 demo treats Linux as untrusted. The host,
  emulator, loader, VMM, reviewer and console path remain in scope for the
  isolation claim. Use test keys only. See the [threat model](01-threat-model.md).

## 3. Where to look first

Paths below are relative to the repository root.

| Surface | Focus | Code |
|---|---|---|
| Payment comparison | Independent list, row order, raw amounts, destination, refusal and residual findings | [Payment review](17-payment-review.md), [embedding contract](16-embedding.md) |
| EVM and Safe | RLP, ABI, Safe domain and operation, extra data, signing targets | `signing-core/crates/clearsign/src/{evm,safe,calls,abi,rlp,review}.rs` |
| MultiSend and nested calls | Deployment and chain checks, offsets, length and interpretation of carried calls | `signing-core/crates/clearsign/src/{multisend,calls,abi}.rs` |
| Typed data | Field declarations, recursion, integers and the distinction between hashing and understanding a request | `signing-core/crates/clearsign/src/typed.rs`, `signing-core/crates/clearsign-safe-json/src/typed_data.rs` |
| QR transport | Fragment bounds, message separation, CRC and request metadata | `signing-core/crates/clearsign-qr/src/` |
| Plan approval | Wire format, classification, dependency flow and policy | `signing-core/crates/authority/src/{wire,flow,policy}.rs` |
| Shared memory | Private copy before decoding, barriers and console ownership | `platform/sel4/*/signer.c` |
| Native interfaces | Pointer lifetimes, sizes, allocation and caller responsibilities | `signing-core/crates/{clearsign-ffi,clearsign-native}/src/lib.rs` |

## 4. Known limits

The isolation prototypes run under emulation. Hardware boot integrity, a
trusted physical display, key storage and resistance to physical attacks
remain untested. Check the provenance of the pinned SDK and manifest keys
independently. Upstream verification does not cover this integration.

MultiSend recognition uses published deployments and the available domain
information. It cannot check live bytecode. Path policy in `authority-agent`
works on the supplied path and does not resolve symlinks. Read the
[support matrix](10-what-is-supported.md) before interpreting any result.

## 5. Reproduce selected checks

Start at the repository root in a disposable checkout. The fuzz sample needs
nightly Rust and cargo-fuzz. The platform scripts require the
[documented build tools and dependencies](../platform/README.md).
Keep the two recorded hash files unchanged during a review.

```sh
set -eu
(cd signing-core && cargo test --workspace --release --locked)
(cd signing-core && cargo build --release --locked -p clearsign-cli)
(cd signing-core && cargo clippy --workspace --all-targets --locked -- -D warnings)
python3 -I -B -S -m unittest discover -s scripts -p 'test_*.py'
python3 -I -B -S vm/test_dev_signer_demo.py
ruby --disable-gems scripts/check-release-workflow.rb
(cd signing-core && cargo +nightly fuzz run rlp_decode -- -max_total_time=300)

# Integration runs each stage once.
platform/run-all.sh

# Separate comparisons build twice.
(cd signing-core && cargo fetch --locked)
SKIP_HOST_BUILD=1 signing-core/scripts/reproducible-cross-check.sh
platform/guest/check-reproducible.sh
platform/signer-image/check-reproducible.sh
git diff --exit-code HEAD -- signing-core/EXPECTED-HASHES.txt platform/signer-image/EXPECTED-HASHES.txt
python3 -I -B platform/signer-image/run.py
```

## 6. Earlier project checks

The project recorded the following findings on 17 September 2026.

| Finding | Where | Fix |
|---|---|---|
| Review published to shared memory without a release barrier: on a weakly ordered machine the reader could see the ready flag before the text | `platform/sel4/*/signer.c` | Acquire fence on entry, release fence before publishing |
| Shared memory read through non-`volatile` pointers | same | Both regions are now `volatile` |
| The wallet-UI demo decoded shared memory in place, so the untrusted domain could change bytes mid-review (TOCTOU) | `platform/sel4/signer-system/signer.c` | Private copy before decoding, as the other compartment already did |
| The QR decoder held mixed fountain parts without limit: a stream of crafted codes could reach tens of megabytes on a device with far less | `signing-core/crates/clearsign-qr/src/ur.rs` | Bounded by the fragment count; solving *n* unknowns never needs more than *n* equations. Regression test included |
| Process 1 could panic on arithmetic in QR rendering, which on the signer image is a kernel panic | `signing-core/crates/clearsign-device/src/main.rs` | Saturating arithmetic, and the no-panic lints now apply to that binary too |
| Unknown: how close a maximal request comes to exhausting the 4 MiB arena | `signing-core/crates/clearsign-ffi` | Measured: worst case 1.57 MB. A budget test now fails at half the arena |

Two earlier passes found: a public `signing_hash` field that let a caller display
one transaction and sign another; a `Lines` iterator holding stdin so the signer
hung forever at the phrase prompt; a build that was not reproducible because cpio
recorded mtimes; three test-suite gaps where a planted bug went uncaught.

## 6a. The first external review

The project reports that an external reviewer examined commit `877caa5e` on 17 Sep 2026 and returned ten
findings. All ten reproduced, and all ten are closed as of 18 Sep 2026, each with
a regression test that fails against the unfixed code. The work is in pull
requests 2, 3, 5 and 6.

| # | What it was | Now |
|---|---|---|
| 1 | A caller holding a `Review` could clear its findings and approve the same digest with nothing acknowledged | `findings` is private; a copy demands what the original demanded |
| 2 | The engine believed the planner about how sensitive its own data was | The wire's tag is discarded and replaced by local policy, on the compartment path as well as the adapter |
| 3 | `.` and empty path segments bypassed the secret prefixes | Paths are tidied before classification and the tidy form is written back into the plan; `..` is refused, not resolved |
| 4 | A wallet's `origin` reached the console unescaped | Every wallet-supplied string is escaped, and labelled as stated rather than signed |
| 5 | The operator read the review from a console the untrusted guest could write | The guest has no serial device; the VMM relays its output behind a prefix it cannot forge, and there is no input path at all |
| 6 | One acknowledgement code covered every finding sharing it | Each finding is numbered and acknowledged individually |
| 7 | A batch past the display limit hid an inner DELEGATECALL behind a length complaint | Judging and displaying are separate; a delegatecall among calls that cannot be shown is still named |
| 8 | Unbounded fragment and console reads on the device | A fragment may not exceed its own message; console lines are capped |
| 9 | Install, write and payment never ran the egress tracer | All three are egress |
| 10 | A v1.1.x Safe signature is not chain-bound, and the review printed a chain ID as though it were | The chain ID is marked as not part of the signature, and replayability is a CRITICAL finding |

The record above describes the September work. The follow-up review needs
to cover changed code and the integration paths added since that date.

## 7. How to report

Follow [SECURITY.md](../SECURITY.md) and use the
[private advisory form](https://github.com/clearsign-dev/clearsign/security/advisories/new).
Include the tested commit, deployment, expected and observed behaviour and a
minimal synthetic example. Keep private keys, recovery phrases and real
payment lists out of reports.
