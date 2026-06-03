import unittest

from strategies.s2_path_aware_portfolio.scripts.fixed_time_hedged_signals import (
    TicketRow,
    hedge_quantity,
    replay_fixed_time_trade,
)


class FixedTimeHedgedSignalsTest(unittest.TestCase):
    def test_hedge_quantity_matches_futures_loss_to_max_hedge_profit(self):
        q = hedge_quantity(leverage=5.0, stop_loss=0.008, hedge_price=0.4)
        futures_capital = 1.0 - q * 0.4

        self.assertAlmostEqual(futures_capital * 5.0 * 0.008, q * (1.0 - 0.4))

    def test_short_stop_marks_up_hedge_at_stop_minute(self):
        rows = [
            TicketRow(0, "t0", 100.0, 100.0, 100.0, 100.0, 0.40, 0.60),
            TicketRow(1, "t1", 100.0, 100.0, 101.0, 99.0, 0.65, 0.35),
            TicketRow(2, "t2", 100.0, 100.0, 100.0, 100.0, 0.20, 0.80),
        ]

        result = replay_fixed_time_trade(
            rows,
            entry_index=0,
            direction="short",
            hedge_side="up",
            leverage=5.0,
            stop_loss=0.008,
            start_price=100.0,
        )

        self.assertEqual(result.exit_reason, "stop")
        self.assertGreater(result.hedge_pnl, 0)
        self.assertLess(result.futures_pnl, 0)

    def test_long_resolution_pays_down_hedge_when_btc_finishes_below_k(self):
        rows = [
            TicketRow(0, "t0", 100.0, 100.0, 100.0, 100.0, 0.55, 0.45),
            TicketRow(1, "t1", 100.0, 100.0, 100.4, 99.9, 0.50, 0.50),
            TicketRow(2, "t2", 100.0, 99.5, 99.7, 99.4, 0.10, 0.90),
        ]

        result = replay_fixed_time_trade(
            rows,
            entry_index=0,
            direction="long",
            hedge_side="down",
            leverage=5.0,
            stop_loss=0.008,
            start_price=100.0,
        )

        self.assertEqual(result.exit_reason, "resolution")
        self.assertGreater(result.hedge_pnl, 0)


if __name__ == "__main__":
    unittest.main()
