import unittest
from datetime import datetime, timezone

from src.hca_backtest.binance import (
    build_monthly_kline_url,
    build_monthly_mark_price_kline_url,
    nearest_funding_at_or_before,
    parse_funding_rate,
    parse_kline_row,
)
from src.hca_backtest.models import FundingRate


class BinanceTest(unittest.TestCase):
    def test_parse_kline_row_converts_ms_timestamps_and_prices(self):
        row = [
            "1715788800000",
            "66000.10",
            "66100.20",
            "65900.30",
            "66050.40",
            "123.45",
            "1715788859999",
        ]

        candle = parse_kline_row(row)

        self.assertEqual(candle.open_time, datetime(2024, 5, 15, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(candle.close_time, datetime(2024, 5, 15, 16, 0, 59, 999000, tzinfo=timezone.utc))
        self.assertEqual(candle.close, 66050.40)
        self.assertEqual(candle.volume, 123.45)
        self.assertIsNone(candle.taker_buy_volume)

    def test_parse_kline_row_preserves_taker_buy_volume_when_present(self):
        row = [
            "1759276800000",
            "113988.70",
            "114045.00",
            "113988.70",
            "114039.00",
            "114.672",
            "1759276859999",
            "13075254.33740",
            "2321",
            "96.954",
            "11054877.36140",
            "0",
        ]

        candle = parse_kline_row(row)

        self.assertEqual(candle.volume, 114.672)
        self.assertEqual(candle.taker_buy_volume, 96.954)

    def test_parse_kline_row_accepts_microsecond_archive_timestamps(self):
        row = [
            "1775001600000000",
            "68284.49",
            "68284.49",
            "68218.35",
            "68218.35",
            "14.7537",
            "1775001659999999",
        ]

        candle = parse_kline_row(row)

        self.assertEqual(candle.open_time, datetime(2026, 4, 1, 0, 0, tzinfo=timezone.utc))
        self.assertEqual(candle.close_time, datetime(2026, 4, 1, 0, 0, 59, 999999, tzinfo=timezone.utc))
        self.assertEqual(candle.close, 68218.35)

    def test_build_monthly_kline_url_supports_spot_and_um_futures(self):
        spot = build_monthly_kline_url("spot", "BTCUSDT", "1m", 2026, 5)
        futures = build_monthly_kline_url("futures_um", "BTCUSDT", "1m", 2026, 5)

        self.assertEqual(
            spot,
            "https://data.binance.vision/data/spot/monthly/klines/BTCUSDT/1m/BTCUSDT-1m-2026-05.zip",
        )
        self.assertEqual(
            futures,
            "https://data.binance.vision/data/futures/um/monthly/klines/BTCUSDT/1m/BTCUSDT-1m-2026-05.zip",
        )

    def test_build_monthly_mark_price_kline_url(self):
        url = build_monthly_mark_price_kline_url("BTCUSDT", "1m", 2026, 4)

        self.assertEqual(
            url,
            "https://data.binance.vision/data/futures/um/monthly/markPriceKlines/"
            "BTCUSDT/1m/BTCUSDT-1m-2026-04.zip",
        )

    def test_parse_funding_rate(self):
        item = {"fundingTime": 1715788800000, "fundingRate": "0.0001"}

        rate = parse_funding_rate(item)

        self.assertEqual(rate.funding_time, datetime(2024, 5, 15, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(rate.rate, 0.0001)

    def test_nearest_funding_at_or_before_snapshot(self):
        rates = [
            FundingRate(datetime(2024, 5, 15, 0, 0, tzinfo=timezone.utc), 0.0001),
            FundingRate(datetime(2024, 5, 15, 8, 0, tzinfo=timezone.utc), 0.0002),
            FundingRate(datetime(2024, 5, 15, 16, 0, tzinfo=timezone.utc), -0.0001),
        ]

        selected = nearest_funding_at_or_before(
            rates, datetime(2024, 5, 15, 15, 59, tzinfo=timezone.utc)
        )

        self.assertEqual(selected.rate, 0.0002)


if __name__ == "__main__":
    unittest.main()
