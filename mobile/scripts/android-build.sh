#!/usr/bin/env bash
# Run in the generated Android project. Gradle can report "plugin not found"
# even when only the Plugin Portal marker is unavailable on a runner.
set -euo pipefail
scripts=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export TALDOKO_GRADLE_REPO="$work/repo"

# This version is a self-contained JAR. Recheck the marker, Gradle metadata
# and runtime dependencies if React Native changes it.
sha=78b86a47dfdf7697c9bd15da78983fd80da7247d6e02fc106bdf07e0388b60a8
version=1.0.0
name="foojay-resolver-$version.jar"
coord="foojay-resolver/$version"
dir="$TALDOKO_GRADLE_REPO/org/gradle/toolchains/$coord"
mkdir -p "$dir"
fetch() {
  curl --disable --fail --show-error --silent --location --proto '=https' \
    --retry 2 --max-time 45 --connect-timeout 10 --max-filesize 1048576 \
    --output "$dir/$name" "$1"
}
# Both URLs are Gradle's own. Only a transport failure gets another attempt.
fetch "https://plugins-artifacts.gradle.org/org.gradle.toolchains/$coord/$sha/$name" ||
  fetch "https://plugins.gradle.org/m2/org/gradle/toolchains/$coord/$name"
(cd "$dir" && printf '%s  %s\n' "$sha" "$name" | shasum -a 256 -c -)

tasks=(assembleRelease)
if [[ ${CHECK_APP_BUNDLE:-0} == 1 ]]; then
  tasks+=(bundleRelease)
fi
./gradlew --init-script "$scripts/foojay.init.gradle" "${tasks[@]}"
