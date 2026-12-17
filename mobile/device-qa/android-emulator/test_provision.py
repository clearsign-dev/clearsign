"""No SDK or credentials. Use a fake SDK root with spaces."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PROVISION = Path(__file__).with_name("provision.sh")


class ProvisionTests(unittest.TestCase):
    def run_setup(self, mode, expected, calls):
        with tempfile.TemporaryDirectory(prefix="test sdk ") as tmp:
            sdk = Path(tmp)
            tool = sdk / "cmdline-tools/latest/bin/sdkmanager"
            tool.parent.mkdir(parents=True)
            tool.write_text("""#!/usr/bin/env bash
set -euo pipefail
[[ "$1" == "--sdk_root=$ANDROID_HOME" ]]
[[ "${!#}" == 'system-images;android-35;default;x86_64' ]]
path=$ANDROID_HOME/system-images/android-35/default/x86_64
mkdir -p "$path"
if [[ -e "$ANDROID_HOME/calls" ]]; then
  [[ "$2" == '--verbose' && "$#" == 3 ]]
else
  [[ "$2" == 'platform-tools' && "$3" == 'emulator' && "$#" == 4 ]]
fi
echo run >> "$ANDROID_HOME/calls"
case "$MODE" in
  stop) exit 7 ;;
  once) echo image > "$path/system.img" ;;
  recovered) if [[ "$2" == '--verbose' ]]; then echo image > "$path/system.img"; fi ;;
  empty) : > "$path/system.img" ;;
  missing) : ;;
esac
""")
            tool.chmod(0o700)
            result = subprocess.run(["bash", PROVISION], env={**os.environ, "ANDROID_HOME": tmp,
                                     "MODE": mode}, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, expected, result.stderr)
            self.assertEqual(len((sdk / "calls").read_text().splitlines()), calls)

    def test_first_attempt_ready(self):
        self.run_setup("once", 0, 1)

    def test_second_attempt_installs_only_the_missing_image(self):
        self.run_setup("recovered", 0, 2)

    def test_missing_or_empty_image_fails(self):
        for mode in ("missing", "empty"):
            with self.subTest(mode=mode):
                self.run_setup(mode, 1, 2)

    def test_nonzero_exit_stops_immediately(self):
        self.run_setup("stop", 7, 1)


if __name__ == "__main__":
    unittest.main()
