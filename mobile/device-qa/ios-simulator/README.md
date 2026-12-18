# Taldoko iOS Simulator checks

Run this **after** the existing unsigned Release build on a
[GitHub-hosted macos-26 arm64 runner](https://docs.github.com/en/actions/reference/runners/github-hosted-runners).
It checks that a fresh install opens the Review screen and displays the native
engine banner. The manual workflow also runs the [UI test](release-ui/README.md)
against the installed app. It uses Xcode and the system Python standard library.

## Prerequisites and invocation

- Select the same full Xcode as the build. Keep its `DEVELOPER_DIR` if set.
  [Apple's command-line reference](https://developer.apple.com/documentation/xcode/xcode-command-line-tool-reference)
  lists the tools that require full Xcode. The [runner inventory](https://github.com/actions/runner-images/blob/main/images/macos/macos-26-arm64-Readme.md)
  changes over time. At least one installed iOS runtime must support both the
  app's deployment target and an iPhone simulator.
- Use the existing `ClearSign` scheme, `Release`, `-sdk iphonesimulator`,
  `-destination 'generic/platform=iOS Simulator'`, `ARCHS=arm64` and
  `CODE_SIGNING_ALLOWED=NO`. Add `-derivedDataPath "$RUNNER_TEMP/clearsign-ios"`
  to that build. Use a fresh path in the same job. The smoke script never builds,
  signs, starts Metro, installs dependencies or downloads a runtime.
- The product must be
  `Build/Products/Release-iphonesimulator/ClearSign.app` within that directory.
  The script checks its simulator platform, `dev.clearsign.mobile` bundle ID,
  executable and bundled `main.jsbundle`. Use a reviewed build with no secrets.

From **`mobile/`**, run the following command. The evidence directory must be new.

```sh
/usr/bin/python3 -I -B -S device-qa/ios-simulator/smoke.py \
  --derived-data "${RUNNER_TEMP:?}/clearsign-ios" \
  --evidence "$RUNNER_TEMP/clearsign-ios-evidence"
```

For diagnostics on the selected runner, use `xcrun simctl list --json`,
`xcrun simctl help bootstatus`, `xcrun simctl help launch` and
`xcrun simctl help io`. These describe the installed Xcode's commands.

## Evidence and pass criteria

1. Before creating a simulator, the script checks that `ClearSign.app` has
   the display name `Taldoko` in its built `Info.plist`.
   It selects an available iPhone profile on the newest compatible
   installed iOS runtime. It creates a disposable simulator, boots it, waits
   for boot completion, installs the product, and launches the exact bundle ID.
   Each operation targets the newly created UUID. Existing simulators are left
   alone. See [Apple's Simulator automation guide](https://developer.apple.com/videos/play/wwdc2019/418/).
2. It captures portrait PNGs directly from Simulator. [Vision text recognition](https://developer.apple.com/documentation/vision/recognizing-text-in-images)
   reads the upper half of each frame in English, preferring the
   [CPU where supported](https://developer.apple.com/documentation/vision/vnrequest/supportedcomputestagedevices).
   Both of the following phrases must appear together on **two consecutive
   frames**, at least two seconds apart, with the launched PID still present.
   Case, punctuation, ligatures and wrapping may vary.

   - `Rust engine loaded. Reviews stay on this device.`
   - `Review the signed fields`

3. An unavailable-engine or missing-bundle warning, failed command or OCR,
   early exit, or insufficient matching frames fails the run. Boot completion
   waits up to 600 seconds for system migration on a fresh runtime. Installation
   has a 120-second limit. The single launch has a 180-second limit. Screen
   checks allow up to 12 attempts within 360 seconds, including the first
   Swift invocation. Each capture can take up to 120 seconds. A partial PNG
   from a timed-out command cannot satisfy the check. The script attempts both
   shutdown and deletion on exit, including on interruption. Cleanup failures
   also fail the check.

Exit zero means the launch smoke passed. Keep `result.json`, `screen-NN.png`
and corresponding `screen-NN.txt` transcripts together. The report records
the simulator, app version and build, executable and JS SHA-256 digests,
launch PID, frame states and errors. On failure, inspect the last PNG alongside
its transcript when available. Files stay in the specified directory. The
script uploads nothing. Temporary runner files disappear after the job.

## Scope

The [Review tab](../../src/app/index.tsx) displays this banner when
[`engineAvailable`](../../src/core/review.ts) reports that Expo resolved
`ClearSignCore`. This smoke does not call `reviewSafeJson`, check a transaction
verdict, establish network isolation, or test a physical iPhone. Keep it
separate from the [physical-device checklist](../README.md).

Add `--journey` for the manual workflow. After the two launch frames, the
[standalone XCTest target](release-ui/README.md) uses the same running app to
check the Bybit warning and refusal, then compare one unchanged payment list
against a synthetic proposal and the original ENS batch. Both comparisons
must retain the BLIND warning. The journey also checks that editing either
input clears the result. The runner deletes the simulator on success or
failure. A launch-only invocation skips these checks.

## Tests without a simulator

From `mobile/device-qa/ios-simulator/`, run either group independently or use
`/usr/bin/python3 -I -B -S -m unittest discover -v` for both.

```sh
/usr/bin/python3 -I -B -S -m unittest discover -p test_smoke.py -v
/usr/bin/python3 -I -B -S -m unittest discover -p test_vision.py -v
```

The first group simulates command results, failures and cleanup. The second
uses the real macOS Swift interpreter, Core Text and Vision on synthetic
light, dark, wrapped, unavailable and incomplete text samples plus a broken PNG.
It needs normal macOS Vision access. Neither group contacts any device.
