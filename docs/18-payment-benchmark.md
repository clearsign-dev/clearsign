# 18 — Safe payment benchmark

On 17 December 2026 the local WebAssembly payment API reported the exact
differences in **8,756 of 8,756 changed batches**. It reported zero differences
in all **8,758 matching controls** and refused all **50 unsupported inputs**.
All 17,514 successful comparisons retained **BLIND** and the required
`SELECTOR_IS_NOT_BEHAVIOUR` acknowledgement.

The [benchmark](../signing-core/scripts/benchmark-payments.mjs) uses the
[payment list](../signing-core/crates/clearsign-api/examples/payments.json)
and [Safe record](../signing-core/crates/clearsign-api/examples/safe-250.json)
from the [ENS MetaGov nonce 250 example](17-payment-review.md). The list was
reconstructed from the four ERC-20 calls. The generated cases exercise the
comparison on this one batch. They give no estimate of a real-world miss rate.
Even exact agreement leaves contract behaviour and payment delivery unverified.

## Reproduce locally

From the repository root, with Node.js and the local release build available, run

```sh
node signing-core/scripts/benchmark-payments.mjs
```

If the module is missing or stale, rebuild it first from the repository root.

```sh
(cd signing-core && cargo build --release --locked -p clearsign-wasm --target wasm32-unknown-unknown)
```

The script uses only Node built-ins. It loads
`signing-core/target/wasm32-unknown-unknown/release/clearsign_wasm.wasm`,
calls `cs_payments` through the public buffer interface and prints JSON to
stdout. It makes no network requests or file writes. A failed case prints
diagnostics to stderr, counts against the total and causes a nonzero exit.
Timings run only after every correctness case passes.

## What counted as a pass

The JavaScript encoder first had to reproduce the fixture's MultiSend calldata
byte for byte. The original files had to match with the claimed hash confirmed.
Removing `safeTxHash` alone had to preserve the computed hash and return
`hashConfirmed: false`. Every generated record omitted the claim so a stale
hash could never reject a mutation before comparison.

For each supported mutation the script compared the new calldata twice. It
first used the unchanged plan, then a plan matching the edited rows. It checked
the decoded rows, the full ordered list of field names and before/after values,
and the candidate's BLIND finding and acknowledgement number. Address case was
ignored. Amounts were exact decimal strings. A single-field change had to yield
exactly one entry such as `Payment 3 · recipient`. Insertions and removals had
to show the right side as `absent` for each field beyond the shorter list.

| Cases | Construction | Passed / run |
| --- | --- | ---: |
| Recipient | 4 rows × 40 hex positions × 15 other digits | 2,400 / 2,400 |
| Token | Same substitutions on each call target independently | 2,400 / 2,400 |
| Amount | 960 single-digit replacements in each 64-digit ABI word plus 20 other values per row | 3,920 / 3,920 |
| Reordered | Every permutation except the original order | 23 / 23 |
| Added | Insert a new payment at all five positions or append a copy of any original row | 9 / 9 |
| Missing | Remove each original row in turn | 4 / 4 |
| Matched | One matching plan per generated batch | 8,756 / 8,756 |
| Fixture | With and without the claimed hash | 2 / 2 |
| Unsupported inner call | Zero token, recipient or amount, DELEGATECALL, nonzero value, approval selector or trailing byte in each row | 28 / 28 |
| Unsupported Safe record | Nonzero value, gas or refund fields, chain conflict, wrong operation or target, truncated or extended calldata | 11 / 11 |
| Invalid plan | Invalid amount types, formats or range, empty or oversized list, unknown or duplicate key, invalid UTF-8 | 11 / 11 |
| **Total** | **Correctness cases only** | **17,564 / 17,564** |

The amount cases used `BigInt`. They included ±1 raw unit, scaling by 10 in
either direction, 1, the uint256 maximum and the values immediately below, at
and above 2³², 2⁵³, 2⁶⁴, 2¹²⁸ and 2²⁵⁵. Deduplication counted +1 only once per
row because it was also a single hex digit change.

There were **0 false negatives** (a changed batch accepted with no changes),
**0 false positives** (a matching pair reported as different) and **0 incorrect
change lists**. There were no unexpected refusals, accepted unsupported cases,
lost BLIND findings, errors or skipped cases. Only an explicit `ok: false`,
`severity: "refused"` response with a message and no change list counted as
an expected refusal.

## Local timings

One run on an Apple M5, Darwin 25.6.0 arm64, Node.js v26.10.0,
V8 14.6.202.34-node.35. The local module's SHA-256 was
`f636a0e7a2c7304a6cdd64c1bc6a6049055a89dfd3b96c4421a006bd607484a9`.

| Repeated input | p50 | p95 |
| --- | ---: | ---: |
| Original files, claimed hash present | 54.2 µs | 58.8 µs |
| First recipient ends in 7 instead of 6, claim omitted | 57.4 µs | 61.9 µs |

After the correctness run, each input had 500 warm-up calls and 2,000 timed
calls on the same instance. The script used `process.hrtime.bigint()` around
each synchronous call and took nearest-rank percentiles. The interval included
allocation, input copies, `cs_payments`, UTF-8 decoding, JSON parsing and
freeing the buffers. File reads, module startup, input preparation and result
checks were outside it. Every warm-up and timed reply was checked. These are
warm local measurements on two fixed inputs. The records also differ in
formatting and hash presence, so the timing gap cannot isolate the cost of
reporting a difference.
