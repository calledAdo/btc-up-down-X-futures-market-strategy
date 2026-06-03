import unittest
import json
import tempfile
from pathlib import Path
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from src.hca_backtest.cli import build_parser, filter_markets_by_date_range, main, resolve_report_split
from src.hca_backtest.lockbox import V41_SPLIT
from src.hca_backtest.market_files import MARKET_CSV_COLUMNS
from src.hca_backtest.models import PolymarketMarket


def _write_har_betas(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "model": "asymmetric_har_rv_v1",
                "fit_on": {"fit_rows": 100},
                "betas": {
                    "intercept": 0.0004,
                    "beta_daily": 0.0,
                    "beta_weekly": 0.0,
                    "beta_monthly": 0.0,
                    "beta_downside": 0.0,
                },
                "residual_rmse_variance_units": 0.0001,
            }
        ),
        encoding="utf-8",
    )


class CliTest(unittest.TestCase):
    def test_build_snapshots_help_command_exists(self):
        parser = build_parser()

        help_text = parser.format_help()

        self.assertIn("build-snapshots", help_text)
        self.assertIn("raw Binance and Polymarket files", help_text)
        self.assertIn("download-polymarket", help_text)
        self.assertIn("download-series", help_text)

    def test_download_polymarket_help_exposes_closed_events_option(self):
        parser = build_parser()

        args = parser.parse_args(
            ["download-polymarket", "--series-slug", "btc-up-or-down-daily", "--closed-events"]
        )

        self.assertTrue(args.closed_events)

    def test_download_polymarket_accepts_all_prices_and_closed_alias(self):
        parser = build_parser()

        args = parser.parse_args(
            [
                "download-polymarket",
                "--start-date", "2025-08-01",
                "--end-date", "2025-09-01",
                "--closed",
                "--download-all-prices",
            ]
        )

        self.assertTrue(args.closed_events)
        self.assertTrue(args.download_all_prices)

    def test_download_polymarket_accepts_month_scope_and_series_slug(self):
        parser = build_parser()

        args = parser.parse_args(
            [
                "download-polymarket",
                "--series-slug", "btc-up-or-down-daily",
                "--month-key", "2025-08",
                "--download-all-prices",
            ]
        )

        self.assertEqual(args.series_slug, "btc-up-or-down-daily")
        self.assertEqual(args.month_key, "2025-08")

    def test_download_polymarket_accepts_price_fidelity(self):
        parser = build_parser()

        args = parser.parse_args(["download-polymarket", "--price-fidelity", "1"])

        self.assertEqual(args.price_fidelity, 1)

    def test_scan_candidates_help_command_exists(self):
        parser = build_parser()

        args = parser.parse_args(["scan-candidates", "--raw-dir", "raw", "--snapshots", "joined.csv"])

        self.assertEqual(args.command, "scan-candidates")

    def test_build_market_files_help_command_exists(self):
        parser = build_parser()

        args = parser.parse_args(
            [
                "build-market-files",
                "--raw-dir",
                "raw",
                "--output-dir",
                "out",
                "--run-id",
                "test-run",
            ]
        )

        self.assertEqual(args.command, "build-market-files")
        self.assertEqual(args.run_id, "test-run")

    def test_backtest_trades_defaults_to_v41_report_calendar(self):
        parser = build_parser()

        args = parser.parse_args(["backtest-trades"])

        self.assertEqual(resolve_report_split(args, []), V41_SPLIT)

    def test_backtest_trades_can_request_generic_ratio_split(self):
        parser = build_parser()
        first = SimpleNamespace(timestamp_utc=datetime(2025, 1, 1, tzinfo=timezone.utc))
        last = SimpleNamespace(timestamp_utc=datetime(2025, 4, 10, tzinfo=timezone.utc))

        args = parser.parse_args(["backtest-trades", "--split-preset", "ratio"])
        split = resolve_report_split(args, [first, last])

        self.assertEqual(split.start, datetime(2025, 1, 1, tzinfo=timezone.utc).date())
        self.assertEqual(split.research_end, datetime(2025, 3, 1, tzinfo=timezone.utc).date())

    def test_volatility_audit_help_command_exists(self):
        parser = build_parser()

        args = parser.parse_args(
            [
                "volatility-audit",
                "--raw-dir",
                "raw",
                "--snapshots",
                "joined.csv",
                "--ai-multipliers",
                "1.0,2.0",
            ]
        )

        self.assertEqual(args.command, "volatility-audit")
        self.assertEqual(args.ai_multipliers, "1.0,2.0")

    def test_z_audit_help_command_exists(self):
        parser = build_parser()

        args = parser.parse_args(
            [
                "z-audit",
                "--raw-dir",
                "raw",
                "--har-betas",
                "betas.json",
                "--output-dir",
                "out",
                "--run-id",
                "run",
                "--z-values",
                "0,1",
            ]
        )

        self.assertEqual(args.command, "z-audit")
        self.assertEqual(args.start, "2025-04-01")
        self.assertEqual(args.end, "2025-11-30")
        self.assertEqual(args.z_values, "0,1")

    def test_har_variant_audit_help_command_exists(self):
        parser = build_parser()

        args = parser.parse_args(
            [
                "har-variant-audit",
                "--raw-dir",
                "raw",
                "--output-dir",
                "out",
                "--run-id",
                "run",
                "--z-values",
                "0.25",
            ]
        )

        self.assertEqual(args.command, "har-variant-audit")
        self.assertEqual(args.fit_start, "2021-11-02")
        self.assertEqual(args.fit_end, "2025-03-31")
        self.assertEqual(args.z_values, "0.25")

    def test_select_entries_help_command_exists(self):
        parser = build_parser()

        args = parser.parse_args(["select-entries", "--candidates", "entry_candidates.csv"])

        self.assertEqual(args.command, "select-entries")

    def test_scan_candidates_writes_entry_candidates_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            snapshots_path = root / "joined.csv"
            output = root / "entry_candidates.csv"
            (raw / "binance" / "futures_um").mkdir(parents=True)
            (raw / "binance" / "funding").mkdir(parents=True)

            ts = datetime(2025, 9, 1, 12, 20, tzinfo=timezone.utc)
            snapshot_row = (
                "market_id,market_slug,open_time_utc,close_time_utc,k_spot,resolution_price_spot,"
                "resolution,timestamp_utc,t_remaining_hours,btc_spot,btc_futures,basis_bps,"
                "poly_up_mid,poly_down_mid,poly_sum,funding_rate,sigma_har,displacement_pct\n"
                f"m1,bitcoin-up-or-down,{(ts.replace(hour=11, minute=20)).isoformat()},"
                f"{(ts + timedelta(hours=23)).isoformat()},100,101,,{ts.isoformat()},23,"
                "98,98.2,20,0.1,0.6,0.7,0.0001,0.5,-0.02\n"
            )
            snapshots_path.write_text(snapshot_row, encoding="utf-8")

            futures_rows = ["open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore"]
            for minute in range(79, -1, -1):
                open_time = ts - timedelta(minutes=minute)
                open_ms = int(open_time.timestamp() * 1000)
                close_ms = int((open_time + timedelta(minutes=1)).timestamp() * 1000) - 1
                futures_rows.append(f"{open_ms},100,101,99,100.5,100,{close_ms},0,0,30,0,0")
            (raw / "binance" / "futures_um" / "BTCUSDT-1m-2025-09.csv").write_text(
                "\n".join(futures_rows) + "\n",
                encoding="utf-8",
            )
            funding_rows = []
            for index in range(30, -1, -1):
                funding_time = ts - timedelta(hours=8 * index)
                funding_rows.append(
                    {
                        "fundingTime": int(funding_time.timestamp() * 1000),
                        "fundingRate": str(0.0001 + index * 0.00001),
                    }
                )
            (raw / "binance" / "funding" / "BTCUSDT-funding.json").write_text(
                json.dumps(funding_rows),
                encoding="utf-8",
            )

            exit_code = main(
                [
                    "scan-candidates",
                    "--raw-dir",
                    str(raw),
                    "--snapshots",
                    str(snapshots_path),
                    "--output",
                    str(output),
                    "--source1-edge-threshold",
                    "0.10",
                    "--excursion-threshold-pct",
                    "0.01",
                ]
            )

            self.assertEqual(exit_code, 0)
            text = output.read_text(encoding="utf-8")
            self.assertIn("market_id,market_slug,timestamp_utc", text)
            self.assertIn("m1,bitcoin-up-or-down", text)

    def test_volatility_audit_writes_audit_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            snapshots_path = root / "joined.csv"
            output = root / "volatility_audit.csv"
            (raw / "binance" / "spot").mkdir(parents=True)

            open_time = datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc)
            close_time = open_time + timedelta(hours=24)
            snapshots_path.write_text(
                (
                    "market_id,market_slug,open_time_utc,close_time_utc,k_spot,resolution_price_spot,"
                    "resolution,timestamp_utc,t_remaining_hours,btc_spot,btc_futures,basis_bps,"
                    "poly_up_mid,poly_down_mid,poly_sum,funding_rate,sigma_har,displacement_pct\n"
                    f"m1,bitcoin-up-or-down,{open_time.isoformat()},{close_time.isoformat()},"
                    f"100,103,,{(open_time + timedelta(minutes=15)).isoformat()},23.75,"
                    "101,101.1,10,0.55,0.45,1.0,0.0001,0.5,0.01\n"
                ),
                encoding="utf-8",
            )
            spot_rows = [
                "open_time,open,high,low,close,volume,close_time",
            ]
            for minute, high, low, close in [(0, 101, 99, 100), (60, 106, 97, 103)]:
                ts = open_time + timedelta(minutes=minute)
                open_ms = int(ts.timestamp() * 1000)
                close_ms = int((ts + timedelta(minutes=1)).timestamp() * 1000) - 1
                spot_rows.append(f"{open_ms},{close},{high},{low},{close},1,{close_ms}")
            (raw / "binance" / "spot" / "BTCUSDT-1m-2026-05.csv").write_text(
                "\n".join(spot_rows) + "\n",
                encoding="utf-8",
            )

            exit_code = main(
                [
                    "volatility-audit",
                    "--raw-dir",
                    str(raw),
                    "--snapshots",
                    str(snapshots_path),
                    "--output",
                    str(output),
                ]
            )

            self.assertEqual(exit_code, 0)
            text = output.read_text(encoding="utf-8")
            sensitivity_text = (root / "volatility_audit_ai_sensitivity.csv").read_text(encoding="utf-8")
            self.assertIn("market_id,market_slug,open_time_utc", text)
            self.assertIn("m1,bitcoin-up-or-down", text)
            self.assertIn("0.06", text)
            self.assertIn("ai_multiplier,rows", sensitivity_text)

    def test_select_entries_writes_selected_entries_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            candidates_path = root / "entry_candidates.csv"
            output = root / "selected_entries.csv"
            ts = datetime(2026, 5, 15, 17, 0, tzinfo=timezone.utc)
            candidates_path.write_text(
                (
                    "market_id,market_slug,timestamp_utc,resolution_time_utc,intended_direction,"
                    "polymarket_side,futures_entry_price,spot_price,reference_price,sigma_final,"
                    "hedge_market_price,time_remaining_hours,source1_edge,sig_a,sig_b,sig_c,"
                    "sig_d,source2_score\n"
                    f"m1,m1,{ts.isoformat()},{(ts + timedelta(hours=23)).isoformat()},"
                    "long,down,98,98,100,0.7,0.5,23,0.05,0.2,0.2,0.2,0.4,0.5\n"
                ),
                encoding="utf-8",
            )

            exit_code = main(
                [
                    "select-entries",
                    "--candidates",
                    str(candidates_path),
                    "--output",
                    str(output),
                ]
            )

            self.assertEqual(exit_code, 0)
            text = output.read_text(encoding="utf-8")
            self.assertIn("market_id,market_slug,timestamp_utc", text)
            self.assertIn("m1,m1", text)
    def test_build_snapshots_writes_joined_csv_from_raw_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            (raw / "binance" / "spot").mkdir(parents=True)
            (raw / "binance" / "futures_um").mkdir(parents=True)
            (raw / "binance" / "funding").mkdir(parents=True)
            (raw / "polymarket" / "prices").mkdir(parents=True)

            spot_rows = (
                "open_time,open,high,low,close,volume,close_time\n"
                "1778860800000,100,100,100,100,1,1778860859999\n"
                "1778861700000,98,98,98,98,1,1778861759999\n"
                "1778947200000,99,99,99,99,1,1778947259999\n"
            )
            futures_rows = (
                "open_time,open,high,low,close,volume,close_time\n"
                "1778860800000,100.2,100.2,100.2,100.2,1,1778860859999\n"
                "1778861700000,98.2,98.2,98.2,98.2,1,1778861759999\n"
                "1778947200000,99.1,99.1,99.1,99.1,1,1778947259999\n"
            )
            (raw / "binance" / "spot" / "BTCUSDT-1m-2026-05.csv").write_text(spot_rows, encoding="utf-8")
            (raw / "binance" / "futures_um" / "BTCUSDT-1m-2026-05.csv").write_text(
                futures_rows, encoding="utf-8"
            )
            (raw / "binance" / "funding" / "BTCUSDT-funding.json").write_text(
                json.dumps([{"fundingTime": 1778860800000, "fundingRate": "0.0001"}]),
                encoding="utf-8",
            )
            (raw / "polymarket" / "markets.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "m1",
                            "slug": "bitcoin-up-or-down-may-15",
                            "question": "Bitcoin Up or Down?",
                            "startDateIso": "2026-05-15T16:00:00Z",
                            "endDateIso": "2026-05-16T16:00:00Z",
                            "outcome": "Down",
                            "resolved": True,
                            "tokens": [
                                {"token_id": "up", "outcome": "Up"},
                                {"token_id": "down", "outcome": "Down"},
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            (raw / "polymarket" / "prices" / "m1-up.json").write_text(
                json.dumps({"history": [{"t": 1778861700, "p": 0.35}]}),
                encoding="utf-8",
            )
            (raw / "polymarket" / "prices" / "m1-down.json").write_text(
                json.dumps({"history": [{"t": 1778861700, "p": 0.65}]}),
                encoding="utf-8",
            )

            output = root / "joined.csv"
            har_betas = root / "har_betas.json"
            _write_har_betas(har_betas)
            exit_code = main([
                "build-snapshots",
                "--raw-dir", str(raw),
                "--output", str(output),
                "--har-betas", str(har_betas),
            ])

            self.assertEqual(exit_code, 0)
            text = output.read_text(encoding="utf-8")
            self.assertIn("market_id", text)
            self.assertIn("m1", text)
            self.assertIn("-0.02", text)

    def test_build_market_files_writes_per_market_csv_from_raw_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            (raw / "binance" / "spot").mkdir(parents=True)
            (raw / "binance" / "futures_um").mkdir(parents=True)
            (raw / "binance" / "mark_price").mkdir(parents=True)
            (raw / "binance" / "funding").mkdir(parents=True)
            (raw / "polymarket" / "prices" / "2026-05").mkdir(parents=True)

            spot_rows = (
                "open_time,open,high,low,close,volume,close_time\n"
                "1778860800000,100,101,99,100.5,1,1778860859999\n"
                "1778860860000,100.5,102,100,101,1,1778860919999\n"
            )
            futures_rows = (
                "open_time,open,high,low,close,volume,close_time\n"
                "1778860800000,100.2,101.2,99.2,100.7,1,1778860859999\n"
                "1778860860000,100.7,102.2,100.2,101.1,1,1778860919999\n"
            )
            mark_rows = (
                "open_time,open,high,low,close,volume,close_time\n"
                "1778860800000,100.1,101.1,99.1,100.6,1,1778860859999\n"
                "1778860860000,100.6,102.1,100.1,101.05,1,1778860919999\n"
            )
            (raw / "binance" / "spot" / "BTCUSDT-1m-2026-05.csv").write_text(spot_rows, encoding="utf-8")
            (raw / "binance" / "futures_um" / "BTCUSDT-1m-2026-05.csv").write_text(
                futures_rows,
                encoding="utf-8",
            )
            (raw / "binance" / "mark_price" / "BTCUSDT-1m-2026-05.csv").write_text(
                mark_rows,
                encoding="utf-8",
            )
            (raw / "binance" / "funding" / "BTCUSDT-funding.json").write_text(
                json.dumps([{"fundingTime": 1778860800000, "fundingRate": "0.0001"}]),
                encoding="utf-8",
            )
            (raw / "polymarket" / "markets.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "m1",
                            "slug": "bitcoin-up-or-down-may-15",
                            "question": "Bitcoin Up or Down?",
                            "startDateIso": "2026-05-15T16:00:00Z",
                            "endDateIso": "2026-05-16T16:00:00Z",
                            "outcome": "Down",
                            "resolved": True,
                            "tokens": [
                                {"token_id": "up", "outcome": "Up"},
                                {"token_id": "down", "outcome": "Down"},
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            (raw / "polymarket" / "prices" / "2026-05" / "m1-up.json").write_text(
                json.dumps({"history": [{"t": 1778860807, "p": 0.42}]}),
                encoding="utf-8",
            )
            (raw / "polymarket" / "prices" / "2026-05" / "m1-down.json").write_text(
                json.dumps({"history": [{"t": 1778860808, "p": 0.58}]}),
                encoding="utf-8",
            )

            output_dir = root / "processed" / "binance_polymarket"
            exit_code = main(
                [
                    "build-market-files",
                    "--raw-dir",
                    str(raw),
                    "--output-dir",
                    str(output_dir),
                    "--run-id",
                    "test-run",
                ]
            )

            self.assertEqual(exit_code, 0)
            output = output_dir / "test-run" / "2026-05" / "bitcoin-up-or-down-may-15.csv"
            metadata = output_dir / "test-run" / "2026-05" / "bitcoin-up-or-down-may-15.meta.json"
            text = output.read_text(encoding="utf-8")
            payload = json.loads(metadata.read_text(encoding="utf-8"))
            self.assertTrue(text.startswith(",".join(MARKET_CSV_COLUMNS)))
            self.assertIn("2026-05-15T16:00:00+00:00", text)
            self.assertIn("0.42,0.58,1.0", text)
            self.assertTrue(metadata.exists())
            self.assertIn("fair_up_price", text)
            self.assertIn("funding_adjusted_forward", text)
            self.assertNotIn("start_reference_price", text.splitlines()[0])
            self.assertEqual(payload.get("start_reference_price"), None)

    def test_build_snapshots_prefers_month_scoped_polymarket_prices(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "raw"
            (raw / "binance" / "spot").mkdir(parents=True)
            (raw / "binance" / "futures_um").mkdir(parents=True)
            (raw / "binance" / "funding").mkdir(parents=True)
            (raw / "polymarket" / "prices" / "2026-05").mkdir(parents=True)
            (raw / "polymarket" / "prices").mkdir(parents=True, exist_ok=True)

            spot_rows = (
                "open_time,open,high,low,close,volume,close_time\n"
                "1778860800000,100,100,100,100,1,1778860859999\n"
                "1778861700000,98,98,98,98,1,1778861759999\n"
                "1778947200000,99,99,99,99,1,1778947259999\n"
            )
            futures_rows = (
                "open_time,open,high,low,close,volume,close_time\n"
                "1778860800000,100.2,100.2,100.2,100.2,1,1778860859999\n"
                "1778861700000,98.2,98.2,98.2,98.2,1,1778861759999\n"
                "1778947200000,99.1,99.1,99.1,99.1,1,1778947259999\n"
            )
            (raw / "binance" / "spot" / "BTCUSDT-1m-2026-05.csv").write_text(spot_rows, encoding="utf-8")
            (raw / "binance" / "futures_um" / "BTCUSDT-1m-2026-05.csv").write_text(
                futures_rows, encoding="utf-8"
            )
            (raw / "binance" / "funding" / "BTCUSDT-funding.json").write_text(
                json.dumps([{"fundingTime": 1778860800000, "fundingRate": "0.0001"}]),
                encoding="utf-8",
            )
            (raw / "polymarket" / "markets.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "m1",
                            "slug": "bitcoin-up-or-down-may-15",
                            "question": "Bitcoin Up or Down?",
                            "startDateIso": "2026-05-15T16:00:00Z",
                            "endDateIso": "2026-05-16T16:00:00Z",
                            "outcome": "Down",
                            "resolved": True,
                            "tokens": [
                                {"token_id": "up", "outcome": "Up"},
                                {"token_id": "down", "outcome": "Down"},
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            (raw / "polymarket" / "prices" / "m1-up.json").write_text(
                json.dumps({"history": [{"t": 1778861700, "p": 0.11}]}),
                encoding="utf-8",
            )
            (raw / "polymarket" / "prices" / "m1-down.json").write_text(
                json.dumps({"history": [{"t": 1778861700, "p": 0.89}]}),
                encoding="utf-8",
            )
            (raw / "polymarket" / "prices" / "2026-05" / "m1-up.json").write_text(
                json.dumps({"history": [{"t": 1778861700, "p": 0.35}]}),
                encoding="utf-8",
            )
            (raw / "polymarket" / "prices" / "2026-05" / "m1-down.json").write_text(
                json.dumps({"history": [{"t": 1778861700, "p": 0.65}]}),
                encoding="utf-8",
            )

            output = root / "joined.csv"
            har_betas = root / "har_betas.json"
            _write_har_betas(har_betas)
            main([
                "build-snapshots",
                "--raw-dir", str(raw),
                "--output", str(output),
                "--har-betas", str(har_betas),
            ])

            text = output.read_text(encoding="utf-8")
            self.assertIn("0.35,0.65", text)
            self.assertNotIn("0.11,0.89", text)

    def test_filter_markets_by_date_range_keeps_overlapping_markets(self):
        feb = PolymarketMarket(
            "feb",
            "feb-market",
            datetime(2026, 2, 20, tzinfo=timezone.utc),
            datetime(2026, 2, 21, tzinfo=timezone.utc),
            "up",
            "down",
            True,
            None,
        )
        apr = PolymarketMarket(
            "apr",
            "apr-market",
            datetime(2026, 4, 2, tzinfo=timezone.utc),
            datetime(2026, 4, 3, tzinfo=timezone.utc),
            "up",
            "down",
            True,
            None,
        )

        filtered = filter_markets_by_date_range([feb, apr], "2026-04-01", "2026-04-30")

        self.assertEqual([market.market_id for market in filtered], ["apr"])


if __name__ == "__main__":
    unittest.main()
