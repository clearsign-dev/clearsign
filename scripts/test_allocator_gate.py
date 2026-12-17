import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / "platform/grapheneos/check-deployment-tests.py"
spec = importlib.util.spec_from_file_location("allocator_gate", path)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class NamedTest:
    def __init__(self, name):
        self.name = name

    def id(self):
        return self.name


class AllocatorGateTests(unittest.TestCase):
    def test_only_the_complete_pinned_suite_passes(self):
        for count in (0, 4, 50, 51, 52):
            result = unittest.TestResult()
            result.testsRun = count
            for deployment in (True, False):
                with self.subTest(count=count, deployment=deployment):
                    self.assertEqual(gate.passed(result, deployment=deployment), count == 51)

    def test_only_known_cpp_assertion_failures_are_allowed(self):
        result = unittest.TestResult()
        result.testsRun = 51
        result.failures = [(NamedTest(name), "failure") for name in gate.ALLOWED_FAILURES]
        self.assertTrue(gate.passed(result, deployment=True))
        self.assertFalse(gate.passed(result, deployment=False))
        result.failures.append((NamedTest("test_smc.TestSimpleMemoryCorruption.test_write_after_free"), "failure"))
        self.assertFalse(gate.passed(result, deployment=True))

    def test_errors_and_skipped_tests_are_rejected(self):
        for field in ["errors", "skipped", "expectedFailures", "unexpectedSuccesses"]:
            result = unittest.TestResult()
            result.testsRun = 51
            setattr(result, field, [(NamedTest(next(iter(gate.ALLOWED_FAILURES))), "error")])
            self.assertFalse(gate.passed(result, deployment=True))
