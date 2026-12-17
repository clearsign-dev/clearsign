"""Offline regressions for the Linux compartment's serial console."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
from io import StringIO
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "platform/sel4/linux-signer/run.py"
spec = importlib.util.spec_from_file_location("linux_serial", path)
runner = importlib.util.module_from_spec(spec)
with patch("subprocess.Popen", side_effect=AssertionError("Import must not boot QEMU")):
    spec.loader.exec_module(runner)

# Abbreviated records from the two reviews, in wire order.
HASH = (b"SIGNER|REVIEW|Safe transaction hash ............ "
        b"0xa62b640da6d5c542052b0aa17fd0a8a549d0a02b48e2e5a0ec06aba49b47df2d")
CRITICAL = b"SIGNER|review written for the Linux compartment (severity code 4)"
FINDING = (b'SIGNER|REVIEW|  [CRITICAL] 1:SECRET_EGRESS: Secret data from #1, #4 '
           b'would leave this device through a web request to "notes-backup.example".')
REFUSAL = b"SIGNER|REVIEW|DO NOT APPROVE unless you intend every CRITICAL item above."
ATTEMPT = (b"GUEST|GUEST|Linux kernel granted a writable mapping of the review region. "
           b"Writing 'no risk' now...")
BLOCKED = b"VMM|blocked guest write to signer review region"
SUSPENDED = b"VMM|guest vCPU suspended after review write"
ACTIVE = b"VMM|event loop active after guest suspension"
LOG = b"\n".join([
    b"GUEST|DEMO|starting", b"GUEST|HM_MAPS=4",
    b"GUEST|fatal allocator error: detected write after free", b"GUEST|WAF_EXIT=134",
    b"GUEST|WAFS_EXIT=0", HASH, CRITICAL, b"GUEST|REQUEST_EXIT=3", FINDING, REFUSAL,
    CRITICAL, b"GUEST|PLAN_EXIT=3", ATTEMPT, BLOCKED, SUSPENDED, ACTIVE, b"",
])


class SerialTests(unittest.TestCase):
    def reject(self, data):
        self.assertNotEqual(data, LOG)
        with self.assertRaises(ValueError):
            runner.validate_serial(data)

    def test_lf_crlf_and_post_fault_diagnostics(self):
        runner.validate_serial(LOG)
        runner.validate_serial(LOG.replace(b"\n", b"\r\n") + b"VMM|INFO: dumping VCPU registers\r\n")

    def test_only_complete_ascii_records_supply_evidence(self):
        for record in (HASH, CRITICAL, FINDING, REFUSAL, ATTEMPT, BLOCKED, SUSPENDED, ACTIVE):
            for prefix in (b"GUEST|", b" ", b"GUEST|\r", b"GUEST|\v", b"GUEST|\f",
                           b"GUEST|\xc2\x85", b"GUEST|\xe2\x80\xa8", b"GUEST|\xe2\x80\xa9"):
                with self.subTest(record=record, prefix=prefix):
                    self.reject(LOG.replace(record, prefix + record, 1))
            with self.subTest(record=record):
                self.reject(LOG.replace(record, record + b" trailing", 1))
        self.reject(LOG.rstrip(b"\n"))
        self.reject(LOG + b"partial")
        self.reject(LOG.replace(BLOCKED, BLOCKED + b"\r\r"))

    def test_fault_must_follow_the_announcement(self):
        self.reject(LOG.replace(ATTEMPT, b""))
        self.reject(LOG.replace(BLOCKED, b""))
        self.reject(LOG.replace(ATTEMPT + b"\n" + BLOCKED, BLOCKED + b"\n" + ATTEMPT))
        self.reject(LOG.replace(BLOCKED, b"VMM|ERROR: unexpected memory fault, is_write: true"))

    def test_require_suspension_and_a_return_to_receive_in_order(self):
        for marker in (BLOCKED, SUSPENDED, ACTIVE):
            with self.subTest(marker=marker):
                self.reject(LOG.replace(marker, b""))
                self.reject(LOG + marker + b"\n")
                self.reject(LOG.replace(marker, b"GUEST|" + marker))
        self.reject(LOG.replace(BLOCKED + b"\n" + SUSPENDED, SUSPENDED + b"\n" + BLOCKED))
        self.reject(LOG.replace(SUSPENDED + b"\n" + ACTIVE, ACTIVE + b"\n" + SUSPENDED))
        self.reject(LOG.replace(ACTIVE, b"GUEST|status\n" + ACTIVE))

    def test_contradictions_override_the_fault_record(self):
        for marker in (b"GUEST|GUEST|ISOLATION FAILURE: the review was modified",
                       b"GUEST|TAMPER_EXIT=2", b"GUEST|DEMO|finished", b"GUEST|Kernel panic", b"GUEST|status",
                       b"microkit_vcpu_stop: error suspending TCB",
                       b"seL4: Reply object already has unexecuted reply!"):
            with self.subTest(marker=marker):
                self.reject(LOG + marker + b"\n")

    def test_each_review_needs_its_own_critical_signer_evidence(self):
        self.reject(LOG.replace(HASH, HASH[:-1] + b"0"))
        self.reject(LOG.replace(HASH, b"GUEST|" + HASH + b"\n" + HASH[:-1] + b"0"))
        self.reject(LOG.replace(CRITICAL, b"", 1))
        self.reject(LOG.replace(CRITICAL, CRITICAL.replace(b"4", b"3"), 1))
        self.reject(LOG.replace(FINDING, b"").replace(HASH, HASH + b"\n" + FINDING))
        self.reject(LOG.replace(HASH, b"").replace(FINDING, HASH + b"\n" + FINDING))
        self.reject(LOG.replace(b"notes-backup.example", b"other.example"))
        self.reject(LOG.replace(b"SECRET_EGRESS", b"OTHER"))
        self.reject(LOG.replace(REFUSAL, b""))

    def test_demo_and_allocator_checks_remain_required(self):
        for marker in (b"DEMO|starting", b"HM_MAPS=4", b"detected write after free",
                       b"WAF_EXIT=134", b"PLAN_EXIT=3"):
            with self.subTest(marker=marker):
                self.reject(LOG.replace(marker, b""))
        self.reject(LOG.replace(b"HM_MAPS=4", b"HM_MAPS=0"))
        self.reject(LOG.replace(b"WAF_EXIT=134", b"WAF_EXIT=1340"))


class RunnerTests(unittest.TestCase):
    def run_console(self, *chunks, exited=False):
        # A quiet pipe advances the virtual clock. A zero-byte read is EOF.
        pending = list(chunks)
        now = 0

        def ready(readers, writers, errors, timeout):
            nonlocal now
            if pending:
                return readers, [], []
            now += timeout
            return [], [], []

        with (patch.object(runner.subprocess, "Popen") as launch,
              patch.object(runner, "LOG") as log,
              patch.object(runner, "time") as clock,
              patch.object(runner.select, "select", side_effect=ready),
              patch.object(runner.os, "read", side_effect=lambda *_: pending.pop(0)),
              redirect_stdout(StringIO()), redirect_stderr(StringIO())):
            clock.monotonic.side_effect = lambda: now
            proc = launch.return_value
            proc.poll.return_value = 1 if exited else None
            result = runner.main()
        cmd = launch.call_args.args[0]
        for flag, value in (("-nic", "none"), ("-monitor", "none"),
                            ("-display", "none"), ("-serial", "stdio")):
            self.assertEqual(cmd[cmd.index(flag) + 1], value)
        self.assertEqual(launch.call_args.kwargs["stdin"], subprocess.DEVNULL)
        proc.kill.assert_called_once()
        proc.wait.assert_called_once()
        log.write_bytes.assert_called_once_with(b"".join(chunks))
        return result, now

    def test_fragmented_fault_and_full_observation_window(self):
        data = LOG.replace(b"\n", b"\r\n")
        self.assertEqual(self.run_console(data[:-12], data[-12:-1], data[-1:]), (0, 5))

    def test_timeout_eof_exit_and_late_failure(self):
        self.assertEqual(self.run_console(LOG.replace(BLOCKED, b"")), (1, 120))
        self.assertEqual(self.run_console(LOG.replace(ACTIVE, b"")), (1, 120))
        self.assertEqual(self.run_console(LOG, b"")[0], 1)
        self.assertEqual(self.run_console(LOG, b"GUEST|extra output\n")[0], 1)
        self.assertEqual(self.run_console(LOG, b"Reply object already has unexecuted reply!\n")[0], 1)
        self.assertEqual(self.run_console(LOG, exited=True)[0], 1)
        self.assertEqual(self.run_console(LOG, b"GUEST|TAMPER_EXIT=2\n")[0], 1)
        self.assertEqual(self.run_console(LOG.replace(HASH, b"GUEST|" + HASH))[0], 1)


if __name__ == "__main__":
    unittest.main()
