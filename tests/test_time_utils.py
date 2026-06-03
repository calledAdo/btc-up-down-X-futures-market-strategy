import unittest
from datetime import datetime, timezone

from src.hca_backtest.time_utils import (
    et_noon_to_utc,
    utc_to_wat,
    daily_window,
)


class TimeUtilsTest(unittest.TestCase):
    def test_may_noon_et_converts_to_1600_utc_and_1700_wat(self):
        utc_dt = et_noon_to_utc(2026, 5, 15)

        self.assertEqual(utc_dt, datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(utc_to_wat(utc_dt).hour, 17)

    def test_january_noon_et_converts_to_1700_utc_and_1800_wat(self):
        utc_dt = et_noon_to_utc(2026, 1, 15)

        self.assertEqual(utc_dt, datetime(2026, 1, 15, 17, 0, tzinfo=timezone.utc))
        self.assertEqual(utc_to_wat(utc_dt).hour, 18)

    def test_daily_window_runs_noon_et_to_next_noon_et(self):
        window = daily_window(2026, 5, 15)

        self.assertEqual(window.open_time_utc, datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(window.close_time_utc, datetime(2026, 5, 16, 16, 0, tzinfo=timezone.utc))


if __name__ == "__main__":
    unittest.main()
