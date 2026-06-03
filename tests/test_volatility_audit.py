import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.hca_backtest.models import Candle, JoinedSnapshot
from src.hca_backtest.volatility_audit import (
    build_ai_multiplier_sensitivity,
    build_volatility_audit,
    summarize_volatility_audit,
    write_ai_multiplier_sensitivity_csv,
    write_volatility_audit_csv,
)


def _snapshot(market_id: str, timestamp: datetime, sigma: float = 0.50) -> JoinedSnapshot:
    open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
    close_time = open_time + timedelta(hours=24)
    return JoinedSnapshot(
        market_id=market_id,
        market_slug=f"{market_id}-slug",
        open_time_utc=open_time,
        close_time_utc=close_time,
        k_spot=100.0,
        resolution_price_spot=103.0,
        resolution=None,
        timestamp_utc=timestamp,
        t_remaining_hours=(close_time - timestamp).total_seconds() / 3600,
        btc_spot=101.0,
        btc_futures=101.1,
        basis_bps=10.0,
        poly_up_mid=0.55,
        poly_down_mid=0.45,
        poly_sum=1.0,
        funding_rate=0.0001,
        sigma_har=sigma,
        displacement_pct=0.01,
    )


def _candle(ts: datetime, high: float, low: float, close: float = 100.0) -> Candle:
    return Candle(
        open_time=ts,
        open=close,
        high=high,
        low=low,
        close=close,
        volume=1.0,
        close_time=ts + timedelta(minutes=1) - timedelta(milliseconds=1),
    )


