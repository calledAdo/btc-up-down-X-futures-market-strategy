import json
import tempfile
import unittest
from pathlib import Path

from scripts.repair_polymarket_price_windows import refetch_markets


class FakeResponse:
    def __init__(self, body: bytes):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeHttp:
    def __init__(self, responses):
        self.responses = responses
        self.urls = []

    def urlopen(self, request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else request
        self.urls.append(url)
        return FakeResponse(self.responses[url])


class RepairPolymarketPriceWindowsTest(unittest.TestCase):
    def test_refetches_rule_derived_noon_et_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp)
            monthly = raw / "polymarket" / "monthly"
            monthly.mkdir(parents=True)
            monthly.joinpath("markets-2025-05.json").write_text(
                json.dumps(
                    [
                        {
                            "id": "m1",
                            "slug": "bitcoin-up-or-down-on-may-29-342",
                            "question": "Bitcoin Up or Down on May 29?",
                            "description": (
                                'This market will resolve to "Up" if the "Close" price for the Binance '
                                "1 minute candle for BTCUSDT 28 May '25 12:00 in the ET timezone (noon) "
                                "is lower than the final \"Close\" price for the 29 May '25 12:00 ET candle."
                            ),
                            "endDate": "2025-05-29T12:00:00Z",
                            "outcomes": json.dumps(["Up", "Down"]),
                            "clobTokenIds": json.dumps(["up-token", "down-token"]),
                        }
                    ]
                ),
                encoding="utf-8",
            )
            up_url = (
                "https://clob.polymarket.com/prices-history?"
                "market=up-token&fidelity=1&startTs=1748448000&endTs=1748534400"
            )
            down_url = (
                "https://clob.polymarket.com/prices-history?"
                "market=down-token&fidelity=1&startTs=1748448000&endTs=1748534400"
            )
            http = FakeHttp(
                {
                    up_url: b'{"history":[{"t":1748448001,"p":0.5}]}',
                    down_url: b'{"history":[{"t":1748448001,"p":0.5}]}',
                }
            )

            summary = refetch_markets(
                raw,
                affected_days={"2025-05-29"},
                http=http,
            )

            self.assertEqual(summary.refetched_files, 2)
            self.assertEqual(http.urls, [up_url, down_url])
            self.assertTrue((raw / "polymarket" / "prices" / "2025-05" / "m1-up.json").exists())
            self.assertTrue((raw / "polymarket" / "prices" / "2025-05" / "m1-up.csv").exists())


if __name__ == "__main__":
    unittest.main()
