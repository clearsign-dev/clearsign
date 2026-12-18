# Taldoko examples on iPhone Simulator

The manual [mobile workflow](../../../../.github/workflows/mobile.yml) runs
this check after a new iPhone Simulator has passed [the launch check](../README.md).
The simulator stays under the control of that script through cleanup.
Pass `--journey` to the parent script to require this check. It needs the
current Release product and a disposable GitHub-hosted macOS runner.

[The test](ReleaseJourneyTests.swift) locates the [installed application by
bundle identifier](https://developer.apple.com/documentation/xcuiautomation/xcuiapplication/init%28bundleidentifier%3A%29).
The Xcode project builds a separate test bundle. It has no app target, test
hooks, package dependencies or publisher keys. The product is the same
Release simulator build used for the launch frames. No signing, external
files, wallet, live transaction or clipboard contents enter the examples.

[The driver](run_ui.py) checks the simulator identifier, app identity,
platform and signature state. It compares regular file contents and symlink
destinations with the build product, checks that the app stays in its
installation directory, and rechecks the bytes after the test. File
metadata and empty directories are outside that comparison. It allows
one test invocation with no simulator clones or retries.

## What passes

[ReleaseJourneyTests.swift](ReleaseJourneyTests.swift) taps the existing controls.
[ReportChecks.swift](ReportChecks.swift) requires two consecutive complete
[accessibility snapshots](https://developer.apple.com/documentation/xcuiautomation/xcuielementsnapshotproviding/snapshot%28%29)
before each checkpoint screenshot. Each snapshot must contain the full set
of expected labels in the viewport. A missing label, conflict or scroll
resets confirmation. Text editors and keyboard descendants cannot supply
report evidence. The driver checks [hittability](https://developer.apple.com/documentation/xcuiautomation/xcuielement/ishittable)
and uses bounded drags in the page margin. This catches a one-frame pass.
It cannot rule out flashes between samples or prove every glyph is unobscured.

| Checkpoints | Required behavior |
| --- | --- |
| 01–03 | Taldoko header, native banner, public Bybit example, CRITICAL verdict, confirmed full hash, legacy unbound domain and all three numbered findings. |
| 04–05 | Select **v1.3+**. The previous report clears. Review again and require REFUSED with the wrong-domain explanation and no signing hash. Clear the transaction. |
| 06–07 | Open **Payments** and tap **Try ENS example** (accessibility label `Load payment example`). Require one difference at `Payment 1 · recipient`. The list address ends in 6 and the synthetic proposal address ends in 7. Require the changed hash below and `Not supplied in record`. |
| 08–09 | Tap **Original batch**. Require `No payment differences`, the original hash and `Matches record`. The changed address must disappear. |
| 10–13 | [Type](https://developer.apple.com/documentation/xcuiautomation/xcuielement/typetext%28_%3A%29) a literal `z` into the list. Clear, reload the changed example and check the difference and warning again. Edit the proposal independently. Each edit must change its accessible value and restore `No comparison yet` before Clear. Neither hash, confirmation state nor report may remain after either edit or the final Clear. |

### Expected payment evidence

Both result cards must show the stop instruction above the comparison title and the chain summary.

Keep the [payment list](../../../assets/fixtures/payments.json) intact. The
demo changes only the first occurrence of its first recipient in a copy of
[proposal.data](../../../assets/fixtures/safe-250.json) and removes the copy's
`safeTxHash`. The original record keeps its claim. The driver reads both editors
after each comparison, including the reload, and verifies their UTF-8 SHA-256
digests against the expected two-space JSON. The signing hashes below come
from the report. A missing claim still permits a computed hash.

| Report field | Exact value |
| --- | --- |
| Payment list | `0x75d91395CD36f24f990bbdE69993cB20B96EcFa6` |
| Safe proposal in the changed copy | `0x75d91395Cd36F24f990BBDe69993CB20B96eCfa7` |
| Changed signing hash | `0x9e7bee87533b96f73e98d156bc8c4a0c9a9c7164358069de7d2ea664b400e694` |
| Original signing hash | `0xa2fd32d2dc43d5d94e48be271926631f70b7065cd778c6a5fe91af47684b9beb` |

Both reports must show chain 1, four proposed transfers in raw units,
`Do not sign. An unresolved finding remains.`, `BLIND`,
`Taldoko cannot fully interpret this` and `#1 SELECTOR_IS_NOT_BEHAVIOUR`.
The original list was reconstructed from the public record. A match cannot
establish independent payment intent.

## Evidence and limits

A successful run captures 14 checkpoints. Step 11 has two attachments,
`11-reloaded` for the difference and `11-reloaded-warning` for the changed
hash and warning. A failure while the app is in front also captures `failure`.

The runner keeps [named screenshots](https://developer.apple.com/documentation/xctest/adding-attachments-to-tests-activities-and-issues) in `$RUNNER_TEMP/clearsign-ios-evidence/ui/PublicExamples.xcresult`. It requires [xcresulttool](https://developer.apple.com/documentation/xcode-release-notes/xcode-16_3-release-notes) to report exactly one pass with no failures or skips. The original top-level JSON gains the successful receipt. A failed subprocess fails the existing smoke run. The nested JSON is available once preflight succeeds.

The workflow retains the launch frames, transcripts and JSON receipts for
seven days. The raw result bundle can include runner diagnostics and is
left on the disposable runner. Check the failing step in the job log first.
The journey covers the built-in examples on a simulator. Network isolation,
physical devices and store packages need separate checks.

## Host checks

Run these commands here from macOS with Command Line Tools.

```sh
python3 -B test_runner.py
swiftc -frontend -parse ReleaseJourneyTests.swift ReportChecks.swift
swiftc -swift-version 5 -warnings-as-errors ReportChecks.swift HostChecks.swift -o "$TMPDIR/clearsign-host-checks"
"$TMPDIR/clearsign-host-checks"
```

Run the host executable from this directory so it can read both unchanged
fixtures. The checks reproduce the copy in memory, reject a modified list or a
stale claim, and test report geometry, confirmation and input invalidation.
They cannot exercise the iOS accessibility tree.
