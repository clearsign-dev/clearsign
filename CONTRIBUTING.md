# Contributing to Taldoko

[Report a bug or ask a question](https://github.com/clearsign-dev/taldoko/issues). Include the app version, input format, network and expected result. A built-in example or a link to an executed transaction is enough to start. Keep private records, payment lists, keys and recovery phrases out of issues.

If a bug could cause someone to sign the wrong transaction or compromise a build, follow [the security policy](SECURITY.md) and [report it privately](https://github.com/clearsign-dev/taldoko/security/advisories/new).

## Run the checks

From the repository root, run the following with the [pinned Rust toolchain](signing-core/rust-toolchain.toml).

```sh
(
  set -eu
  cd signing-core
  cargo test --workspace --release --locked
  cargo clippy --workspace --all-targets --locked -- -D warnings
  cargo fmt --all --check
)
```

For interface changes, run the relevant [browser](app/README.md), [desktop](desktop/README.md) or [mobile](mobile/README.md) tests. The [platform tests](platform/README.md) use Docker, QEMU and an ARM cross toolchain. Start them with `platform/run-all.sh`.

## Review requirements

- Return a typed error for malformed input. Keep the existing lint restrictions on unsafe code, unchecked arithmetic, indexing and panics.
- Derive signed fields from the bytes. Label transport metadata separately, escape untrusted text and ignore service-provided descriptions such as `dataDecoded`.
- Keep unresolved operations visible as **BLIND** or refuse the request. Recognising a selector cannot establish contract behaviour.
- Respect the [decoder scope](docs/02-v1-scope.md). A new protocol reader needs evidence of a gap and an explicit scope tradeoff. Keep network requests, token metadata and address books outside the signer.
- Add a regression test that fails on the previous implementation. For a decoder change, include an independent vector from a published specification, Foundry or Alloy. Check that warnings survive across interfaces.

Run the relevant fuzz targets after a parser change. With cargo-fuzz installed, a short Safe parser run looks like this.

```sh
(cd signing-core && cargo +nightly fuzz run safe_tx -- -max_total_time=60)
```

## Pull requests

Describe what changes for the reviewer, how to reproduce the result and which platforms you tested. Call out any compatibility implications and checks you could not run. Record user-visible changes in [the changelog](CHANGELOG.md). For a fix, explain the behaviour of affected versions so readers can decide whether they need to update.
