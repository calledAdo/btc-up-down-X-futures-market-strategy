import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import download_raw_sample


class DownloadRawSampleScriptTest(unittest.TestCase):
    def test_zero_polymarket_markets_skips_polymarket_downloads(self):
        argv = [
            "download_raw_sample.py",
            "--year",
            "2026",
            "--month",
            "3",
            "--raw-dir",
            "data/raw",
            "--max-polymarket-markets",
            "0",
        ]

        with (
            patch.object(sys, "argv", argv),
            patch.object(download_raw_sample, "download_binance_month", return_value=Path("binance.csv")),
            patch.object(download_raw_sample, "download_funding_history", return_value=Path("funding.json")),
            patch.object(download_raw_sample, "download_polymarket_market_search") as market_search,
            patch.object(download_raw_sample, "download_polymarket_prices_for_markets") as price_download,
        ):
            exit_code = download_raw_sample.main()

        self.assertEqual(exit_code, 0)
        market_search.assert_not_called()
        price_download.assert_not_called()


if __name__ == "__main__":
    unittest.main()
