import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import fit_har_betas as script
from src.hca_backtest.har_rv import DailyRV
from src.hca_backtest.har_variants import HARVariantModel


class FilterToTargetWindowTest(unittest.TestCase):
    def test_keeps_only_target_window_days(self):
        target_start = date(2025, 1, 1)
        target_end = date(2025, 3, 1)
        history = [
            DailyRV(day=target_start, rv=0.0001, rv_minus=0.00004),
            DailyRV(day=target_end, rv=0.0002, rv_minus=0.00008),
            DailyRV(day=target_end + timedelta(days=1), rv=0.0003, rv_minus=0.00009),
        ]
        filtered = script.filter_to_target_window(history, target_start, target_end)
        self.assertEqual([row.day for row in filtered], [target_start, target_end])

    def test_keeps_pre_target_warmup_and_targets_only(self):
        target_start = date(2025, 1, 23)
        target_end = date(2025, 3, 1)
        warmup_day = target_start - timedelta(days=1)
        later_day = target_end + timedelta(days=1)
        history = [
            DailyRV(day=warmup_day, rv=0.00009, rv_minus=0.00003),
            DailyRV(day=target_start, rv=0.0001, rv_minus=0.00004),
            DailyRV(day=target_end, rv=0.0002, rv_minus=0.00008),
            DailyRV(day=later_day, rv=0.0003, rv_minus=0.00009),
        ]

        filtered = script.filter_to_fit_history(history, target_end)

        self.assertEqual([row.day for row in filtered], [warmup_day, target_start, target_end])


class LoadOneMinCandlesTest(unittest.TestCase):
    def test_skips_header_row_and_parses_data_rows(self):
        with TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "BTCUSDT-1m-2025-09.csv"
            csv_path.write_text(
                "open_time,open,high,low,close,volume,close_time,quote_volume,count,"
                "taker_buy_volume,taker_buy_quote_volume,ignore\n"
                "1756684800000,100.0,101.0,99.0,100.5,87.8,1756684859999,9499660.7,2278,"
                "28.2,3052570.0,0\n"
                "1756684860000,100.5,102.0,100.0,101.5,90.0,1756684919999,9120000.0,2100,"
                "30.0,3000000.0,0\n",
                encoding="utf-8",
            )

            candles = script.load_one_min_candles(csv_path)

            self.assertEqual(len(candles), 2)
            self.assertEqual(candles[0].close, 100.5)
            self.assertEqual(candles[1].taker_buy_volume, 30.0)


class BuildPayloadTest(unittest.TestCase):
    def test_payload_records_warmup_and_fit_row_counts(self):
        target_start = date(2025, 1, 23)
        target_end = date(2025, 5, 2)
        model = HARVariantModel(
            variant="plain_har",
            betas={
                "intercept": 1.0,
                "beta_daily": 2.0,
                "beta_weekly": 3.0,
                "beta_monthly": 4.0,
            },
            residual_rmse=6.0,
            fit_rows=7,
        )

        payload = script.build_payload(
            model,
            target_start,
            target_end,
            fit_history=[
                DailyRV(day=target_start - timedelta(days=1), rv=0.1, rv_minus=0.01),
                DailyRV(day=target_start, rv=0.2, rv_minus=0.02),
            ],
            source_files=["BTCUSDT-1m-2024-12.csv", "BTCUSDT-1m-2025-01.csv"],
        )

        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["model"], "plain_har")
        self.assertEqual(payload["fit_on"]["fit_window_start"], "2025-01-23")
        self.assertEqual(payload["fit_on"]["fit_window_end"], "2025-05-02")
        self.assertEqual(payload["fit_on"]["warmup_days_used"], 1)
        self.assertEqual(payload["fit_on"]["target_days_available"], 1)
        self.assertEqual(payload["fit_on"]["effective_target_start"], "2025-01-23")
        self.assertEqual(payload["fit_on"]["effective_target_end"], "2025-01-23")
        self.assertEqual(payload["fit_on"]["fit_rows"], model.fit_rows)
        self.assertEqual(payload["source_files"], ["BTCUSDT-1m-2024-12.csv", "BTCUSDT-1m-2025-01.csv"])
        self.assertEqual(set(payload["betas"]), {"intercept", "beta_daily", "beta_weekly", "beta_monthly"})


if __name__ == "__main__":
    unittest.main()
