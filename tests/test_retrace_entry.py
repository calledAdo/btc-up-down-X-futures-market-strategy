import unittest

from src.hca_backtest.retrace_entry import (
    DIRECTION_LONG,
    DIRECTION_SHORT,
    RetraceBar,
    find_retrace_entry,
)


def _bar(index, high, low, close):
    return RetraceBar(index=index, timestamp=f"t{index}", high=high, low=low, close=close)


class RetraceEntryTest(unittest.TestCase):
    def test_upward_fakeout_enters_short_on_half_retrace(self):
        entry = find_retrace_entry(
            bars=[
                _bar(0, 100.1, 99.9, 100.0),
                _bar(1, 101.0, 100.4, 100.8),
                _bar(2, 100.7, 100.3, 100.5),  # trigger = 100.5
                _bar(3, 100.4, 99.9, 100.0),
            ],
            start_price=100.0,
            fakeout_threshold=0.0015,
            fakeout_window_minutes=300,
            retrace_fraction=0.5,
            side="up",
        )

        self.assertIsNotNone(entry)
        self.assertEqual(entry.direction, DIRECTION_SHORT)
        self.assertEqual(entry.hedge_side, "up")
        self.assertEqual(entry.extreme_index, 1)
        self.assertEqual(entry.entry_index, 2)
        self.assertAlmostEqual(entry.trigger_price, 100.5)

    def test_downward_fakeout_enters_long_on_half_retrace(self):
        entry = find_retrace_entry(
            bars=[
                _bar(0, 100.1, 99.9, 100.0),
                _bar(1, 99.6, 98.0, 98.5),
                _bar(2, 99.1, 98.5, 99.0),  # trigger = 99.0
                _bar(3, 100.1, 99.3, 100.0),
            ],
            start_price=100.0,
            fakeout_threshold=0.0015,
            fakeout_window_minutes=300,
            retrace_fraction=0.5,
            side="down",
        )

        self.assertIsNotNone(entry)
        self.assertEqual(entry.direction, DIRECTION_LONG)
        self.assertEqual(entry.hedge_side, "down")
        self.assertEqual(entry.extreme_index, 1)
        self.assertEqual(entry.entry_index, 2)
        self.assertAlmostEqual(entry.trigger_price, 99.0)

    def test_returns_none_when_fakeout_never_retraces(self):
        entry = find_retrace_entry(
            bars=[
                _bar(0, 100.1, 99.9, 100.0),
                _bar(1, 101.0, 100.7, 100.9),
                _bar(2, 100.8, 100.6, 100.7),
            ],
            start_price=100.0,
            fakeout_threshold=0.0015,
            fakeout_window_minutes=300,
            retrace_fraction=0.5,
            side="up",
        )

        self.assertIsNone(entry)

    def test_ignores_fakeout_after_window(self):
        entry = find_retrace_entry(
            bars=[
                _bar(0, 100.1, 99.9, 100.0),
                _bar(301, 101.0, 100.4, 100.8),
                _bar(302, 100.4, 99.9, 100.0),
            ],
            start_price=100.0,
            fakeout_threshold=0.0015,
            fakeout_window_minutes=300,
            retrace_fraction=0.5,
            side="up",
        )

        self.assertIsNone(entry)


if __name__ == "__main__":
    unittest.main()
