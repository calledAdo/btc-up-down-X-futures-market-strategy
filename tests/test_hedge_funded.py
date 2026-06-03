import unittest

from src.hca_backtest.hedge_funded import (
    distance_to_strike,
    evaluate_hedge_funded_entry,
    required_leverage_to_cover_hedge,
)


class HedgeFundedMathTest(unittest.TestCase):
    def test_required_leverage_cancels_share_count(self):
        self.assertAlmostEqual(
            required_leverage_to_cover_hedge(
                hedge_price=0.65,
                distance_to_strike=0.02,
            ),
            92.85714285714286,
        )

    def test_cover_ratio_reaches_one_at_required_leverage(self):
        result = evaluate_hedge_funded_entry(
            hedge_price=0.65,
            entry_price=102.0,
            strike_price=100.0,
            intended_direction="short",
            safety_markup=1.15,
            leverage_cap=110.0,
        )

        self.assertTrue(result.geometry_valid)
        self.assertAlmostEqual(result.distance_to_strike, 2.0 / 102.0)
        self.assertAlmostEqual(result.cover_ratio_at_required, 1.0)
        self.assertAlmostEqual(result.actual_leverage, result.required_leverage * 1.15)
        self.assertTrue(result.accepted_by_cap)

    def test_rejects_wrong_geometry(self):
        result = evaluate_hedge_funded_entry(
            hedge_price=0.65,
            entry_price=99.0,
            strike_price=100.0,
            intended_direction="short",
            safety_markup=1.15,
            leverage_cap=200.0,
        )

        self.assertFalse(result.geometry_valid)
        self.assertFalse(result.accepted_by_cap)

    def test_distance_requires_distinct_prices(self):
        with self.assertRaises(ValueError):
            distance_to_strike(entry_price=100.0, strike_price=100.0)

    def test_hedge_price_must_be_open_interval(self):
        with self.assertRaises(ValueError):
            required_leverage_to_cover_hedge(
                hedge_price=1.0,
                distance_to_strike=0.02,
            )


if __name__ == "__main__":
    unittest.main()
