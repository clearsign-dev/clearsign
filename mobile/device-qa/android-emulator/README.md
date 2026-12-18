# Android Release smoke test on GitHub

Run on a fresh **GitHub-hosted Ubuntu 24.04 x86_64** job after building Taldoko.
No additional action, pip packages, Maestro, Metro, Expo Go, connected device or
signing credentials are needed. For hardware testing use the
[physical-device procedure](../README.md).

## Inputs

- Use the existing `assembleRelease` output at
  `mobile/android/app/build/outputs/apk/release/app-release.apk`. The generated
  Expo project uses its debug signing configuration for this evaluation build.
  Keep that APK on the runner. The smoke test neither builds nor re-signs it.
- [build-rust.sh](../../scripts/build-rust.sh) already adds
  `x86_64-linux-android` and passes `-t x86_64` to cargo-ndk alongside the two
  ARM targets. The [module](../../modules/clearsign-core/android/build.gradle)
  packages the output as JNI libraries. An ARM-only APK will fail preflight.
- Use Python 3.11+, the runner JDK, Android command-line tools in
  `$ANDROID_HOME/cmdline-tools/latest`, accepted SDK licenses, working KVM and
  free loopback ports 5554 and 5555. Allow disk space for the system image
  and a cold AVD in addition to the build. Use a dedicated runner with no
  other Android tests running. See the [runner image inventory](https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2404-Readme.md)
  and [Android acceleration requirements](https://developer.android.com/studio/run/emulator-acceleration).

## Commands from the repository root

Host checks only, safe without an SDK or a device

```sh
python3 -B mobile/device-qa/android-emulator/test_smoke.py -v
python3 -B mobile/device-qa/android-emulator/test_review_ui.py -v
python3 -B mobile/device-qa/android-emulator/test_provision.py -v
```

The tests use a fake SDK, synthetic UI dumps and a dummy APK in a temporary
directory. They check the app ID, the public Bybit fixture and both ENS inputs
against the checkout. They also exercise the combined tablet and phone command
and its failure paths. They do not start an emulator or download anything.

**Only in the disposable GitHub job**, install the emulator and AOSP image
before building the app. The [setup script](provision.sh) uses the runner's
[sdkmanager](https://developer.android.com/tools/sdkmanager) and checks that
the expected system image exists and is nonempty. If a successful command
leaves no usable file, it requests just that package once more. A failed SDK
command or a second missing file stops the job.

```bash
timeout --kill-after=30s 9m bash mobile/device-qa/android-emulator/provision.sh
```

After the Android build, check the installed app on the same runner.

```bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
test "$(uname -sm)" = "Linux x86_64"
test -c /dev/kvm
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
  sudo setfacl -m "u:$(id -un):rw" /dev/kvm
fi
timeout --kill-after=30s 13m python3 -B mobile/device-qa/android-emulator/smoke.py \
  --apk mobile/android/app/build/outputs/apk/release/app-release.apk
```

If the working directory is `mobile/`, use `python3 -B device-qa/android-emulator/smoke.py`
with the same outer timeout. Omitting `--apk` uses the path above relative
to the script. Allow time for both provisioning and testing in the job.

The script checks the APK for the manifest, embedded `assets/index.android.bundle`
and `lib/x86_64/libclearsign_native.so`. It starts a new headless API 35
AVD with KVM, software rendering and snapshots disabled. Every ADB invocation
targets `emulator-5554`. Before sending input, changing guest settings or
installing the APK it verifies the random AVD name, emulator flag and ABI.
It refuses a local or self-hosted run. The script has no device selector.

### Optional draft recovery check

Select **Check payment draft recovery** in the manual workflow, or pass
`-f draft_recovery=true` to `gh workflow run mobile.yml`. It defaults to off.
The flag adds a two-minute budget between the tablet and phone passes.
Use `--draft-recovery` directly only on the fresh offline API 35 AOSP
guest above. The host tests use synthetic windows and UI trees.

The check reloads the public ENS mismatch and taps the list import. Two
consecutive focus checks must identify DocumentsUI's PickActivity. The
driver rechecks focus before sending Back once. It avoids inspecting the
picker, selecting a document or granting permissions. Each app dump is
bracketed by focus checks. A mixed or foreign UI tree fails the check.

Both original editor strings must survive cancellation. The list notice
and disabled **Compare files** must survive an attempted tap with no report
or hash. **Use previous text** must enable comparison and leave the report
empty for two fresh checks. Only an explicit comparison may restore the
same recipient difference, BLIND warning, finding and full hash. Clear must
leave both editors empty, Compare disabled and the example available.
Every action requires two fresh observations with matching button bounds.
Success adds `draftRecovery` to `result.json`
without adding screenshots or exported XML. Any failure stops the run.
Use the [manual checks](../../README.md#repeat-the-native-and-device-checks)
for compact layout, speech, independent errors and oversized replacements.

## What a pass establishes

The runner enables airplane mode and disables Wi-Fi and mobile data on
the guest before installation. It requires one offline reading before
installing the APK. After installation it reapplies all three settings
and waits for **two consecutive offline readings one second apart** before
starting the activity. Each reading requires airplane mode enabled and
exactly one `Active default network: none` line from Android. A failed
probe resets the count. Each prelaunch polling phase has a 30-second limit.

Once the activity starts, the runner checks immediately and again before
accepting each checkpoint. A failed isolation check aborts the run without
retrying, changing the radios or saving the current frame. These checks
sample the guest's reported network state. They cannot establish whether
the app attempted network access.

The runner sets and reads back **1080 × 2160 at 160 dpi** before installing
the APK. It checks portrait rotation and screenshot dimensions. The first
ten checkpoints use the wide layout so the editors, controls and required
report fields must be visible together. The tablet pass never scrolls.
Both layouts use current control bounds and neither types into the editors.

### Review tab · public Bybit record

Before the first tap, two fresh views must agree on the bounds of one
enabled, clickable **Load attack example** button. The runner checks the
foreground activity and network isolation again before tapping once. If
the record never appears, the report distinguishes an empty editor, a
placeholder, malformed or ambiguous JSON and a different record. It
does not include the editor text or parser error.

| Checkpoint | Required observation |
| --- | --- |
| ready | `Rust engine loaded. Reviews stay on this device.`, chain 1, empty JSON editor and `The exact review appears here` |
| example | `Load attack example` loads the complete [public Bybit record](../../assets/fixtures/bybit-safe-tx.json) without a verdict |
| reviewed | `Review transaction` yields `CRITICAL`, `Do not approve this transaction`, `SIGNING HASH`, `Matches record`, `Safe v1.1.x or v1.2.0` and `Domain is not chain-bound` |
| cleared | Tapping `v1.3+` restores the empty result and removes the verdict, findings and result hash while the input remains |
| refused | Reviewing again shows `REFUSED`, `Review refused` and the wrong-domain explanation with no result hash |
| reset | Tapping `Auto` clears the refusal and restores the empty result |

The reviewed screen must display the standalone signing hash
`0xb3476d061aeb8fc1d605a873c483a2402d88a68a9cdd1a8b47655dd55ba004f8`.
The editor's copy cannot satisfy this check. It also requires
`#1 SAFE_DELEGATECALL`, `#2 SIGNATURE_NOT_CHAIN_BOUND`, `#3 COMPARE_SAFE_TX_HASH`,
the unbound chain 1 label, nonce 71, operation `DELEGATECALL` and selector
`0xa9059cbb`.

### Payments tab · public ENS batch, nonce 250

After `reset`, tap the tab labelled **Payments** in the same installed APK.
Every tablet Payments checkpoint requires **Compare payments** and exactly two
visible editors labelled **Payment list JSON** and **Proposed Safe JSON**.
The example buttons run the comparison automatically. The four standard
checkpoints below require no tap on **Compare files**.

| Checkpoint | Action and required observation |
| --- | --- |
| payments-ready | The tab opens with empty editors, `No comparison yet` and the enabled `Load payment example` button shown as **Try ENS example**. |
| payments-changed | Tap `Load payment example`. Require `1 difference found`, `Payment 1 · recipient`, both full addresses below and the confirmed BLIND report. |
| payments-matched | Tap `Use matching list`. Require `No payment differences`, the same BLIND report and no stale difference. |
| payments-cleared | Tap `Clear payments`. Require empty editors and `No comparison yet`. Reject any remaining result, severity, signing hash or difference. |

Only the first recipient of the [payment list](../../assets/fixtures/payments.json)
changes from a final `6` to `7`. The [proposal](../../assets/fixtures/safe-250.json)
stays unchanged. The standalone WebAssembly app's `cs_payments` output for
the [canonical examples](../../../signing-core/crates/clearsign-api/examples)
gives these exact, case-sensitive values in list → proposal order.

- Payment list · `0x75d91395Cd36F24f990BBDe69993CB20B96eCfa7`
- Safe proposal · `0x75d91395CD36f24f990bbdE69993cB20B96EcFa6`

Both reports must expose the `review-result` test ID, `BLIND`,
`Taldoko cannot fully interpret this`, `SIGNING HASH`,
`Matches record`, `#1 SELECTOR_IS_NOT_BEHAVIOUR` and the standalone signing hash
`0xa2fd32d2dc43d5d94e48be271926631f70b7065cd778c6a5fe91af47684b9beb`.
The sample list comes from the proposal. Agreement cannot demonstrate
independent authorization, contract behavior or delivery.

### Compact phone · same installation

The [manual workflow](../../../.github/workflows/mobile.yml#L93-L113)
runs both passes in one command. After `payments-cleared`, the runner
force-stops the package, keeps **1080 × 2160 px**, changes density to
**480 dpi** and verifies both settings. The nominal display is **360 × 720 dp**
before system insets. Android must report a cold start of MainActivity on
the same AVD. There is no reinstall, app data reset or radio change.
The runner checks isolation around the restart, on every phone poll,
around any swipe and before accepting each image.

| Required PNG | Evidence in a single viewport |
| --- | --- |
| `phone-review.png` | The Taldoko header, native Rust banner, `Review the signed fields`, `Load attack example` and `Clear transaction` appear in vertical order. Both controls and the Payments tab are enabled and clickable. Tap Payments. |
| `phone-payments.png` | `Compare payments` appears above the enabled `Load payment example` button shown as **Try ENS example**. `Clear payments` is also reachable. Tap the example once. |
| `phone-payments-changed.png` | Require the `payment-result` marker, `1 difference found`, four proposed transfers on chain 1, the stop warning, `Payment 1 · recipient` and both exact checksummed addresses under their respective labels, list first. |

The first two views establish [the stacked layout](../../src/app/index.tsx#L34)
and access to the example. The third checks the [visible difference card](../../src/components/PaymentResult.tsx#L20-L40).
Editors outside the viewport may be absent. Every exposed editor must still
match its expected empty state or pinned public input. The phone evidence
does not establish a full verdict, signing hash or complete findings.
Those assertions remain mandatory on the tablet.

The [Payments screen](../../src/app/payments.tsx#L85-L101) normally scrolls
to the result itself. Only two consecutive dumps requesting the same movement
can trigger a drag in the panel margin. The runner needs a pinned example
input and example or comparison control, or a low difference heading.
It allows at most three drags. A refusal, contradictory verdict, missing
recipient at timeout or failed isolation check fails the run. The runner
never substitutes an input screen for the difference card.

## Evidence and failures

Read the exit status and the printed path under
`mobile/device-qa/android-emulator/runs/smoke-*/`. A completed run has
`result.json`, nine tablet PNG/XML pairs and three distinct phone PNGs.
Phone XML stays in memory on the host. The JSON records the APK SHA-256,
system image, all 13 completed checks, phone dimensions, density and
per-image phone SHA-256 digests. It also records the final
status, `signingHash` after the Bybit review and `paymentSigningHash` after
both ENS comparisons pass.

Each image stays in memory until a second fresh UIAutomator dump passes
the same assertions and the guest passes the offline check. Both dumps
must contain only the app package and the expected empty or pinned public
editor contents. Editor text never counts as a report label. Unexpected
inputs, duplicate JSON keys and stale results block capture. Only the optional
draft check opens the picker. Neither path uses the clipboard, a wallet,
private records, keys, funds or logcat.
The workflow uploads only PNGs and `result.json`, including evidence from
completed steps if a later one fails. Check the final status before using them.

Failures exit nonzero. The last missing label or failed command is printed.
Network diagnostics name the phase (`pre-install`, `post-install`,
`post-launch` or the checkpoint) and report the airplane-mode status.
The default network category is `none`, `numeric` (a network ID),
`missing`, `multiple` or `unrecognized`. Only `none` passes. The runner
keeps raw connectivity dumps out of logs and artifacts.

Check the ABI and embedded bundle for APK failures, KVM and available disk
for early exits, and the image and display settings for missing UI labels.
Every SDK command has a timeout. Boot polling has a 240-second budget,
display verification 15 seconds, the first screen 60 seconds and subsequent
screens 30 seconds each, including each automatic payment comparison.
The tablet pass retains its 480-second limit. The phone pass adds at most
180 seconds, including a 15-second display wait and initial view waits of
45, 30 and 45 seconds respectively. The combined limit leaves room for
cleanup inside the workflow's 13-minute timeout. The emulator process
group is stopped on success, error or cancellation and the scratch AVD is
discarded. Previously validated checkpoints remain available on failure.
