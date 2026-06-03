import unittest
import csv
import json
import tempfile
from datetime import date
from pathlib import Path

from strategies.s3_swing_reversal_pattern_g.scripts.mine_hedged_patterns import (
    AggregateCandle,
    MarketRow,
    PatternVariant,
    aggregate_rows,
    combined_trade_pnl,
    detect_pattern_signals,
    hedge_pnl,
    load_market,
    replay_trade,
    split_label,
    summarize_split,
)


def _row(
    minute,
    *,
    futures_open,
    futures_high,
    futures_low,
    futures_close,
    mark_high=None,
    mark_low=None,
    poly_up=0.5,
    poly_down=0.5,
    source1=0.0,
    displacement=0.0,
):
    return MarketRow(
        market_slug="market",
        market_date=date(2025, 4, 1),
        minute_index=minute,
        timestamp_utc=f"t{minute}",
        spot_close=futures_close,
        futures_open=futures_open,
        futures_high=futures_high,
        futures_low=futures_low,
        futures_close=futures_close,
        mark_high=futures_high if mark_high is None else mark_high,
        mark_low=futures_low if mark_low is None else mark_low,
        poly_up_price=poly_up,
        poly_down_price=poly_down,
        up_edge=source1,
        down_edge=source1,
        displacement_pct=displacement,
        start_reference_price=100.0,
        resolution_spot_price=101.0,
    )


