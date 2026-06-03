import unittest
from math import isclose

from src.hca_backtest.pricing import binary_fair_probability, compute_basis_bps
from src.hca_backtest.volatility import ewma_annualized_volatility


class PricingTest(unittest.TestCase):
    def test_compute_basis_bps(self):
        self.assertEqual(compute_basis_bps(101.0, 100.0), 100.0)

    def test_binary_fair_probability_is_near_half_when_forward_equals_strike(self):
        up = binary_fair_probability(forward=100.0, strike=100.0, sigma=0.5, years_to_expiry=1 / 365)

        self.assertTrue(0.48 < up < 0.52)

    def test_binary_fair_probability_increases_when_forward_above_strike(self):
        up = binary_fair_probability(forward=105.0, strike=100.0, sigma=0.5, years_to_expiry=1 / 365)

        self.assertGreater(up, 0.90)

    def test_ewma_annualized_volatility_returns_zero_for_flat_prices(self):
        vol = ewma_annualized_volatility([100.0, 100.0, 100.0, 100.0], periods_per_year=365 * 24 * 6)

        self.assertTrue(isclose(vol, 0.0, abs_tol=1e-12))

    def test_ewma_annualized_volatility_is_positive_for_moving_prices(self):
        vol = ewma_annualized_volatility([100.0, 101.0, 99.0, 102.0], periods_per_year=365 * 24 * 6)

        self.assertGreater(vol, 0.0)


if __name__ == "__main__":
    unittest.main()
