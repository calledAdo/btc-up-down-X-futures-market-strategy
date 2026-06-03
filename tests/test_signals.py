import unittest
from datetime import datetime, timezone
from math import isclose

from src.hca_backtest.models import Candle
from src.hca_backtest.signals import signal_a, signal_b, signal_c, signal_d, source2_score


def candle(volume: float, taker_buy_volume: float | None) -> Candle:
    ts = datetime(2025, 9, 1, tzinfo=timezone.utc)
    return Candle(
        open_time=ts,
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.5,
        volume=volume,
        close_time=ts,
        taker_buy_volume=taker_buy_volume,
    )


class SignalCTest(unittest.TestCase):
    def test_long_direction_returns_positive_flow_when_buyers_dominate(self):
        value = signal_c(
            [
                candle(volume=100.0, taker_buy_volume=70.0),
                candle(volume=50.0, taker_buy_volume=35.0),
            ],
            intended_direction="long",
        )

        self.assertTrue(isclose(value, 0.4))

    def test_short_direction_flips_positive_buy_flow_negative(self):
        value = signal_c(
            [
                candle(volume=100.0, taker_buy_volume=70.0),
                candle(volume=50.0, taker_buy_volume=35.0),
            ],
            intended_direction="short",
        )

        self.assertTrue(isclose(value, -0.4))

    def test_zero_total_volume_returns_zero(self):
        value = signal_c([candle(volume=0.0, taker_buy_volume=0.0)], intended_direction="long")

        self.assertEqual(value, 0.0)

    def test_missing_taker_buy_volume_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "taker_buy_volume"):
            signal_c([candle(volume=100.0, taker_buy_volume=None)], intended_direction="long")

    def test_unknown_direction_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "intended_direction"):
            signal_c([candle(volume=100.0, taker_buy_volume=50.0)], intended_direction="flat")


class SignalATest(unittest.TestCase):
    def test_long_direction_scores_oversold_rsi_positive(self):
        value = signal_a(rsi=30.0, intended_direction="long")

        self.assertTrue(isclose(value, 0.4))

    def test_short_direction_scores_overbought_rsi_positive(self):
        value = signal_a(rsi=70.0, intended_direction="short")

        self.assertTrue(isclose(value, 0.4))

    def test_signal_a_clamps_to_unit_range(self):
        self.assertEqual(signal_a(rsi=-50.0, intended_direction="long"), 1.0)
        self.assertEqual(signal_a(rsi=150.0, intended_direction="long"), -1.0)


class SignalBTest(unittest.TestCase):
    def test_short_direction_scores_positive_extreme_funding_positive(self):
        value = signal_b(current_funding=0.0003, trailing_funding=[0.0, 0.0, 0.0, 0.0001], intended_direction="short")

        self.assertGreater(value, 0.0)

    def test_long_direction_scores_negative_extreme_funding_positive(self):
        value = signal_b(current_funding=-0.0003, trailing_funding=[0.0, 0.0, 0.0, -0.0001], intended_direction="long")

        self.assertGreater(value, 0.0)

    def test_signal_b_returns_zero_when_std_is_zero(self):
        value = signal_b(current_funding=0.0001, trailing_funding=[0.0001] * 30, intended_direction="short")

        self.assertEqual(value, 0.0)


class SignalDTest(unittest.TestCase):
    def test_signal_d_is_zero_when_displacement_is_inside_normal_volatility(self):
        value = signal_d(displacement_pct=0.01, sigma_annual=0.50, elapsed_hours=24.0)

        self.assertEqual(value, 0.0)

    def test_signal_d_increases_when_stretch_exceeds_one(self):
        value = signal_d(displacement_pct=0.10, sigma_annual=0.50, elapsed_hours=24.0, k=1.5)

        self.assertGreater(value, 0.0)
        self.assertLessEqual(value, 1.0)


class Source2ScoreTest(unittest.TestCase):
    def test_returns_weighted_score_when_two_signals_confirm(self):
        value = source2_score(sig_a=0.4, sig_b=0.2, sig_c=0.1, sig_d=0.5)

        expected = (0.25 * 0.4) + (0.20 * 0.2) + (0.15 * 0.1) + (0.40 * 0.5)
        self.assertTrue(isclose(value, expected))

    def test_returns_zero_when_fewer_than_two_signals_exceed_threshold(self):
        value = source2_score(sig_a=0.16, sig_b=0.15, sig_c=0.0, sig_d=0.0)

        self.assertEqual(value, 0.0)

    def test_clamps_confirmed_score_to_one(self):
        value = source2_score(sig_a=2.0, sig_b=2.0, sig_c=2.0, sig_d=2.0)

        self.assertEqual(value, 1.0)

    def test_clamps_confirmed_negative_score_to_zero(self):
        value = source2_score(sig_a=0.2, sig_b=0.2, sig_c=-4.0, sig_d=-4.0)

        self.assertEqual(value, 0.0)


if __name__ == "__main__":
    unittest.main()
