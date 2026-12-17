#!/usr/bin/env bash
# Run in the generated Android project. React Native resolves this plugin
# while loading settings, before any application tasks run.
set -euo pipefail
log=$(mktemp)
trap 'rm -f "$log"' EXIT
plugin=org.gradle.toolchains.foojay-resolver-convention

for attempt in 1 2 3; do
  options=(assembleRelease)
  # Rehearse bundle packaging without uploading or using a publisher key.
  if [[ ${CHECK_APP_BUNDLE:-0} == 1 ]]; then
    options+=(bundleRelease)
  fi
  if (( attempt > 1 )); then
    # Expire Gradle's cached negative resolution on the same runner.
    options+=(--refresh-dependencies)
  fi
  if ./gradlew "${options[@]}" 2>&1 | tee "$log"; then
    exit 0
  else
    results=("${PIPESTATUS[@]}")
  fi
  if (( results[1] != 0 )); then exit "${results[1]}"; fi
  if (( attempt == 3 )) ||
     ! grep -Fq "Plugin [id: '$plugin', version: '1.0.0'] was not found" "$log" ||
     ! grep -Fq "could not resolve plugin artifact '$plugin:$plugin.gradle.plugin:1.0.0'" "$log"; then
    exit "${results[0]}"
  fi
  echo "::warning::Gradle could not resolve $plugin 1.0.0. Retrying after $((attempt * 20)) seconds."
  sleep "$((attempt * 20))"
done