class MineHedgedPatternsTest(unittest.TestCase):
    def test_load_market_keeps_market_when_one_polymarket_minute_is_missing(self):
        fieldnames = [
            "timestamp_utc",
            "spot_close",
            "futures_open",
            "futures_high",
            "futures_low",
            "futures_close",
            "poly_up_price",
            "poly_down_price",
            "up_edge",
            "down_edge",
            "displacement_pct",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "market.csv"
            path.with_suffix(".meta.json").write_text(
                json.dumps({"close_time_utc": "2025-04-01T16:00:00+00:00"}),
                encoding="utf-8",
            )
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerow({
                    "timestamp_utc": "t0",
                    "spot_close": "100",
                    "futures_open": "100",
                    "futures_high": "101",
                    "futures_low": "99",
                    "futures_close": "100",
                    "poly_up_price": "0",
                    "poly_down_price": "0.5",
                    "up_edge": "0",
                    "down_edge": "0",
                    "displacement_pct": "0",
                })
                writer.writerow({
                    "timestamp_utc": "t1",
                    "spot_close": "101",
                    "futures_open": "100",
                    "futures_high": "102",
                    "futures_low": "100",
                    "futures_close": "101",
                    "poly_up_price": "0.4",
                    "poly_down_price": "0.6",
                    "up_edge": "0",
                    "down_edge": "0",
                    "displacement_pct": "0.01",
                })

            market = load_market(path, start_date=date(2025, 4, 1), end_date=date(2025, 4, 30))

        self.assertIsNotNone(market)
        self.assertEqual(len(market.rows), 2)
        self.assertEqual(market.rows[0].poly_up_price, 0.0)

    def test_aggregate_rows_builds_ohlc_and_uses_first_open_last_close(self):
        rows = [
            _row(0, futures_open=100, futures_high=101, futures_low=99, futures_close=100.5),
            _row(1, futures_open=100.5, futures_high=102, futures_low=100, futures_close=101),
        ]

        candles = aggregate_rows(rows, timeframe_minutes=2)

        self.assertEqual(len(candles), 1)
        self.assertEqual(candles[0].open, 100)
        self.assertEqual(candles[0].high, 102)
        self.assertEqual(candles[0].low, 99)
        self.assertEqual(candles[0].close, 101)

    def test_detects_short_swing_high_pattern_at_next_candle_open(self):
        candles = [
            AggregateCandle(index=0, minute_index=0, timestamp_utc="t0", open=100, high=101, low=99, close=100, mark_high=101, mark_low=99, poly_up_price=0.4, poly_down_price=0.6, up_edge=0.1, down_edge=0.1, displacement_pct=0.01),
            AggregateCandle(index=1, minute_index=5, timestamp_utc="t1", open=100, high=105, low=99, close=103, mark_high=105, mark_low=99, poly_up_price=0.4, poly_down_price=0.6, up_edge=0.1, down_edge=0.1, displacement_pct=0.03),
            AggregateCandle(index=2, minute_index=10, timestamp_utc="t2", open=103, high=104, low=98, close=99, mark_high=104, mark_low=98, poly_up_price=0.4, poly_down_price=0.6, up_edge=0.1, down_edge=0.1, displacement_pct=-0.01),
            AggregateCandle(index=3, minute_index=15, timestamp_utc="t3", open=98.5, high=99, low=94, close=95, mark_high=99, mark_low=94, poly_up_price=0.4, poly_down_price=0.6, up_edge=0.1, down_edge=0.1, displacement_pct=-0.05),
        ]
        variant = PatternVariant(
            timeframe_minutes=5,
            reward_r=3.0,
            body_ratio=1.0,
            rsi_long_threshold=50.0,
            rsi_short_threshold=50.0,
            hedge_price_cap=1.0,
            min_source1_edge=-1.0,
            min_abs_displacement=0.0,
        )

        signals = detect_pattern_signals(candles, variant, rsi_values={2: 45.0})

        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].direction, "short")
        self.assertEqual(signals[0].entry_price, 98.5)
        self.assertEqual(signals[0].stop_price, 105)
        self.assertEqual(signals[0].target_price, 79.0)
        self.assertEqual(signals[0].hedge_side, "up")

    def test_detects_long_swing_low_pattern(self):
        candles = [
            AggregateCandle(index=0, minute_index=0, timestamp_utc="t0", open=100, high=101, low=99, close=100, mark_high=101, mark_low=99, poly_up_price=0.6, poly_down_price=0.4, up_edge=0.1, down_edge=0.1, displacement_pct=-0.01),
            AggregateCandle(index=1, minute_index=5, timestamp_utc="t1", open=100, high=101, low=95, close=97, mark_high=101, mark_low=95, poly_up_price=0.6, poly_down_price=0.4, up_edge=0.1, down_edge=0.1, displacement_pct=-0.03),
            AggregateCandle(index=2, minute_index=10, timestamp_utc="t2", open=97, high=103, low=96, close=102, mark_high=103, mark_low=96, poly_up_price=0.6, poly_down_price=0.4, up_edge=0.1, down_edge=0.1, displacement_pct=0.02),
            AggregateCandle(index=3, minute_index=15, timestamp_utc="t3", open=102.5, high=108, low=102, close=107, mark_high=108, mark_low=102, poly_up_price=0.6, poly_down_price=0.4, up_edge=0.1, down_edge=0.1, displacement_pct=0.07),
        ]
        variant = PatternVariant(
            timeframe_minutes=5,
            reward_r=2.0,
            body_ratio=1.0,
            rsi_long_threshold=50.0,
            rsi_short_threshold=50.0,
            hedge_price_cap=1.0,
            min_source1_edge=-1.0,
            min_abs_displacement=0.0,
        )

        signals = detect_pattern_signals(candles, variant, rsi_values={2: 55.0})

        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].direction, "long")
        self.assertEqual(signals[0].entry_price, 102.5)
        self.assertEqual(signals[0].stop_price, 95)
        self.assertEqual(signals[0].target_price, 117.5)
        self.assertEqual(signals[0].hedge_side, "down")

    def test_replay_trade_is_adverse_first_when_stop_and_target_same_candle(self):
        signal = detect_pattern_signals(
            [
                AggregateCandle(index=0, minute_index=0, timestamp_utc="t0", open=100, high=101, low=99, close=100, mark_high=101, mark_low=99, poly_up_price=0.4, poly_down_price=0.6, up_edge=0, down_edge=0, displacement_pct=0),
                AggregateCandle(index=1, minute_index=5, timestamp_utc="t1", open=100, high=105, low=99, close=103, mark_high=105, mark_low=99, poly_up_price=0.4, poly_down_price=0.6, up_edge=0, down_edge=0, displacement_pct=0),
                AggregateCandle(index=2, minute_index=10, timestamp_utc="t2", open=103, high=104, low=98, close=99, mark_high=104, mark_low=98, poly_up_price=0.4, poly_down_price=0.6, up_edge=0, down_edge=0, displacement_pct=0),
                AggregateCandle(index=3, minute_index=15, timestamp_utc="t3", open=100, high=110, low=80, close=90, mark_high=110, mark_low=80, poly_up_price=0.4, poly_down_price=0.6, up_edge=0, down_edge=0, displacement_pct=0),
            ],
            PatternVariant(5, 1.0, 1.0, 50.0, 50.0, 1.0, -1.0, 0.0),
            rsi_values={2: 45.0},
        )[0]

        outcome = replay_trade(signal, [
            AggregateCandle(index=3, minute_index=15, timestamp_utc="t3", open=100, high=110, low=80, close=90, mark_high=110, mark_low=80, poly_up_price=0.4, poly_down_price=0.6, up_edge=0, down_edge=0, displacement_pct=0)
        ])

        self.assertEqual(outcome.exit_reason, "stop")
        self.assertEqual(outcome.r_multiple, -1.0)

    def test_hedge_pnl_uses_opposite_settlement_side(self):
        self.assertAlmostEqual(hedge_pnl("down", hedge_price=0.25, resolution_spot=99, start_price=100), 0.73)
        self.assertAlmostEqual(hedge_pnl("down", hedge_price=0.25, resolution_spot=101, start_price=100), -0.25)

    def test_combined_trade_pnl_scales_futures_r_by_risk_and_adds_hedge(self):
        pnl = combined_trade_pnl(r_multiple=3.0, risk_dollars=0.5, hedge_result=-0.25)
        self.assertAlmostEqual(pnl, 1.25)

    def test_split_label_uses_existing_lockbox_dates(self):
        self.assertEqual(split_label(date(2025, 11, 30)), "research")
        self.assertEqual(split_label(date(2025, 12, 1)), "validation")
        self.assertEqual(split_label(date(2026, 2, 22)), "holdout")

    def test_summarize_split_reports_hedge_loss_offset_on_futures_losers(self):
        variant = PatternVariant(60, 1.0, 1.0, 50.0, 50.0, 1.0, -1.0, 0.0)
        records = [
            # Losing futures trade where hedge pays and softens the loss.
            __import__("strategies.s3_swing_reversal_pattern_g.scripts.mine_hedged_patterns", fromlist=["TradeRecord"]).TradeRecord(
                variant=variant,
                market_slug="a",
                market_date=date(2025, 4, 1),
                split="research",
                direction="long",
                hedge_side="down",
                entry_timestamp_utc="t0",
                exit_reason="stop",
                entry_price=100,
                stop_price=99,
                target_price=101,
                hedge_price=0.20,
                futures_r=-1.0,
                futures_pnl=-1.0,
                hedge_pnl=0.78,
                combined_pnl=-0.22,
                bars_held=1,
                source1_edge=0.0,
                displacement_pct=0.0,
                rsi=55.0,
            ),
            # Winning futures trade where hedge is expected to cost money.
            __import__("strategies.s3_swing_reversal_pattern_g.scripts.mine_hedged_patterns", fromlist=["TradeRecord"]).TradeRecord(
                variant=variant,
                market_slug="b",
                market_date=date(2025, 4, 2),
                split="research",
                direction="short",
                hedge_side="up",
                entry_timestamp_utc="t0",
                exit_reason="target",
                entry_price=100,
                stop_price=101,
                target_price=99,
                hedge_price=0.30,
                futures_r=1.0,
                futures_pnl=1.0,
                hedge_pnl=-0.30,
                combined_pnl=0.70,
                bars_held=1,
                source1_edge=0.0,
                displacement_pct=0.0,
                rsi=45.0,
            ),
        ]

        stats = summarize_split(records)

        self.assertEqual(stats.futures_losers, 1)
        self.assertAlmostEqual(stats.futures_loss_total, -1.0)
        self.assertAlmostEqual(stats.combined_loss_total, -0.22)
        self.assertAlmostEqual(stats.hedge_offset_on_futures_losers, 0.78)


if __name__ == "__main__":
    unittest.main()
