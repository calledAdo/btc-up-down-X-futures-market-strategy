import csv
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from src.hca_backtest.backtest import (
    BacktestRow,
    VERDICT_ACCEPTED,
    VERDICT_REJECT_GEOMETRY,
)
from src.hca_backtest.backtest_io import write_backtest_rows_csv
from src.hca_backtest.scanner import EntryCandidate
from src.hca_backtest.simulator import EXIT_RESOLUTION, TradeResult
from src.hca_backtest.sizing import TradePlan


T0 = datetime(2025, 9, 1, 16, 0, tzinfo=timezone.utc)


def _candidate() -> EntryCandidate:
    return EntryCandidate(
        market_id="m", market_slug="m-slug", timestamp_utc=T0,
        resolution_time_utc=T0, intended_direction="long",
        polymarket_side="down", futures_entry_price=99.0,
        spot_price=99.0, reference_price=100.0, sigma_final=0.4,
        hedge_market_price=0.45, time_remaining_hours=4.0,
        source1_edge=0.05, sig_a=0.0, sig_b=0.0, sig_c=0.0, sig_d=0.5,
        source2_score=0.6,
    )


def _plan() -> TradePlan:
    return TradePlan(
        intended_direction="long", hedge_side="down",
        futures_entry_price=99.03, reference_price=100.0,
        hedge_price_effective=0.452, hedge_shares=1000.0,
        floor_shares=774.0, alpha=0.45,
        futures_notional=5000.0, futures_margin=500.0, leverage=10.0,
        stop_distance_fraction=0.02, stop_price=97.0,
        liquidation_price=89.5, liquidation_distance_fraction=0.096,
        bound_by="CASH_CAP",
    )


def _result() -> TradeResult:
    return TradeResult(
        exit_reason=EXIT_RESOLUTION, exit_time=T0, exit_price=99.5,
        futures_gross_pnl=20.0, futures_funding_cost=1.5, futures_fees=5.0,
        hedge_cost=452.0, hedge_payout_gross=1000.0, hedge_winner_fee=20.0,
        net_pnl=541.5, mae_fraction=0.012, mfe_fraction=0.008,
        min_distance_to_liquidation=0.06, time_underwater_minutes=30,
        minutes_held=240,
    )


class WriteBacktestRowsTest(unittest.TestCase):
    def test_accepted_row_serializes_full_fields(self):
        rows = [BacktestRow(_candidate(), VERDICT_ACCEPTED, _plan(), 0.018, _result(), None)]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.csv"
            write_backtest_rows_csv(path, rows)
            with path.open(encoding="utf-8") as fp:
                reader = csv.DictReader(fp)
                [row] = list(reader)
        self.assertEqual(row["verdict"], VERDICT_ACCEPTED)
        self.assertEqual(row["exit_reason"], EXIT_RESOLUTION)
        self.assertEqual(float(row["net_pnl"]), 541.5)
        self.assertEqual(row["bound_by"], "CASH_CAP")
        self.assertEqual(float(row["e_max"]), 0.018)

    def test_rejected_row_leaves_result_fields_blank(self):
        rows = [BacktestRow(_candidate(), VERDICT_REJECT_GEOMETRY, None, None, None, "bad")]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.csv"
            write_backtest_rows_csv(path, rows)
            with path.open(encoding="utf-8") as fp:
                [row] = list(csv.DictReader(fp))
        self.assertEqual(row["verdict"], VERDICT_REJECT_GEOMETRY)
        self.assertEqual(row["reject_reason"], "bad")
        self.assertEqual(row["exit_reason"], "")
        self.assertEqual(row["net_pnl"], "")


if __name__ == "__main__":
    unittest.main()
