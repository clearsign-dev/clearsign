"""Host release CLI and simulated Alpine serial replies. No guest required."""
import hashlib
from pathlib import Path
import tempfile
import runpy
import shlex
import subprocess
import time
import unittest
from unittest.mock import Mock, patch

with patch("subprocess.Popen", side_effect=AssertionError("unexpected launch")):
    demo = runpy.run_path(str(Path(__file__).with_name("dev_signer_demo.py")))

SAFE_HASH = "0xa62b640da6d5c542052b0aa17fd0a8a549d0a02b48e2e5a0ec06aba49b47df2d"


class AlpineReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        binary = demo["ROOT"] / "signing-core/target/release/clearsign"
        args = shlex.split(demo["DEMO"])
        if args[:2] != ["/mnt/cs/clearsign", "safe-tx"]:
            raise AssertionError("expected only a public review")
        result = subprocess.run([binary, *args[1:]], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=10, env={})
        if result.returncode != 3 or result.stderr:
            raise AssertionError("expected a critical host review")
        cls.review = result.stdout.decode("ascii")

    def console(self, change=lambda s: s, newline="\n"):
        con = Mock()
        con.proc.wait.return_value = 0
        replies = iter([("NET", "/sys/class/net/lo\n", 0), ("ARCH", "aarch64\n", 0),
                        ("MOUNT", "", 0), ("REVIEW", self.review, 3)])

        def expect(needle, deadline):
            if needle == "login:" or con.send.call_args.args == ("root",):
                return needle
            tag, body, status = next(replies)
            echo = con.send.call_args.args[0]
            self.assertNotIn(f"CS_{tag}_", echo)
            self.assertTrue(echo.endswith(f"printf 'CS_%s_EXIT=%s\\n' {tag} \"$?\""))
            reply = f"CS_{tag}_BEGIN\n{body}CS_{tag}_EXIT={status}\n"
            return (echo + "\n" + change(reply) + "localhost:~# ").replace("\n", newline)

        con.expect.side_effect = expect
        return con

    def test_recheck_the_iso_at_boot(self):
        with tempfile.TemporaryDirectory() as tmp:
            iso = Path(tmp) / "guest.iso"
            iso.write_bytes(b"test ISO")
            expected = hashlib.sha256(iso.read_bytes()).hexdigest()
            demo["check_iso"](iso, expected)
            iso.write_bytes(iso.read_bytes() + b" changed")
            with self.assertRaises(RuntimeError):
                demo["check_iso"](iso, expected)

    def test_complete_host_review(self):
        self.assertIn("Safe transaction hash ............ " + SAFE_HASH, self.review.splitlines())
        self.assertIn("[CRITICAL] 1:SAFE_DELEGATECALL - ", self.review)
        self.assertIn("  1:SAFE_DELEGATECALL", self.review.splitlines())
        self.assertIn("\nDO NOT SIGN ", self.review)
        for newline in ("\n", "\r\n"):
            con = self.console(newline=newline)
            demo["exercise"](con, time.monotonic() + 10)
            commands = [c.args[0] for c in con.send.call_args_list]
            self.assertEqual(commands[-1], "poweroff")
            self.assertEqual(commands[-3].count("mount -t vfat -o ro "), 2)
            self.assertIn(demo["DEMO"] + "; printf", commands[-2])
            self.assertNotRegex("\n".join(commands), r"sign-safe-tx|--ack|CLEARSIGN_DEV_ONLY")
            self.assertNotIn("|", commands[-2])

    def test_fail_closed(self):
        for old, new in [
            ("/sys/class/net/lo\n", "/sys/class/net/eth0\n/sys/class/net/lo\n"),
            ("aarch64", "x86_64"), ("MOUNT_EXIT=0", "MOUNT_EXIT=1"),
            ("CS_REVIEW_BEGIN\n" + self.review + "CS_REVIEW_EXIT=3\n", ""),  # echo only
            ("CS_REVIEW_EXIT=3\n", ""), ("EXIT=3", "EXIT=0"), ("EXIT=3", "EXIT=30"),
            ("CS_REVIEW_BEGIN", "CS_REVIEW_BEGIN\nCS_REVIEW_BEGIN"),
            ("CS_REVIEW_EXIT=3\n", "CS_REVIEW_EXIT=3\nCS_REVIEW_EXIT=0"),
            ("CS_REVIEW_EXIT=3\n", "CS_REVIEW_EXIT=3"),
            (SAFE_HASH, SAFE_HASH[:-1] + "0"), ("1:SAFE_DELEGATECALL", "SAFE_DELEGATECALL"),
            ("DO NOT SIGN", "SIGN"), (self.review, self.review * 2),
        ]:
            with self.subTest(change=old[:16]):
                con = self.console(lambda s: s.replace(old, new))
                with self.assertRaises(RuntimeError):
                    demo["exercise"](con, time.monotonic() + 10)
                con.proc.wait.assert_not_called()

    def test_shutdown_is_mandatory(self):
        con = self.console()
        con.proc.wait.return_value = 1
        with self.assertRaises(RuntimeError):
            demo["exercise"](con, time.monotonic() + 10)
        con = self.console()
        con.proc.wait.side_effect = subprocess.TimeoutExpired("poweroff", 1)
        with self.assertRaises(subprocess.TimeoutExpired):
            demo["exercise"](con, time.monotonic() + 10)


if __name__ == "__main__":
    unittest.main()
