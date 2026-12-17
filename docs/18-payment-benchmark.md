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

## Historical coverage across 27 networks

On 17 December 2026 we also replayed the October [Safe corpus](../signing-core/bench/corpus/safe)
through the payment checker at [9e2705a9](https://github.com/clearsign-dev/clearsign/tree/9e2705a9153bd0071b748d71c71fc9ceded49b28).
After building the WebAssembly module, run `node signing-core/scripts/payment-coverage.mjs`
from the repository root.

All 10,851 self-comparisons agreed with the individual service hashes. Only
1,773 records (16.34%) were eligible for ordered payment comparison. There was
at least one comparable payment on 25 networks and a comparable batch on 12.
An empty result says nothing about transactions outside that sample.

The harness reconstructs expected lists from transfer-shaped calldata, then
changes one recipient digit and one raw amount separately on each of the
2,874 rows. The original record and hash stay fixed. All 5,748 comparisons
identified the expected row, field and both values. For unrecognized shapes
the harness supplies a valid placeholder list and requires refusal. These
reconstructions cannot validate who approved a list.

Of 5,122 records from Safes with a reported threshold of at least two, 1,170
fit the payment check. Of those, 152 were batches from only 17 Safe and chain
pairs. One pair contributed 30 batches. These observations are correlated.
They cannot establish a market size, loss prevention rate or general accuracy.

| Network | Chain ID | Records | Direct | Batches | Refused | Payment rows |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Ethereum | 1 | 648 | 81 | 16 | 551 | 125 |
| OP Mainnet | 10 | 468 | 12 | 45 | 411 | 303 |
| BNB Chain | 56 | 423 | 210 | 0 | 213 | 210 |
| Gnosis | 100 | 907 | 8 | 0 | 899 | 8 |
| Unichain | 130 | 348 | 20 | 0 | 328 | 20 |
| Polygon | 137 | 977 | 65 | 0 | 912 | 65 |
| Sonic | 146 | 710 | 13 | 5 | 692 | 31 |
| X Layer | 196 | 44 | 0 | 0 | 44 | 0 |
| opBNB | 204 | 17 | 0 | 0 | 17 | 0 |
| zkSync Era | 324 | 349 | 51 | 24 | 274 | 218 |
| World Chain | 480 | 200 | 100 | 0 | 100 | 100 |
| Morph | 2818 | 108 | 7 | 0 | 101 | 7 |
| MegaETH | 4326 | 118 | 16 | 0 | 102 | 16 |
| Mantle | 5000 | 244 | 2 | 0 | 242 | 2 |
| Kaia | 8217 | 335 | 127 | 30 | 178 | 435 |
| Base | 8453 | 614 | 35 | 7 | 572 | 49 |
| Plasma | 9745 | 254 | 99 | 0 | 155 | 99 |
| Arbitrum One | 42161 | 440 | 2 | 1 | 437 | 6 |
| Celo | 42220 | 392 | 87 | 16 | 289 | 141 |
| Hemi | 43111 | 429 | 85 | 11 | 333 | 162 |
| Avalanche C-Chain | 43114 | 458 | 42 | 12 | 404 | 176 |
| Ink | 57073 | 241 | 108 | 0 | 133 | 108 |
| Linea | 59144 | 320 | 48 | 30 | 242 | 117 |
| Berachain | 80094 | 572 | 86 | 0 | 486 | 86 |
| Scroll | 534352 | 225 | 4 | 0 | 221 | 4 |
| Katana | 747474 | 478 | 14 | 18 | 446 | 150 |
| Aurora | 1313161554 | 532 | 236 | 0 | 296 | 236 |
| **Total** | | **10,851** | **1,558** | **215** | **9,078** | **2,874** |
