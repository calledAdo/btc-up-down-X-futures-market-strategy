import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import (
    download_funding_month,
    download_futures_month,
    download_mark_price_month,
    download_spot_month,
)


class DownloadOneMonthScriptsTest(unittest.TestCase):
    def test_spot_month_script_downloads_one_spot_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(download_spot_month.downloader, "download_binance_month") as mocked:
                mocked.return_value = root / "binance" / "spot" / "BTCUSDT-1m-2025-09.csv"

                code = download_spot_month.main(["--raw-dir", str(root), "--year", "2025", "--month", "9"])

        self.assertEqual(code, 0)
        mocked.assert_called_once_with(
            "spot",
            2025,
            9,
            root,
            symbol="BTCUSDT",
            interval="1m",
            timeout_seconds=120,
        )

    def test_futures_month_script_downloads_one_futures_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(download_futures_month.downloader, "download_binance_month") as mocked:
                mocked.return_value = root / "binance" / "futures_um" / "BTCUSDT-1m-2025-09.csv"

                code = download_futures_month.main(["--raw-dir", str(root), "--year", "2025", "--month", "9"])

        self.assertEqual(code, 0)
        mocked.assert_called_once_with(
            "futures_um",
            2025,
            9,
            root,
            symbol="BTCUSDT",
            interval="1m",
            timeout_seconds=120,
        )

    def test_mark_price_month_script_downloads_one_mark_price_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(download_mark_price_month.downloader, "download_mark_price_month") as mocked:
                mocked.return_value = root / "binance" / "mark_price" / "BTCUSDT-1m-2025-09.csv"

                code = download_mark_price_month.main(["--raw-dir", str(root), "--year", "2025", "--month", "9"])

        self.assertEqual(code, 0)
        mocked.assert_called_once_with(
            2025,
            9,
            root,
            symbol="BTCUSDT",
            interval="1m",
            timeout_seconds=120,
        )

    def test_funding_month_script_downloads_one_month_funding_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(download_funding_month.downloader, "download_funding_history_range") as mocked:
                mocked.return_value = root / "binance" / "funding" / "BTCUSDT-funding-2025-09-to-2025-09.json"

                code = download_funding_month.main(["--raw-dir", str(root), "--year", "2025", "--month", "9"])

        self.assertEqual(code, 0)
        mocked.assert_called_once_with(
            root,
            "2025-09",
            "2025-09",
            symbol="BTCUSDT",
            timeout_seconds=120,
        )


if __name__ == "__main__":
    unittest.main()
