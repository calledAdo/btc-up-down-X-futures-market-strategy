import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from src.hca_backtest.io import (
    load_candles_csv,
    load_funding_csv,
    load_funding_json,
    load_joined_snapshots_csv,
    load_markets_json,
    load_price_history_json,
)


class IoTest(unittest.TestCase):
    def test_load_candles_csv_skips_header_and_parses_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "candles.csv"
            path.write_text(
                "open_time,open,high,low,close,volume,close_time\n"
                "1778860800000,100,101,99,100.5,12,1778860859999\n",
                encoding="utf-8",
            )

            candles = load_candles_csv(path)

        self.assertEqual(len(candles), 1)
        self.assertEqual(candles[0].close, 100.5)

    def test_load_funding_json_accepts_binance_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "funding.json"
            path.write_text(
                json.dumps([{"fundingTime": 1778860800000, "fundingRate": "0.0001"}]),
                encoding="utf-8",
            )

            rates = load_funding_json(path)

        self.assertEqual(len(rates), 1)
        self.assertEqual(rates[0].rate, 0.0001)

    def test_load_funding_csv_accepts_header_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "funding.csv"
            path.write_text(
                "fundingTime,fundingRate\n1778860800000,0.0001\n",
                encoding="utf-8",
            )

            rates = load_funding_csv(path)

        self.assertEqual(len(rates), 1)
        self.assertEqual(rates[0].rate, 0.0001)

    def test_load_markets_json_filters_btc_daily_markets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "markets.json"
            path.write_text(
                json.dumps(
                    [
                        {
                            "id": "m1",
                            "slug": "bitcoin-up-or-down-may-15",
                            "question": "Bitcoin Up or Down?",
                            "startDateIso": "2026-05-15T16:00:00Z",
                            "endDateIso": "2026-05-16T16:00:00Z",
                            "tokens": [
                                {"token_id": "up", "outcome": "Up"},
                                {"token_id": "down", "outcome": "Down"},
                            ],
                        },
                        {"id": "m2", "question": "Ethereum Up or Down?", "tokens": []},
                    ]
                ),
                encoding="utf-8",
            )

            markets = load_markets_json(path)

        self.assertEqual(len(markets), 1)
        self.assertEqual(markets[0].market_id, "m1")

    def test_load_markets_json_flattens_public_search_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "markets.json"
            path.write_text(
                json.dumps(
                    {
                        "events": [
                            {
                                "markets": [
                                    {
                                        "id": "m1",
                                        "slug": "bitcoin-up-or-down-may-15",
                                        "question": "Bitcoin Up or Down?",
                                        "startDateIso": "2026-05-15T16:00:00Z",
                                        "endDateIso": "2026-05-16T16:00:00Z",
                                        "outcomes": json.dumps(["Up", "Down"]),
                                        "clobTokenIds": json.dumps(["up", "down"]),
                                    }
                                ]
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            markets = load_markets_json(path)

        self.assertEqual(len(markets), 1)
        self.assertEqual(markets[0].up_token_id, "up")

    def test_load_markets_json_uses_series_events_when_they_have_token_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "markets.json"
            path.write_text(
                json.dumps(
                    [
                        {
                            "slug": "btc-up-or-down-daily",
                            "events": [
                                {
                                    "id": "e1",
                                    "slug": "bitcoin-up-or-down-on-may-9-2026",
                                    "title": "Bitcoin Up or Down on May 9?",
                                    "endDate": "2026-05-09T16:00:00Z",
                                    "outcomes": json.dumps(["Up", "Down"]),
                                    "clobTokenIds": json.dumps(["up", "down"]),
                                }
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )

            markets = load_markets_json(path)

        self.assertEqual(len(markets), 1)
        self.assertEqual(markets[0].market_id, "e1")
        self.assertEqual(markets[0].market_slug, "bitcoin-up-or-down-on-may-9-2026")

    def test_load_price_history_json_accepts_history_wrappers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prices.json"
            path.write_text(json.dumps({"history": [{"t": 1778860800, "p": 0.42}]}), encoding="utf-8")

            points = load_price_history_json(path)

        self.assertEqual(len(points), 1)
        self.assertEqual(points[0].price, 0.42)

    def test_load_joined_snapshots_csv_parses_snapshot_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "joined.csv"
            path.write_text(
                "market_id,market_slug,open_time_utc,close_time_utc,k_spot,resolution_price_spot,"
                "resolution,timestamp_utc,t_remaining_hours,btc_spot,btc_futures,basis_bps,"
                "poly_up_mid,poly_down_mid,poly_sum,funding_rate,sigma_har,displacement_pct\n"
                "m1,bitcoin-up-or-down,2025-09-01T00:00:00+00:00,2025-09-02T00:00:00+00:00,"
                "100,101,,2025-09-01T12:00:00+00:00,12,98,98.2,20,0.1,0.9,1.0,0.0001,0.5,-0.02\n",
                encoding="utf-8",
            )

            rows = load_joined_snapshots_csv(path)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].market_id, "m1")
        self.assertEqual(rows[0].timestamp_utc, datetime(2025, 9, 1, 12, 0, tzinfo=timezone.utc))
        self.assertEqual(rows[0].poly_up_mid, 0.1)
        self.assertIsNone(rows[0].resolution)
        self.assertEqual(rows[0].sigma_har, 0.5)


if __name__ == "__main__":
    unittest.main()
