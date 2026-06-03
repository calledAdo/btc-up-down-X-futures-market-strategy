import math
import unittest
from datetime import date, timedelta

from src.hca_backtest.har_rv import DailyRV
from src.hca_backtest.har_variants import (
    HAR_VARIANTS,
    forecast_loss,
    fit_variant,
    forecast_by_day,
)


def _history(n: int) -> list[DailyRV]:
    rows = []
    state = 17
    for i in range(n):
        state = (1103515245 * state + 12345) & 0x7FFFFFFF
        shock = (state / 0x7FFFFFFF - 0.5) * 0.00005
        rv_plus = 0.0002 + (i % 11) * 0.000006 + shock
        state = (1103515245 * state + 12345) & 0x7FFFFFFF
        shock = (state / 0x7FFFFFFF - 0.5) * 0.00003
        rv_minus = 0.0001 + (i % 7) * 0.000004 + shock
        rows.append(
            DailyRV(
                day=date(2025, 1, 1) + timedelta(days=i),
                rv=rv_plus + rv_minus,
                rv_minus=rv_minus,
                realized_quarticity=0.00000001 + (rv_plus + rv_minus) ** 2 * (1.0 + (i % 5) * 0.1),
                bipower_variation=(rv_plus + rv_minus) * (0.75 + (i % 4) * 0.05),
            )
        )
    return rows


class HARVariantsTest(unittest.TestCase):
    def test_all_expected_variants_are_registered(self):
        self.assertEqual(
            sorted(HAR_VARIANTS),
            ["asymmetric_downside", "har_j", "harq", "plain_har", "split_semivariance"],
        )

    def test_fit_variant_uses_expected_coefficients_per_model_shape(self):
        history = _history(80)

        plain = fit_variant("plain_har", history)
        harq = fit_variant("harq", history)
        har_j = fit_variant("har_j", history)
        asymmetric = fit_variant("asymmetric_downside", history)
        split = fit_variant("split_semivariance", history)

        self.assertEqual(set(plain.betas), {"intercept", "beta_daily", "beta_weekly", "beta_monthly"})
        self.assertEqual(
            set(harq.betas),
            {"intercept", "beta_daily", "beta_daily_quarticity", "beta_weekly", "beta_monthly"},
        )
        self.assertEqual(
            set(har_j.betas),
            {"intercept", "beta_continuous_daily", "beta_jump_daily", "beta_weekly", "beta_monthly"},
        )
        self.assertEqual(
            set(asymmetric.betas),
            {"intercept", "beta_daily", "beta_weekly", "beta_monthly", "beta_downside"},
        )
        self.assertEqual(
            set(split.betas),
            {"intercept", "beta_upside", "beta_downside", "beta_weekly", "beta_monthly"},
        )
        self.assertGreater(plain.residual_rmse, 0)
        self.assertGreater(harq.residual_rmse, 0)
        self.assertGreater(har_j.residual_rmse, 0)
        self.assertGreater(asymmetric.residual_rmse, 0)
        self.assertGreater(split.residual_rmse, 0)

    def test_forecast_by_day_uses_prior_22_day_features(self):
        history = _history(40)
        model = fit_variant("plain_har", history[:35])

        forecasts = forecast_by_day(model, history)

        self.assertIn(date(2025, 1, 23), forecasts)
        self.assertNotIn(date(2025, 1, 22), forecasts)

    def test_forecast_loss_includes_rmse_mae_and_qlike(self):
        history = _history(35)
        model = fit_variant("plain_har", history[:30])
        forecasts = forecast_by_day(model, history)

        loss = forecast_loss(history, forecasts, start=date(2025, 1, 23), end=date(2025, 2, 4))

        self.assertEqual(loss["rows"], 13)
        self.assertGreaterEqual(loss["rmse"], 0)
        self.assertGreaterEqual(loss["mae"], 0)
        self.assertTrue(math.isfinite(loss["qlike"]))


if __name__ == "__main__":
    unittest.main()
