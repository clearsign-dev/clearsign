#!/usr/bin/env bash
# Install build tools only inside the pinned Debian containers. APT 3.0.3 can
# exhaust memory retrying delayed items (Debian #1152704). Give each download
# attempt a new process, and do not retry an interrupted package installation.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
[[ $# -gt 0 ]] || { echo "Expected package names" >&2; exit 2; }

fetch() {
  local attempt
  for attempt in 1 2 3 4; do
    if apt-get -o Acquire::Retries=0 -o APT::Update::Error-Mode=any -qq "$@" >/dev/null; then
      return 0
    fi
    echo "APT fetch attempt $attempt of 4 failed" >&2
    if [[ "$attempt" -lt 4 ]]; then sleep "$((2 * attempt))"; fi
  done
  return 1
}

fetch update
fetch install -y --download-only --no-install-recommends "$@"
apt-get -o Acquire::Retries=0 -qq install -y --no-download --no-install-recommends "$@" >/dev/null
