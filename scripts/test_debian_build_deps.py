"""Check the pinned-container package bootstrap without using a mirror or Docker."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "signing-core/scripts/debian-build-deps.sh"


class DebianBuildDeps(unittest.TestCase):
    def exercise(self, failure, expected, ok=False):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            apt = work / "apt-get"
            apt.write_text("""#!/bin/bash
set -eu
test "$DEBIAN_FRONTEND" = noninteractive
case "$*" in
    '-o Acquire::Retries=0 -o APT::Update::Error-Mode=any -qq update') stage=update ;;
    '-o Acquire::Retries=0 -o APT::Update::Error-Mode=any -qq install -y --download-only --no-install-recommends foo bar') stage=fetch ;;
    '-o Acquire::Retries=0 -qq install -y --no-download --no-install-recommends foo bar') stage=install ;;
    *) exit 22 ;;
esac
echo "$stage" >> log
if [[ "$stage" == "$FAIL" ]]; then exit 100; fi
if [[ "$FAIL" == retry && "$stage" != install && ! -e "$stage" ]]; then
    touch "$stage"
    exit 100
fi
""")
            delay = work / "sleep"
            delay.write_text('#!/bin/bash\necho "delay-$1" >> log\n')
            for command in (apt, delay):
                command.chmod(0o755)
            result = subprocess.run(
                ["/bin/bash", SCRIPT, "foo", "bar"], cwd=work,
                env=dict(PATH=directory + os.pathsep + "/usr/bin:/bin", FAIL=failure),
                stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
            )
            self.assertEqual(result.returncode == 0, ok, result.stderr)
            self.assertEqual((work / "log").read_text().splitlines(), expected.split())

    def test_only_network_stages_retry(self):
        self.exercise("", "update fetch install", ok=True)
        self.exercise("retry", "update delay-2 update fetch delay-2 fetch install", ok=True)
        self.exercise("install", "update fetch install")

    def test_failed_fetch_stops_before_install(self):
        self.exercise("update", "update delay-2 update delay-4 update delay-6 update")
        self.exercise("fetch", "update fetch delay-2 fetch delay-4 fetch delay-6 fetch")


if __name__ == "__main__":
    unittest.main()
