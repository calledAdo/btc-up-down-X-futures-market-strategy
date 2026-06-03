import unittest
from math import isclose

from src.hca_backtest.sizing import (
    GeometryError,
    SizingConfig,
    StopInsideLiquidationError,
    size_trade,
)


COMMON = dict(
    budget=1000.0,
    leverage=10.0,
    stop_distance_fraction=0.02,
    config=SizingConfig(),
)


class GeometryTest(unittest.TestCase):
    def test_long_requires_displacement_down(self):
        plan = size_trade(
            intended_direction="long",
            futures_reference_price=99.0,
            reference_price=100.0,
            hedge_market_price=0.45,
            danger=0.3,
            **COMMON,
        )
        self.assertEqual(plan.hedge_side, "down")

    def test_long_with_E_above_K_raises(self):
        with self.assertRaises(GeometryError):
            size_trade(
                intended_direction="long",
                futures_reference_price=101.0,
                reference_price=100.0,
                hedge_market_price=0.45,
                danger=0.3,
                **COMMON,
            )

    def test_short_requires_displacement_up(self):
        plan = size_trade(
            intended_direction="short",
            futures_reference_price=101.0,
            reference_price=100.0,
            hedge_market_price=0.45,
            danger=0.3,
            **COMMON,
        )
        self.assertEqual(plan.hedge_side, "up")

    def test_short_with_E_below_K_raises(self):
        with self.assertRaises(GeometryError):
            size_trade(
                intended_direction="short",
                futures_reference_price=99.0,
                reference_price=100.0,
                hedge_market_price=0.45,
                danger=0.3,
                **COMMON,
            )


class StopVsLiquidationTest(unittest.TestCase):
    def test_stop_strictly_inside_liquidation_passes(self):
        # leverage=10, MM=0.004 ⇒ liq distance ≈ 0.096. Stop 0.02 < 0.096.
        plan = size_trade(
            intended_direction="long",
            futures_reference_price=99.0,
            reference_price=100.0,
            hedge_market_price=0.45,
            danger=0.5,
            **COMMON,
        )
        self.assertLess(plan.stop_distance_fraction, plan.liquidation_distance_fraction)

    def test_stop_at_or_beyond_liquidation_raises(self):
        with self.assertRaises(StopInsideLiquidationError):
            size_trade(
                budget=1000.0,
                intended_direction="long",
                futures_reference_price=99.0,
                reference_price=100.0,
                hedge_market_price=0.45,
                danger=0.5,
                leverage=10.0,
                stop_distance_fraction=0.10,  # exceeds 0.096 liq distance
            )

    def test_leverage_too_high_for_maintenance_margin_raises(self):
        with self.assertRaises(StopInsideLiquidationError):
            size_trade(
                budget=1000.0,
                intended_direction="long",
                futures_reference_price=99.0,
                reference_price=100.0,
                hedge_market_price=0.45,
                danger=0.5,
                leverage=250.0,  # 1/250 = 0.004 = MM, leaves no room
                stop_distance_fraction=0.001,
            )


class TwoLayerHedgeTest(unittest.TestCase):
    def test_cheap_hedge_clamps_alpha_to_market_price(self):
        # P = 0.20 < alpha_floor = 0.35 ⇒ alpha capped at P, full coverage.
        plan = size_trade(
            intended_direction="long",
            futures_reference_price=99.0,
            reference_price=100.0,
            hedge_market_price=0.20,
            danger=1.0,
            **COMMON,
        )
        self.assertTrue(isclose(plan.alpha, 0.20))

    def test_expensive_hedge_with_zero_danger_uses_only_floor(self):
        # P = 0.55, danger = 0 ⇒ alpha = alpha_floor = 0.35.
        plan = size_trade(
            intended_direction="long",
            futures_reference_price=99.0,
            reference_price=100.0,
            hedge_market_price=0.55,
            danger=0.0,
            **COMMON,
        )
        self.assertTrue(isclose(plan.alpha, 0.35))

    def test_expensive_hedge_with_max_danger_uses_full_price(self):
        # P = 0.55, danger = 1.0 ⇒ alpha = min(0.35 + 1.0*(0.55-0.35), 0.55) = 0.55.
        plan = size_trade(
            intended_direction="long",
            futures_reference_price=99.0,
            reference_price=100.0,
            hedge_market_price=0.55,
            danger=1.0,
            **COMMON,
        )
        self.assertTrue(isclose(plan.alpha, 0.55))

    def test_floor_shares_independent_of_danger(self):
        a = size_trade(
            intended_direction="long",
            futures_reference_price=99.0,
            reference_price=100.0,
            hedge_market_price=0.55,
            danger=0.0,
            **COMMON,
        )
        b = size_trade(
            intended_direction="long",
            futures_reference_price=99.0,
            reference_price=100.0,
            hedge_market_price=0.55,
            danger=1.0,
            **COMMON,
        )
        # The survival guarantee comes from the floor, which must not depend
        # on the (sigma-driven) danger score (spec §9.1).
        self.assertTrue(isclose(a.floor_shares, b.floor_shares))


