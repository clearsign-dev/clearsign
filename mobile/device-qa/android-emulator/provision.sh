#!/usr/bin/env bash
# Provision the exact image before Gradle fills the runner's build directory.
set -euo pipefail
: "${ANDROID_HOME:?ANDROID_HOME must name the Android SDK}"
manager=$ANDROID_HOME/cmdline-tools/latest/bin/sdkmanager
image='system-images;android-35;default;x86_64'
system=$ANDROID_HOME/system-images/android-35/default/x86_64/system.img
df -h "$ANDROID_HOME"
"$manager" --sdk_root="$ANDROID_HOME" "platform-tools" "emulator" "$image" </dev/null
if [[ ! -f "$system" || ! -s "$system" ]]; then
  # sdkmanager can exit successfully without leaving the requested image.
  # Try only that package. Never retry a failed installer or an app test.
  echo 'The SDK manager returned success without the API 35 x86_64 system image.' >&2
  df -h "$ANDROID_HOME"
  "$manager" --sdk_root="$ANDROID_HOME" --verbose "$image" </dev/null
fi
if [[ ! -f "$system" || ! -s "$system" ]]; then
  echo "Missing or empty system image at $system" >&2
  if [[ -d "$ANDROID_HOME/system-images" ]]; then
    find "$ANDROID_HOME/system-images" -maxdepth 5 -name system.img -print >&2
  fi
  exit 1
fi
ls -lh "$system"
df -h "$ANDROID_HOME"
