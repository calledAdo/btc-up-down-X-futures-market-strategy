import unittest
from datetime import datetime, timedelta, timezone

from src.hca_backtest.models import Candle, FundingRate
from src.hca_backtest.simulator import (
    EXIT_LIQUIDATION,
    EXIT_RESOLUTION,
    EXIT_STOP_LOSS,
    simulate_trade,
)
from src.hca_backtest.sizing import TradePlan


T0 = datetime(2025, 9, 1, 16, 0, tzinfo=timezone.utc)  # noon ET
T_RES = T0 + timedelta(hours=24)


def _futures(ts, o, h, l, c) -> Candle:
    return Candle(open_time=ts, open=o, high=h, low=l, close=c,
                  volume=0.0, close_time=ts, taker_buy_volume=None)


def _mark(ts, h, l) -> Candle:
    return Candle(open_time=ts, open=l, high=h, low=l, close=l,
                  volume=0.0, close_time=ts, taker_buy_volume=None)


def _long_plan(entry=100.0) -> TradePlan:
    return TradePlan(
        intended_direction="long",
        hedge_side="down",
        futures_entry_price=entry,
        reference_price=101.0,
        hedge_price_effective=0.452,
        hedge_shares=1000.0,
        floor_shares=774.0,
        alpha=0.45,
        futures_notional=5000.0,
        futures_margin=500.0,
        leverage=10.0,
        stop_distance_fraction=0.02,
        stop_price=entry * 0.98,
        liquidation_price=entry * 0.904,
        liquidation_distance_fraction=0.096,
        bound_by="CASH_CAP",
    )


def _short_plan(entry=100.0) -> TradePlan:
    return TradePlan(
        intended_direction="short",
        hedge_side="up",
        futures_entry_price=entry,
        reference_price=99.0,
        hedge_price_effective=0.452,
        hedge_shares=1000.0,
        floor_shares=774.0,
        alpha=0.45,
        futures_notional=5000.0,
        futures_margin=500.0,
        leverage=10.0,
        stop_distance_fraction=0.02,
        stop_price=entry * 1.02,
        liquidation_price=entry * 1.096,
        liquidation_distance_fraction=0.096,
        bound_by="CASH_CAP",
    )


def _path(prices_oh_lc):
    """Build aligned futures + mark candles from a list of (o,h,l,c) tuples."""
    futures, marks = [], []
    for i, (o, h, l, c) in enumerate(prices_oh_lc):
        ts = T0 + timedelta(minutes=i)
        futures.append(_futures(ts, o, h, l, c))
        marks.append(_mark(ts, h, l))
    return futures, marks


class LongStopLossTest(unittest.TestCase):
    def test_long_exits_on_stop_when_price_dips_below_stop(self):
        plan = _long_plan()
        # Drift down through the stop on minute 3.
        bars = [
            (100, 100.5, 99.5, 100),
            (100, 100.2, 99.0, 99.2),
            (99.2, 99.5, 97.5, 97.8),  # low 97.5 < stop 98.0
        ]
        futures, marks = _path(bars)
        result = simulate_trade(
            plan, entry_time=T0, resolution_time=T_RES,
            futures_candles=futures, mark_candles=marks,
            funding=[], resolution_spot_price=99.0,
        )
        self.assertEqual(result.exit_reason, EXIT_STOP_LOSS)
        # Stop price = 98.0, slipped down by 0.03% on exit.
        self.assertAlmostEqual(result.exit_price, 98.0 * (1 - 0.0003), places=6)
        # Futures realized loss is bounded by the stop distance.
        self.assertLess(result.futures_gross_pnl, 0)
        self.assertGreater(result.mae_fraction, 0.02)


class LongLiquidationTest(unittest.TestCase):
    def test_long_liquidates_when_mark_pierces_liquidation(self):
        plan = _long_plan()
        bars = [
            (100, 100.5, 99.0, 99.2),
            (99.2, 99.2, 90.0, 90.5),  # low 90 < liq 90.4
        ]
        futures, marks = _path(bars)
        result = simulate_trade(
            plan, entry_time=T0, resolution_time=T_RES,
            futures_candles=futures, mark_candles=marks,
            funding=[], resolution_spot_price=92.0,
        )
        self.assertEqual(result.exit_reason, EXIT_LIQUIDATION)
        self.assertAlmostEqual(result.exit_price, 90.4, places=6)