class InsuredLossFuturesTest(unittest.TestCase):
    def test_marks_hedge_coverage_when_coverage_is_tighter_than_cash(self):
        # The spec warns that with normal leverage and a normal stop the
        # cash-cap almost always wins. The HEDGE_COVERAGE branch only binds at
        # the high-leverage, expensive-hedge, tight-stop corner — exercised here.
        plan = size_trade(
            budget=1000.0,
            intended_direction="long",
            futures_reference_price=99.0,
            reference_price=100.0,
            hedge_market_price=0.70,
            danger=0.0,
            leverage=100.0,
            stop_distance_fraction=0.003,
        )
        self.assertEqual(plan.bound_by, "HEDGE_COVERAGE")
        self.assertTrue(isclose(plan.futures_margin, plan.futures_notional / 100.0))

    def test_marks_cash_cap_when_cash_is_tighter_than_coverage(self):
        # Wide stop + low leverage burns coverage faster than cash.
        plan = size_trade(
            budget=1000.0,
            intended_direction="long",
            futures_reference_price=99.0,
            reference_price=100.0,
            hedge_market_price=0.45,
            danger=1.0,
            leverage=2.0,
            stop_distance_fraction=0.05,
        )
        self.assertEqual(plan.bound_by, "CASH_CAP")
        # Notional should not exceed leverage * cash-after-hedge.
        cash_after_hedge = 1000.0 - plan.alpha * 1000.0
        self.assertLessEqual(plan.futures_notional, cash_after_hedge * 2.0 + 1e-9)


class StopAndLiquidationPriceTest(unittest.TestCase):
    def test_long_places_stop_and_liquidation_below_entry(self):
        plan = size_trade(
            intended_direction="long",
            futures_reference_price=100.0,
            reference_price=101.0,
            hedge_market_price=0.45,
            danger=0.3,
            **COMMON,
        )
        self.assertLess(plan.stop_price, plan.futures_entry_price)
        self.assertLess(plan.liquidation_price, plan.stop_price)

    def test_short_places_stop_and_liquidation_above_entry(self):
        plan = size_trade(
            intended_direction="short",
            futures_reference_price=101.0,
            reference_price=100.0,
            hedge_market_price=0.45,
            danger=0.3,
            **COMMON,
        )
        self.assertGreater(plan.stop_price, plan.futures_entry_price)
        self.assertGreater(plan.liquidation_price, plan.stop_price)


class SlippageApplicationTest(unittest.TestCase):
    def test_long_pays_slippage_above_reference(self):
        plan = size_trade(
            intended_direction="long",
            futures_reference_price=100.0,
            reference_price=101.0,
            hedge_market_price=0.45,
            danger=0.3,
            **COMMON,
        )
        self.assertGreater(plan.futures_entry_price, 100.0)
        self.assertGreater(plan.hedge_price_effective, 0.45)

    def test_short_pays_slippage_below_reference(self):
        plan = size_trade(
            intended_direction="short",
            futures_reference_price=101.0,
            reference_price=100.0,
            hedge_market_price=0.45,
            danger=0.3,
            **COMMON,
        )
        self.assertLess(plan.futures_entry_price, 101.0)


if __name__ == "__main__":
    unittest.main()
