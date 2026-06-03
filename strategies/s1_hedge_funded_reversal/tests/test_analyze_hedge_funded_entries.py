import csv
import tempfile
import unittest
from pathlib import Path

from strategies.s1_hedge_funded_reversal.scripts.analyze_hedge_funded_entries import (
    entry_from_row,
    iter_csv_rows,
    summarize_entries,
)


def _row(**overrides):
    row = {
        "timestamp_utc": "2026-01-01T12:00:00+00:00",
        "spot_close": "102.0",
        "futures_close": "102.0",
        "displacement_pct": "0.02",
        "intended_direction": "short",
        "insurance_market_price": "0.65",
        "minutes_to_resolution": "240",
    }
    row.update(overrides)
    return row


class AnalyzeHedgeFundedEntriesTest(unittest.TestCase):
    def test_entry_from_row_reconstructs_strike_and_evaluates(self):
        entry = entry_from_row(
            _row(),
            safety_markup=1.15,
            leverage_cap=110.0,
            source_path=Path("sample.csv"),
        )

        self.assertIsNotNone(entry)
        self.assertAlmostEqual(entry.strike_price, 100.0)
        self.assertTrue(entry.evaluation.geometry_valid)
        self.assertTrue(entry.evaluation.accepted_by_cap)
        self.assertEqual(entry.timestamp_utc, "2026-01-01T12:00:00+00:00")

    def test_entry_from_row_skips_wrong_geometry(self):
        entry = entry_from_row(
            _row(futures_close="99.0", spot_close="99.0", displacement_pct="-0.01"),
            safety_markup=1.15,
            leverage_cap=200.0,
            source_path=Path("sample.csv"),
        )

        self.assertIsNotNone(entry)
        self.assertFalse(entry.evaluation.geometry_valid)
        self.assertFalse(entry.evaluation.accepted_by_cap)

    def test_iter_csv_rows_reads_nested_csv_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / "2026-01"
            nested.mkdir()
            path = nested / "market.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(_row().keys()))
                writer.writeheader()
                writer.writerow(_row())

            rows = list(iter_csv_rows(root))

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0]["timestamp_utc"], "2026-01-01T12:00:00+00:00")
        self.assertEqual(rows[0][1].name, "market.csv")

    def test_summarize_entries_counts_by_cap_and_markup(self):
        rows = [
            (_row(), Path("a.csv")),
            (
                _row(
                    timestamp_utc="2026-01-02T12:00:00+00:00",
                    insurance_market_price="0.80",
                    futures_close="103.0",
                    spot_close="103.0",
                    displacement_pct="0.03",
                ),
                Path("b.csv"),
            ),
        ]

        summary = summarize_entries(
            rows,
            hedge_price_caps=[0.7, 0.8],
            leverage_caps=[110.0, 150.0],
            safety_markups=[1.0, 1.15],
        )

        self.assertEqual(summary.total_rows, 2)
        self.assertEqual(summary.geometry_valid_rows, 2)
        self.assertEqual(summary.counts[(0.7, 110.0, 1.0)].accepted_rows, 1)
        self.assertEqual(summary.counts[(0.7, 110.0, 1.15)].accepted_rows, 1)
        self.assertEqual(summary.counts[(0.8, 150.0, 1.0)].accepted_rows, 2)
        self.assertEqual(summary.counts[(0.8, 150.0, 1.15)].accepted_rows, 1)


if __name__ == "__main__":
    unittest.main()
