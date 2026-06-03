import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import download_backtest_missing_data as script


class DownloadBacktestMissingDataScriptTest(unittest.TestCase):
    def test_main_downloads_inferred_months_and_funding_range(self):
        calls = []

        def mark(year, month, raw_dir, force=False, timeout_seconds=120):
            calls.append(("mark", year, month, raw_dir, force, timeout_seconds))
            return raw_dir / "binance" / "mark_price" / f"BTCUSDT-1m-{year:04d}-{month:02d}.csv", True

        with TemporaryDirectory() as tmp:
            raw_dir = Path(tmp)
            with (
                patch.object(script.downloader, "infer_polymarket_months", return_value=[(2025, 9), (2025, 10)]),
                patch.object(script.downloader, "download_mark_price_month_if_needed", side_effect=mark),
                patch.object(script.downloader, "download_funding_history_range", return_value=raw_dir / "funding.json"),
            ):
                code = script.main(["--raw-dir", str(raw_dir)])

        self.assertEqual(code, 0)
        self.assertEqual(calls[0][:3], ("mark", 2025, 9))
        self.assertEqual(calls[1][:3], ("mark", 2025, 10))

    def test_select_months_from_explicit_range(self):
        months = script.select_months([(2025, 9)], "2025-12", "2026-02")

        self.assertEqual(months, [(2025, 12), (2026, 1), (2026, 2)])


if __name__ == "__main__":
    unittest.main()
