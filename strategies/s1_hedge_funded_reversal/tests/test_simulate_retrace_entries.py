import csv
import tempfile
import unittest
from pathlib import Path

from strategies.s1_hedge_funded_reversal.scripts.simulate_retrace_entries import load_markets, simulate_retrace_entries


FIELDNAMES = [
    "timestamp_utc",
    "spot_high",
    "spot_low",
    "spot_close",
    "futures_high",
    "futures_low",
    "futures_close",
    "mark_high",
    "mark_low",
    "displacement_pct",
]


def _row(ts, spot_high, spot_low, spot_close, futures_high, futures_low, futures_close, mark_high, mark_low, displacement):
    return {
        "timestamp_utc": ts,
        "spot_high": str(spot_high),
        "spot_low": str(spot_low),
        "spot_close": str(spot_close),
        "futures_high": str(futures_high),
        "futures_low": str(futures_low),
        "futures_close": str(futures_close),
        "mark_high": str(mark_high),
        "mark_low": str(mark_low),
        "displacement_pct": str(displacement),
    }


class SimulateRetraceEntriesTest(unittest.TestCase):
    def test_load_markets_reads_nested_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            month = root / "2026-01"
            month.mkdir()
            path = month / "market.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
                writer.writeheader()
                writer.writerow(_row("t0", 100.1, 99.9, 100.0, 100.1, 99.9, 100.0, 100.1, 99.9, 0.0))

            markets = load_markets(root)

        self.assertEqual(len(markets), 1)
        self.assertEqual(markets[0].path.name, "market.csv")
        self.assertEqual(len(markets[0].retrace_bars), 1)

    def test_simulates_target_hit_after_up_fakeout_short(self):
        rows = [
            _row("t0", 100.1, 99.9, 100.0, 100.1, 99.9, 100.0, 100.1, 99.9, 0.0),
            _row("t1", 101.0, 100.4, 100.8, 101.0, 100.4, 100.8, 101.0, 100.4, 0.008),
            _row("t2", 100.7, 100.3, 100.5, 100.7, 100.3, 100.5, 100.7, 100.3, 0.005),
            _row("t3", 100.2, 99.8, 99.9, 100.2, 99.8, 99.9, 100.2, 99.8, -0.001),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            month = root / "2026-01"
            month.mkdir()
            path = month / "market.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
                writer.writeheader()
                writer.writerows(rows)

            summary = simulate_retrace_entries(
                load_markets(root),
                fakeout_threshold=0.0015,
                fakeout_window=300,
                retrace_fractions=[0.5],
                leverages=[25.0],
            )

        stats = summary.counts[(0.5, 25.0)]
        self.assertEqual(stats.setups, 1)
        self.assertEqual(stats.entered, 1)
        self.assertEqual(stats.target_hits, 1)
        self.assertEqual(stats.liquidations, 0)


if __name__ == "__main__":
    unittest.main()
