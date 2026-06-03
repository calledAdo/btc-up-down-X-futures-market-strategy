import csv
import json
import math
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from src.hca_backtest.har_rv import DailyRV, HARModel
from src.hca_backtest.models import Candle
from src.hca_backtest.z_audit import (
    CHECKPOINT_Z_AUDIT_COLUMNS,
    DAILY_Z_AUDIT_COLUMNS,
    build_checkpoint_z_audit_rows,
    build_daily_z_audit_rows,
    summarize_daily_z_audit,
    write_checkpoint_z_audit_csv,
    write_daily_z_audit_csv,
    load_z_audit_model_json,
)


def _candle(ts: datetime, open_: float, high: float, low: float, close: float) -> Candle:
    return Candle(
        open_time=ts,
        open=open_,
        high=high,
        low=low,
        close=close,
        volume=1.0,
        close_time=ts + timedelta(minutes=1) - timedelta(milliseconds=1),
    )


class ZAuditTest(unittest.TestCase):
    def test_load_z_audit_model_json_accepts_plain_har_variant_betas(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plain_har.json"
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

            model = load_z_audit_model_json(path)

        self.assertEqual(model.residual_rmse, 0.01)
        self.assertAlmostEqual(model.forecast(1.0, 2.0, 3.0, 99.0), 2.1)

    def test_load_z_audit_model_json_accepts_harq_variant_betas(self):
        with tempfile.TemporaryDirectory() as tmp:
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

            model = load_z_audit_model_json(path)

        self.assertEqual(model.model_name, "harq")
        self.assertAlmostEqual(model.forecast(1.0, 2.0, 3.0, 99.0, 4.0), 3.2)

    def test_load_z_audit_model_json_accepts_har_j_variant_betas(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "har_j.json"
            path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "model": "har_j",
                        "betas": {
                            "intercept": 0.1,
                            "beta_continuous_daily": 0.2,
                            "beta_jump_daily": 0.3,
                            "beta_weekly": 0.4,
                            "beta_monthly": 0.5,
                        },
                        "residual_rmse_variance_units": 0.01,
                    }
                ),
                encoding="utf-8",
            )

            model = load_z_audit_model_json(path)

        self.assertEqual(model.model_name, "har_j")
        self.assertAlmostEqual(model.forecast(1.0, 2.0, 3.0, 99.0, 4.0, 0.25, 0.75), 2.675)

    def test_build_daily_z_audit_rows_uses_har_forecast_and_futures_excursion(self):
        history = []
        start_day = date(2025, 3, 10)
        for offset in range(23):
            day = start_day + timedelta(days=offset)
            history.append(DailyRV(day=day, rv=0.0004, rv_minus=0.0001))
        model = HARModel(
            intercept=0.0001,
            beta_daily=1.0,
            beta_weekly=0.0,
            beta_monthly=0.0,
            beta_downside=0.0,
            residual_rmse=0.0001,
            fit_rows=100,
        )
        open_time = datetime(2025, 3, 31, 16, 0, tzinfo=timezone.utc)
        futures = [
            _candle(open_time, 100000, 100500, 99500, 100100),
            _candle(open_time + timedelta(hours=6), 100100, 103000, 100000, 102000),
            _candle(open_time + timedelta(hours=12), 102000, 102500, 98000, 99000),
            _candle(open_time + timedelta(hours=24), 99000, 99100, 98900, 99050),
        ]

        rows = build_daily_z_audit_rows(
            history,
            futures,
            model,
            start=date(2025, 4, 1),
            end=date(2025, 4, 1),
            z_values=[1.0],
        )

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.market_day, date(2025, 4, 1))
        self.assertEqual(row.window_open_utc, open_time)
        self.assertEqual(row.window_close_utc, datetime(2025, 4, 1, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(row.start_futures_price, 100000)
        self.assertEqual(row.end_futures_price, 99050)
        self.assertAlmostEqual(row.rv_forecast, 0.0005)
        self.assertAlmostEqual(row.sigma_daily, math.sqrt(0.0006))
        self.assertAlmostEqual(row.sigma_annual, math.sqrt(0.0006) * math.sqrt(365))
        self.assertAlmostEqual(row.actual_high_log_move, math.log(103000 / 100000))
        self.assertAlmostEqual(row.actual_low_log_move, math.log(100000 / 98000))
        self.assertAlmostEqual(row.actual_max_abs_log_move, math.log(103000 / 100000))
        self.assertAlmostEqual(
            row.model_expected_max_abs_log_move,
            math.sqrt(math.pi / 2) * math.sqrt(0.0006),
        )

    def test_write_daily_z_audit_csv_uses_exact_columns(self):
        history = []
        start_day = date(2025, 3, 10)
        for offset in range(23):
            history.append(DailyRV(day=start_day + timedelta(days=offset), rv=0.0004, rv_minus=0.0001))
        model = HARModel(0.0001, 1.0, 0.0, 0.0, 0.0, 0.0001)
        open_time = datetime(2025, 3, 31, 16, 0, tzinfo=timezone.utc)
        rows = build_daily_z_audit_rows(
            history,
            [
                _candle(open_time, 100000, 101000, 99000, 100500),
                _candle(open_time + timedelta(hours=24), 100500, 100600, 100400, 100450),
            ],
            model,
            start=date(2025, 4, 1),
            end=date(2025, 4, 1),
            z_values=[0.0],
        )

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "z_0_00.csv"
            write_daily_z_audit_csv(output, rows)
            with output.open(encoding="utf-8", newline="") as handle:
                header = next(csv.reader(handle))

        self.assertEqual(header, DAILY_Z_AUDIT_COLUMNS)

    def test_summarize_daily_z_audit_groups_by_z(self):
        history = []
        start_day = date(2025, 3, 10)
        for offset in range(24):
            history.append(DailyRV(day=start_day + timedelta(days=offset), rv=0.0004, rv_minus=0.0001))
        model = HARModel(0.0001, 1.0, 0.0, 0.0, 0.0, 0.0001)
        open_time = datetime(2025, 3, 31, 16, 0, tzinfo=timezone.utc)
        candles = [
            _candle(open_time, 100000, 110000, 99000, 100500),
            _candle(open_time + timedelta(days=1), 100500, 100600, 100400, 100450),
            _candle(open_time + timedelta(days=1, minutes=1), 100450, 101000, 100000, 100500),
            _candle(open_time + timedelta(days=2), 100500, 100700, 100300, 100650),
        ]

        rows = build_daily_z_audit_rows(
            history,
            candles,
            model,
            start=date(2025, 4, 1),
            end=date(2025, 4, 2),
            z_values=[0.0, 1.0],
        )
        summary = summarize_daily_z_audit(rows)

        self.assertEqual([row["z"] for row in summary], [0.0, 1.0])
        self.assertEqual(summary[0]["days"], 2)
        self.assertIn("breach_95_max_rate", summary[0])

    def test_build_checkpoint_z_audit_rows_scales_with_remaining_time(self):
        history = []
        start_day = date(2025, 3, 10)
        for offset in range(23):
            history.append(DailyRV(day=start_day + timedelta(days=offset), rv=0.0004, rv_minus=0.0001))
        model = HARModel(0.0001, 1.0, 0.0, 0.0, 0.0, 0.0001)
        open_time = datetime(2025, 3, 31, 16, 0, tzinfo=timezone.utc)
        futures = [
            _candle(open_time, 100000, 100200, 99800, 100000),
            _candle(open_time + timedelta(hours=14), 100000, 100500, 99500, 100000),
            _candle(open_time + timedelta(hours=23, minutes=59), 100000, 103000, 99000, 102000),
            _candle(open_time + timedelta(hours=24), 102000, 102500, 101500, 102000),
        ]

        rows = build_checkpoint_z_audit_rows(
            history,
            futures,
            model,
            start=date(2025, 4, 1),
            end=date(2025, 4, 1),
            z_values=[0.0],
            checkpoint_minutes_to_resolution=[1440, 600],
        )

        self.assertEqual(len(rows), 2)
        full_day, ten_hours = rows
        self.assertEqual(full_day.minutes_to_resolution, 1440)
        self.assertEqual(ten_hours.minutes_to_resolution, 600)
        self.assertAlmostEqual(full_day.sigma_remaining, math.sqrt(0.0005))
        self.assertAlmostEqual(ten_hours.sigma_remaining, math.sqrt(0.0005) * math.sqrt(600 / 1440))
        self.assertLess(ten_hours.model_expected_max_abs_log_move, full_day.model_expected_max_abs_log_move)
        self.assertAlmostEqual(ten_hours.actual_high_log_move, math.log(103000 / 100000))

    def test_write_checkpoint_z_audit_csv_uses_exact_columns(self):
        history = []
        start_day = date(2025, 3, 10)
        for offset in range(23):
            history.append(DailyRV(day=start_day + timedelta(days=offset), rv=0.0004, rv_minus=0.0001))
        model = HARModel(0.0001, 1.0, 0.0, 0.0, 0.0, 0.0001)
        open_time = datetime(2025, 3, 31, 16, 0, tzinfo=timezone.utc)
        rows = build_checkpoint_z_audit_rows(
            history,
            [
                _candle(open_time, 100000, 100200, 99800, 100000),
                _candle(open_time + timedelta(hours=24), 100000, 103000, 99000, 102000),
            ],
            model,
            start=date(2025, 4, 1),
            end=date(2025, 4, 1),
            z_values=[0.25],
            checkpoint_minutes_to_resolution=[1440],
        )

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "z_0_25.csv"
            write_checkpoint_z_audit_csv(output, rows)
            with output.open(encoding="utf-8", newline="") as handle:
                header = next(csv.reader(handle))

        self.assertEqual(header, CHECKPOINT_Z_AUDIT_COLUMNS)


if __name__ == "__main__":
    unittest.main()
