import csv
import tempfile
import unittest
from pathlib import Path

from strategies.s1_hedge_funded_reversal.scripts.simulate_retrace_cover_targets import (
    load_markets,
    simulate_retrace_cover_targets,
)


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
    "poly_up_price",
    "poly_down_price",
    "displacement_pct",
]


def _row(
    ts,
    spot_high,
    spot_low,
    spot_close,
    futures_high,
    futures_low,
    futures_close,
    mark_high,
    mark_low,
    up_price,
    down_price,
    displacement,
):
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
        "poly_up_price": str(up_price),
        "poly_down_price": str(down_price),
        "displacement_pct": str(displacement),
    }


def _write_market(root: Path, rows):
    month = root / "2026-01"
    month.mkdir()
    path = month / "market.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)


class SimulateRetraceCoverTargetsTest(unittest.TestCase):
    def test_short_counts_k_hit_and_beyond_k_cover_hit(self):
        rows = [
            _row("t0", 100.1, 99.9, 100.0, 100.1, 99.9, 100.0, 100.1, 99.9, 0.60, 0.40, 0.0),
            _row("t1", 103.0, 102.0, 102.5, 103.0, 102.0, 102.5, 103.0, 102.0, 0.60, 0.40, 0.025),
            _row("t2", 101.6, 101.4, 101.5, 101.6, 101.4, 101.5, 101.6, 101.4, 0.60, 0.40, 0.015),
            _row("t3", 100.5, 99.8, 100.0, 100.5, 99.8, 100.0, 100.5, 99.8, 0.60, 0.40, 0.0),
            _row("t4", 99.0, 96.8, 97.0, 99.0, 96.8, 97.0, 99.0, 96.8, 0.60, 0.40, -0.03),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_market(root, rows)
            summary = simulate_retrace_cover_targets(
                load_markets(root),
                fakeout_threshold=0.0015,
                fakeout_window=300,
                entry_window=300,
                retrace_fractions=[0.5],
                leverages=[50.0],
            )

        stats = summary.counts[(0.5, 50.0)]
        self.assertEqual(stats.entered, 1)
        self.assertEqual(stats.k_hits, 1)
        self.assertEqual(stats.cover_hits, 1)
        self.assertEqual(stats.liquidations, 0)
        self.assertAlmostEqual(stats.median_required_beyond_k_pct, 1.5450000000000017)

    def test_entry_window_excludes_late_retrace_even_when_fakeout_is_early(self):
        rows = [
            _row("t0", 100.1, 99.9, 100.0, 100.1, 99.9, 100.0, 100.1, 99.9, 0.60, 0.40, 0.0),
            _row("t1", 103.0, 102.0, 102.5, 103.0, 102.0, 102.5, 103.0, 102.0, 0.60, 0.40, 0.025),
            _row("t301", 101.6, 101.4, 101.5, 101.6, 101.4, 101.5, 101.6, 101.4, 0.60, 0.40, 0.015),
            _row("t302", 99.0, 96.8, 97.0, 99.0, 96.8, 97.0, 99.0, 96.8, 0.60, 0.40, -0.03),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_market(root, rows)
            summary = simulate_retrace_cover_targets(
                load_markets(root),
                fakeout_threshold=0.0015,
                fakeout_window=300,
                entry_window=1,
                retrace_fractions=[0.5],
                leverages=[50.0],
            )

        self.assertEqual(summary.counts[(0.5, 50.0)].entered, 0)


if __name__ == "__main__":
    unittest.main()
