"""Tests for scripts/score.py (opportunity-validation skill).

Run from the skill directory:  python3 -m unittest scripts/test_score.py -v
Each test names one behaviour of the Side Gigs OPPORTUNITY_RUBRIC port.
"""
import json
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import score  # noqa: E402  (import after sys.path tweak)

FULL = {
    "demand": 5, "gap": 4, "buildability": 4, "distribution": 5,
    "monetization": 4, "low_maintenance": 3, "low_risk": 4, "first_dollar": 4,
}  # total 33 — the ledger's rank-1 Blender add-ons row


class TotalTests(unittest.TestCase):
    def test_total_is_sum_of_the_eight_criteria(self):
        result = score.evaluate(FULL)
        self.assertEqual(result["total"], 33)


def with_total(total):
    """Eight scores that add up to `total` (24 <= total <= 40 -> all >= 3)."""
    base, extra = divmod(total, 8)
    return {c: base + (1 if i < extra else 0) for i, c in enumerate(score.CRITERIA)}


class BandTests(unittest.TestCase):
    def test_32_or_more_is_validate_now(self):
        self.assertEqual(score.evaluate(with_total(32))["band"], "validate")
        self.assertEqual(score.evaluate(with_total(40))["band"], "validate")

    def test_24_to_31_is_watchlist(self):
        self.assertEqual(score.evaluate(with_total(24))["band"], "watchlist")
        self.assertEqual(score.evaluate(with_total(31))["band"], "watchlist")

    def test_under_24_is_drop_but_the_row_is_kept(self):
        result = score.evaluate(with_total(23))
        self.assertEqual(result["band"], "drop")
        self.assertIn("keep the row", result["decision"])


class VetoTests(unittest.TestCase):
    def test_legal_or_ethical_doubt_vetoes_regardless_of_score(self):
        result = score.evaluate(with_total(40), legal_ethical_doubt=True)
        self.assertEqual(result["total"], 40)
        self.assertTrue(result["vetoed"])
        self.assertEqual(result["band"], "drop")
        self.assertIn("veto", result["decision"].lower())

    def test_low_risk_score_of_one_counts_as_doubt_and_vetoes(self):
        scores = dict(with_total(40))
        scores["low_risk"] = 1  # "ToS gray areas, scraped data, trademarks, regulated domain"
        result = score.evaluate(scores)
        self.assertTrue(result["vetoed"])
        self.assertEqual(result["band"], "drop")

    def test_clean_candidate_is_not_vetoed(self):
        result = score.evaluate(FULL)
        self.assertFalse(result["vetoed"])
        self.assertEqual(result["band"], "validate")


class ValidationTests(unittest.TestCase):
    def test_rejects_a_score_outside_1_to_5(self):
        bad = dict(FULL, demand=6)
        with self.assertRaises(score.ScoreError) as ctx:
            score.evaluate(bad)
        self.assertIn("demand", str(ctx.exception))

    def test_rejects_a_missing_criterion(self):
        bad = {k: v for k, v in FULL.items() if k != "first_dollar"}
        with self.assertRaises(score.ScoreError) as ctx:
            score.evaluate(bad)
        self.assertIn("first_dollar", str(ctx.exception))

    def test_rejects_a_non_integer_score(self):
        bad = dict(FULL, gap="4")
        with self.assertRaises(score.ScoreError):
            score.evaluate(bad)


def run_cli(*args, stdin=None):
    return subprocess.run(
        [sys.executable, str(HERE / "score.py"), *args],
        input=stdin, capture_output=True, text=True,
    )


class CliTests(unittest.TestCase):
    def test_scores_shorthand_in_ledger_order_prints_total_and_band(self):
        # ledger order: demand / gap / build / distribution / monetization /
        # low-maintenance / low-risk / first-dollar
        proc = run_cli("--scores", "5,4,4,5,4,3,4,4", "--name", "Blender 5.x add-ons")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("33/40", proc.stdout)
        self.assertIn("validate", proc.stdout)
        self.assertIn("Blender 5.x add-ons", proc.stdout)

    def test_json_input_file_with_veto_flag_outputs_json(self):
        payload = {"name": "scraper", "scores": dict(FULL), "legal_ethical_doubt": True}
        proc = run_cli("--json", "-", stdin=json.dumps(payload))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["name"], "scraper")
        self.assertTrue(out["vetoed"])
        self.assertEqual(out["band"], "drop")

    def test_bad_input_exits_2_with_the_reason(self):
        proc = run_cli("--scores", "5,4,4")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("eight", proc.stderr.lower())


if __name__ == "__main__":
    unittest.main()
