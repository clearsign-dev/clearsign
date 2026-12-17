"""Require the complete suite for the allocator in release 2026091000."""

from pathlib import Path
import os
import sys
import unittest

EXPECTED_COUNT = 51
ALLOWED_FAILURES = {
    "test_smc.TestSimpleMemoryCorruption.test_delete_type_size_mismatch",
    "test_smc.TestSimpleMemoryCorruption.test_invalid_aligned_sized_delete_large",
    "test_smc.TestSimpleMemoryCorruption.test_invalid_aligned_sized_delete_small",
}


def passed(result, *, deployment):
    return (
        result.testsRun == EXPECTED_COUNT
        and not result.errors
        and not result.skipped
        and not result.expectedFailures
        and not result.unexpectedSuccesses
        and all(deployment and test.id() in ALLOWED_FAILURES for test, _ in result.failures)
    )


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in {"upstream", "deployment"}:
        sys.exit("expected source directory and upstream or deployment")
    deployment = sys.argv[2] == "deployment"
    os.chdir(Path(sys.argv[1]).resolve())
    suite = unittest.defaultTestLoader.discover("test")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not passed(result, deployment=deployment):
        sys.exit(f"{sys.argv[2]} must run all {EXPECTED_COUNT} tests with no unexpected failures")
    if result.failures:
        print(f"{len(result.failures)} allowed failures in disabled C++ delete checks")
