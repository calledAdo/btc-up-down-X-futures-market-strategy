import csv
import json
import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.hca_backtest.market_files import build_market_metadata, build_market_rows, write_market_csv, write_market_metadata
from src.hca_backtest.models import Candle, FundingRate, PolymarketMarket, PricePoint


def _candle(ts: datetime, close: float) -> Candle:
    return Candle(
        open_time=ts,
        open=close - 0.5,
        high=close + 1.0,
        low=close - 1.0,
        close=close,
        volume=10.0,
        close_time=ts + timedelta(minutes=1) - timedelta(milliseconds=1),
        taker_buy_volume=4.0,
    )


class MarketFilesTest(unittest.TestCase):
    def test_build_market_rows_aligns_inputs_to_minute_candles(self):
        start = datetime(2026, 5, 14, 16, 0, tzinfo=timezone.utc)
        close = start + timedelta(days=1)
        market = PolymarketMarket(
            market_id="m1",
            market_slug="bitcoin-up-or-down-on-may-15",
            open_time_utc=start,
            close_time_utc=close,
            up_token_id="up",
            down_token_id="down",
            resolved=True,
            resolution="up",
        )
        spot = [_candle(start, 100.0), _candle(start + timedelta(minutes=1), 101.0)]
        futures = [_candle(start, 100.5), _candle(start + timedelta(minutes=1), 101.5)]
        mark = [_candle(start, 100.4), _candle(start + timedelta(minutes=1), 101.4)]

        rows = build_market_rows(
            market,
            spot_candles=spot,
            futures_candles=futures,
            mark_candles=mark,
            funding_rates=[FundingRate(funding_time=start - timedelta(hours=1), rate=0.0001)],
            up_prices=[PricePoint(timestamp=start + timedelta(seconds=7), price=0.45)],
            down_prices=[PricePoint(timestamp=start + timedelta(seconds=8), price=0.55)],
            volatility_forecast={
                "rv_forecast": 0.0004,
                "residual_rmse_variance_units": 0.0001,
                "z": 0.25,
                "sigma_daily": math.sqrt(0.000425),
                "intraday_curve_shares": {
                    1440: {"remaining": 0.25, "cumulative": 0.0, "elapsed_minutes": 0},
                    1439: {"remaining": 0.24, "cumulative": 0.01, "elapsed_minutes": 1},
                },
            },
        )

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["timestamp_utc"], "2026-05-14T16:00:00+00:00")
        self.assertEqual(rows[0]["spot_close"], 100.0)
        self.assertEqual(rows[0]["futures_close"], 100.5)
        self.assertEqual(rows[0]["mark_close"], 100.4)
        self.assertEqual(rows[0]["funding_rate"], 0.0001)
        self.assertEqual(rows[0]["poly_up_price"], 0.45)
        self.assertEqual(rows[0]["poly_down_price"], 0.55)
        self.assertEqual(rows[0]["poly_sum"], 1.0)
        self.assertEqual(rows[0]["minutes_to_resolution"], 1440.0)
        self.assertAlmostEqual(rows[0]["sigma_remaining"], math.sqrt(0.000425) * 0.5)
        self.assertAlmostEqual(
            rows[0]["funding_adjusted_forward"],
            100.5 * math.exp(-0.0001 * 3.0),
        )
        self.assertAlmostEqual(rows[0]["years_to_resolution"], 1 / 365)
        self.assertGreater(rows[0]["fair_up_price"], 0.5)
        self.assertAlmostEqual(rows[0]["fair_down_price"], 1.0 - rows[0]["fair_up_price"])
        self.assertAlmostEqual(rows[0]["up_edge"], rows[0]["fair_up_price"] - 0.45)
        self.assertAlmostEqual(rows[0]["down_edge"], rows[0]["fair_down_price"] - 0.55)
        self.assertAlmostEqual(
            rows[0]["model_expected_max_abs_log_move"],
            math.sqrt(math.pi / 2.0) * math.sqrt(0.000425) * 0.5,
        )
        self.assertNotIn("rv_forecast", rows[0])
        self.assertNotIn("sigma_daily", rows[0])
        self.assertLess(rows[1]["sigma_remaining"], rows[0]["sigma_remaining"])
        self.assertEqual(rows[1]["poly_up_price"], "")
        self.assertEqual(rows[1]["poly_down_price"], "")

    def test_build_market_rows_adds_strategy_signal_columns_without_future_data(self):
        start = datetime(2026, 5, 14, 16, 0, tzinfo=timezone.utc)
        close = start + timedelta(days=1)
        market = PolymarketMarket(
            market_id="m1",
            market_slug="bitcoin-up-or-down-on-may-15",
            open_time_utc=start,
            close_time_utc=close,
            up_token_id="up",
            down_token_id="down",
            resolved=True,
            resolution="up",
        )
        spot = [_candle(start, 100.0)]
        # Include enough pre-open futures history for 14-period 5m RSI and
        # trailing flow; only the row at ``start`` should be emitted.
        futures = []
        for minute in range(80, -1, -1):
            ts = start - timedelta(minutes=minute)
            candle = _candle(ts, 100.0 - minute * 0.05)
            futures.append(
                Candle(
                    open_time=candle.open_time,
                    open=candle.open,
                    high=candle.high,
                    low=candle.low,
                    close=99.0 if ts == start else candle.close,
                    volume=10.0,
                    close_time=candle.close_time,
                    taker_buy_volume=7.0,
                )
            )
        mark = [_candle(start, 99.0)]
        funding_rates = [
            FundingRate(funding_time=start - timedelta(hours=8 * i), rate=-0.0002 + i * 0.00001)
            for i in range(30, -1, -1)
        ]

        rows = build_market_rows(
            market,
            spot_candles=spot,
            futures_candles=futures,
            mark_candles=mark,
            funding_rates=funding_rates,
            up_prices=[PricePoint(timestamp=start, price=0.60)],
            down_prices=[PricePoint(timestamp=start, price=0.40)],
            volatility_forecast={
                "sigma_daily": 0.03,
                "start_reference_price": 100.0,
            },
            signal_c_window=20,
        )

        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertAlmostEqual(row["displacement_log"], math.log(99.0 / 100.0))
        self.assertAlmostEqual(row["displacement_pct"], -0.01)
        self.assertEqual(row["intended_direction"], "long")
        self.assertEqual(row["insurance_side"], "down")
        self.assertEqual(row["insurance_market_price"], 0.40)
        self.assertAlmostEqual(row["source1_edge"], row["down_edge"])
        self.assertNotEqual(row["rsi_14_5m"], "")
        self.assertNotEqual(row["sig_a"], "")
        self.assertEqual(row["flow_buy_volume"], 140.0)
        self.assertEqual(row["flow_sell_volume"], 60.0)
        self.assertAlmostEqual(row["flow_imbalance"], 0.4)
        self.assertAlmostEqual(row["sig_c"], 0.4)
        self.assertEqual(row["elapsed_minutes"], 0.0)
        self.assertEqual(row["elapsed_hours"], 0.0)
        self.assertEqual(row["stretch"], "")
        self.assertEqual(row["sig_d"], 0.0)
        self.assertGreaterEqual(row["source2_confirm_count"], 0)
        self.assertGreaterEqual(row["source2_score"], 0.0)

    def test_build_market_rows_adds_pretrade_leverage_recommendation(self):
        start = datetime(2026, 5, 14, 16, 0, tzinfo=timezone.utc)
        market = PolymarketMarket(
            market_id="m1",
            market_slug="bitcoin-up-or-down-on-may-15",
            open_time_utc=start,
            close_time_utc=start + timedelta(days=1),
            up_token_id="up",
            down_token_id="down",
            resolved=True,
            resolution="up",
        )

        rows = build_market_rows(
            market,
            spot_candles=[_candle(start, 100.0)],
            futures_candles=[_candle(start, 100.0)],
            mark_candles=[_candle(start, 100.0)],
            funding_rates=[FundingRate(funding_time=start - timedelta(hours=1), rate=0.0)],
            up_prices=[PricePoint(timestamp=start, price=0.5)],
            down_prices=[PricePoint(timestamp=start, price=0.5)],
            volatility_forecast={
                "sigma_daily": 0.02,
                "start_reference_price": 100.0,
                "intraday_curve_shares": {
                    1440: {"remaining": 1.0, "cumulative": 0.0, "elapsed_minutes": 0},
                },
            },
            maintenance_margin_rate=0.004,
            leverage_buffer=1.5,
            strategy_max_leverage=20.0,
        )

        row = rows[0]
        expected_max = math.sqrt(math.pi / 2.0) * 0.02
        max_95 = 1.96 * expected_max
        max_99 = 2.576 * expected_max
        expected_lev_95 = 1.0 / (1.5 * max_95 + 0.004)
        expected_lev_99 = 1.0 / (1.5 * max_99 + 0.004)

        self.assertEqual(row["maintenance_margin_rate"], 0.004)
        self.assertEqual(row["leverage_buffer"], 1.5)
        self.assertEqual(row["strategy_max_leverage"], 20.0)
        self.assertAlmostEqual(row["max_leverage_95"], expected_lev_95)
        self.assertAlmostEqual(row["max_leverage_99"], expected_lev_99)
        self.assertEqual(row["recommended_leverage"], math.floor(expected_lev_95))
        self.assertAlmostEqual(row["approx_liquidation_move"], 1.0 / math.floor(expected_lev_95) - 0.004)
        self.assertAlmostEqual(row["liq_safety_ratio_95"], row["approx_liquidation_move"] / max_95)

    def test_write_market_csv_uses_exact_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "market.csv"
            write_market_csv(
                output,
                [
                    {
                        "timestamp_utc": "t",
                        "spot_open": 1,
                        "spot_high": 2,
                        "spot_low": 3,
                        "spot_close": 4,
                        "futures_open": 5,
                        "futures_high": 6,
                        "futures_low": 7,
                        "futures_close": 8,
                        "mark_open": 9,
                        "mark_high": 10,
                        "mark_low": 11,
                        "mark_close": 12,
                        "funding_rate": 13,
                        "poly_up_price": 14,
                        "poly_down_price": 15,
                        "poly_sum": 29,
                        "basis_bps": 16,
                        "minutes_to_resolution": 17,
                        "funding_adjusted_forward": 18,
                        "years_to_resolution": 19,
                        "fair_up_price": 20,
                        "fair_down_price": 21,
                        "up_edge": 22,
                        "down_edge": 23,
                        "sigma_remaining": 22,
                        "model_expected_max_abs_log_move": 23,
                        "model_95_max_abs_log_move": 24,
                        "model_99_max_abs_log_move": 25,
                        "displacement_log": 26,
                        "displacement_pct": 27,
                        "intended_direction": "short",
                        "insurance_side": "up",
                        "insurance_market_price": 28,
                        "source1_edge": 29,
                        "rsi_14_5m": 30,
                        "sig_a": 31,
                        "funding_mean_30": 32,
                        "funding_std_30": 33,
                        "funding_z": 34,
                        "sig_b": 35,
                        "flow_buy_volume": 36,
                        "flow_sell_volume": 37,
                        "flow_imbalance": 38,
                        "sig_c": 39,
                        "elapsed_minutes": 40,
                        "elapsed_hours": 41,
                        "stretch": 42,
                        "sig_d": 43,
                        "source2_confirm_count": 44,
                        "source2_score": 45,
                        "maintenance_margin_rate": 46,
                        "leverage_buffer": 47,
                        "strategy_max_leverage": 48,
                        "max_leverage_expected": 49,
                        "max_leverage_95": 50,
                        "max_leverage_99": 51,
                        "recommended_leverage": 52,
                        "approx_liquidation_move": 53,
                        "liq_safety_ratio_expected": 54,
                        "liq_safety_ratio_95": 55,
                        "liq_safety_ratio_99": 56,
                    }
                ],
            )

            with output.open(newline="", encoding="utf-8") as fp:
                reader = csv.reader(fp)
                header = next(reader)

            self.assertEqual(
                header,
                [
                    "timestamp_utc",
                    "spot_open",
                    "spot_high",
                    "spot_low",
                    "spot_close",
                    "futures_open",
                    "futures_high",
                    "futures_low",
                    "futures_close",
                    "mark_open",
                    "mark_high",
                    "mark_low",
                    "mark_close",
                    "funding_rate",
                    "poly_up_price",
                    "poly_down_price",
                    "poly_sum",
                    "basis_bps",
                    "minutes_to_resolution",
                    "funding_adjusted_forward",
                    "years_to_resolution",
                    "fair_up_price",
                    "fair_down_price",
                    "up_edge",
                    "down_edge",
                    "sigma_remaining",
                    "model_expected_max_abs_log_move",
                    "model_95_max_abs_log_move",
                    "model_99_max_abs_log_move",
                    "displacement_log",
                    "displacement_pct",
                    "intended_direction",
                    "insurance_side",
                    "insurance_market_price",
                    "source1_edge",
                    "rsi_14_5m",
                    "sig_a",
                    "funding_mean_30",
                    "funding_std_30",
                    "funding_z",
                    "sig_b",
                    "flow_buy_volume",
                    "flow_sell_volume",
                    "flow_imbalance",
                    "sig_c",
                    "elapsed_minutes",
                    "elapsed_hours",
                    "stretch",
                    "sig_d",
                    "source2_confirm_count",
                    "source2_score",
                    "maintenance_margin_rate",
                    "leverage_buffer",
                    "strategy_max_leverage",
                    "max_leverage_expected",
                    "max_leverage_95",
                    "max_leverage_99",
                    "recommended_leverage",
                    "approx_liquidation_move",
                    "liq_safety_ratio_expected",
                    "liq_safety_ratio_95",
                    "liq_safety_ratio_99",
                ],
            )

    def test_write_market_metadata_keeps_daily_constants_out_of_rows(self):
        start = datetime(2026, 5, 14, 16, 0, tzinfo=timezone.utc)
        market = PolymarketMarket(
            market_id="m1",
            market_slug="bitcoin-up-or-down-on-may-15",
            open_time_utc=start,
            close_time_utc=start + timedelta(days=1),
            up_token_id="up",
            down_token_id="down",
            resolved=True,
            resolution="up",
        )
        metadata = build_market_metadata(
            market,
            volatility_forecast={
                "rv_forecast": 0.0004,
                "residual_rmse_variance_units": 0.0001,
                "z": 0.25,
                "sigma_daily": math.sqrt(0.000425),
                "har_model": "plain_har",
                "har_betas_path": "data/processed/har_betas.json",
                "start_reference_price": 100.0,
            },
        )

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "market.meta.json"
            write_market_metadata(output, metadata)
            payload = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual(payload["market_slug"], "bitcoin-up-or-down-on-may-15")
        self.assertEqual(payload["rv_forecast"], 0.0004)
        self.assertEqual(payload["z"], 0.25)
        self.assertEqual(payload["har_model"], "plain_har")
        self.assertEqual(payload["start_reference_price"], 100.0)
        self.assertEqual(payload["fee_schedule"]["polymarket"]["maker_fee_rate"], 0.0)
        self.assertEqual(payload["fee_schedule"]["polymarket"]["taker_fee_rate"], 0.07)
        self.assertEqual(payload["fee_schedule"]["polymarket"]["fee_formula"], "shares * fee_rate * price * (1 - price)")
        self.assertEqual(payload["fee_schedule"]["binance_usdm_futures"]["maker_fee_rate"], 0.0002)
        self.assertEqual(payload["fee_schedule"]["binance_usdm_futures"]["taker_fee_rate"], 0.0005)
        self.assertEqual(payload["fee_schedule"]["binance_usdm_futures"]["funding_interval_hours"], 8)


if __name__ == "__main__":
    unittest.main()
