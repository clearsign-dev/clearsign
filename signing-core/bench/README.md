# Benchmarks

The measurements behind [docs/11-benchmarks.md](../../docs/11-benchmarks.md):
clearsign against real transactions from many chains, against the transactions
real attacks got people to sign, and against the record of real hacks.

This is its own Cargo workspace, like `fuzz/`. It needs alloy, its RPC types and
a gzip reader, and none of that belongs in the product's lockfile or near the
reproducible build. Nothing here is part of any signer build.

## Layout

| Path | What it is |
|---|---|
| `collect/` | Python collectors, standard library only (plus `certifi` if present). They read public RPC endpoints and Safe's Transaction Service and write `corpus/` |
| `corpus/safe/` | Safe records from 27 networks after sampling 28, one gzipped JSON-lines file per chain, with a manifest of how each Safe was chosen |
| `corpus/evm/` | Transactions from sampled blocks on 31 chains, with the block numbers, so the same corpus can be fetched again |
| `corpus/attacks/` | The attack transactions and receipts, exactly as the chains returned them |
| `corpus/permits/` | Permit submissions on Ethereum, for checking typed-data hashing against real signatures |
| `corpus/hacks/` | DeFiLlama's hack list as fetched on 5 Oct 2026, the per-incident research with sources, and the loss-landscape notes |
| `src/bin/` | The checks: `verify-evm`, `verify-safe`, `detect`, `verify-permits`, `perf` |
| `replay.py`, `landscape.py`, `report.py`, `page.py` | Shared replay definitions, incident classification and report generators |
| `results/` | What the checks wrote. `results/before-3258e8d3/` is the same harness run against the decoder as it was before this work |

## Running it

```sh
# Collect (needs network; collecting afresh samples newer blocks)
python3 collect/safe_corpus.py
python3 collect/evm_corpus.py
python3 collect/attack_corpus.py
python3 collect/permit_corpus.py

# Check (offline, from corpus/)
cargo run --release --locked --bin verify-evm
cargo run --release --locked --bin verify-safe
cargo run --release --locked --bin detect
cargo run --release --locked --bin verify-permits
cargo run --release --locked --bin perf

# Classify and write docs/11
python3 landscape.py
python3 report.py
python3 -B -m unittest test_replay
```

`verify-evm` and `verify-safe` exit non-zero on any disagreement: a digest that
is not what the sender signed, a hash that differs from Safe's service or from
alloy, or a checked signature that recovers outside the recorded addresses.

Pull-request CI replays the four deterministic checks from the committed corpus,
regenerates the landscape and report, and fails if any committed result drifts.
`perf` is deliberately excluded from that gate: its timings describe the named
machine that produced `results/perf.json` and should be refreshed intentionally
on a documented machine, not rewritten by whichever shared runner happens to run.

The timed corpus loops measure work on prepared inputs. Safe reviews use
pre-parsed transactions and the version recorded at collection. EVM attempts
include every payload the harness can encode, even if review fails. Neither
loop verifies signatures. Use the verification reports to count matches.
Only the strict Safe JSON scenario includes parsing the record. The hash-only
scenario skips review and rendering.

## What each check proves, and what it rests on

- **`verify-evm`** rebuilds each transaction's unsigned payload with alloy and uses
  it only when the on-chain signature recovers to the sender over it. clearsign's
  digest is then compared with the digest that signature was made over.
- **`verify-safe`** tries the two domains against ECDSA confirmations. When
  the match is ambiguous or unavailable, it tries the service hash, then the
  current version. In this corpus 8,693 records used confirmations and 2,158
  relied on the service hash. A comparison with that hash depends on this choice.
  Alloy recomputes the digest for the selected domain. Signature checks use
  supplied addresses and cannot establish the historical owner set.
- **`detect`** matches Safe calls to the emitted hash by searching nonce and
  domain. For other transactions, the reconstructed payload has to recover
  the recorded sender. The report counts failed reconstruction as unreviewed
  and counts a general stop separately from a named mechanism. Repeated
  payloads for an incident label contribute only their strongest result to
  the label count. The payload count includes each distinct transaction.
- **`verify-permits`** rebuilds the typed data each permit submission carried and
  requires the signature to recover to the owner over clearsign's EIP-712 hash.

The research in `corpus/hacks/research-2026-10-05.json` was done with AI
assistance from public sources, which are cited per incident. It is a
classification with judgement in it, published so the judgements can be checked.
