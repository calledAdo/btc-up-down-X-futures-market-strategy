import unittest

from src.hca_backtest.hedge_path import (
    OUTCOME_LIQUIDATION,
    OUTCOME_NO_TARGET,
    OUTCOME_TARGET,
    PathBar,
    liquidation_distance,
    replay_to_strike,
)


class HedgePathTest(unittest.TestCase):
    def test_liquidation_distance_uses_leverage_and_maintenance_margin(self):
        self.assertAlmostEqual(
            liquidation_distance(leverage=100.0, maintenance_margin_rate=0.004),
            0.006,
        )

    def test_short_hits_target_when_futures_low_reaches_strike(self):
        outcome = replay_to_strike(
            direction="short",
            entry_price=102.0,
            strike_price=100.0,
            leverage=100.0,
            bars=[
                PathBar(index=0, futures_high=102.4, futures_low=101.0, mark_high=102.3, mark_low=101.1),
                PathBar(index=1, futures_high=101.2, futures_low=99.9, mark_high=101.1, mark_low=99.9),
            ],
        )

        self.assertEqual(outcome.reason, OUTCOME_TARGET)
        self.assertEqual(outcome.bars_held, 2)

    def test_short_liquidation_wins_when_same_bar_hits_target_and_liq(self):
        outcome = replay_to_strike(
            direction="short",
            entry_price=102.0,
            strike_price=100.0,
            leverage=100.0,
            bars=[
                PathBar(index=0, futures_high=103.0, futures_low=99.9, mark_high=103.0, mark_low=99.9),
            ],
        )

        self.assertEqual(outcome.reason, OUTCOME_LIQUIDATION)

    def test_long_hits_target_when_futures_high_reaches_strike(self):
        outcome = replay_to_strike(
            direction="long",
            entry_price=98.0,
            strike_price=100.0,
            leverage=100.0,
            bars=[
                PathBar(index=0, futures_high=99.0, futures_low=97.8, mark_high=99.0, mark_low=97.8),
                PathBar(index=1, futures_high=100.1, futures_low=98.8, mark_high=100.0, mark_low=98.8),
            ],
        )

        self.assertEqual(outcome.reason, OUTCOME_TARGET)
        self.assertEqual(outcome.bars_held, 2)

    def test_no_target_when_path_never_hits_target_or_liquidation(self):
        outcome = replay_to_strike(
            direction="long",
            entry_price=98.0,
            strike_price=100.0,
            leverage=50.0,
            bars=[
                PathBar(index=0, futures_high=98.5, futures_low=97.8, mark_high=98.5, mark_low=97.8),
                PathBar(index=1, futures_high=99.0, futures_low=97.9, mark_high=99.0, mark_low=97.9),
            ],
        )

        self.assertEqual(outcome.reason, OUTCOME_NO_TARGET)
        self.assertEqual(outcome.bars_held, 2)


if __name__ == "__main__":
    unittest.main()
