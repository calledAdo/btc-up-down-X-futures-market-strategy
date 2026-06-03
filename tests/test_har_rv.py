import math
import unittest
from datetime import date, datetime, timedelta, timezone
from math import isclose, sqrt

from src.hca_backtest.har_rv import (
    BARS_PER_DAY,
    DailyRV,
    aggregate_5min_closes,
    build_features,
    daily_realized_variance,
    fit_har,
    polymarket_window_realized_variance,
    sigma_final,
)
from src.hca_backtest.models import Candle


def _candle(ts: datetime, close: float) -> Candle:
    return Candle(
        open_time=ts,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=0.0,
        close_time=ts,
        taker_buy_volume=None,
    )


class AggregateFiveMinuteTest(unittest.TestCase):
    def test_keeps_close_of_each_five_minute_bucket(self):
        base = datetime(2025, 9, 1, tzinfo=timezone.utc)
        # Build 15 one-min candles; closes of minutes 4, 9, 14 should survive.
        candles = [_candle(base + timedelta(minutes=i), 100.0 + i) for i in range(15)]
        out = aggregate_5min_closes(candles)
        self.assertEqual([row[0].minute for row in out], [4, 9, 14])
        self.assertEqual([row[1] for row in out], [104.0, 109.0, 114.0])

    def test_sorts_input_before_selecting_five_minute_boundaries(self):
        base = datetime(2025, 9, 1, tzinfo=timezone.utc)
        candles = [
            _candle(base + timedelta(minutes=9), 109.0),
            _candle(base + timedelta(minutes=4), 104.0),
            _candle(base + timedelta(minutes=14), 114.0),
        ]

        out = aggregate_5min_closes(candles)

        self.assertEqual([row[0].minute for row in out], [4, 9, 14])
        self.assertEqual([row[1] for row in out], [104.0, 109.0, 114.0])


class DailyRealizedVarianceTest(unittest.TestCase):
    def test_rv_and_downside_on_known_series(self):
        base = datetime(2025, 9, 1, tzinfo=timezone.utc)
        closes = [
            (base + timedelta(minutes=5), 100.0),
            (base + timedelta(minutes=10), 101.0),  # +log(1.01)
            (base + timedelta(minutes=15), 100.0),  # -log(1.01)
            (base + timedelta(minutes=20), 99.0),   # -log(100/99)
        ]
        [row] = daily_realized_variance(closes)
        from math import log as ln
        r1 = ln(101 / 100)
        r2 = ln(100 / 101)
        r3 = ln(99 / 100)
        self.assertTrue(isclose(row.rv, r1 ** 2 + r2 ** 2 + r3 ** 2))
        self.assertTrue(isclose(row.rv_minus, r2 ** 2 + r3 ** 2))

    def test_assigns_cross_midnight_return_to_day_where_return_ends(self):
        base = datetime(2025, 9, 1, 23, 59, tzinfo=timezone.utc)
        closes = [
            (base, 100.0),
            (base + timedelta(minutes=5), 99.0),
            (base + timedelta(minutes=10), 98.0),
        ]

        [row] = daily_realized_variance(closes)

        from math import log as ln
        r1 = ln(99 / 100)
        r2 = ln(98 / 99)
        self.assertEqual(row.day, date(2025, 9, 2))
        self.assertTrue(isclose(row.rv, r1 ** 2 + r2 ** 2))
        self.assertTrue(isclose(row.rv_minus, r1 ** 2 + r2 ** 2))

    def test_sorts_closes_before_computing_returns(self):
        base = datetime(2025, 9, 1, tzinfo=timezone.utc)
        closes = [
            (base + timedelta(minutes=10), 102.0),
            (base, 100.0),
            (base + timedelta(minutes=5), 101.0),
        ]

        [row] = daily_realized_variance(closes)

        from math import log as ln
        r1 = ln(101 / 100)
        r2 = ln(102 / 101)
        self.assertTrue(isclose(row.rv, r1 ** 2 + r2 ** 2))

    def test_polymarket_window_labels_returns_by_noon_et_close_date(self):
        # May 1, 2025 is in EDT, so the Polymarket window labeled 2025-05-01
        # runs from 2025-04-30 16:00 UTC through 2025-05-01 16:00 UTC.
        closes = [
            (datetime(2025, 4, 30, 15, 59, tzinfo=timezone.utc), 100.0),
            (datetime(2025, 4, 30, 16, 4, tzinfo=timezone.utc), 101.0),
            (datetime(2025, 5, 1, 15, 59, tzinfo=timezone.utc), 99.0),
            (datetime(2025, 5, 1, 16, 4, tzinfo=timezone.utc), 98.0),
        ]

        rows = polymarket_window_realized_variance(closes, min_returns_per_window=1)

        self.assertEqual([row.day for row in rows], [date(2025, 5, 1), date(2025, 5, 2)])

    def test_polymarket_window_drops_incomplete_first_label(self):
        closes = [
            (datetime(2021, 11, 1, 16, 4, tzinfo=timezone.utc), 100.0),
            (datetime(2021, 11, 1, 16, 9, tzinfo=timezone.utc), 100.5),
            (datetime(2021, 11, 2, 15, 59, tzinfo=timezone.utc), 101.0),
            (datetime(2021, 11, 2, 16, 4, tzinfo=timezone.utc), 102.0),
        ]

        rows = polymarket_window_realized_variance(closes, min_returns_per_window=2)

        self.assertEqual([row.day for row in rows], [date(2021, 11, 2)])

    def test_polymarket_window_realized_variance_computes_realized_quarticity(self):
        start = datetime(2025, 1, 1, 16, 55, tzinfo=timezone.utc)
        price = 100.0
        returns = [0.001, -0.002] + [0.0] * (BARS_PER_DAY - 2)
        closes = [(start, price)]
        for index, ret in enumerate(returns, start=1):
            price *= math.exp(ret)
            closes.append((start + timedelta(minutes=5 * index), price))

        rows = polymarket_window_realized_variance(closes, min_returns_per_window=BARS_PER_DAY)

        self.assertEqual(len(rows), 1)
        expected_rq = (BARS_PER_DAY / 3.0) * (0.001 ** 4 + 0.002 ** 4)
        self.assertTrue(isclose(rows[0].realized_quarticity, expected_rq))

    def test_polymarket_window_realized_variance_computes_jump_decomposition(self):
        start = datetime(2025, 1, 1, 16, 55, tzinfo=timezone.utc)
        price = 100.0
        returns = [0.01, 0.01, 0.08, 0.01] + [0.0] * (BARS_PER_DAY - 4)
        closes = [(start, price)]
        for index, ret in enumerate(returns, start=1):
            price *= math.exp(ret)
            closes.append((start + timedelta(minutes=5 * index), price))

        [row] = polymarket_window_realized_variance(closes, min_returns_per_window=BARS_PER_DAY)

        self.assertGreater(row.jump_variance, 0.0)
        self.assertAlmostEqual(row.continuous_variance + row.jump_variance, row.rv)


