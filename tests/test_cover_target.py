import unittest

from src.hca_backtest.cover_target import (
    required_cover_target_price,
    required_distance_to_cover_hedge,
)


class CoverTargetTest(unittest.TestCase):
    def test_required_distance_uses_hedge_net_win_as_margin(self):
        self.assertAlmostEqual(
            required_distance_to_cover_hedge(hedge_price=0.60, leverage=50.0),
            0.03,
        )

    def test_short_cover_target_is_below_entry(self):
        self.assertAlmostEqual(
            required_cover_target_price(
                direction="short",
                entry_price=101.0,
                hedge_price=0.60,
                leverage=50.0,
            ),
            97.97,
        )

    def test_long_cover_target_is_above_entry(self):
        self.assertAlmostEqual(
            required_cover_target_price(
                direction="long",
                entry_price=99.0,
                hedge_price=0.60,
                leverage=50.0,
            ),
            101.97,
        )

    def test_rejects_invalid_hedge_price(self):
        with self.assertRaises(ValueError):
            required_distance_to_cover_hedge(hedge_price=1.0, leverage=50.0)


if __name__ == "__main__":
    unittest.main()
