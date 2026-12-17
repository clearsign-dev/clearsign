# ClearSign for iOS and Android

This is the phone and tablet client for the same Rust transaction reviewer used
by the ClearSign desktop app, command-line tool and browser build. The interface
can lay out a result differently; it cannot decode or assign severity itself.

The current mobile input is Safe transaction JSON. The app holds no keys, signs
nothing and does not send the transaction to a ClearSign service.

## Development build

Expo Go cannot load the custom Rust module. Build a native development client:

```sh
npm ci

# macOS with full Xcode
./scripts/build-rust.sh ios
npx expo run:ios

# Android SDK/NDK with cargo-ndk installed
./scripts/build-rust.sh android
npx expo run:android
```

Run `npm run typecheck` and `npx expo-doctor` before submitting a change. CI
builds the Rust libraries and both native applications from clean runners.

`npm run audit` tests the audit checker and requires a clean production
dependency report. There are no advisory exceptions. Run `npm audit` as well
to include development dependencies. Expo fingerprinting uses a scoped
`minimatch` override. Recheck it when upgrading Expo.

The [browser preview](https://clearsign-dev.github.io/clearsign.dev/) also
compares payment lists and pairs of Safe records. The native client currently
reviews one record at a time.

For an offline check on Android and iOS hardware, follow the
[physical-device smoke test](device-qa/README.md). It includes public examples,
an optional Android Maestro flow and a local evidence template.

The [mobile workflow](../.github/workflows/mobile.yml) builds both apps on
changes to mobile inputs. Run it manually to exercise the installed APK
in a [disconnected Android emulator](device-qa/android-emulator/README.md)
and check the engine banner in a [fresh iPhone simulator](device-qa/ios-simulator/README.md).
Each manual attempt keeps screenshots and a JSON record for seven days.
Only the Android test exercises transaction review. Neither run tests a
physical phone, a store-signed build or a hardware wallet.

## Native boundary

`clearsign-native` exposes a caller-owned C buffer API. iOS links its generated
XCFramework directly. Android loads the same crate as a shared library through
a small JNI adapter. Both return Review API v1 JSON from `clearsign-api`.
The native boundary publishes and enforces the same one-megabyte record limit as
the Rust parser, and each structured finding carries its canonical acknowledgement
number.

Generated `ios/`, `android/`, XCFramework and `.so` files are ignored. They are
build products, not source or release artifacts.
