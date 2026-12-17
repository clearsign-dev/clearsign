# ClearSign

ClearSign checks the transaction a wallet asks you to sign. Its Rust engine reads Safe and supported EVM transactions locally, recomputes the signing hash and identifies what it cannot verify.

**Review a Safe payout.** [Compare an independent payment list with a proposed batch](docs/17-payment-review.md) or compare two Safe records. The examples use public data. For an offline payment comparison, build the [desktop or standalone reviewer](app/README.md). The v0.1.7 downloads predate both comparisons.

[Website](https://clearsign-dev.github.io/clearsign.dev/) · [Downloads](https://github.com/clearsign-dev/clearsign/releases) · [Supported formats](docs/10-what-is-supported.md) · [Embedding](docs/16-embedding.md) · [Verification status](docs/03-verification-status.md) · [Benchmarks](docs/11-benchmarks.md)

## Status

**Developer preview. Do not use the signing tools with real keys or funds.**

See [GitHub Releases](https://github.com/clearsign-dev/clearsign/releases) for
the latest published download, and consult the [changelog](CHANGELOG.md) when
choosing a version.

The desktop reviewer does not need keys and does not sign transactions. It is a second opinion, not a trusted display: a compromised computer can alter what you see. Compare the recomputed hash with the signing device and follow your existing approval procedure. A successful decode is not a safety assessment of the destination contract.

The dedicated signer and seL4 platform have been tested in emulation only. v0.1.7 is an unsigned evaluation prerelease. The release workflow rejects signed mode until a separately administered signer is available. See [release signing](docs/15-release-signing.md) and the [verification record](docs/03-verification-status.md) for the remaining work.

The [iOS and Android client](mobile/README.md) checks Safe records and payment lists with the Rust engine. It is available as source. App Store and Google Play distribution still require device testing, signing and store approval.

## Try the Reviewer

Download the desktop application for macOS, Windows or Linux from [Releases](https://github.com/clearsign-dev/clearsign/releases), or build the CLI:

```sh
cd signing-core
cargo build --release --locked -p clearsign-cli
./target/release/clearsign safe-json \
  crates/clearsign-cli/tests/fixtures/bybit-safe-tx.json --chain-id 1
```

This historical fixture contains the Bybit attack transaction. The reviewer reports `SAFE_DELEGATECALL` and exits with code `3`. It is a retrospective test, not a claim that ClearSign prevented the incident.

For transaction review, exit `0` means no BLIND or CRITICAL finding was raised; warnings may still be present. Exit `2` reports BLIND content and exit `3` reports a CRITICAL finding. Malformed inputs are refused. See [Using it before you sign](docs/06-using-it-before-you-sign.md) for the workflow.

Wallet, custody and native application integrations should start with the
versioned interfaces in [Embedding ClearSign](docs/16-embedding.md). An API
being available does not mean a wallet or hardware device has been tested.

## Scope

- EVM transaction formats: legacy, EIP-2930, EIP-1559, EIP-4844 and EIP-7702, with canonical RLP checks. EIP-7702 authorities are recovered, skipped tuples and unknown state checks are explicit, and actionable delegations are flagged.
- Safe transaction hashes for supported domain versions, including the inner call and operation type.
- Token calls shaped like `transfer`, `transferFrom`, `approve`, `increaseAllowance`, `setApprovalForAll` and Permit2 `approve`. Matching a selector does not establish the target's identity or execution behaviour.
- Contract administration: ownership transfers, role grants, proxy upgrades and admin changes, on any contract a Safe or an account calls.
- Calls that carry other calls — Safe MultiSend batches at listed address-chain pairs, `multicall`, timelock operations and smart-account batches (ERC-7579 / ERC-7821) — with every carried call judged by the same rules. Display and parsing limits are explicit; not every call in a large batch is shown.
- EIP-712 typed data, reviewed from the command line: permits, Permit2 and Safe transactions are interpreted, and any other structure is shown field by field and marked BLIND. Typed data is not yet read by the window or signed by the signer.
- Uniform Resources and EIP-4527 transport in the development signing tools.
- An experimental authority engine for reviewing proposed agent actions.

Unsupported formats and unknown calls are refused or marked BLIND — which is most DeFi activity, by design. Bitcoin, Solana and chain-specific transaction types (Celo's fee-currency transactions, zkSync's EIP-712 transactions) are outside the current scope. The [support matrix](docs/10-what-is-supported.md) separates implemented support, test coverage and external comparisons; a listed chain is not a tested wallet integration.

## Measured

The [benchmark report](docs/11-benchmarks.md) separates hash agreement from what the reviewer could explain.

- **EVM transactions.** Of 10,493 transactions sampled on 31 networks including Sepolia, 9,998 passed sender recovery. ClearSign matched all 9,998 digests.
- **Safe records.** All 10,851 hashes across 27 networks matched both Safe’s service and alloy. Confirmations selected the signing domain for 8,693 records. The other 2,158 used the service hash itself to select the domain. In 84.8% of records the review still had an unresolved finding (BLIND).
- **Historical incidents.** Of 26 submitted payloads, 11 drew a specific finding, eight a general stop, six no finding and one could not be reviewed. Within the signer-deception subset, nine of 13 incident labels had at least one specific finding. These results measure what ClearSign displayed. They cannot tell us how many losses a signer would have avoided.

## Network Access

The Rust decoder does not access the network. Pasted, dropped and imported records are reviewed locally. The optional desktop fetch-by-hash feature contacts Safe's transaction service; the returned fields are reviewed locally and its `dataDecoded` description is ignored. The mobile client has no fetch path. The experimental signer image is built without a network stack.

## Development and Reports

[CONTRIBUTING.md](CONTRIBUTING.md) covers builds, tests and pull requests. [The review package](docs/05-review-package.md) introduces the trust boundaries. [CHANGELOG.md](CHANGELOG.md) records release changes and known limitations.

[Release and pilot readiness](docs/13-release-readiness.md) separates the current
reviewer from the independent review, hardware validation and customer evidence
still needed before high-value deployment.

Report ordinary bugs through [GitHub issues](https://github.com/clearsign-dev/clearsign/issues/new/choose). Report vulnerabilities privately through [GitHub security advisories](https://github.com/clearsign-dev/clearsign/security/advisories/new). Do not include recovery phrases, private keys or confidential transaction data.

## Licence

MIT OR Apache-2.0. See [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
