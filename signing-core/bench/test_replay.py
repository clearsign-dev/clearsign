"""Regression checks for the captured sample and its published denominators."""

import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import page
from replay import ON_PATH, RANK, describe, grade, safe_scope, summarize


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = page.load("detect.json")["outcomes"]
        cls.by_case = {r["case"]: r for r in cls.rows}
        cls.chains = page.load("safe.json")["chains"]

    def test_full_replay_keeps_misses_and_failed_reconstruction(self):
        labels, counts = summarize(self.rows)
        self.assertEqual(sum(map(len, labels.values())), 20)
        self.assertEqual(sum(counts.values()), 26)
        self.assertEqual([counts.get(k, 0) for k in RANK], [1, 6, 0, 8, 11])
        self.assertEqual(grade(self.by_case["klayswap"]), 0)
        self.assertEqual(grade(self.by_case["coindash"]), 1)

    def test_subset_counts_each_payload_and_strongest_result_per_label(self):
        rows = [o for o in self.rows if o["vector"] in ON_PATH]
        groups, counts = summarize(rows)
        self.assertEqual(summarize(reversed(rows)), (groups, counts))
        self.assertEqual([len(groups.get(k, [])) for k in RANK], [1, 0, 0, 3, 9])
        self.assertEqual([counts.get(k, 0) for k in RANK], [1, 0, 0, 4, 11])
        self.assertIn("MM Finance (Cronos)", groups[RANK[4]])
        self.assertEqual(sorted(grade(o) for o in rows if o["case"] == "mm-finance"), [3, 4])

    def test_general_stop_preserves_actual_reason(self):
        for case in ["poap-rpl", "nexus-mutual"]:
            self.assertEqual(grade(self.by_case[case]), 3)
            self.assertEqual(describe(self.by_case[case]), "DO NOT SIGN · SELECTOR_IS_NOT_BEHAVIOUR")
        self.assertEqual(describe(self.by_case["jaypegs-miso"]), "DO NOT SIGN · UNKNOWN_SELECTOR")

    def test_invalid_verdict_cannot_become_a_miss(self):
        row = self.rows[0]
        with self.assertRaises(ValueError):
            grade(dict(row, verdict="unknown verdict"))
        with self.assertRaises(ValueError):
            grade(dict(row, specific=True, decisive=[]))
        self.assertEqual(grade(dict(row, verdict="refused: unsupported")), 0)

    def test_duplicate_transactions_are_an_error(self):
        row = self.rows[0]
        with self.assertRaises(ValueError):
            summarize([row, dict(row, tx=row["tx"].upper())])
        _, tally = summarize([row, dict(row, chain_id=999)])
        self.assertEqual(sum(tally.values()), 2)

    def test_domain_selection_and_address_counts(self):
        self.assertEqual(safe_scope(self.chains), {
            "addresses": 227, "pairs": 248, "by_signature": 8693,
            "fallback": 2158, "other_confirmations": 4252,
        })
        a, b = self.chains[:2]
        with self.assertRaises(ValueError):
            safe_scope([a, a])
        # Don't allow two erroneous networks to cancel each other out.
        with self.assertRaises(ValueError):
            safe_scope([dict(a, records=a["records"] - 1), dict(b, records=b["records"] + 1)])

    def test_page_matches_current_sample(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            path = Path(directory) / "index.html"
            page.main(path)
            html = path.read_text(encoding="utf-8")
        data = json.loads(html.split("const D = ", 1)[1].split(";\n", 1)[0])
        self.assertEqual([data["named_before"], data["named"], len(data["attacks"])], [3, 9, 13])
        self.assertEqual([data["evm"][k] for k in ["total", "proven", "exact"]], [10493, 9998, 9998])
        self.assertEqual(data["safe"]["by_signature"] + data["safe"]["fallback"], data["safe"]["records"])
        self.assertEqual(data["replay"], {
            "attempts": 26, "unreviewed": 1, "stops": 19, "named": 11, "no_finding": 6,
            "warnings": 0, "path_attempts": 16, "path_named": 11, "path_stops": 3, "path_unreviewed": 1,
        })
        self.assertNotIn("BLIND, not decoded", html)
        self.assertNotIn("https://fonts.", html)


if __name__ == "__main__":
    unittest.main()
