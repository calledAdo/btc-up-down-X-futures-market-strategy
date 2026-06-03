import csv
import tempfile
import unittest
from pathlib import Path

from strategies.s1_hedge_funded_reversal.scripts.path_check_hedge_funded_entries import (
    BucketPathStats,
    load_market_rows,
    path_check_entries,
)


FIELDNAMES = [
    "timestamp_utc",
    "spot_close",
    "futures_close",
    "futures_high",
    "futures_low",
    "mark_high",
    "mark_low",
    "displacement_pct",
    "intended_direction",
    "insurance_market_price",
    "minutes_to_resolution",
]


def _row(ts, spot, futures, *, high, low, mark_high, mark_low, displacement, direction, hedge):
    return {
        "timestamp_utc": ts,
        "spot_close": str(spot),
        "futures_close": str(futures),
        "futures_high": str(high),
        "futures_low": str(low),
        "mark_high": str(mark_high),
        "mark_low": str(mark_low),
        "displacement_pct": str(displacement),
        "intended_direction": direction,
        "insurance_market_price": str(hedge),
        "minutes_to_resolution": "240",
    }


class PathCheckScriptTest(unittest.TestCase):
    def test_load_market_rows_reads_each_file_as_a_market(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            month = root / "2026-01"
            month.mkdir()
            path = month / "market.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
                writer.writeheader()
                writer.writerow(_row("t0", 102, 102, high=102, low=101, mark_high=102, mark_low=101, displacement=0.02, direction="short", hedge=0.65))

            markets = load_market_rows(root)

        self.assertEqual(len(markets), 1)
        self.assertEqual(markets[0][0].name, "market.csv")
        self.assertEqual(markets[0][1][0]["timestamp_utc"], "t0")

    def test_path_check_counts_target_and_liquidation(self):
        rows = [
            _row("t0", 102, 102, high=102.2, low=101.5, mark_high=102.2, mark_low=101.5, displacement=0.02, direction="short", hedge=0.65),
            _row("t1", 101, 101, high=101.2, low=99.8, mark_high=101.2, mark_low=99.8, displacement=0.01, direction="short", hedge=0.65),
            _row("t2", 100, 100, high=100.1, low=99.9, mark_high=100.1, mark_low=99.9, displacement=0.0, direction="short", hedge=0.65),
        ]

        summary = path_check_entries(
            [(Path("target.csv"), rows)],
            hedge_price_caps=[0.7],
            leverage_caps=[150.0],
            safety_markups=[1.15],
        )

        stats = summary.counts[(0.7, 150.0, 1.15)]
        self.assertIsInstance(stats, BucketPathStats)
        self.assertEqual(stats.accepted_entries, 1)
        self.assertEqual(stats.target_hits, 1)
        self.assertEqual(stats.liquidations, 0)

    def test_path_check_counts_adverse_first_liquidation(self):
        rows = [
            _row("t0", 102, 102, high=102.2, low=101.5, mark_high=102.2, mark_low=101.5, displacement=0.02, direction="short", hedge=0.65),
            _row("t1", 101, 101, high=103.0, low=99.8, mark_high=103.0, mark_low=99.8, displacement=0.01, direction="short", hedge=0.65),
        ]

        summary = path_check_entries(
            [(Path("liq.csv"), rows)],
            hedge_price_caps=[0.7],
            leverage_caps=[150.0],
            safety_markups=[1.15],
        )

        stats = summary.counts[(0.7, 150.0, 1.15)]
        self.assertEqual(stats.accepted_entries, 1)
        self.assertEqual(stats.target_hits, 0)
        self.assertEqual(stats.liquidations, 1)


if __name__ == "__main__":
    unittest.main()
