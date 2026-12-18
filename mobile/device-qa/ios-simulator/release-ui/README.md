# Public examples in an installed iPhone app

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

[ReleaseJourneyTests.swift](ReleaseJourneyTests.swift) taps the existing controls. [ReportChecks.swift](ReportChecks.swift) checks exact labels and their positions together in a [single accessibility snapshot](https://developer.apple.com/documentation/xcuiautomation/xcuielementsnapshotproviding/snapshot%28%29) per checkpoint. It excludes text editors and keyboard descendants so JSON cannot supply a result hash. The driver uses [hittability](https://developer.apple.com/documentation/xcuiautomation/xcuielement/ishittable) for controls and bounded drags within the measured scroll area. Geometry checks cannot prove that every glyph is unobscured.

| Checkpoints | Required behavior |
| --- | --- |
| 01–03 | Taldoko header, native banner, public Bybit example, CRITICAL verdict, confirmed full hash, legacy unbound domain and all three numbered findings. |
| 04–05 | Changing to v1.3+ removes the old verdict, hash and finding. Re-review refuses without a signing hash. |
| 06–07 | Payments runs the bundled ENS example. Show one recipient difference, both complete checksummed values ending in 7 then 6 beneath the correct headings, chain 1, four transfers, stop warning, BLIND, confirmed proposal hash and selector finding. |
| 08–09 | Use matching list removes the difference. The stop warning, BLIND finding, selector warning and exact same signing hash remain. |
| 10–13 | [Type](https://developer.apple.com/documentation/xcuiautomation/xcuielement/typetext%28_%3A%29) a literal `z` into the matching list, reload the changed example after clearing, and edit the proposal independently. Each real edit must change the accessible value and restore `No comparison yet` before clearing. The final reset also has no result. |

The runner keeps [named screenshots](https://developer.apple.com/documentation/xctest/adding-attachments-to-tests-activities-and-issues) in `$RUNNER_TEMP/clearsign-ios-evidence/ui/PublicExamples.xcresult`. It requires [xcresulttool](https://developer.apple.com/documentation/xcode-release-notes/xcode-16_3-release-notes) to report exactly one pass with no failures or skips. The original top-level JSON gains the successful receipt. A failed subprocess fails the existing smoke run. The nested JSON is available once preflight succeeds.

The workflow retains the launch frames, transcripts and JSON receipts for
seven days. The raw result bundle can include runner diagnostics and is
left on the disposable runner. Check the failing step in the job log first.
The UI test checks the displayed public fixtures, not network isolation,
a physical iPhone, an App Store package or the authority of a payment list.

## Host checks

Run these commands here from macOS with Command Line Tools.

```sh
python3 -B test_runner.py
swiftc -frontend -parse ReleaseJourneyTests.swift ReportChecks.swift
swiftc -swift-version 5 -warnings-as-errors ReportChecks.swift HostChecks.swift -o "$TMPDIR/clearsign-host-checks"
"$TMPDIR/clearsign-host-checks"
```

These commands use simulated command responses and test report geometry.
They cannot exercise the iOS accessibility tree.
