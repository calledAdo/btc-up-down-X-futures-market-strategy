import unittest

from src.hca_backtest.reversal_days import (
    MarketBar,
    REVERSAL_DOWN_THEN_UP,
    REVERSAL_UP_THEN_DOWN,
    classify_reversal_day,
)


def _bar(index, high, low, close):
    return MarketBar(index=index, timestamp=f"t{index}", high=high, low=low, close=close)


class ReversalDaysTest(unittest.TestCase):
    def test_classifies_up_then_down_and_settled_time(self):
        result = classify_reversal_day(
            bars=[
                _bar(0, 100.1, 99.9, 100.0),
                _bar(1, 101.0, 100.2, 100.8),  # fakeout high
                _bar(2, 100.3, 99.7, 99.8),    # first cross below K
                _bar(3, 100.1, 99.6, 100.05),  # crosses back above
                _bar(4, 99.9, 99.2, 99.6),     # settled below
                _bar(5, 99.8, 99.0, 99.3),
            ],
            start_price=100.0,
            threshold=0.0015,
        )

        self.assertIsNotNone(result)
        self.assertEqual(result.reversal_type, REVERSAL_UP_THEN_DOWN)
        self.assertEqual(result.extreme_index, 1)
        self.assertEqual(result.first_final_side_index, 2)
        self.assertEqual(result.settled_index, 4)
        self.assertAlmostEqual(result.extreme_move_pct, 0.01)

    def test_classifies_down_then_up(self):
        result = classify_reversal_day(
            bars=[
                _bar(0, 100.1, 99.9, 100.0),
                _bar(1, 99.8, 98.7, 99.0),     # fakeout low
                _bar(2, 100.2, 99.2, 100.1),   # first cross above K and settled
                _bar(3, 100.6, 100.1, 100.5),
            ],
            start_price=100.0,
            threshold=0.0015,
        )

        self.assertIsNotNone(result)
        self.assertEqual(result.reversal_type, REVERSAL_DOWN_THEN_UP)
        self.assertEqual(result.extreme_index, 1)
        self.assertEqual(result.first_final_side_index, 2)
        self.assertEqual(result.settled_index, 2)
        self.assertAlmostEqual(result.extreme_move_pct, 0.013)

    def test_returns_none_when_day_ends_on_same_side_as_fakeout(self):
        result = classify_reversal_day(
            bars=[
                _bar(0, 100.1, 99.9, 100.0),
                _bar(1, 101.0, 100.2, 100.8),
                _bar(2, 101.2, 100.6, 101.0),
            ],
            start_price=100.0,
            threshold=0.0015,
        )

        self.assertIsNone(result)

    def test_returns_none_when_fakeout_is_below_threshold(self):
        result = classify_reversal_day(
            bars=[
                _bar(0, 100.1, 99.9, 100.0),
                _bar(1, 100.1, 99.9, 100.05),
                _bar(2, 99.9, 99.6, 99.7),
            ],
            start_price=100.0,
            threshold=0.0015,
        )

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
