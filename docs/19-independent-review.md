# Taldoko independent review request · 17 December 2026

The frozen revisions use the earlier name ClearSign. This review covers those
specific revisions. Later changes need a separate review.

**Independent human review pending.** Can callers distinguish a match, a
difference and a refusal without losing Safe digests or warnings? Also verify
the QR correction and build pins. Use public or synthetic fixtures offline,
without credentials, funds or signing.

The [September review](05-review-package.md#6a-the-first-external-review) covered
`877caa5e`. The project reports ten findings closed and [nine fixes awaiting
outside review](03-verification-status.md). CI, AI-assisted checks and benchmarks
cannot close that gap. This request covers only the changes below.

## Freeze the inputs

Compare the [target](https://github.com/clearsign-dev/taldoko/tree/409f90d0b57532261d801e8926664e46e20193a7)
with the commit before December's merges. The v0.1.7 downloads predate these APIs.

```sh
base=0b73438390532f473404cdca4a7a71fd02ff2214
target=409f90d0b57532261d801e8926664e46e20193a7
git rev-parse HEAD 'HEAD^{tree}'
git diff --no-renames --name-status "$base" "$target"
git diff 2916ae5f "$target" -- signing-core
git show "${target}:signing-core/EXPECTED-HASHES.txt"
```

Expect the target and tree `3dbb5998ce125a58f71768bf112e5a310d7ec9e7`.
The full diff has 16 additions and 22 modifications. The second diff isolates
the QR change, tests and pins. Exclude desktop, mobile, the separate website,
release operations and signer hardware.

The [helper](../scripts/review-packet/manifest.py) accompanies this brief outside
the target. It reads both commits locally, ignoring working files. Omit
`--check` and its digest to print JSON with changed paths and all 589 target
files, modes, blob IDs and SHA-256 hashes. Confirm the commit independently.

```sh
python3 -I -B scripts/review-packet/manifest.py --check 59a32dbc9b1245674b21aa84f12104d8a48d9cc91a2fca5701bb48ae9a3fb1c9
```

## Questions for the reviewer

1. **Two Safe records** · [compare_safe_json](../signing-core/crates/clearsign-api/src/compare.rs)
   and `cs_compare`. Recompute each digest independently. Version 0 requires a
   matching hash per record. Versions 1 and 3 select v1.1.x and v1.3.0+.
   Check that the diff shows chain changes even when legacy hashes match. Trace all
   signed fields including calldata, gas and refunds. Ignore service labels.
   Expect refusal for duplicate keys, ambiguous wrappers or conflicting claims.
   Identical CRITICAL inputs must retain both reviews and numbered acknowledgements.
2. **Ordered payouts** · [check_payments](../signing-core/crates/clearsign-api/src/payments.rs)
   and `cs_payments`. Source the plan independently. Verify the plan supplies a
   missing chain ID and a conflicting ID causes refusal. Check the modern domain,
   Safe, nonce, executor and zero value, gas and refunds. Expect one direct CALL
   or MultiSend DELEGATECALL with 1–32 zero-value CALLs. Require exact ERC-20
   `transfer` shapes. Compare nonzero token and recipient addresses and positive
   raw uint256 amounts by position, including duplicates, reorders and absent rows.
   Verify [MultiSend pins](../signing-core/crates/clearsign/src/multisend.rs)
   by **address and chain** against a recorded [Safe registry](https://github.com/safe-global/safe-deployments)
   revision. Listing cannot prove deployed code, behaviour or delivery.
3. **[WebAssembly boundary](../signing-core/crates/clearsign-wasm/src)** · Follow
   original UTF-8 bytes, 32 KiB plan and 1 MiB per-record limits, length prefixes
   and buffer frees. Check Rust/Wasm agreement. A refusal omits `changes`.
   An empty list means agreement. For differences verify every before/after
   value. Without a claimed `safeTxHash`, payment review leaves `hashConfirmed`
   false. Even a confirmed hash and `ok: true` confer no approval.
4. **[Single-part QR](../signing-core/crates/clearsign-qr/src/ur.rs)** · After
   the reported `ur_decode` failure, verify that `parse` bounds Bytewords at
   `2 × (65,536 + 4)` characters before decoding. Trace the [two regressions](../signing-core/crates/clearsign-qr/tests/single_part.rs)
   through `Decoder::receive`. Reject checksum-only and 65,537-byte payloads
   without changing type or progress. Accept 64 KiB on retry. The former empty
   transport result was already invalid as a signing request.

## Reproduce and record

Use a clean target, Rust 1.98.1, cached dependencies, the Wasm target and Node.
Record versions, exit codes and module SHA-256. Stop on any failure.

```sh
cd signing-core
cargo test --release --locked --offline -p clearsign-api --test compare --test payments
cargo test --release --locked --offline -p clearsign-qr --test single_part
cargo build --release --locked --offline -p clearsign-wasm --target wasm32-unknown-unknown
node scripts/benchmark-payments.mjs
node scripts/payment-coverage.mjs
```

* Expect 10 comparison, 7 payment and 2 QR tests within the [337-test target](https://github.com/clearsign-dev/taldoko/blob/409f90d0b57532261d801e8926664e46e20193a7/docs/10-what-is-supported.md).
  The separate [example](17-payment-review.md)
  matches four reconstructed rows but exits 2 with BLIND and `SELECTOR_IS_NOT_BEHAVIOUR`.
* Reconcile [17,564 cases](18-payment-benchmark.md) from one batch (8,756 changes,
  8,758 controls, 50 refusals). Of 10,851 self-comparisons across 27 chains,
  payment checks covered 1,773 records with 5,748 row edits and refused 9,078.
  Neither sample establishes intent or predicts real-world accuracy.
* **Use the [post-QR pins](../signing-core/EXPECTED-HASHES.txt)** for
  `aarch64-unknown-linux-musl` CLI `54b27aa1…` and device `ac73c5f9…`.
  The `7fa8af69…` and `907d6b01…` pair in the verification history predates the fix.
  Check root and workspace Rust pins, `signing-core/Cargo.lock` and the Debian
  digest in [pins.env](../config/pins.env). Compare both canonical builds against the
  **original full hashes**. The [script at the frozen target](https://github.com/clearsign-dev/taldoko/blob/409f90d0b57532261d801e8926664e46e20193a7/signing-core/scripts/reproducible-cross-check.sh)
  rewrites them, so work in a disposable copy. The [current script](../signing-core/scripts/reproducible-cross-check.sh)
  verifies by default. [Branch CI](../.github/workflows/verify.yml) checks
  repeatability and can pass with a notice about stale pins. The release
  workflow requires pin equality. These hashes cover neither Wasm nor installers.

## Return a dated assessment

Name reviewers, affiliations, conflicts, commit and paths read. Separate human
conclusions from test logs. Mark each item verified, disputed or unexamined,
with evidence and limits. For discrepancies give file and line, expected and
observed results, severity, impact, fixture, status and any fix commit and
retest. Report sensitive details privately under [SECURITY.md](../SECURITY.md).

## External review options for maintainers

* Start with [OSTIF's intake](https://ostif.org/get-an-audit/) for independent
  team selection and possible sponsor help. Clarify funding and report timing.
* For a paid Rust and wallet review, request a scoped quote including a fix
  retest from [Least Authority](https://leastauthority.com/security-consulting/).
  Its [Keystone report](https://leastauthority.com/wp-content/uploads/2025/03/Least-Authority-ZCG-Keystone-Hardware-Wallet-Final-Audit-Report.pdf)
  includes Rust UR handling.
* Consider [Sovereign Tech Resilience](https://www.sovereign.tech/programs/resilience)
  only with evidence of downstream reliance and limited maintenance capacity
  under its [infrastructure criteria](https://www.sovereign.tech/programs/resilience/criteria).
  Eligibility and funding remain unconfirmed.
