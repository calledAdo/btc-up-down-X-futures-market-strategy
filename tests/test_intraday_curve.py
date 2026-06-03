import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile

from src.hca_backtest.intraday_curve import (
    build_intraday_variance_curve,
    load_intraday_remaining_variance_share,
    remaining_variance_share_for_minutes,
    write_intraday_variance_curve,
)
from src.hca_backtest.models import Candle


def _candle(ts: datetime, close: float) -> Candle:
    return Candle(
        open_time=ts,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=1.0,
        close_time=ts + timedelta(minutes=1) - timedelta(milliseconds=1),
    )


def _day(open_time: datetime, returns: list[float]) -> list[Candle]:
    price = 100.0
    candles = [_candle(open_time, price)]
    for offset, ret in enumerate(returns, start=1):
        price *= 2.718281828459045 ** ret
        candles.append(_candle(open_time + timedelta(minutes=offset), price))
    return candles


class IntradayCurveTest(unittest.TestCase):
    def test_curve_normalizes_each_day_before_averaging(self):
        day1 = _day(datetime(2025, 1, 1, 16, 59, tzinfo=timezone.utc), [0.01, 0.0, 0.0, 0.0])
        day2 = _day(datetime(2025, 1, 2, 16, 59, tzinfo=timezone.utc), [0.0, 0.02, 0.0, 0.0])

        payload = build_intraday_variance_curve(
            day1 + day2,
            fit_start=datetime(2025, 1, 2, tzinfo=timezone.utc).date(),
            fit_end=datetime(2025, 1, 3, tzinfo=timezone.utc).date(),
            minutes_per_day=4,
            min_returns_per_day=4,
        )

        curve = payload["curve"]
        self.assertEqual(payload["diagnostics"]["days_used"], 2)
        self.assertAlmostEqual(sum(row["mean_minute_variance_share"] for row in curve), 1.0)
        self.assertAlmostEqual(curve[0]["mean_minute_variance_share"], 0.5)
        self.assertAlmostEqual(curve[1]["mean_minute_variance_share"], 0.5)
        self.assertAlmostEqual(curve[-1]["remaining_variance_share"], 0.0)

    def test_remaining_variance_share_is_monotone_decreasing(self):
        day = _day(datetime(2025, 1, 1, 16, 59, tzinfo=timezone.utc), [0.01, 0.02, 0.03, 0.04])

        payload = build_intraday_variance_curve(
            day,
            fit_start=datetime(2025, 1, 2, tzinfo=timezone.utc).date(),
            fit_end=datetime(2025, 1, 2, tzinfo=timezone.utc).date(),
            minutes_per_day=4,
            min_returns_per_day=4,
        )

        remaining = [row["remaining_variance_share"] for row in payload["curve"]]
        self.assertEqual(remaining, sorted(remaining, reverse=True))

    def test_load_remaining_variance_share_indexes_by_minutes_to_resolution(self):
        day = _day(datetime(2025, 1, 1, 16, 59, tzinfo=timezone.utc), [0.01, 0.02, 0.03, 0.04])
        payload = build_intraday_variance_curve(
            day,
            fit_start=datetime(2025, 1, 2, tzinfo=timezone.utc).date(),
            fit_end=datetime(2025, 1, 2, tzinfo=timezone.utc).date(),
            minutes_per_day=4,
            min_returns_per_day=4,
        )

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "curve.json"
            write_intraday_variance_curve(path, payload)
            curve = load_intraday_remaining_variance_share(path)

        self.assertIn(4, curve)
        self.assertIn(1, curve)
        self.assertEqual(curve[1], 0.0)
        self.assertEqual(remaining_variance_share_for_minutes(curve, 123.0), 123.0 / 1440.0)


if __name__ == "__main__":
    unittest.main()
