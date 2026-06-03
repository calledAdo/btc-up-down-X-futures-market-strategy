import json
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError

from src.hca_backtest.downloader import (
    DownloadError,
    download_binance_month,
    download_funding_history,
    download_funding_history_range,
    download_mark_price_month,
    download_mark_price_month_if_needed,
    download_polymarket_market_search,
    download_polymarket_markets_for_series,
    download_polymarket_markets_for_series_slug,
    download_polymarket_series,
    download_polymarket_prices_for_markets,
    infer_polymarket_months,
    month_range,
)
from src.hca_backtest.models import PolymarketMarket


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
        self.headers = []

    def urlopen(self, request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else request
        self.urls.append(url)
        self.headers.append(dict(request.header_items()) if hasattr(request, "header_items") else {})
        return FakeResponse(self.responses[url])


class FailingHttp:
    def urlopen(self, url, timeout=None):
        raise URLError("Temporary failure in name resolution")


def zipped_csv(csv_text: str) -> bytes:
    with tempfile.NamedTemporaryFile(suffix=".zip") as handle:
        with zipfile.ZipFile(handle.name, "w") as archive:
            archive.writestr("BTCUSDT-1m.csv", csv_text)
        return Path(handle.name).read_bytes()


class DownloaderTest(unittest.TestCase):
    def test_download_binance_month_unzips_csv_to_expected_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            expected_url = (
                "https://data.binance.vision/data/spot/monthly/klines/"
                "BTCUSDT/1m/BTCUSDT-1m-2026-05.zip"
            )
            http = FakeHttp({expected_url: zipped_csv("1,2,3\n")})

            path = download_binance_month("spot", 2026, 5, output_root, http=http)

            self.assertEqual(path, output_root / "binance" / "spot" / "BTCUSDT-1m-2026-05.csv")
            self.assertEqual(path.read_text(encoding="utf-8"), "1,2,3\n")

    def test_download_mark_price_month_unzips_csv_to_expected_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            expected_url = (
                "https://data.binance.vision/data/futures/um/monthly/markPriceKlines/"
                "BTCUSDT/1m/BTCUSDT-1m-2026-04.zip"
            )
            http = FakeHttp({expected_url: zipped_csv("open_time,open,high,low,close\n")})

            path = download_mark_price_month(2026, 4, output_root, http=http)

            self.assertEqual(path, output_root / "binance" / "mark_price" / "BTCUSDT-1m-2026-04.csv")
            self.assertEqual(path.read_text(encoding="utf-8"), "open_time,open,high,low,close\n")

    def test_infer_polymarket_months_from_monthly_market_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            monthly = output_root / "polymarket" / "monthly"
            monthly.mkdir(parents=True)
            (monthly / "markets-2026-04.json").write_text("[]", encoding="utf-8")
            (monthly / "markets-2025-09.json").write_text("[]", encoding="utf-8")
            (monthly / "events-2025-09.json").write_text("[]", encoding="utf-8")

            months = infer_polymarket_months(output_root)

            self.assertEqual(months, [(2025, 9), (2026, 4)])

    def test_month_range_is_inclusive(self):
        months = month_range("2025-12", "2026-02")

        self.assertEqual(months, [(2025, 12), (2026, 1), (2026, 2)])

    def test_download_mark_price_month_skips_existing_file_without_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            existing = output_root / "binance" / "mark_price" / "BTCUSDT-1m-2026-04.csv"
            existing.parent.mkdir(parents=True)
            existing.write_text("already here", encoding="utf-8")

            path, downloaded = download_mark_price_month_if_needed(
                2026,
                4,
                output_root,
                force=False,
                http=FakeHttp({}),
            )

            self.assertEqual(path, existing)
            self.assertFalse(downloaded)
            self.assertEqual(existing.read_text(encoding="utf-8"), "already here")

    def test_download_funding_history_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            body = json.dumps([{"fundingTime": 1, "fundingRate": "0.1"}]).encode()
            http = FakeHttp(
                {
                    "https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&limit=1000": body
                }
            )

            path = download_funding_history(output_root, http=http)

            self.assertEqual(path, output_root / "binance" / "funding" / "BTCUSDT-funding.json")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))[0]["fundingRate"], "0.1")
            self.assertIn("User-agent", http.headers[0])

    def test_download_funding_history_range_paginates_and_dedupes(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            first_url = (
                "https://fapi.binance.com/fapi/v1/fundingRate?"
                "symbol=BTCUSDT&startTime=1756684800000&endTime=1759276800000&limit=2"
            )
            second_url = (
                "https://fapi.binance.com/fapi/v1/fundingRate?"
                "symbol=BTCUSDT&startTime=1756742400001&endTime=1759276800000&limit=2"
            )
            third_url = (
                "https://fapi.binance.com/fapi/v1/fundingRate?"
                "symbol=BTCUSDT&startTime=1756771200001&endTime=1759276800000&limit=2"
            )
            http = FakeHttp(
                {
                    first_url: json.dumps(
                        [
                            {"fundingTime": 1756684800000, "fundingRate": "0.0001"},
                            {"fundingTime": 1756742400000, "fundingRate": "0.0002"},
                        ]
                    ).encode(),
                    second_url: json.dumps(
                        [
                            {"fundingTime": 1756742400000, "fundingRate": "0.0002"},
                            {"fundingTime": 1756771200000, "fundingRate": "0.0003"},
                        ]
                    ).encode(),
                    third_url: b"[]",
                }
            )

            path = download_funding_history_range(
                output_root,
                "2025-09",
                "2025-09",
                symbol="BTCUSDT",
                limit=2,
                http=http,
            )

            rows = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(path, output_root / "binance" / "funding" / "BTCUSDT-funding-2025-09-to-2025-09.json")
            self.assertEqual([row["fundingTime"] for row in rows], [1756684800000, 1756742400000, 1756771200000])

    def test_download_polymarket_market_search_writes_gamma_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            url = (
                "https://gamma-api.polymarket.com/public-search?"
                "q=bitcoin+up+down&limit_per_type=500"
            )
            http = FakeHttp({url: b'[{"id":"m1"}]'})

            path = download_polymarket_market_search(output_root, http=http)

            self.assertEqual(path, output_root / "polymarket" / "markets.json")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))[0]["id"], "m1")

    def test_download_polymarket_series_writes_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            url = "https://gamma-api.polymarket.com/series?limit=500&closed=false&include_chat=false"
            http = FakeHttp({url: b'[{"id":"s1","slug":"bitcoin-up-or-down"}]'})

            path = download_polymarket_series(output_root, http=http)

            self.assertEqual(path, output_root / "polymarket" / "series.json")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))[0]["id"], "s1")

    def test_download_polymarket_markets_for_series_fetches_event_markets(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            series_payload = [
                {
                    "slug": "btc-up-or-down-daily",
                    "events": [{"id": "e1", "slug": "bitcoin-up-or-down-on-may-9-2026"}],
                }
            ]
            series_path = output_root / "polymarket" / "series.json"
            series_path.parent.mkdir(parents=True)
            series_path.write_text(json.dumps(series_payload), encoding="utf-8")
            url = "https://gamma-api.polymarket.com/markets?event_id=e1&limit=100"
            http = FakeHttp({url: b'[{"id":"m1"}]'})

            path = download_polymarket_markets_for_series(series_path, output_root, http=http)

            self.assertEqual(path, output_root / "polymarket" / "markets.json")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))[0]["id"], "m1")

    def test_download_polymarket_markets_for_series_slug_flattens_matching_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            url = (
                "https://gamma-api.polymarket.com/events?"
                "limit=500&offset=0&closed=true&order=end_date&ascending=false&include_chat=false"
            )
            body = json.dumps(
                [
                    {
                        "id": "event-1",
                        "seriesSlug": "btc-up-or-down-daily",
                        "markets": [{"id": "daily-market"}],
                    },
                    {
                        "id": "event-2",
                        "seriesSlug": "eth-up-or-down-daily",
                        "markets": [{"id": "wrong-series"}],
                    },
                ]
            ).encode()
            http = FakeHttp({url: body})

            path = download_polymarket_markets_for_series_slug(
                output_root,
                "btc-up-or-down-daily",
                http=http,
            )

            self.assertEqual(path, output_root / "polymarket" / "markets.json")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), [{"id": "daily-market"}])
            events = json.loads((output_root / "polymarket" / "events.json").read_text(encoding="utf-8"))
            self.assertEqual([event["id"] for event in events], ["event-1"])

    def test_download_polymarket_markets_for_daily_series_falls_back_to_date_slugs(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            list_url = (
                "https://gamma-api.polymarket.com/events?"
                "limit=500&offset=0&closed=true&order=end_date&ascending=false&include_chat=false"
                "&end_date_min=2026-04-15T00%3A00%3A00Z&end_date_max=2026-04-16T23%3A59%3A59Z"
            )
            april_15_url = (
                "https://gamma-api.polymarket.com/events/slug/"
                "bitcoin-up-or-down-on-april-15-2026"
            )
            april_16_url = (
                "https://gamma-api.polymarket.com/events/slug/"
                "bitcoin-up-or-down-on-april-16-2026"
            )
            http = FakeHttp(
                {
                    list_url: b"[]",
                    april_15_url: json.dumps(
                        {
                            "id": "event-15",
                            "seriesSlug": "btc-up-or-down-daily",
                            "markets": [{"id": "market-15"}],
                        }
                    ).encode(),
                    april_16_url: json.dumps(
                        {
                            "id": "event-16",
                            "seriesSlug": "btc-up-or-down-daily",
                            "markets": [{"id": "market-16"}],
                        }
                    ).encode(),
                }
            )

            path = download_polymarket_markets_for_series_slug(
                output_root,
                "btc-up-or-down-daily",
                start_date="2026-04-15",
                end_date="2026-04-16",
                http=http,
            )

            self.assertEqual(
                json.loads(path.read_text(encoding="utf-8")),
                [{"id": "market-15"}, {"id": "market-16"}],
            )

    def test_download_polymarket_markets_for_daily_series_supports_legacy_slugs(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            list_url = (
                "https://gamma-api.polymarket.com/events?"
                "limit=500&offset=0&closed=true&order=end_date&ascending=false&include_chat=false"
                "&end_date_min=2025-09-03T00%3A00%3A00Z&end_date_max=2025-09-03T23%3A59%3A59Z"
            )
            new_slug_url = (
                "https://gamma-api.polymarket.com/events/slug/"
                "bitcoin-up-or-down-on-september-3-2025"
            )
            legacy_slug_url = (
                "https://gamma-api.polymarket.com/events/slug/"
                "bitcoin-up-or-down-on-september-3"
            )
            http = FakeHttp(
                {
                    list_url: b"[]",
                    new_slug_url: b'{"type":"not found error","error":"slug not found"}',
                    legacy_slug_url: json.dumps(
                        {
                            "id": "event-legacy",
                            "seriesSlug": "btc-up-or-down-daily",
                            "markets": [{"id": "legacy-market"}],
                        }
                    ).encode(),
                }
            )

            path = download_polymarket_markets_for_series_slug(
                output_root,
                "btc-up-or-down-daily",
                start_date="2025-09-03",
                end_date="2025-09-03",
                http=http,
            )

            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), [{"id": "legacy-market"}])

    def test_download_polymarket_markets_for_daily_series_accepts_nested_series_dict(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            list_url = (
                "https://gamma-api.polymarket.com/events?"
                "limit=500&offset=0&closed=true&order=end_date&ascending=false&include_chat=false"
                "&end_date_min=2025-09-03T00%3A00%3A00Z&end_date_max=2025-09-03T23%3A59%3A59Z"
            )
            new_slug_url = (
                "https://gamma-api.polymarket.com/events/slug/"
                "bitcoin-up-or-down-on-september-3-2025"
            )
            legacy_slug_url = (
                "https://gamma-api.polymarket.com/events/slug/"
                "bitcoin-up-or-down-on-september-3"
            )
            http = FakeHttp(
                {
                    list_url: b"[]",
                    new_slug_url: b'{"type":"not found error","error":"slug not found"}',
                    legacy_slug_url: json.dumps(
                        {
                            "id": "event-legacy",
                            "series": {"slug": "btc-up-or-down-daily"},
                            "markets": [{"id": "legacy-market"}],
                        }
                    ).encode(),
                }
            )

            path = download_polymarket_markets_for_series_slug(
                output_root,
                "btc-up-or-down-daily",
                start_date="2025-09-03",
                end_date="2025-09-03",
                http=http,
            )

            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), [{"id": "legacy-market"}])

    def test_download_polymarket_daily_series_rejects_wrong_year_slug_match(self):
        # Slug "bitcoin-up-or-down-on-november-1" is reused each year. When a
        # historical date range is requested (2024-11-01) the no-year slug
        # returns the most-recent year's market (endDate 2025-11-01). The
        # downloader must reject it rather than silently store the wrong year.
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            list_url = (
                "https://gamma-api.polymarket.com/events?"
                "limit=500&offset=0&closed=true&order=end_date&ascending=false&include_chat=false"
                "&end_date_min=2024-11-01T00%3A00%3A00Z&end_date_max=2024-11-01T23%3A59%3A59Z"
            )
            year_slug_url = (
                "https://gamma-api.polymarket.com/events/slug/"
                "bitcoin-up-or-down-on-november-1-2024"
            )
            legacy_slug_url = (
                "https://gamma-api.polymarket.com/events/slug/"
                "bitcoin-up-or-down-on-november-1"
            )
            http = FakeHttp(
                {
                    list_url: b"[]",
                    year_slug_url: b'{"type":"not found error","error":"slug not found"}',
                    legacy_slug_url: json.dumps(
                        {
                            "id": "event-nov-2025",
                            "endDate": "2025-11-01T12:00:00Z",
                            "seriesSlug": "btc-up-or-down-daily",
                            "markets": [{"id": "wrong-year-market"}],
                        }
                    ).encode(),
                }
            )

            path = download_polymarket_markets_for_series_slug(
                output_root,
                "btc-up-or-down-daily",
                start_date="2024-11-01",
                end_date="2024-11-01",
                http=http,
            )

            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), [])

    def test_download_polymarket_prices_for_markets_writes_up_and_down_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            open_time = datetime(2026, 4, 1, 16, 0, tzinfo=timezone.utc)
            close_time = datetime(2026, 4, 2, 16, 0, tzinfo=timezone.utc)
            market = PolymarketMarket(
                market_id="m1",
                market_slug="bitcoin-up-or-down",
                open_time_utc=open_time,
                close_time_utc=close_time,
                up_token_id="up-token",
                down_token_id="down-token",
                resolved=True,
                resolution="up",
            )
            up_url = (
                "https://clob.polymarket.com/prices-history?"
                "market=up-token&fidelity=15&startTs=1775059200&endTs=1775145600"
            )
            down_url = (
                "https://clob.polymarket.com/prices-history?"
                "market=down-token&fidelity=15&startTs=1775059200&endTs=1775145600"
            )
            http = FakeHttp({up_url: b'{"history":[]}', down_url: b'{"history":[]}'})

            paths = download_polymarket_prices_for_markets([market], output_root, http=http)

            self.assertEqual(
                paths,
                [
                    output_root / "polymarket" / "prices" / "m1-up.json",
                    output_root / "polymarket" / "prices" / "m1-down.json",
                ],
            )

    def test_download_polymarket_prices_can_write_month_scoped_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            open_time = datetime(2026, 4, 1, 16, 0, tzinfo=timezone.utc)
            close_time = datetime(2026, 4, 2, 16, 0, tzinfo=timezone.utc)
            market = PolymarketMarket(
                market_id="m1",
                market_slug="bitcoin-up-or-down",
                open_time_utc=open_time,
                close_time_utc=close_time,
                up_token_id="up-token",
                down_token_id="down-token",
                resolved=True,
                resolution="up",
            )
            up_url = (
                "https://clob.polymarket.com/prices-history?"
                "market=up-token&fidelity=15&startTs=1775059200&endTs=1775145600"
            )
            down_url = (
                "https://clob.polymarket.com/prices-history?"
                "market=down-token&fidelity=15&startTs=1775059200&endTs=1775145600"
            )
            http = FakeHttp({up_url: b'{"history":[]}', down_url: b'{"history":[]}'})

            paths = download_polymarket_prices_for_markets(
                [market],
                output_root,
                month_key="2026-04",
                http=http,
            )

            self.assertEqual(
                paths,
                [
                    output_root / "polymarket" / "prices" / "2026-04" / "m1-up.json",
                    output_root / "polymarket" / "prices" / "2026-04" / "m1-down.json",
                ],
            )

    def test_download_polymarket_prices_skips_existing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            price_dir = output_root / "polymarket" / "prices"
            price_dir.mkdir(parents=True)
            existing = price_dir / "m1-up.json"
            existing.write_text('{"history":["cached"]}', encoding="utf-8")
            open_time = datetime(2026, 4, 1, 16, 0, tzinfo=timezone.utc)
            close_time = datetime(2026, 4, 2, 16, 0, tzinfo=timezone.utc)
            market = PolymarketMarket(
                market_id="m1",
                market_slug="bitcoin-up-or-down",
                open_time_utc=open_time,
                close_time_utc=close_time,
                up_token_id="up-token",
                down_token_id="down-token",
                resolved=True,
                resolution="up",
            )
            down_url = (
                "https://clob.polymarket.com/prices-history?"
                "market=down-token&fidelity=15&startTs=1775059200&endTs=1775145600"
            )
            http = FakeHttp({down_url: b'{"history":[]}'})

            paths = download_polymarket_prices_for_markets([market], output_root, http=http)

            self.assertEqual(paths, [existing, price_dir / "m1-down.json"])
            self.assertEqual(http.urls, [down_url])

    def test_download_polymarket_prices_refetches_cached_empty_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            output_root = Path(tmp)
            price_dir = output_root / "polymarket" / "prices"
            price_dir.mkdir(parents=True)
            existing = price_dir / "m1-up.json"
            existing.write_text('{"history":[]}', encoding="utf-8")
            open_time = datetime(2026, 4, 1, 16, 0, tzinfo=timezone.utc)
            close_time = datetime(2026, 4, 2, 16, 0, tzinfo=timezone.utc)
            market = PolymarketMarket(
                market_id="m1",
                market_slug="bitcoin-up-or-down",
                open_time_utc=open_time,
                close_time_utc=close_time,
                up_token_id="up-token",
                down_token_id="down-token",
                resolved=True,
                resolution="up",
            )
            up_url = (
                "https://clob.polymarket.com/prices-history?"
                "market=up-token&fidelity=15&startTs=1775059200&endTs=1775145600"
            )
            down_url = (
                "https://clob.polymarket.com/prices-history?"
                "market=down-token&fidelity=15&startTs=1775059200&endTs=1775145600"
            )
            http = FakeHttp({up_url: b'{"history":[{"t":1,"p":0.5}]}', down_url: b'{"history":[]}'})

            download_polymarket_prices_for_markets([market], output_root, http=http)

            self.assertEqual(http.urls, [up_url, down_url])
            self.assertIn('"p":0.5', existing.read_text(encoding="utf-8"))

    def test_download_network_failure_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(DownloadError, "Network/DNS failure"):
                download_funding_history(Path(tmp), http=FailingHttp())


if __name__ == "__main__":
    unittest.main()
