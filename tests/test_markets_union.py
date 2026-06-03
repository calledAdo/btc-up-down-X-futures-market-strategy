import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from src.hca_backtest.io import load_markets_union


def _market_payload(market_id: str, end_date: str, slug: str = "bitcoin-up-or-down") -> dict:
    """Minimal Polymarket payload that ``extract_btc_daily_market`` accepts."""
    return {
        "id": market_id,
        "slug": slug,
        "question": "Bitcoin Up or Down?",
        "description": "BTC up or down daily",
        "endDate": end_date,
        "outcomes": json.dumps(["Up", "Down"]),
        "clobTokenIds": json.dumps([f"{market_id}-up", f"{market_id}-down"]),
        "resolved": True,
        "outcome": "Up",
    }


class LoadMarketsUnionTest(unittest.TestCase):
    def test_dedupes_market_ids_across_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sept.json").write_text(json.dumps([
                _market_payload("583323", "2025-09-01T16:00:00Z"),
                _market_payload("583324", "2025-09-02T16:00:00Z"),
            ]))
            # The same market_id appears again in the next month's file; it
            # must NOT produce a duplicate entry.
            (root / "oct.json").write_text(json.dumps([
                _market_payload("583324", "2025-09-02T16:00:00Z"),
                _market_payload("583325", "2025-10-01T16:00:00Z"),
            ]))

            markets = load_markets_union([root / "sept.json", root / "oct.json"])

            self.assertEqual([m.market_id for m in markets], ["583323", "583324", "583325"])

    def test_returns_markets_sorted_by_open_time(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "out_of_order.json").write_text(json.dumps([
                _market_payload("c", "2025-12-01T16:00:00Z"),
                _market_payload("a", "2025-09-01T16:00:00Z"),
                _market_payload("b", "2025-10-15T16:00:00Z"),
            ]))

            markets = load_markets_union([root / "out_of_order.json"])

            self.assertEqual([m.market_id for m in markets], ["a", "b", "c"])

    def test_empty_paths_returns_empty(self):
        self.assertEqual(load_markets_union([]), [])


if __name__ == "__main__":
    unittest.main()
