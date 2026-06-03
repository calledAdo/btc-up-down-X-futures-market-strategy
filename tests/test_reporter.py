import unittest
from datetime import date, datetime, timedelta, timezone

from src.hca_backtest.backtest import (
    BacktestRow,
    VERDICT_ACCEPTED,
    VERDICT_REJECT_EXCURSION,
)
from src.hca_backtest.lockbox import compute_split
from src.hca_backtest.reporter import bucket_results, format_report
from src.hca_backtest.scanner import EntryCandidate
from src.hca_backtest.simulator import (
    EXIT_LIQUIDATION,
    EXIT_RESOLUTION,
    EXIT_STOP_LOSS,
    TradeResult,
)


SPLIT = compute_split(date(2025, 1, 1), date(2025, 4, 10))
# research [2025-01-01 .. 2025-03-01], validation [.. 2025-03-21], holdout [.. 2025-04-10]


def _candidate(day: date) -> EntryCandidate:
    ts = datetime(day.year, day.month, day.day, 16, tzinfo=timezone.utc)
    return EntryCandidate(
        market_id="m", market_slug="m", timestamp_utc=ts,
        resolution_time_utc=ts + timedelta(hours=24),
        intended_direction="long", polymarket_side="down",
        futures_entry_price=99.0, spot_price=99.0,
        reference_price=100.0, sigma_final=0.4, hedge_market_price=0.45,
        time_remaining_hours=4.0, source1_edge=0.0,
        sig_a=0.0, sig_b=0.0, sig_c=0.0, sig_d=0.0,
        source2_score=0.0,
    )


def _result(exit_reason: str, net_pnl: float, mae: float = 0.01, min_dist: float = 0.05) -> TradeResult:
    return TradeResult(
        exit_reason=exit_reason,
        exit_time=datetime(2025, 1, 1, tzinfo=timezone.utc),
        exit_price=100.0,
        futures_gross_pnl=0.0, futures_funding_cost=0.0, futures_fees=0.0,
        hedge_cost=0.0, hedge_payout_gross=0.0, hedge_winner_fee=0.0,
        net_pnl=net_pnl, mae_fraction=mae, mfe_fraction=0.0,
        min_distance_to_liquidation=min_dist, time_underwater_minutes=0,
        minutes_held=60,
    )


def _accepted(day: date, exit_reason: str, net_pnl: float) -> BacktestRow:
    return BacktestRow(
        candidate=_candidate(day),
        verdict=VERDICT_ACCEPTED, plan=None, e_max=0.01,
        result=_result(exit_reason, net_pnl), reject_reason=None,
    )


def _rejected(day: date) -> BacktestRow:
    return BacktestRow(
        candidate=_candidate(day),
        verdict=VERDICT_REJECT_EXCURSION, plan=None, e_max=0.05,
        result=None, reject_reason="E_max too large",
    )


class BucketingTest(unittest.TestCase):
    def test_bucketing_aggregates_per_split(self):
        rows = [
            _accepted(date(2025, 1, 10), EXIT_RESOLUTION, +50.0),  # research, win
            _accepted(date(2025, 2, 5),  EXIT_STOP_LOSS,  -30.0),  # research, loss
            _accepted(date(2025, 2, 8),  EXIT_LIQUIDATION,-500.0), # research, liq
            _rejected(date(2025, 2, 15)),                          # research, rejected
            _accepted(date(2025, 3, 10), EXIT_RESOLUTION, +20.0),  # validation, win
        ]
        buckets = bucket_results(rows, SPLIT, holdout_unlocked=False)

        r = buckets["research"]
        self.assertEqual(r.candidates, 4)
        self.assertEqual(r.accepted, 3)
        self.assertEqual(r.exits_by_reason[EXIT_STOP_LOSS], 1)
        self.assertEqual(r.exits_by_reason[EXIT_LIQUIDATION], 1)
        self.assertAlmostEqual(r.stop_out_rate, 1 / 3)
        self.assertAlmostEqual(r.liquidation_rate, 1 / 3)
        self.assertAlmostEqual(r.win_rate, 1 / 3)

        v = buckets["validation"]
        self.assertEqual(v.candidates, 1)
        self.assertAlmostEqual(v.mean_net_pnl, 20.0)

    def test_holdout_locked_by_default(self):
        rows = [_accepted(date(2025, 4, 5), EXIT_RESOLUTION, +999.0)]
        buckets = bucket_results(rows, SPLIT, holdout_unlocked=False)
        h = buckets["holdout"]
        self.assertTrue(h.locked)
        self.assertEqual(h.candidates, 1)
        # P&L must not leak into the locked bucket.
        self.assertEqual(h.mean_net_pnl, 0.0)
        self.assertEqual(h.accepted, 0)

    def test_holdout_unlocked_shows_real_stats(self):
        rows = [_accepted(date(2025, 4, 5), EXIT_RESOLUTION, +999.0)]
        buckets = bucket_results(rows, SPLIT, holdout_unlocked=True)
        h = buckets["holdout"]
        self.assertFalse(h.locked)
        self.assertEqual(h.accepted, 1)
        self.assertAlmostEqual(h.mean_net_pnl, 999.0)

    def test_drops_rows_outside_split_window(self):
        rows = [_accepted(date(2024, 12, 31), EXIT_RESOLUTION, +1.0)]  # before split.start
        buckets = bucket_results(rows, SPLIT, holdout_unlocked=False)
        self.assertEqual(buckets["research"].candidates, 0)
        self.assertEqual(buckets["validation"].candidates, 0)
        self.assertEqual(buckets["holdout"].candidates, 0)


class FormatReportTest(unittest.TestCase):
    def test_report_contains_each_label_row(self):
        rows = [_accepted(date(2025, 1, 10), EXIT_RESOLUTION, +50.0)]
        out = format_report(bucket_results(rows, SPLIT))
        self.assertIn("research", out)
        self.assertIn("validation", out)
        self.assertIn("holdout", out)

    def test_locked_holdout_shows_LOCKED_marker(self):
        rows = [_accepted(date(2025, 4, 5), EXIT_RESOLUTION, +999.0)]
        out = format_report(bucket_results(rows, SPLIT, holdout_unlocked=False))
        self.assertIn("LOCKED", out)
        self.assertNotIn("999", out)


if __name__ == "__main__":
    unittest.main()
