import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from src.hca_backtest.har_forecast import (
    forecast_sigma_by_day,
    load_har_model_json,
)
from src.hca_backtest.har_rv import DailyRV, sigma_final


class HARForecastTest(unittest.TestCase):
    def test_load_har_model_json_reads_frozen_betas(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "har_betas.json"
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "model": "asymmetric_har_rv_v1",
                        "betas": {
                            "intercept": 0.1,
                            "beta_daily": 0.2,
                            "beta_weekly": 0.3,
                            "beta_monthly": 0.4,
                            "beta_downside": 0.5,
                        },
                        "residual_rmse_variance_units": 0.01,
                    }
                ),
                encoding="utf-8",
            )

            model = load_har_model_json(path)

            self.assertEqual(model.intercept, 0.1)
            self.assertEqual(model.beta_downside, 0.5)
            self.assertEqual(model.residual_rmse, 0.01)

    def test_load_har_model_json_accepts_plain_har_betas(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "har_betas.json"
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "model": "plain_har",
                        "betas": {
                            "intercept": 0.1,
                            "beta_daily": 0.2,
                            "beta_weekly": 0.3,
                            "beta_monthly": 0.4,
                        },
                        "residual_rmse_variance_units": 0.01,
                    }
                ),
                encoding="utf-8",
            )

            model = load_har_model_json(path)

        self.assertEqual(model.residual_rmse, 0.01)
        self.assertAlmostEqual(model.forecast(1.0, 2.0, 3.0, 99.0), 2.1)

    def test_load_har_model_json_accepts_harq_betas(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "harq.json"
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "model": "harq",
                        "betas": {
                            "intercept": 0.1,
                            "beta_daily": 0.2,
                            "beta_daily_quarticity": 0.3,
                            "beta_weekly": 0.4,
                            "beta_monthly": 0.5,
                        },
                        "residual_rmse_variance_units": 0.01,
                    }
                ),
                encoding="utf-8",
            )

            model = load_har_model_json(path)

        self.assertEqual(model.residual_rmse, 0.01)
        self.assertAlmostEqual(model.forecast(1.0, 2.0, 3.0, 99.0, 4.0), 3.2)

    def test_forecast_sigma_by_day_uses_only_prior_days(self):
        history = [
            DailyRV(day=date(2025, 1, 1) + timedelta(days=i), rv=0.0004, rv_minus=0.0001)
            for i in range(23)
        ]
        model = load_har_model_json_payload(
            intercept=0.0,
            beta_daily=1.0,
            beta_weekly=0.0,
            beta_monthly=0.0,
            beta_downside=0.0,
            residual_rmse=0.0,
        )

        forecasts = forecast_sigma_by_day(history, model)

        target_day = date(2025, 1, 23)
        self.assertTrue(target_day in forecasts)
        self.assertAlmostEqual(forecasts[target_day], sigma_final(0.0004, 0.0, z=1.0, ai_multiplier=1.0))


def load_har_model_json_payload(
    *,
    intercept: float,
    beta_daily: float,
    beta_weekly: float,
    beta_monthly: float,
    beta_downside: float,
    residual_rmse: float,
):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "har_betas.json"
        path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "model": "asymmetric_har_rv_v1",
                    "betas": {
                        "intercept": intercept,
                        "beta_daily": beta_daily,
                        "beta_weekly": beta_weekly,
                        "beta_monthly": beta_monthly,
                        "beta_downside": beta_downside,
                    },
                    "residual_rmse_variance_units": residual_rmse,
                }
            ),
            encoding="utf-8",
        )
        return load_har_model_json(path)


if __name__ == "__main__":
    unittest.main()
