import csv
import tempfile
import unittest
from pathlib import Path

from scripts.study_reversal_days import load_market, summarize_reversals


FIELDNAMES = [
    "timestamp_utc",
    "spot_high",
    "spot_low",
    "spot_close",
    "displacement_pct",
]


def _row(ts, high, low, close, displacement):
    return {
        "timestamp_utc": ts,
        "spot_high": str(high),
        "spot_low": str(low),
        "spot_close": str(close),
        "displacement_pct": str(displacement),
    }


class StudyReversalDaysTest(unittest.TestCase):
    def test_load_market_reconstructs_start_price(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "market.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
                writer.writeheader()
                writer.writerow(_row("t0", 100.2, 99.8, 100.0, 0.0))
                writer.writerow(_row("t1", 101.0, 100.1, 100.8, 0.008))

            market = load_market(path)

        self.assertEqual(market.path.name, "market.csv")
        self.assertAlmostEqual(market.start_price, 100.0)
        self.assertEqual(len(market.bars), 2)

    def test_summarize_reversals_counts_by_threshold_and_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            month = root / "2026-01"
            month.mkdir()
            path = month / "market.csv"
            rows = [
                _row("t0", 100.1, 99.9, 100.0, 0.0),
                _row("t1", 101.0, 100.2, 100.8, 0.008),
                _row("t2", 100.3, 99.7, 99.8, -0.002),
                _row("t3", 99.9, 99.2, 99.6, -0.004),
            ]
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
                writer.writeheader()
                writer.writerows(rows)

            summary = summarize_reversals(root, thresholds=[0.0015, 0.002])

        self.assertEqual(summary.total_markets, 1)
        self.assertEqual(summary.counts[(0.0015, "up_then_down")], 1)
        self.assertEqual(summary.counts[(0.002, "up_then_down")], 1)
        self.assertEqual(summary.counts[(0.0015, "down_then_up")], 0)


if __name__ == "__main__":
    unittest.main()
