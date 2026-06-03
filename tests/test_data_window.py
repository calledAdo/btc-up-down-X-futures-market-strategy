import unittest
from datetime import datetime, timedelta, timezone

from src.hca_backtest.data_window import build_trade_context, find_resolution_spot_price
from src.hca_backtest.models import Candle, FundingRate
from src.hca_backtest.scanner import EntryCandidate


T0 = datetime(2025, 9, 1, 16, 0, tzinfo=timezone.utc)
T_RES = T0 + timedelta(hours=24)


def _candle(ts, close=100.0) -> Candle:
    return Candle(open_time=ts, open=close, high=close, low=close, close=close,
                  volume=0.0, close_time=ts, taker_buy_volume=None)


def _candidate() -> EntryCandidate:
    return EntryCandidate(
        market_id="m", market_slug="m", timestamp_utc=T0,
        resolution_time_utc=T_RES, intended_direction="long",
        polymarket_side="down", futures_entry_price=99.0,
        spot_price=99.0, reference_price=100.0, sigma_final=0.4,
        hedge_market_price=0.45, time_remaining_hours=24.0,
        source1_edge=0.0, sig_a=0.0, sig_b=0.0, sig_c=0.0, sig_d=0.0,
        source2_score=0.6,
    )


class FindResolutionSpotPriceTest(unittest.TestCase):
    def test_returns_close_at_resolution_minute(self):
        spot_by_time = {T_RES: _candle(T_RES, close=102.5)}
        self.assertEqual(find_resolution_spot_price(_candidate(), spot_by_time), 102.5)

    def test_returns_none_when_resolution_minute_missing(self):
        self.assertIsNone(find_resolution_spot_price(_candidate(), {}))


class BuildTradeContextTest(unittest.TestCase):
    def test_slices_candles_to_entry_to_resolution_half_open(self):
        # Span 30 hours of 1-min candles so we cover the [entry, resolution) window
        # and a few minutes before/after to verify they're excluded.
        futures = [_candle(T0 + timedelta(minutes=i)) for i in range(-5, 24 * 60 + 5)]
        marks = list(futures)
        funding = [
            FundingRate(funding_time=T0 - timedelta(minutes=1), rate=0.0001),  # before
            FundingRate(funding_time=T0 + timedelta(hours=8), rate=0.0002),    # in window
            FundingRate(funding_time=T_RES + timedelta(hours=1), rate=0.0003), # after
        ]
        spot_by_time = {T_RES: _candle(T_RES, close=101.0)}

        ctx = build_trade_context(
            _candidate(),
            futures_candles=futures,
            mark_candles=marks,
            funding=funding,
            spot_candles_by_time=spot_by_time,
        )
        self.assertIsNotNone(ctx)
        self.assertEqual(len(ctx.futures_candles), 24 * 60)
        # Entry candle is the first; resolution candle is excluded (half-open).
        self.assertEqual(ctx.futures_candles[0].open_time, T0)
        self.assertEqual(ctx.futures_candles[-1].open_time, T_RES - timedelta(minutes=1))
        # Only the in-window funding tick should survive.
        self.assertEqual([f.funding_time for f in ctx.funding], [T0 + timedelta(hours=8)])
        self.assertEqual(ctx.resolution_spot_price, 101.0)

    def test_returns_none_when_resolution_spot_missing(self):
        ctx = build_trade_context(
            _candidate(),
            futures_candles=[],
            mark_candles=[],
            funding=[],
            spot_candles_by_time={},
        )
        self.assertIsNone(ctx)


if __name__ == "__main__":
    unittest.main()
