# Taldoko desktop reviewer

Build from the repository root with Node.js, Chrome, Python 3, the pinned Rust
toolchain and the [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/).

```sh
rustup target add wasm32-unknown-unknown
app/build.sh
cd desktop
npm ci
npm run build -- -- --locked
```

This generates the review window before Tauri packages the application. macOS
builds an app and DMG, Windows an MSI and EXE, and Linux a Debian package and
AppImage. The [standalone version](../app/README.md) runs the same Rust
reviewer as WebAssembly.

## Review a public example

Choose **Payment list** and **Try ENS demo**. The first intended recipient
differs from the original proposal by one digit. Check the direction of that
difference, all four transfers, the full hash and the warnings. Choose **Use
matching list**. The difference should disappear while the BLIND warning
remains. Both lists come from the same public transaction for demonstration.
In a real workflow the payment list needs a separate, authenticated source.

The v0.1.7 download predates payment comparison. Build this branch
to exercise the new command. Use public fixtures and no real funds.

## What the window trusts

The window sends original JSON text to the local Rust commands
`review_transaction` or `check_payments`. The `build_info` command reports
the native build version. The desktop host, WebView and display must be
trusted. No keys or signatures are needed. A successful review cannot bind
a wallet to the displayed transaction or establish how a contract will behave.

Local review works without a connection. An explicit fetch by hash contacts
Safe's transaction service with the selected network and hash. Taldoko
ignores the service's decoded description. The payment comparison has no fetch
step. New single-record history stays in this window. **Forget history** also removes
history saved by earlier versions in the same WebView, subject to storage
permissions. Use **Clear** to discard the open record.

## Distribution

The [release workflow](../.github/workflows/release.yml) tests installed packages
on Linux and Windows. It starts the installed application on macOS. Branch
candidates have no publisher signature. A release tag can only stage an
unpublished draft. Signed mode is disabled pending a
separately administered signing system. The macOS linker may apply an ad hoc
signature, which identifies no publisher.

The Apple silicon app declares macOS 11.0 as its minimum. Packaging checks
that the installed executable and app metadata agree. This check does not
establish compatibility with every macOS version since 11.0.

See the [upgrade guide](UPGRADING.md) for earlier installations and the
[release record](../docs/15-release-signing.md) for platform-specific
checks. Reproducible CLI and device hashes do not apply to desktop installers.