def _synthetic_history(n_days: int, seed: int = 7) -> list[DailyRV]:
    # Deterministic RV series with autocorrelation so HAR has something to fit.
    rng_state = seed
    history: list[DailyRV] = []
    prev = 0.0004
    for i in range(n_days):
        # LCG for reproducibility without pulling in numpy.
        rng_state = (1103515245 * rng_state + 12345) & 0x7FFFFFFF
        noise = (rng_state / 0x7FFFFFFF - 0.5) * 0.0002
        rv = max(0.0001, 0.7 * prev + 0.0001 + noise)
        rng_state = (1103515245 * rng_state + 12345) & 0x7FFFFFFF
        downside_share = 0.3 + (rng_state / 0x7FFFFFFF) * 0.5  # 0.3..0.8, decorrelates rv_minus
        rv_minus = rv * downside_share
        history.append(DailyRV(day=date(2025, 1, 1) + timedelta(days=i), rv=rv, rv_minus=rv_minus))
        prev = rv
    return history


class FitHARTest(unittest.TestCase):
    def test_fit_predicts_in_sample_with_small_residual(self):
        history = _synthetic_history(120)
        model = fit_har(history)

        # In-sample sanity: forecast on the last day should be near the actual.
        rv_daily, rv_weekly, rv_monthly, rv_minus = build_features(history, len(history) - 1)
        predicted = model.forecast(rv_daily, rv_weekly, rv_monthly, rv_minus)
        actual = history[-1].rv
        # Synthetic process has tight autocorrelation, so the error should be small.
        self.assertLess(abs(predicted - actual), actual * 0.5)
        self.assertGreater(model.residual_rmse, 0.0)
        self.assertLess(model.residual_rmse, actual)

    def test_fit_requires_minimum_history(self):
        with self.assertRaises(ValueError):
            fit_har(_synthetic_history(10))

    def test_fit_can_restrict_targets_while_using_prior_feature_history(self):
        history = _synthetic_history(80)
        target_start = history[30].day
        target_end = history[40].day

        model = fit_har(history, target_start=target_start, target_end=target_end)

        self.assertGreater(model.residual_rmse, 0.0)
        self.assertEqual(model.fit_rows, 11)


class SigmaFinalTest(unittest.TestCase):
    def test_annualizes_and_applies_band_and_multiplier(self):
        # Daily variance = 0.0004 → daily vol = 0.02 → annual vol = 0.02 * sqrt(365).
        # With z=0 and ai=1.0, sigma_final should equal that.
        expected = sqrt(0.0004) * sqrt(365)
        out = sigma_final(0.0004, residual_rmse=0.0, z=0.0, ai_multiplier=1.0)
        self.assertTrue(isclose(out, expected, rel_tol=1e-9))

    def test_band_inflates_variance_conservatively(self):
        plain = sigma_final(0.0004, 0.0, z=0.0, ai_multiplier=1.0)
        banded = sigma_final(0.0004, 0.0002, z=1.0, ai_multiplier=1.0)
        self.assertGreater(banded, plain)

    def test_ai_multiplier_scales_the_result(self):
        plain = sigma_final(0.0004, 0.0, z=0.0, ai_multiplier=1.0)
        crisis = sigma_final(0.0004, 0.0, z=0.0, ai_multiplier=3.0)
        self.assertTrue(isclose(crisis, plain * 3.0, rel_tol=1e-9))


if __name__ == "__main__":
    unittest.main()
