import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from src.hca_backtest.joiner import build_joined_snapshots
from src.hca_backtest.models import Candle, FundingRate, PolymarketMarket, PricePoint


def candle_at(timestamp, close):
    return Candle(
        open_time=timestamp,
        open=close,
        high=close,
        low=close,
        close=close,
        volume=1.0,
        close_time=timestamp + timedelta(minutes=1) - timedelta(milliseconds=1),
    )


class JoinerTest(unittest.TestCase):
    def test_build_joined_snapshots_for_one_market(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        close_time = datetime(2026, 5, 16, 16, 0, tzinfo=timezone.utc)
        market = PolymarketMarket(
            market_id="m1",
            market_slug="bitcoin-up-or-down",
            open_time_utc=open_time,
            close_time_utc=close_time,
            up_token_id="up",
            down_token_id="down",
            resolved=True,
            resolution="down",
        )
        spot = [
            candle_at(open_time, 100.0),
            candle_at(open_time + timedelta(minutes=15), 98.0),
            candle_at(close_time, 99.0),
        ]
        futures = [
            candle_at(open_time, 100.2),
            candle_at(open_time + timedelta(minutes=15), 98.2),
            candle_at(close_time, 99.1),
        ]
        funding = [FundingRate(open_time, 0.0001)]
        up_prices = [PricePoint(open_time + timedelta(minutes=15), 0.35)]
        down_prices = [PricePoint(open_time + timedelta(minutes=15), 0.65)]

        rows = build_joined_snapshots(
            market=market,
            spot_candles=spot,
            futures_candles=futures,
            funding_rates=funding,
            up_prices=up_prices,
            down_prices=down_prices,
            snapshot_minutes=15,
            volatility_lookback=2,
        )

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.market_id, "m1")
        self.assertEqual(row.k_spot, 100.0)
        self.assertEqual(row.resolution_price_spot, 99.0)
        self.assertEqual(row.btc_spot, 98.0)
        self.assertEqual(row.btc_futures, 98.2)
        self.assertAlmostEqual(row.basis_bps, 20.4081632653)
        self.assertEqual(row.poly_sum, 1.0)
        self.assertEqual(row.funding_rate, 0.0001)
        self.assertGreater(row.sigma_har, 0.0)
        self.assertEqual(row.displacement_pct, -0.02)

    def test_build_joined_snapshots_uses_polymarket_prices_as_of_snapshot(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        close_time = datetime(2026, 5, 15, 17, 0, tzinfo=timezone.utc)
        market = PolymarketMarket(
            market_id="m1",
            market_slug="bitcoin-up-or-down",
            open_time_utc=open_time,
            close_time_utc=close_time,
            up_token_id="up",
            down_token_id="down",
            resolved=True,
            resolution="up",
        )
        spot = [
            candle_at(open_time, 100.0),
            candle_at(open_time + timedelta(minutes=15), 101.0),
            candle_at(open_time + timedelta(minutes=30), 102.0),
            candle_at(close_time, 103.0),
        ]
        futures = [
            candle_at(open_time, 100.1),
            candle_at(open_time + timedelta(minutes=15), 101.1),
            candle_at(open_time + timedelta(minutes=30), 102.1),
            candle_at(close_time, 103.1),
        ]
        funding = [FundingRate(open_time, 0.0001)]
        up_prices = [PricePoint(open_time + timedelta(seconds=55), 0.52)]
        down_prices = [PricePoint(open_time + timedelta(minutes=15, seconds=51), 0.48)]

        rows = build_joined_snapshots(
            market=market,
            spot_candles=spot,
            futures_candles=futures,
            funding_rates=funding,
            up_prices=up_prices,
            down_prices=down_prices,
            snapshot_minutes=15,
            volatility_lookback=2,
        )

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].timestamp_utc, open_time + timedelta(minutes=15))
        self.assertEqual(rows[0].poly_up_mid, 0.52)
        self.assertIsNone(rows[0].poly_down_mid)
        self.assertEqual(rows[1].timestamp_utc, open_time + timedelta(minutes=30))
        self.assertEqual(rows[1].poly_up_mid, 0.52)
        self.assertEqual(rows[1].poly_down_mid, 0.48)

    def test_build_joined_snapshots_uses_frozen_har_sigma_by_snapshot_day(self):
        open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
        close_time = datetime(2026, 5, 16, 16, 0, tzinfo=timezone.utc)
        market = PolymarketMarket(
            market_id="m1",
            market_slug="bitcoin-up-or-down",
            open_time_utc=open_time,
            close_time_utc=close_time,
            up_token_id="up",
            down_token_id="down",
            resolved=True,
            resolution="down",
        )
        spot = [
            candle_at(open_time, 100.0),
            candle_at(open_time + timedelta(minutes=15), 98.0),
            candle_at(close_time, 99.0),
        ]
        futures = [
            candle_at(open_time, 100.2),
            candle_at(open_time + timedelta(minutes=15), 98.2),
            candle_at(close_time, 99.1),
        ]

        with patch("src.hca_backtest.joiner.forecast_sigma_by_day", return_value={open_time.date(): 0.77}):
            [row] = build_joined_snapshots(
                market=market,
                spot_candles=spot,
                futures_candles=futures,
                funding_rates=[FundingRate(open_time, 0.0001)],
                up_prices=[PricePoint(open_time + timedelta(minutes=15), 0.35)],
                down_prices=[PricePoint(open_time + timedelta(minutes=15), 0.65)],
                snapshot_minutes=15,
            )

        self.assertEqual(row.sigma_har, 0.77)


if __name__ == "__main__":
    unittest.main()
