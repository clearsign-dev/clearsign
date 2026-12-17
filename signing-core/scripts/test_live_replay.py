"""Offline integration tests for the public replay helper. No SDK, build or network."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("against-real-transactions.sh")
FIRST = "0x1Db92e2EeBC8E0c075a02BeA49a2935BcD2dFCF4"
BASE = "https://api.safe.global/tx-service/eth/api/v1/safes/"
LIMIT = 16 * 1024 * 1024
HASH = "0x" + "ab" * 32

# These doubles only run in a temporary project. PATH has no real curl.
CURL = r'''
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
with open("fetches", "a") as log:
    print(json.dumps(args), file=log)
safe = args[-1].split("/")[-3]
mode = os.environ["MODE"]
digest = "0x" + safe[2:].upper().ljust(64, "A")
item = {"safe": safe, "safeTxHash": digest, "nonce": 4}
items = [item]
if mode == "replace" and safe.startswith("0x1Db"):
    items.append(dict(item, safeTxHash="0x" + "b" * 64))
body = json.dumps({"results": items, "next": "https://example.invalid/never"}).encode()
if Path("response").exists():
    body = Path("response").read_bytes()
if mode == "late" and safe.startswith("0xA7A"):
    body = b'{"results":[]}'
if mode in ("limit", "over") and safe.startswith("0x1Db"):
    body = body.ljust(16 * 1024 * 1024 + int(mode == "over"))
sys.stdout.buffer.write(body + b"\n" + os.environ.get("STATUS", "200").encode())
sys.exit(int(os.environ.get("CURL_EXIT", "0")))
'''

REVIEWER = r'''
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
with open("reviews", "a") as log:
    print(json.dumps(args), file=log)
tx = json.loads(Path(args[1]).read_text())
digest = tx["safeTxHash"].lower()
code = {"1db": 0, "a7a": 2, "e1a": 3, "2eb": 3, "6f4": 2, "c33": 0}[tx["safe"][2:5].lower()]
mode = os.environ["MODE"]
line = "Hash in the file ................. matches the one computed here, " + digest
if mode == "wrong":
    line = line[:-1] + "0"
elif mode == "suffix":
    line += "0"
elif mode == "embedded":
    line = "unverified " + line
elif mode == "duplicate":
    print(line)
elif mode == "none":
    line = "Hash computed from the fields .... " + digest
elif mode == "refusal":
    code = 1
elif mode == "crash":
    code = 70
print(line, file=sys.stderr if mode == "stderr" else sys.stdout)
if code == 3:
    print("[CRITICAL] 1:EXAMPLE - synthetic finding")
    print("[CRITICAL] 2:EXAMPLE - same code twice")
sys.exit(code)
'''


class ReplayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.out = self.root / "results with spaces"
        self.script = self.root / "scripts" / SCRIPT.name
        self.script.parent.mkdir()
        shutil.copyfile(SCRIPT, self.script)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "python3").symlink_to(sys.executable)
        (self.bin / "dirname").symlink_to(shutil.which("dirname"))
        self.cli = self.root / "target/release/clearsign"
        self.cli.parent.mkdir(parents=True)
        for path, program in ((self.bin / "curl", CURL), (self.cli, REVIEWER)):
            path.write_text("#!/usr/bin/env python3\n" + program)
            path.chmod(0o700)

    def run_helper(self, mode="ok", **options):
        for log in ("fetches", "reviews"):
            (self.root / log).write_text("")
        env = {"PATH": str(self.bin), "MODE": mode, "PYTHONDONTWRITEBYTECODE": "1", **options}
        return subprocess.run([shutil.which("bash"), self.script, self.out], cwd=self.root,
                              env=env, capture_output=True, text=True, timeout=30)

    def calls(self, log):
        return [json.loads(line) for line in (self.root / log).read_text().splitlines()]

    def failed(self, result):
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Replay failed", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(list(self.out.glob("replay-*")), [])

    def test_public_routes_versions_exit_codes_and_outputs(self):
        result = self.run_helper()
        self.assertEqual(result.returncode, 0, result.stderr)
        fetches, reviews = self.calls("fetches"), self.calls("reviews")
        self.assertEqual(len(fetches), 6)
        self.assertEqual(len(reviews), 6)
        self.assertEqual(len({args[-1] for args in fetches}), 6)
        run, = self.out.glob("replay-*")
        rows = (run / "rows.tsv").read_text().splitlines()
        self.assertEqual(len(rows), 6)
        for i, (curl, cli, row) in enumerate(zip(fetches, reviews, rows)):
            safe, version, code, verdict, codes = row.split("\t")
            self.assertEqual(curl[0], "-q")
            self.assertIn("--no-location", curl)
            self.assertNotIn("--location", curl)
            self.assertNotIn("-L", curl)
            for flag, expected in (("--proto", "=https"), ("--max-redirs", "0"),
                                   ("--max-time", "120"), ("--connect-timeout", "15"),
                                   ("--max-filesize", str(LIMIT)), ("--write-out", "\n%{http_code}")):
                self.assertEqual(curl[curl.index(flag) + 1], expected)
            self.assertEqual(curl[-1], BASE + safe + "/multisig-transactions/?limit=100")
            self.assertEqual(version, "1.1.x" if i < 3 else "1.3.0+")
            path = Path(cli[1])
            self.assertEqual(cli, ["safe-json", str(path), "--chain-id", "1", "--safe-version", version])
            self.assertEqual(path.parent, run / "tx")
            self.assertRegex(path.name, r"^0x[0-9a-f]{64}\.json$")
            self.assertEqual(json.loads(path.read_text())["safeTxHash"].lower(), path.stem)
            self.assertIn(path.stem, path.with_suffix(".json.out").read_text())
            self.assertEqual(verdict, "agree")
            self.assertEqual(code, "023320"[i])
            self.assertEqual(codes, "EXAMPLE" if code == "3" else "-")
        self.assertRegex(result.stdout, r"hash agrees with Safe \.+ 6\n")
        self.assertIn("2 EXAMPLE", result.stdout)

    def test_repeated_output_directory_and_replaced_nonce(self):
        self.out.mkdir()
        (self.out / "tx").mkdir()
        old = self.out / "tx" / f"{FIRST}-{HASH}.json"
        old.write_text("unrelated")
        (self.out / "rows.tsv").write_text("old")
        for mode, n in (("replace", 7), ("ok", 6)):
            result = self.run_helper(mode)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(self.calls("reviews")), n)
            self.assertIn(f"{n} real transactions", result.stdout)
        self.assertEqual(len(list(self.out.glob("replay-*"))), 2)
        self.assertEqual(old.read_text(), "unrelated")
        self.assertEqual((self.out / "rows.tsv").read_text(), "old")

    def test_http_redirect_error_missing_status_and_transport_error(self):
        for status, code in (("308", "0"), ("302", "0"), ("204", "0"), ("401", "22"),
                             ("429", "0"), ("503", "22"), ("", "0"), ("200", "28"), ("200", "63")):
            with self.subTest(status=status, code=code):
                result = self.run_helper(STATUS=status, CURL_EXIT=code)
                self.failed(result)
                if status and status != "200":
                    self.assertIn("HTTP " + status, result.stderr)
                self.assertEqual(len(self.calls("fetches")), 1)
                self.assertEqual(self.calls("reviews"), [])

    def test_exact_page_limit_and_stream_ignoring_curl_limit(self):
        self.failed(self.run_helper("over"))
        self.assertEqual(self.calls("reviews"), [])
        result = self.run_helper("limit")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_malformed_empty_ambiguous_and_oversized_data(self):
        tx = {"safe": FIRST, "safeTxHash": HASH}
        many = [dict(tx, safeTxHash=f"0x{i:064x}") for i in range(101)]
        pages = [None, [], {}, {"results": None}, {"results": {}}, {"results": []},
                 {"results": [None]}, {"results": [tx, dict(tx, safeTxHash="0x" + "AB" * 32)]},
                 {"results": [{"safe": FIRST}]}, {"results": [{"safeTxHash": HASH}]},
                 {"results": [dict(tx, safe=FIRST[:-1] + "0")]}, {"results": [dict(tx, results=[tx])]},
                 {"results": [dict(tx, data="0" * (1024 * 1024))]}, {"results": many}]
        good = json.dumps({"results": [tx]}).encode()
        bodies = [b"", b"not json", b"\xff", good + b" trailing", b'{"extra":NaN,' + good[1:],
                  b'{"results":[],' + good[1:],
                  good.replace(b'"safeTxHash"', b'"safeTxHash":"ignored","safeTxHash"')]
        for body in bodies + [json.dumps(p).encode() for p in pages]:
            with self.subTest(prefix=body[:45]):
                (self.root / "response").write_bytes(body)
                self.failed(self.run_helper())
                self.assertEqual(self.calls("reviews"), [])

    def test_hash_must_be_exact_before_any_file_or_review(self):
        tx = {"safe": FIRST, "safeTxHash": HASH}
        for bad in (None, True, 123, [], "", "../escape", "0x" + "../" * 21 + "a", HASH + "\n",
                    HASH[:-1], HASH + "b", HASH.upper(), HASH[:-1] + "g", "0x" + "０" * 64):
            with self.subTest(value=bad):
                body = {"results": [tx, dict(tx, safeTxHash=bad)]}
                (self.root / "response").write_text(json.dumps(body))
                self.failed(self.run_helper())
                self.assertEqual(self.calls("reviews"), [])
                self.assertFalse((self.out / "escape.json").exists())

    def test_late_empty_page_discards_partial_run(self):
        self.failed(self.run_helper("late"))
        self.assertEqual(len(self.calls("reviews")), 1)

    def test_refuses_output_symlink_and_missing_reviewer_before_fetching(self):
        self.out.symlink_to(self.root, target_is_directory=True)
        self.failed(self.run_helper())
        self.assertEqual(self.calls("fetches"), [])
        self.cli.unlink()
        self.assertEqual(self.run_helper().returncode, 2)
        self.assertEqual(self.calls("fetches"), [])

    def test_exit_or_hash_text_alone_never_proves_agreement(self):
        for mode in ("wrong", "suffix", "embedded", "duplicate", "none", "stderr", "refusal", "crash"):
            with self.subTest(mode=mode):
                result = self.run_helper(mode)
                self.failed(result)
                self.assertIn("no confirmed hash agreement", result.stderr)
                self.assertEqual(len(self.calls("reviews")), 1)


if __name__ == "__main__":
    unittest.main()
