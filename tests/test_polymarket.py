import unittest
import json
from datetime import datetime, timezone

from src.hca_backtest.polymarket import (
    extract_btc_daily_market,
    is_daily_btc_updown_candidate,
    parse_price_history_point,
    rule_window_from_description,
)


class PolymarketTest(unittest.TestCase):
    def test_extract_btc_daily_market_from_gamma_metadata(self):
        raw = {
            "id": "123",
            "slug": "bitcoin-up-or-down-may-15",
            "question": "Bitcoin Up or Down on May 15?",
            "startDateIso": "2026-05-15T16:00:00Z",
            "endDateIso": "2026-05-16T16:00:00Z",
            "resolved": True,
            "outcome": "Down",
            "tokens": [
                {"token_id": "up-token", "outcome": "Up"},
                {"token_id": "down-token", "outcome": "Down"},
            ],
        }

        market = extract_btc_daily_market(raw)

        self.assertIsNotNone(market)
        self.assertEqual(market.market_id, "123")
        self.assertEqual(market.market_slug, "bitcoin-up-or-down-may-15")
        self.assertEqual(market.up_token_id, "up-token")
        self.assertEqual(market.down_token_id, "down-token")
        self.assertEqual(market.open_time_utc, datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(market.close_time_utc, datetime(2026, 5, 16, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(market.resolution, "down")

    def test_non_btc_daily_market_returns_none(self):
        raw = {
            "id": "999",
            "slug": "ethereum-up-or-down-may-15",
            "question": "Ethereum Up or Down on May 15?",
            "tokens": [],
        }

        self.assertIsNone(extract_btc_daily_market(raw))

    def test_extract_market_from_real_gamma_clob_token_arrays(self):
        raw = {
            "id": "456",
            "slug": "bitcoin-up-or-down-may-16",
            "question": "Bitcoin Up or Down on May 16?",
            "startDateIso": "2026-05-14T16:00:00Z",
            "endDateIso": "2026-05-17T16:00:00Z",
            "outcomes": json.dumps(["Up", "Down"]),
            "clobTokenIds": json.dumps(["up-token", "down-token"]),
        }

        market = extract_btc_daily_market(raw)

        self.assertIsNotNone(market)
        self.assertEqual(market.up_token_id, "up-token")
        self.assertEqual(market.down_token_id, "down-token")
        self.assertEqual(market.open_time_utc, datetime(2026, 5, 16, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(market.close_time_utc, datetime(2026, 5, 17, 16, 0, tzinfo=timezone.utc))

    def test_extract_market_prefers_full_end_date_over_date_only_end_date_iso(self):
        raw = {
            "id": "1970325",
            "slug": "bitcoin-up-or-down-on-april-15-2026",
            "question": "Bitcoin Up or Down on April 15?",
            "endDate": "2026-04-15T16:00:00Z",
            "endDateIso": "2026-04-15",
            "outcomes": json.dumps(["Up", "Down"]),
            "clobTokenIds": json.dumps(["up-token", "down-token"]),
        }

        market = extract_btc_daily_market(raw)

        self.assertIsNotNone(market)
        self.assertEqual(market.open_time_utc, datetime(2026, 4, 14, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(market.close_time_utc, datetime(2026, 4, 15, 16, 0, tzinfo=timezone.utc))

    def test_rule_window_from_description_parses_older_no_year_noon_et_text(self):
        description = (
            'This market will resolve to "Up" if the "Close" price for the Binance '
            "1 minute candle for BTCUSDT 28 May 12:00 in the ET timezone (noon) "
            "is lower than the final \"Close\" price for the 29 May 12:00 ET candle."
        )

        window = rule_window_from_description(description, fallback_year=2025)

        self.assertIsNotNone(window)
        self.assertEqual(window.open_time_utc, datetime(2025, 5, 28, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(window.close_time_utc, datetime(2025, 5, 29, 16, 0, tzinfo=timezone.utc))

    def test_rule_window_from_description_parses_quoted_year_noon_et_text(self):
        description = (
            'This market will resolve to "Up" if the "Close" price for the Binance '
            "1 minute candle for BTC/USDT 20 Apr '26 12:00 in the ET timezone (noon) "
            "is lower than the final \"Close\" price for the Apr 21 '26 12:00 ET candle."
        )

        window = rule_window_from_description(description, fallback_year=2026)

        self.assertIsNotNone(window)
        self.assertEqual(window.open_time_utc, datetime(2026, 4, 20, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(window.close_time_utc, datetime(2026, 4, 21, 16, 0, tzinfo=timezone.utc))

    def test_rule_window_from_description_parses_comma_year_noon_et_text(self):
        description = (
            'This market will resolve to "Up" if the "Close" price for the Binance '
            "1 minute candle for BTCUSDT May 31, 25 12:00 in the ET timezone (noon) "
            "is lower than the final \"Close\" price for the Jun 1, 25 12:00 ET candle."
        )

        window = rule_window_from_description(description, fallback_year=2025)

        self.assertIsNotNone(window)
        self.assertEqual(window.open_time_utc, datetime(2025, 5, 31, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(window.close_time_utc, datetime(2025, 6, 1, 16, 0, tzinfo=timezone.utc))

    def test_extract_market_prefers_rule_window_over_bad_gamma_end_date(self):
        raw = {
            "id": "789",
            "slug": "bitcoin-up-or-down-on-may-29-342",
            "question": "Bitcoin Up or Down on May 29?",
            "endDate": "2025-05-29T12:00:00Z",
            "description": (
                'This market will resolve to "Up" if the "Close" price for the Binance '
                "1 minute candle for BTCUSDT 28 May 12:00 in the ET timezone (noon) "
                "is lower than the final \"Close\" price for the 29 May 12:00 ET candle."
            ),
            "outcomes": json.dumps(["Up", "Down"]),
            "clobTokenIds": json.dumps(["up-token", "down-token"]),
        }

        market = extract_btc_daily_market(raw)

        self.assertIsNotNone(market)
        self.assertEqual(market.open_time_utc, datetime(2025, 5, 28, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(market.close_time_utc, datetime(2025, 5, 29, 16, 0, tzinfo=timezone.utc))

    def test_parse_price_history_point_accepts_timestamp_and_price(self):
        point = {"t": 1778860800, "p": 0.61}

        parsed = parse_price_history_point(point)

        self.assertEqual(parsed.timestamp, datetime(2026, 5, 15, 16, 0, tzinfo=timezone.utc))
        self.assertEqual(parsed.price, 0.61)

    def test_daily_candidate_excludes_5m_and_15m_markets(self):
        self.assertFalse(
            is_daily_btc_updown_candidate(
                {
                    "slug": "btc-updown-5m-1775181000",
                    "question": "Bitcoin Up or Down - April 2, 9:50PM-9:55PM ET",
                }
            )
        )
        self.assertFalse(
            is_daily_btc_updown_candidate(
                {
                    "slug": "btc-updown-15m-1771868700",
                    "question": "Bitcoin Up or Down - February 23, 12:45PM-1:00PM ET",
                }
            )
        )

    def test_daily_candidate_accepts_single_time_bitcoin_up_or_down_market(self):
        self.assertTrue(
            is_daily_btc_updown_candidate(
                {
                    "slug": "bitcoin-up-or-down-february-23-12pm-et",
                    "question": "Bitcoin Up or Down - February 23, 12PM ET",
                }
            )
        )


if __name__ == "__main__":
    unittest.main()
