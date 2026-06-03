import unittest
from datetime import datetime, timedelta, timezone

from src.hca_backtest.backtest import (
    BacktestParams,
    TradeContext,
    VERDICT_ACCEPTED,
    VERDICT_REJECT_EXCURSION,
    VERDICT_REJECT_GEOMETRY,
    VERDICT_REJECT_STOP_VS_LIQ,
    run_candidate,
)
from src.hca_backtest.models import Candle
from src.hca_backtest.risk_envelope import RiskEnvelopeConfig
from src.hca_backtest.scanner import EntryCandidate


T0 = datetime(2025, 9, 1, 16, 0, tzinfo=timezone.utc)
T_RES = T0 + timedelta(hours=4)


def _candle(ts, o, h, l, c) -> Candle:
    return Candle(open_time=ts, open=o, high=h, low=l, close=c,
                  volume=0.0, close_time=ts, taker_buy_volume=None)


def _quiet_context(entry_price: float, hours: int = 4, resolution_price: float = 99.0) -> TradeContext:
    futures, marks = [], []
    for i in range(hours * 60):
        ts = T0 + timedelta(minutes=i)
        futures.append(_candle(ts, entry_price, entry_price + 0.2, entry_price - 0.2, entry_price))
        marks.append(_candle(ts, entry_price, entry_price + 0.2, entry_price - 0.2, entry_price))
    return TradeContext(
        futures_candles=futures,
        mark_candles=marks,
        funding=[],
        resolution_spot_price=resolution_price,
    )


def _candidate(
    direction: str = "long",
    futures_price: float = 99.0,
    reference_price: float = 100.0,
    sigma_final: float = 0.4,
    hours_left: float = 4.0,
    hedge_market_price: float = 0.45,
    source2_score: float = 0.6,
) -> EntryCandidate:
    return EntryCandidate(
        market_id="m1",
        market_slug="m1",
        timestamp_utc=T0,
        resolution_time_utc=T_RES,
        intended_direction=direction,
        polymarket_side="down" if direction == "long" else "up",
        futures_entry_price=futures_price,
        spot_price=futures_price,
        reference_price=reference_price,
        sigma_final=sigma_final,
        hedge_market_price=hedge_market_price,
        time_remaining_hours=hours_left,
        source1_edge=0.05,
        sig_a=0.4, sig_b=0.4, sig_c=0.4, sig_d=0.6,
        source2_score=source2_score,
    )


PARAMS_FAST = BacktestParams(
    budget=1000.0, leverage=10.0, stop_distance_fraction=0.02,
    excursion_quantile=0.95, excursion_n_paths=400, danger_from="source2",
)


class RunCandidateHappyPathTest(unittest.TestCase):
    def test_passes_all_gates_and_simulates(self):
        candidate = _candidate(direction="long", hours_left=1.0, sigma_final=0.4)
        context = _quiet_context(entry_price=99.0, hours=4, resolution_price=99.5)
        row = run_candidate(candidate, context, PARAMS_FAST)
        self.assertEqual(row.verdict, VERDICT_ACCEPTED)
        self.assertIsNotNone(row.plan)
        self.assertIsNotNone(row.result)
        self.assertEqual(row.plan.intended_direction, "long")


class GeometryRejectTest(unittest.TestCase):
    def test_long_with_E_above_K_rejected(self):
        candidate = _candidate(direction="long", futures_price=101.0, reference_price=100.0)
        context = _quiet_context(entry_price=101.0)
        row = run_candidate(candidate, context, PARAMS_FAST)
        self.assertEqual(row.verdict, VERDICT_REJECT_GEOMETRY)
        self.assertIsNone(row.plan)


class StopVsLiquidationRejectTest(unittest.TestCase):
    def test_stop_beyond_liquidation_rejected(self):
        candidate = _candidate(direction="long", futures_price=99.0, reference_price=100.0)
        context = _quiet_context(entry_price=99.0)
        params = BacktestParams(
            budget=1000.0, leverage=10.0,
            stop_distance_fraction=0.15,  # > 1/10 - 0.004 = 0.096
            excursion_n_paths=200,
        )
        row = run_candidate(candidate, context, params)
        self.assertEqual(row.verdict, VERDICT_REJECT_STOP_VS_LIQ)


class ExcursionRejectTest(unittest.TestCase):
    def test_high_sigma_far_horizon_rejected_by_excursion(self):
        # Long, 24h, σ=1.0 ⇒ E_max_95 ~ 9-10% — far beyond stop 2%.
        candidate = _candidate(
            direction="long", hours_left=24.0, sigma_final=1.0,
        )
        context = _quiet_context(entry_price=99.0)
        row = run_candidate(candidate, context, PARAMS_FAST)
        self.assertEqual(row.verdict, VERDICT_REJECT_EXCURSION)
        # Plan is built before the gate runs, so it should still be attached.
        self.assertIsNotNone(row.plan)
        self.assertIsNotNone(row.e_max)
        self.assertGreater(row.e_max, 0.02)
        self.assertIsNone(row.result)


class DangerFromConfigTest(unittest.TestCase):
    def test_fixed_danger_value_overrides_source2(self):
        candidate = _candidate(source2_score=0.0)
        context = _quiet_context(entry_price=99.0)
        params = BacktestParams(
            budget=1000.0, leverage=10.0, stop_distance_fraction=0.02,
            excursion_n_paths=200, danger_from="fixed:1.0",
        )
        row = run_candidate(candidate, context, params)
        # With danger=1.0 the adaptive layer kicks in for any P > alpha_floor.
        self.assertEqual(row.verdict, VERDICT_ACCEPTED)
        self.assertGreater(row.plan.alpha, 0.35)


class DerivedRiskEnvelopeTest(unittest.TestCase):
    def test_derived_mode_sets_leverage_and_stop_from_e_max(self):
        candidate = _candidate(
            direction="long",
            hours_left=1.0,
            sigma_final=0.4,
        )
        context = _quiet_context(entry_price=99.0, hours=4, resolution_price=99.5)
        params = BacktestParams(
            budget=1000.0,
            leverage_mode="derived",
            excursion_quantile=0.95,
            excursion_n_paths=400,
            danger_from="source2",
            risk_envelope_config=RiskEnvelopeConfig(max_leverage=20.0),
        )

        row = run_candidate(candidate, context, params)

        self.assertEqual(row.verdict, VERDICT_ACCEPTED)
        self.assertIsNotNone(row.e_max)
        self.assertGreater(row.plan.stop_distance_fraction, row.e_max)
        self.assertGreater(row.plan.liquidation_distance_fraction, row.plan.stop_distance_fraction)
        self.assertLessEqual(row.plan.leverage, 20.0)

    def test_derived_mode_rejects_when_no_safe_leverage_exists(self):
        candidate = _candidate(
            direction="long",
            hours_left=24.0,
            sigma_final=8.0,
        )
        context = _quiet_context(entry_price=99.0, hours=4, resolution_price=99.5)
        params = BacktestParams(
            budget=1000.0,
            leverage_mode="derived",
            excursion_quantile=0.95,
            excursion_n_paths=200,
            danger_from="source2",
            risk_envelope_config=RiskEnvelopeConfig(max_leverage=20.0),
        )

        row = run_candidate(candidate, context, params)

        self.assertEqual(row.verdict, VERDICT_REJECT_EXCURSION)
        self.assertIsNone(row.plan)
        self.assertIn("no leverage", row.reject_reason)


if __name__ == "__main__":
    unittest.main()