class VolatilityAuditTest(unittest.TestCase):
    def test_builds_terminal_bands_and_actual_intraday_displacement(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        snapshots = [_snapshot("m1", open_time + timedelta(minutes=15), sigma=0.50)]
        spot_candles = [
            _candle(open_time, high=101.0, low=99.0),
            _candle(open_time + timedelta(hours=6), high=106.0, low=98.0),
            _candle(open_time + timedelta(hours=12), high=104.0, low=97.0),
            _candle(open_time + timedelta(hours=24), high=200.0, low=50.0),
        ]

        rows = build_volatility_audit(snapshots, spot_candles)

        self.assertEqual(len(rows), 1)
        row = rows[0]
        one_sigma = 0.50 * math.sqrt(24 / 8760)
        self.assertEqual(row.market_id, "m1")
        self.assertAlmostEqual(row.model_1sigma_terminal_pct, one_sigma)
        self.assertAlmostEqual(row.model_95_terminal_pct, 1.645 * one_sigma)
        self.assertAlmostEqual(row.model_99_terminal_pct, 2.33 * one_sigma)
        self.assertAlmostEqual(row.actual_close_displacement_pct, 0.03)
        self.assertAlmostEqual(row.actual_high_displacement_pct, 0.06)
        self.assertAlmostEqual(row.actual_low_displacement_pct, -0.03)
        self.assertAlmostEqual(row.actual_max_abs_displacement_pct, 0.06)
        self.assertAlmostEqual(row.actual_max_abs_to_1sigma, 0.06 / one_sigma)

    def test_builds_model_expected_max_within_day_comparison(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        snapshots = [_snapshot("m1", open_time + timedelta(minutes=15), sigma=0.50)]
        spot_candles = [
            _candle(open_time, high=105.0, low=99.0),
        ]

        row = build_volatility_audit(snapshots, spot_candles)[0]

        one_sigma = 0.50 * math.sqrt(24 / 8760)
        expected_max = math.sqrt(math.pi / 2) * one_sigma
        self.assertAlmostEqual(row.model_expected_max_abs_displacement_pct, expected_max)
        self.assertAlmostEqual(row.model_95_max_abs_displacement_pct, 1.645 * expected_max)
        self.assertAlmostEqual(row.model_99_max_abs_displacement_pct, 2.33 * expected_max)
        self.assertAlmostEqual(row.actual_max_abs_to_expected_max, 0.05 / expected_max)
        self.assertAlmostEqual(row.actual_max_abs_to_95_max, 0.05 / (1.645 * expected_max))
        self.assertAlmostEqual(row.actual_max_abs_to_99_max, 0.05 / (2.33 * expected_max))
        self.assertAlmostEqual(row.model_expected_max_to_actual_max_abs, expected_max / 0.05)
        self.assertAlmostEqual(row.model_95_max_to_actual_max_abs, (1.645 * expected_max) / 0.05)
        self.assertAlmostEqual(row.model_99_max_to_actual_max_abs, (2.33 * expected_max) / 0.05)

    def test_uses_first_snapshot_sigma_and_reports_market_sigma_range(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        snapshots = [
            _snapshot("m1", open_time + timedelta(minutes=15), sigma=0.40),
            _snapshot("m1", open_time + timedelta(hours=12), sigma=0.70),
        ]
        spot_candles = [_candle(open_time, high=100.5, low=99.5)]

        row = build_volatility_audit(snapshots, spot_candles)[0]

        self.assertAlmostEqual(row.sigma_final, 0.40)
        self.assertAlmostEqual(row.sigma_min, 0.40)
        self.assertAlmostEqual(row.sigma_max, 0.70)

    def test_summary_counts_band_breaches(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        snapshots = [_snapshot("m1", open_time + timedelta(minutes=15), sigma=0.50)]
        spot_candles = [
            _candle(open_time, high=120.0, low=99.0),
        ]
        rows = build_volatility_audit(snapshots, spot_candles)

        summary = summarize_volatility_audit(rows)

        self.assertEqual(summary["rows"], 1)
        self.assertEqual(summary["breach_1sigma"], 1)
        self.assertEqual(summary["breach_95"], 1)
        self.assertEqual(summary["breach_99"], 1)

    def test_ai_multiplier_sensitivity_scales_model_bands_without_changing_actuals(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        rows = build_volatility_audit(
            [_snapshot("m1", open_time + timedelta(minutes=15), sigma=0.50)],
            [_candle(open_time, high=105.0, low=99.0)],
        )

        sensitivity = build_ai_multiplier_sensitivity(rows, [1.0, 2.0])

        self.assertEqual(len(sensitivity), 2)
        self.assertEqual(sensitivity[0].ai_multiplier, 1.0)
        self.assertEqual(sensitivity[0].rows, 1)
        self.assertEqual(sensitivity[0].breach_expected_max, 1)
        self.assertEqual(sensitivity[1].ai_multiplier, 2.0)
        self.assertEqual(sensitivity[1].breach_expected_max, 0)
        self.assertAlmostEqual(
            sensitivity[1].median_model_expected_max_abs_displacement_pct,
            2 * sensitivity[0].median_model_expected_max_abs_displacement_pct,
        )
        self.assertAlmostEqual(
            sensitivity[1].median_actual_max_abs_displacement_pct,
            sensitivity[0].median_actual_max_abs_displacement_pct,
        )

    def test_writes_ai_multiplier_sensitivity_csv(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        rows = build_volatility_audit(
            [_snapshot("m1", open_time + timedelta(minutes=15), sigma=0.50)],
            [_candle(open_time, high=105.0, low=99.0)],
        )
        sensitivity = build_ai_multiplier_sensitivity(rows, [1.0, 2.0])

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "sensitivity.csv"
            write_ai_multiplier_sensitivity_csv(output, sensitivity)

            text = output.read_text(encoding="utf-8")

        self.assertIn("ai_multiplier,rows", text)
        self.assertIn("2.0,1", text)

    def test_writes_csv_with_expected_columns(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        rows = build_volatility_audit(
            [_snapshot("m1", open_time + timedelta(minutes=15))],
            [_candle(open_time, high=101.0, low=99.0)],
        )

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "audit.csv"
            write_volatility_audit_csv(output, rows)

            text = output.read_text(encoding="utf-8")

        self.assertIn("market_id,market_slug,open_time_utc", text)
        self.assertIn("model_99_terminal_pct", text)
        self.assertIn("model_expected_max_abs_displacement_pct", text)
        self.assertIn("model_expected_max_to_actual_max_abs", text)
        self.assertIn("m1,m1-slug", text)


if __name__ == "__main__":
    unittest.main()
