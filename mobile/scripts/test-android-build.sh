#!/usr/bin/env bash
# Exercise the actual digest check with a small stand-in for the JAR.
set -euo pipefail
scripts=$(cd "$(dirname "$0")" && pwd)
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
cd "$temp"
export PATH="$temp:$PATH"
export TMPDIR="$temp/work"
mkdir "$TMPDIR"
printf 'fixture' > payload
pin=$(shasum -a 256 payload | cut -d' ' -f1)
sed -E "s/^sha=[a-f0-9]{64}$/sha=$pin/" "$scripts/android-build.sh" > build.sh
cp "$scripts/foojay.init.gradle" .
cat > curl <<'STUB'
#!/usr/bin/env bash
set -eu
until [[ $1 == --output ]]; do shift; done
printf '%s\n' "$3" >> requests
if [[ $CASE == down || ( $CASE == fallback && $3 == https://plugins-artifacts.* ) ]]; then
  exit 22
fi
cp payload "$2"
if [[ $CASE == damaged ]]; then printf 'x' >> "$2"; fi
STUB
cat > gradlew <<'STUB'
#!/usr/bin/env bash
set -eu
[[ $1 == --init-script && -s $2 && $2 == */foojay.init.gradle ]]
jar=org/gradle/toolchains/foojay-resolver/1.0.0/foojay-resolver-1.0.0.jar
cmp payload "$TALDOKO_GRADLE_REPO/$jar"
shift 2
echo "$*" >> builds
if [[ $CASE == compile ]]; then exit 7; fi
STUB
chmod +x curl gradlew
check() {
  : > requests
  : > builds
  code=0
  CASE=$1 CHECK_APP_BUNDLE=$2 bash build.sh > log 2>&1 || code=$?
  [[ $code == "$3" && $(wc -l < requests) -eq "$4" && $(cat builds) == "$5" ]]
  grep -q "^https://plugins-artifacts.gradle.org/org.gradle.toolchains/foojay-resolver/1.0.0/$pin/" requests
  if (( $4 == 2 )); then
    grep -Fxq 'https://plugins.gradle.org/m2/org/gradle/toolchains/foojay-resolver/1.0.0/foojay-resolver-1.0.0.jar' requests
  fi
  [[ -z $(ls -A "$TMPDIR") ]]
  echo "Passed $1"
}
check apk 0 0 1 assembleRelease
check bundle 1 0 1 'assembleRelease bundleRelease'
check fallback 1 0 2 'assembleRelease bundleRelease'
check down 0 22 2 ''
check damaged 0 1 1 ''
check compile 0 7 1 assembleRelease
