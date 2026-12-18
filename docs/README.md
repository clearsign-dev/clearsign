# Taldoko documentation

[Project overview](../README.md) · [Public example](https://clearsign-dev.github.io/clearsign.dev/#review) · [Repository map](#repository-map)

## Check a payout

Start with public examples. The reviewer needs no keys. Keep private records,
wallets and funds out of the evaluation.

| Your question | Start here |
| --- | --- |
| Does the proposal match the list from finance? | [Review a Safe payout](17-payment-review.md) explains the two inputs, how to keep them independent and when the reviewer refuses a comparison. |
| What does one proposal ask the Safe to do? | [Review a public Safe proposal](06-using-it-before-you-sign.md) walks through a single record, its signing hash and the warnings to investigate. |
| Which transactions can it read? | The [support matrix](10-what-is-supported.md) distinguishes listed deployments, test fixtures and external checks. Payment comparison has a narrower scope than single-record review. |

A **BLIND** finding can remain even when every payment matches. Stop and resolve
what the reviewer cannot verify. No result authorizes signing.

## Build or integrate

The [embedding guide](16-embedding.md) describes the versioned Rust, WebAssembly
and native interfaces. The Rust functions below belong to `clearsign_api`.

| Input | Rust API | WebAssembly |
| --- | --- | --- |
| Approved list and proposed Safe record | [`payments::check_payments`](../signing-core/crates/clearsign-api/src/payments.rs) | `cs_payments` |
| Earlier and proposed Safe records | [`compare_safe_json`](../signing-core/crates/clearsign-api/src/compare.rs) | `cs_compare` |
| One Safe record | [`review_safe_json`](../signing-core/crates/clearsign-api/src/lib.rs) | `cs_review` |

Preserve the original JSON bytes, show all findings and clear the result when
either input changes. A refusal has no comparison result. A matching hash in
the file confirms internal consistency. It cannot authenticate the source.

### Repository map

| Area | Where to look |
| --- | --- |
| Rust engine | [Workspace](../signing-core/Cargo.toml), [decoder](../signing-core/crates/clearsign/), [Safe JSON reader](../signing-core/crates/clearsign-safe-json/) and [command-line tool](../signing-core/crates/clearsign-cli/) |
| Application interfaces | [Rust API and examples](../signing-core/crates/clearsign-api/), [WebAssembly](../signing-core/crates/clearsign-wasm/) and [native library](../signing-core/crates/clearsign-native/) |
| Reviewers | [Standalone HTML](../app/README.md), [desktop](../desktop/README.md) and [iOS and Android](../mobile/README.md). The [website](https://github.com/clearsign-dev/clearsign.dev) has its own repository. |
| Test and release tools | [Benchmark workspace](../signing-core/bench/README.md), [scripts](../scripts/) and [GitHub workflows](../.github/workflows/) |
| Experimental systems | [Alpine virtual machine](../vm/README.md), [seL4 platform and signer](../platform/README.md) and [background research](../research/README.md) |

See [Contributing](../CONTRIBUTING.md) for build prerequisites and tests.
The command, CLI archives and Rust package names retain `clearsign` for compatibility.
The [brand files](../brand/) contain the Taldoko mark.

## Evaluate the evidence

- [Payment comparison benchmark](18-payment-benchmark.md) separates generated
  changes to one four-payment example from a replay of 10,851 historical Safe
  records. Both used reconstructed lists.
- [Transaction benchmarks](11-benchmarks.md) measure signing hashes and findings
  on Safe and EVM records. Of 26 historical incident payloads, 11 triggered a
  specific finding, eight a general stop and six no finding. One could not be
  reviewed. This replay cannot measure losses prevented.
- [Verification status](03-verification-status.md) records what was checked and
  what remains open. [Release and pilot readiness](13-release-readiness.md)
  covers the work still needed before wider use.
- [Pilot evaluation record](14-pilot-evaluation.md) is a template for testing
  with a team. The [roadmap](07-timeline.md) explains which observations would
  guide the next change.

## Review security and releases

- [Threat model](01-threat-model.md) and [review package](05-review-package.md)
  describe what the host, reviewer and experimental signer each have to protect.
- [Independent review request](19-independent-review.md) identifies the exact
  revisions and components awaiting review. It excludes the website, desktop,
  mobile and release processes.
- [Release signing and verification](15-release-signing.md) explains the checks
  on published files and the remaining barriers to signed releases. Check the
  [changelog](../CHANGELOG.md) for the features in a given build.
- [Security reporting](../SECURITY.md) explains how to report a vulnerability
  privately.

## Design history

The document numbers follow the order of the work. These earlier records give
context for the current reviewer.

- [Why a dedicated operating system](00-why-a-dedicated-os.md), [original scope and revisions](02-v1-scope.md)
  and [long-term platform research](04-platform-architecture.md) trace the design of the experimental signer.
- [Earlier verification runs](08-what-was-checked.md), [the first 238 Safe records](09-against-real-transactions.md)
  and [the October review follow-up](12-review-followup.md) record the evidence available at the time.