class LongResolutionTest(unittest.TestCase):
    def test_long_runs_to_resolution_when_neither_stop_nor_liq_fires(self):
        plan = _long_plan()
        bars = [(100, 100.5, 99.5, 100.2)] * 5
        futures, marks = _path(bars)
        result = simulate_trade(
            plan, entry_time=T0, resolution_time=T_RES,
            futures_candles=futures, mark_candles=marks,
            funding=[], resolution_spot_price=102.0,
        )
        self.assertEqual(result.exit_reason, EXIT_RESOLUTION)
        # Hedge side is "down"; resolution 102.0 > reference 101.0 ⇒ "Up" wins ⇒ hedge loses.
        self.assertEqual(result.hedge_payout_gross, 0.0)

    def test_long_hedge_pays_when_resolution_below_reference(self):
        plan = _long_plan()
        bars = [(100, 100.5, 99.5, 100.2)] * 3
        futures, marks = _path(bars)
        result = simulate_trade(
            plan, entry_time=T0, resolution_time=T_RES,
            futures_candles=futures, mark_candles=marks,
            funding=[], resolution_spot_price=100.5,  # < K=101 ⇒ "down" wins
        )
        # The reference is 101 in _long_plan, and 100.5 < 101 so the hedge pays.
        self.assertGreater(result.hedge_payout_gross, 0.0)
        # 2% winner fee was deducted.
        self.assertAlmostEqual(result.hedge_winner_fee, result.hedge_payout_gross * 0.02)


class ShortSymmetryTest(unittest.TestCase):
    def test_short_stops_out_when_price_pierces_stop_from_below(self):
        plan = _short_plan()
        bars = [
            (100, 100.5, 99.5, 100.2),
            (100.2, 102.5, 100.0, 102.1),  # high 102.5 > stop 102.0
        ]
        futures, marks = _path(bars)
        result = simulate_trade(
            plan, entry_time=T0, resolution_time=T_RES,
            futures_candles=futures, mark_candles=marks,
            funding=[], resolution_spot_price=100.0,
        )
        self.assertEqual(result.exit_reason, EXIT_STOP_LOSS)


class FundingAccrualTest(unittest.TestCase):
    def test_long_pays_positive_funding_through_an_8h_boundary(self):
        plan = _long_plan()
        bars = [(100, 100.5, 99.5, 100.0)] * 600  # 10 hours
        futures, marks = _path(bars)
        funding_time = T0 + timedelta(hours=8)
        funding = [FundingRate(funding_time=funding_time, rate=0.0001)]
        result = simulate_trade(
            plan, entry_time=T0, resolution_time=T_RES,
            futures_candles=futures, mark_candles=marks,
            funding=funding, resolution_spot_price=100.0,
        )
        # Long pays funding when rate is positive: cost = 0.0001 * 5000 = 0.5.
        self.assertAlmostEqual(result.futures_funding_cost, 0.5, places=6)

    def test_short_receives_positive_funding(self):
        plan = _short_plan()
        bars = [(100, 100.5, 99.5, 100.0)] * 600
        futures, marks = _path(bars)
        funding_time = T0 + timedelta(hours=8)
        funding = [FundingRate(funding_time=funding_time, rate=0.0001)]
        result = simulate_trade(
            plan, entry_time=T0, resolution_time=T_RES,
            futures_candles=futures, mark_candles=marks,
            funding=funding, resolution_spot_price=100.0,
        )
        # Short receives funding ⇒ negative cost.
        self.assertAlmostEqual(result.futures_funding_cost, -0.5, places=6)


class LiquidationVsStopAdverseFirstTest(unittest.TestCase):
    def test_minute_that_pierces_both_resolves_to_liquidation(self):
        # Mark-low pierces liq AND futures-low pierces stop in the same minute.
        # Adverse-first: liquidation takes priority.
        plan = _long_plan()
        bars = [
            (100, 100.5, 90.0, 95.0),  # futures low 90 < stop 98 AND < liq 90.4
        ]
        futures, marks = _path(bars)
        result = simulate_trade(
            plan, entry_time=T0, resolution_time=T_RES,
            futures_candles=futures, mark_candles=marks,
            funding=[], resolution_spot_price=95.0,
        )
        self.assertEqual(result.exit_reason, EXIT_LIQUIDATION)


class MinDistanceToLiquidationTest(unittest.TestCase):
    def test_tracks_smallest_mark_to_liq_buffer_over_path(self):
        # Decouple futures (stop check) from mark (liq buffer) so neither
        # the stop nor the liquidation fires; we only observe the buffer.
        plan = _long_plan()  # stop = 98, liq = 90.4
        futures = [
            _futures(T0,                      99.5, 99.8, 99.0, 99.4),
            _futures(T0 + timedelta(minutes=1), 99.4, 99.6, 99.0, 99.2),
            _futures(T0 + timedelta(minutes=2), 99.2, 99.4, 99.0, 99.3),
        ]
        marks = [
            _mark(T0,                      99.8, 95.0),  # buffer (95 - 90.4)/100 = 0.046
            _mark(T0 + timedelta(minutes=1), 99.6, 92.0),  # buffer (92 - 90.4)/100 = 0.016 ← tightest
            _mark(T0 + timedelta(minutes=2), 99.4, 99.0),
        ]
        result = simulate_trade(
            plan, entry_time=T0, resolution_time=T_RES,
            futures_candles=futures, mark_candles=marks,
            funding=[], resolution_spot_price=99.3,
        )
        self.assertEqual(result.exit_reason, EXIT_RESOLUTION)
        self.assertAlmostEqual(result.min_distance_to_liquidation, (92.0 - 90.4) / 100.0, places=6)


if __name__ == "__main__":
    unittest.main()
