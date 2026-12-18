import io
import subprocess
import unittest
from unittest.mock import patch

from audit_dependencies import ADVISORY, REGISTRY, audit, audit_options


def package(version):
    return {"name": "crypto-bigint", "version": version, "source": REGISTRY}


def graph(text):
    return subprocess.CompletedProcess(["cargo", "tree"], 0, stdout=text)


class DependencyTests(unittest.TestCase):
    current = package("0.7.12")
    optional = package("0.5.5")
    good = graph("clearsign v0.1.8\ncrypto-bigint v0.7.12\ncrypto-bigint v0.7.12 (*)\n")

    def options(self):
        return audit_options("signing-core", [self.current, self.optional])

    @patch("audit_dependencies.subprocess.run")
    def test_only_known_optional_package_gets_an_exception(self, run):
        for workspace in ("signing-core", "signing-core/bench"):
            with self.subTest(workspace=workspace):
                run.reset_mock()
                run.return_value = self.good
                self.assertEqual(audit_options(workspace, [self.current, self.optional]),
                                 ["--ignore", ADVISORY])
                self.assertEqual(run.call_count, 2)
                for index, call in enumerate(run.call_args_list):
                    cmd = call.args[0]
                    self.assertTrue(call.kwargs["check"])
                    self.assertIn("--locked", cmd)
                    self.assertIn("--workspace", cmd)
                    self.assertEqual(cmd[cmd.index("--target") + 1], "all")
                    self.assertEqual("--all-features" in cmd, bool(index))
        run.reset_mock()
        self.assertEqual(audit_options("signing-core", [self.current]), [])
        run.assert_not_called()

    @patch("audit_dependencies.subprocess.run")
    def test_tree_must_succeed_on_both_runs(self, run):
        run.side_effect = [self.good, subprocess.CalledProcessError(101, "cargo")]
        with self.assertRaises(subprocess.CalledProcessError):
            self.options()

    @patch("audit_dependencies.subprocess.run")
    def test_empty_invalid_or_unreviewed_tree_blocks_audit(self, run):
        for row in ("", "unrelated v1.2.3", "crypto-bigint !", "crypto-bigint v0.5.5",
                    "crypto-bigint v0.7.12\ncrypto-bigint v0.5.5 (*)",
                    "crypto-bigint v0.7.99", "crypto-bigint v0.7.12 (local)"):
            with self.subTest(row=row):
                run.side_effect = [self.good, graph(row)]
                with self.assertRaises(ValueError):
                    self.options()

    def test_exception_cannot_cover_another_lockfile_source_or_version(self):
        for item in (package("0.5.4"), package("0.7.8"), package("0.8.1"),
                     package("0.7.12-rc"), dict(self.optional, source="path+local")):
            with self.assertRaises(ValueError):
                audit_options("signing-core", [self.current, self.optional, item])
        for workspace in ("signing-core/fuzz", "desktop/src-tauri"):
            with self.assertRaises(ValueError):
                audit_options(workspace, [self.current, self.optional])
        with self.assertRaises(ValueError):
            audit_options("signing-core", [self.optional])

    @patch("audit_dependencies.subprocess.run")
    def test_incomplete_yank_checks_fail_even_on_exit_zero(self, run):
        for message in ("warning: couldn't update crates.io index: offline",
                        "warning: couldn't open crates.io index: locked",
                        "error: couldn't check if the package is yanked: missing"):
            with self.subTest(message=message), patch("sys.stderr", new_callable=io.StringIO) as log:
                run.return_value = subprocess.CompletedProcess(["cargo", "audit"], 0, stderr=message)
                with self.assertRaisesRegex(ValueError, "incomplete yanked-crate check"):
                    audit("desktop/src-tauri")
                self.assertEqual(log.getvalue(), message)

    @patch("audit_dependencies.subprocess.run")
    def test_audit_errors_propagate_and_yanks_block(self, run):
        run.side_effect = subprocess.CalledProcessError(1, "cargo", stderr="1 vulnerability found")
        with patch("sys.stderr", new_callable=io.StringIO) as log:
            with self.assertRaises(subprocess.CalledProcessError):
                audit("desktop/src-tauri")
            self.assertEqual(log.getvalue(), "1 vulnerability found")
        self.assertTrue(run.call_args.kwargs["check"])
        cmd = run.call_args.args[0]
        self.assertNotIn("--ignore", cmd)
        self.assertEqual(cmd[-4:], ["--deny", "unsound", "--deny", "yanked"])


if __name__ == "__main__":
    unittest.main()
