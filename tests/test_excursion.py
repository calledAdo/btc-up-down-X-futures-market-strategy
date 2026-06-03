import math
import unittest

from src.hca_backtest.excursion import (
    HOURS_PER_YEAR,
    adverse_excursion,
    excursion_gate_passes,
)


class AdverseExcursionTest(unittest.TestCase):
    def test_zero_horizon_returns_zero(self):
        result = adverse_excursion(
            sigma_annual=0.5, T_hours=0.0, side="long", n_paths=100,
        )
        self.assertEqual(result.e_max, 0.0)
        self.assertEqual(result.mean_excursion, 0.0)

    def test_zero_sigma_returns_zero(self):
        result = adverse_excursion(
            sigma_annual=0.0, T_hours=12.0, side="long", n_paths=100,
        )
        self.assertEqual(result.e_max, 0.0)

    def test_mean_matches_closed_form_for_zero_drift_brownian_motion(self):
        # For zero-drift BM starting at 0, E[-min_{t<=T} B_t] = sigma * sqrt(2T/pi).
        # With small sigma*sqrt(T), the price-fraction (1 - exp(L_min)) is well
        # approximated by -L_min, so the MC mean should match the closed form.
        sigma_annual = 0.5
        T_hours = 24.0
        T_years = T_hours / HOURS_PER_YEAR
        expected = sigma_annual * math.sqrt(2.0 * T_years / math.pi)

        result = adverse_excursion(
            sigma_annual=sigma_annual,
            T_hours=T_hours,
            side="long",
            drift_annual=0.0,
            quantile=0.95,
            n_paths=10000,
            steps_per_hour=12,
            seed=42,
        )
        # Within 8% — MC noise plus a tiny exp() correction at this sigma*sqrt(T).
        self.assertAlmostEqual(result.mean_excursion, expected, delta=expected * 0.08)

    def test_long_and_short_are_symmetric_under_zero_drift(self):
        kwargs = dict(
            sigma_annual=0.5, T_hours=12.0, drift_annual=0.0,
            quantile=0.95, n_paths=4000, steps_per_hour=12,
        )
        long_result = adverse_excursion(side="long", seed=7, **kwargs)
        short_result = adverse_excursion(side="short", seed=7, **kwargs)
        # Under zero drift the running min and running max have the same
        # distribution; on the same seed the means should track closely.
        self.assertAlmostEqual(
            long_result.mean_excursion,
            short_result.mean_excursion,
            delta=long_result.mean_excursion * 0.10,
        )

    def test_e_max_grows_with_horizon(self):
        short_horizon = adverse_excursion(
            sigma_annual=0.5, T_hours=1.0, side="long", n_paths=2000, seed=1,
        )
        long_horizon = adverse_excursion(
            sigma_annual=0.5, T_hours=24.0, side="long", n_paths=2000, seed=1,
        )
        self.assertGreater(long_horizon.e_max, short_horizon.e_max)

    def test_e_max_grows_with_volatility(self):
        calm = adverse_excursion(
            sigma_annual=0.2, T_hours=12.0, side="long", n_paths=2000, seed=2,
        )
        wild = adverse_excursion(
            sigma_annual=1.0, T_hours=12.0, side="long", n_paths=2000, seed=2,
        )
        self.assertGreater(wild.e_max, calm.e_max)

    def test_higher_quantile_is_at_least_as_extreme(self):
        kwargs = dict(
            sigma_annual=0.5, T_hours=12.0, side="long",
            n_paths=4000, steps_per_hour=12, seed=3,
        )
        q50 = adverse_excursion(quantile=0.50, **kwargs)
        q95 = adverse_excursion(quantile=0.95, **kwargs)
        q99 = adverse_excursion(quantile=0.99, **kwargs)
        self.assertLessEqual(q50.e_max, q95.e_max)
        self.assertLessEqual(q95.e_max, q99.e_max)

    def test_rejects_invalid_side(self):
        with self.assertRaises(ValueError):
            adverse_excursion(sigma_annual=0.5, T_hours=12.0, side="bad")

    def test_rejects_quantile_out_of_range(self):
        with self.assertRaises(ValueError):
            adverse_excursion(sigma_annual=0.5, T_hours=12.0, side="long", quantile=0.0)
        with self.assertRaises(ValueError):
            adverse_excursion(sigma_annual=0.5, T_hours=12.0, side="long", quantile=1.0)


class ExcursionGateTest(unittest.TestCase):
    def test_gate_passes_when_stop_strictly_exceeds_e_max(self):
        passed, result = excursion_gate_passes(
            sigma_annual=0.5,
            T_hours=4.0,
            side="long",
            stop_distance_fraction=0.50,  # absurdly wide
            n_paths=2000,
            seed=4,
        )
        self.assertTrue(passed)
        self.assertLess(result.e_max, 0.50)

    def test_gate_fails_when_stop_is_inside_e_max(self):
        passed, result = excursion_gate_passes(
            sigma_annual=0.5,
            T_hours=24.0,
            side="long",
            stop_distance_fraction=0.0001,  # tighter than any realistic excursion
            n_paths=2000,
            seed=4,
        )
        self.assertFalse(passed)
        self.assertGreater(result.e_max, 0.0001)

    def test_gate_rejects_non_positive_stop(self):
        with self.assertRaises(ValueError):
            excursion_gate_passes(
                sigma_annual=0.5, T_hours=4.0, side="long",
                stop_distance_fraction=0.0,
            )


if __name__ == "__main__":
    unittest.main()
