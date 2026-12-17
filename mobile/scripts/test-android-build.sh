#!/usr/bin/env bash
set -euo pipefail
script=$(cd "$(dirname "$0")" && pwd)/android-build.sh
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
cd "$temp"
export PATH="$temp:$PATH"
printf '#!/bin/bash\necho "$1" >> waits\n' > sleep
cat > gradlew <<'STUB'
#!/usr/bin/env bash
echo "$*" >> calls
case "$CASE" in
  ok) exit 0 ;;
  compile) echo 'Compilation failed' >&2; exit 7 ;;
  recover) if [[ -f waits ]]; then exit 0; fi ;;
  later) if [[ -f waits ]]; then exit 8; fi ;;
esac
plugin=org.gradle.toolchains.foojay-resolver-convention
if [[ "$CASE" == other ]]; then plugin=another.plugin; fi
echo "Plugin [id: '$plugin', version: '1.0.0'] was not found in any of the following sources:" >&2
echo "Plugin Repositories (could not resolve plugin artifact '$plugin:$plugin.gradle.plugin:1.0.0')" >&2
exit 9
STUB
chmod +x gradlew sleep
check() {
  rm -f calls waits
  code=0
  CHECK_APP_BUNDLE=0 CASE=$1 bash "$script" > log || code=$?
  [[ $code == "$2" ]]
  [[ $(wc -l < calls) -eq "$3" ]]
  [[ $(head -1 calls) == assembleRelease ]]
  if (( $3 > 1 )); then
    [[ $(grep -cx 'assembleRelease --refresh-dependencies' calls) -eq $(( $3 - 1 )) ]]
    [[ $(paste -sd, waits) == "$4" ]]
  else
    [[ ! -e waits ]]
  fi
  echo "Passed $1"
}
check ok 0 1
check compile 7 1
check other 9 1
check recover 0 2 20
check later 8 2 20
check persistent 9 3 20,40
rm -f calls waits
CHECK_APP_BUNDLE=1 CASE=recover bash "$script" > log
[[ $(wc -l < calls) -eq 2 ]]
[[ $(head -1 calls) == 'assembleRelease bundleRelease' ]]
[[ $(tail -1 calls) == 'assembleRelease bundleRelease --refresh-dependencies' ]]
echo "Passed app bundle retry"
