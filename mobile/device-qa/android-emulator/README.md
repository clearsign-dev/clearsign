# Android Release smoke test on GitHub

Run on a fresh **GitHub-hosted Ubuntu 24.04 x86_64** job after building ClearSign.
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
```

The tests use an in-memory SDK stand-in, synthetic UI dumps and a dummy ZIP.
They also check the package ID and the public example in this checkout.

**Only in the disposable GitHub job**, use a Bash step after the existing
Android release build. The runner can fetch the emulator and AOSP image
before the guest goes offline. The SDK setup uses the runner's existing
[sdkmanager](https://developer.android.com/tools/sdkmanager).

```bash
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
test "${RUNNER_ENVIRONMENT:-}" = github-hosted
test "$(uname -sm)" = "Linux x86_64"
test -c /dev/kvm
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
  sudo setfacl -m "u:$(id -un):rw" /dev/kvm
fi
timeout --kill-after=30s 8m "$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager" \
  --sdk_root="$ANDROID_HOME" "platform-tools" "emulator" \
  "system-images;android-35;default;x86_64" </dev/null
timeout --kill-after=30s 10m python3 -B mobile/device-qa/android-emulator/smoke.py \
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

## What a pass establishes

The guest uses airplane mode with Wi-Fi and mobile data disabled. The script
checks for airplane mode and no active default network before launch and at
each UI checkpoint. Only the guest's network settings change. This checks
offline operation without making any claim about attempted network access.

The display is 1080 × 2160 at 160 dpi. This deliberately exercises the
reviewer's wide layout, keeping both columns in one UIAutomator dump.
Phone scrolling, touch ergonomics and real hardware remain manual checks.
Taps use current bounds from the app's text or accessibility labels.

| Checkpoint | Required observation |
| --- | --- |
| ready | `Rust engine loaded. Reviews stay on this device.`, chain 1, empty JSON editor and `The exact review appears here` |
| example | `Load attack example` loads the complete [public Bybit record](../../assets/fixtures/bybit-safe-tx.json) without a verdict |
| reviewed | `Review transaction` yields `CRITICAL`, `Do not approve this transaction`, `SIGNING HASH`, `Matches record`, `Safe v1.1.x` and `Domain is not chain-bound` |
| cleared | Tapping `v1.3+` restores the empty result and removes the verdict, findings and result hash while the input remains |
| refused | Reviewing again shows `REFUSED`, `Review refused` and the wrong-domain explanation with no result hash |
| reset | Tapping `Auto` clears the refusal and restores the empty result |

The reviewed screen must display the standalone signing hash
`0xb3476d061aeb8fc1d605a873c483a2402d88a68a9cdd1a8b47655dd55ba004f8`.
The editor's copy cannot satisfy this check. It also requires
`#1 SAFE_DELEGATECALL`, `#2 SIGNATURE_NOT_CHAIN_BOUND`, `#3 COMPARE_SAFE_TX_HASH`,
the unbound chain 1 label, nonce 71, operation `DELEGATECALL` and selector
`0xa9059cbb`.

## Evidence and failures

Read the exit status and the printed path under
`mobile/device-qa/android-emulator/runs/smoke-*/`. A completed run has
`result.json` and a PNG/XML pair for each checkpoint after `ready`.
The JSON records the APK SHA-256, image, completed checks, signing hash
when verified and final status. Only a matching ClearSign foreground
hierarchy with the pinned public JSON can trigger a capture. No clipboard,
file picker, wallet, private records, keys, funds or logcat are used.
The script does not upload anything. Artifacts on a hosted runner disappear
with the job unless separately retained.

Failures exit nonzero. The last missing label or failed command is printed.
Check the ABI and embedded bundle for APK failures, KVM and available disk
for early exits, and the image and display settings for missing UI labels.
Every SDK command has a timeout. Boot polling has a 240-second budget,
the first screen 60 seconds and subsequent screens 30 seconds each.
The overall script budget is 480 seconds plus cleanup. The emulator process
group is stopped on success, error or cancellation and the scratch AVD is
discarded. Previously validated checkpoints remain available on failure.
