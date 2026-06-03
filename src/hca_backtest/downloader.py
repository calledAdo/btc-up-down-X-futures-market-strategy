import json
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from src.hca_backtest.binance import (
    build_monthly_kline_url,
    build_monthly_mark_price_kline_url,
)
from src.hca_backtest.models import PolymarketMarket

BINANCE_FUNDING_URL = "https://fapi.binance.com/fapi/v1/fundingRate"
GAMMA_MARKETS_URL = "https://gamma-api.polymarket.com/markets"
GAMMA_SEARCH_URL = "https://gamma-api.polymarket.com/public-search"
GAMMA_SERIES_URL = "https://gamma-api.polymarket.com/series"
GAMMA_EVENTS_URL = "https://gamma-api.polymarket.com/events"
CLOB_PRICE_HISTORY_URL = "https://clob.polymarket.com/prices-history"
DEFAULT_TIMEOUT_SECONDS = 12
DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) hca-backtest/0.1",
    "Accept": "application/json,text/csv,*/*",
}


class DownloadError(RuntimeError):
    """Raised when a public data download fails before a usable file is saved."""


def _client(http):
    return http if http is not None else type("UrllibClient", (), {"urlopen": staticmethod(urlopen)})


def _read_url(url: str, http=None, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS) -> bytes:
    request = Request(url, headers=DEFAULT_HEADERS)
    try:
        try:
            response_context = _client(http).urlopen(request, timeout=timeout_seconds)
        except TypeError:
            response_context = _client(http).urlopen(request)
        with response_context as response:
            return response.read()
    except HTTPError as exc:
        raise DownloadError(
            f"HTTP {exc.code} while downloading {url}. "
            "The endpoint may reject this network, require different query parameters, or block automated requests."
        ) from exc
    except URLError as exc:
        raise DownloadError(
            f"Network/DNS failure while downloading {url}. "
            "Check that the machine has internet access and DNS is working, then retry."
        ) from exc


def _write_bytes(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _read_first_zip_member(content: bytes) -> bytes:
    with NamedTemporaryFile(suffix=".zip") as tmp:
        tmp.write(content)
        tmp.flush()
        with zipfile.ZipFile(tmp.name) as archive:
            member = archive.namelist()[0]
            return archive.read(member)


def month_range(start_month: str, end_month: str) -> list[tuple[int, int]]:
    start_year, start_mon = [int(part) for part in start_month.split("-")]
    end_year, end_mon = [int(part) for part in end_month.split("-")]
    months: list[tuple[int, int]] = []
    year, month = start_year, start_mon
    while (year, month) <= (end_year, end_mon):
        months.append((year, month))
        month += 1
        if month == 13:
            year += 1
            month = 1
    return months


def infer_polymarket_months(output_root: Path) -> list[tuple[int, int]]:
    monthly_dir = output_root / "polymarket" / "monthly"
    months: list[tuple[int, int]] = []
    for path in monthly_dir.glob("markets-*.json"):
        match = re.fullmatch(r"markets-(\d{4})-(\d{2})\.json", path.name)
        if match:
            months.append((int(match.group(1)), int(match.group(2))))
    return sorted(set(months))


def _mark_price_output_path(output_root: Path, symbol: str, interval: str, year: int, month: int) -> Path:
    return output_root / "binance" / "mark_price" / f"{symbol}-{interval}-{year:04d}-{month:02d}.csv"


def download_binance_month(
    venue: str,
    year: int,
    month: int,
    output_root: Path,
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    http=None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> Path:
    url = build_monthly_kline_url(venue, symbol, interval, year, month)
    content = _read_url(url, http=http, timeout_seconds=timeout_seconds)
    csv_bytes = _read_first_zip_member(content)

    directory_name = "futures_um" if venue == "futures_um" else "spot"
    output_path = output_root / "binance" / directory_name / f"{symbol}-{interval}-{year:04d}-{month:02d}.csv"
    return _write_bytes(output_path, csv_bytes)


def download_mark_price_month(
    year: int,
    month: int,
    output_root: Path,
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    http=None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> Path:
    url = build_monthly_mark_price_kline_url(symbol, interval, year, month)
    content = _read_url(url, http=http, timeout_seconds=timeout_seconds)
    csv_bytes = _read_first_zip_member(content)
    output_path = _mark_price_output_path(output_root, symbol, interval, year, month)
    return _write_bytes(output_path, csv_bytes)


def download_mark_price_month_if_needed(
    year: int,
    month: int,
    output_root: Path,
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    force: bool = False,
    http=None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[Path, bool]:
    output_path = _mark_price_output_path(output_root, symbol, interval, year, month)
    if output_path.exists() and not force:
        return output_path, False
    return (
        download_mark_price_month(
            year,
            month,
            output_root,
            symbol=symbol,
            interval=interval,
            http=http,
            timeout_seconds=timeout_seconds,
        ),
        True,
    )


def download_funding_history(
    output_root: Path,
    symbol: str = "BTCUSDT",
    http=None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> Path:
    query = urlencode({"symbol": symbol, "limit": 1000})
    content = _read_url(f"{BINANCE_FUNDING_URL}?{query}", http=http, timeout_seconds=timeout_seconds)
    output_path = output_root / "binance" / "funding" / f"{symbol}-funding.json"
    return _write_bytes(output_path, content)


def _month_start_ms(month_key: str) -> int:
    year, month = [int(part) for part in month_key.split("-")]
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp() * 1000)


def _month_after_ms(month_key: str) -> int:
    year, month = [int(part) for part in month_key.split("-")]
    if month == 12:
        year += 1
        month = 1
    else:
        month += 1
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp() * 1000)


def download_funding_history_range(
    output_root: Path,
    start_month: str,
    end_month: str,
    symbol: str = "BTCUSDT",
    limit: int = 1000,
    http=None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
) -> Path:
    start_ms = _month_start_ms(start_month)
    end_ms = _month_after_ms(end_month)
    cursor = start_ms
    rows_by_time: dict[int, dict] = {}

    while cursor < end_ms:
        query = urlencode({"symbol": symbol, "startTime": cursor, "endTime": end_ms, "limit": limit})
        content = _read_url(
            f"{BINANCE_FUNDING_URL}?{query}",
            http=http,
            timeout_seconds=timeout_seconds,
        )
        page = json.loads(content.decode("utf-8"))
        if not page:
            break

        for row in page:
            funding_time = int(row["fundingTime"])
            if start_ms <= funding_time < end_ms:
                rows_by_time[funding_time] = row

        max_time = max(int(row["fundingTime"]) for row in page)
        next_cursor = max_time + 1
        if next_cursor <= cursor:
            break
        cursor = next_cursor
        if len(page) < limit:
            break

    rows = [rows_by_time[key] for key in sorted(rows_by_time)]
    output_path = output_root / "binance" / "funding" / f"{symbol}-funding-{start_month}-to-{end_month}.json"
    return _write_bytes(output_path, json.dumps(rows).encode("utf-8"))


def download_polymarket_markets(output_root: Path, limit: int = 500, http=None) -> Path:
    query = urlencode(
        {
            "closed": "true",
            "limit": limit,
            "order": "end_date",
            "ascending": "false",
        }
    )
    content = _read_url(f"{GAMMA_MARKETS_URL}?{query}", http=http)
    output_path = output_root / "polymarket" / "markets.json"
    return _write_bytes(output_path, content)


def download_polymarket_market_search(
    output_root: Path, query_text: str = "bitcoin up down", limit: int = 500, http=None
) -> Path:
    query = urlencode({"q": query_text, "limit_per_type": limit})
    content = _read_url(f"{GAMMA_SEARCH_URL}?{query}", http=http)
    output_path = output_root / "polymarket" / "markets.json"
    return _write_bytes(output_path, content)


def download_polymarket_series(
    output_root: Path,
    limit: int = 500,
    closed: bool = False,
    include_chat: bool = False,
    slug: str | None = None,
    http=None,
) -> Path:
    params = {
        "limit": limit,
        "closed": str(closed).lower(),
        "include_chat": str(include_chat).lower(),
    }
    if slug:
        params["slug"] = slug
    query = urlencode(params)
    content = _read_url(f"{GAMMA_SERIES_URL}?{query}", http=http)
    output_path = output_root / "polymarket" / "series.json"
    return _write_bytes(output_path, content)


def download_polymarket_prices_for_markets(
    markets: list[PolymarketMarket],
    output_root: Path,
    interval: str = "1d",
    fidelity: int = 15,
    skip_existing: bool = True,
    month_key: str | None = None,
    progress=None,
    http=None,
) -> list[Path]:
    written: list[Path] = []
    price_dir = output_root / "polymarket" / "prices"
    if month_key:
        price_dir = price_dir / month_key
    for market in markets:
        for side, token_id in (("up", market.up_token_id), ("down", market.down_token_id)):
            output_path = price_dir / f"{market.market_id}-{side}.json"
            if skip_existing and _has_non_empty_history(output_path):
                written.append(output_path)
                continue
            if progress is not None:
                progress(market, side, token_id)
            query = urlencode(_price_history_params(token_id, market, interval, fidelity))
            content = _read_url(f"{CLOB_PRICE_HISTORY_URL}?{query}", http=http)
            written.append(_write_bytes(output_path, content))
    return written


def _has_non_empty_history(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    rows = payload.get("history", payload.get("data", payload)) if isinstance(payload, dict) else payload
    return isinstance(rows, list) and len(rows) > 0


def _price_history_params(
    token_id: str,
    market: PolymarketMarket,
    interval: str,
    fidelity: int,
) -> dict:
    params = {"market": token_id, "fidelity": fidelity}
    if market.open_time_utc and market.close_time_utc:
        params["startTs"] = int(market.open_time_utc.timestamp())
        params["endTs"] = int(market.close_time_utc.timestamp())
    else:
        params["interval"] = interval
    return params


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _rows_from_payload(payload, key: str) -> list[dict]:
    # Gamma usually returns raw lists, but some gateways wrap arrays as
    # {"data": [...]} or {"events": [...]}. Normalize those shapes once.
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        return []
    rows = payload.get(key, payload.get("data", []))
    return rows if isinstance(rows, list) else []


def _events_from_series_payload(payload, series_slug: str | None = None) -> list[dict]:
    series_rows = payload.get("series", payload.get("data", payload)) if isinstance(payload, dict) else payload
    events: list[dict] = []
    for series in series_rows:
        if series_slug and series.get("slug") != series_slug:
            continue
        events.extend(series.get("events", []))
    return events


def download_polymarket_markets_for_series(
    series_path: Path,
    output_root: Path,
    series_slug: str | None = None,
    per_event_limit: int = 100,
    http=None,
) -> Path:
    payload = read_json(series_path)
    markets: list[dict] = []
    for event in _events_from_series_payload(payload, series_slug=series_slug):
        event_id = event.get("id")
        if not event_id:
            continue
        query = urlencode({"event_id": event_id, "limit": per_event_limit})
        content = _read_url(f"{GAMMA_MARKETS_URL}?{query}", http=http)
        event_markets = json.loads(content.decode("utf-8"))
        if isinstance(event_markets, dict):
            event_markets = event_markets.get("markets", event_markets.get("data", []))
        markets.extend(event_markets)
    output_path = output_root / "polymarket" / "markets.json"
    return _write_bytes(output_path, json.dumps(markets).encode("utf-8"))


def _event_belongs_to_series(event: dict, series_slug: str) -> bool:
    # Some Gamma event rows expose seriesSlug directly; others expose a nested
    # series array. Support both so the downloader is not tied to one payload.
    if event.get("seriesSlug") == series_slug:
        return True
    series_rows = event.get("series", [])
    if isinstance(series_rows, dict):
        series_rows = [series_rows]
    return any(series.get("slug") == series_slug for series in series_rows)


def _date_bound(value: str | None, end_of_day: bool = False) -> str | None:
    # The events endpoint accepts ISO date-time strings. CLI users pass simple
    # YYYY-MM-DD values, so expand those to full UTC bounds for the query.
    if not value:
        return None
    suffix = "T23:59:59Z" if end_of_day else "T00:00:00Z"
    return f"{value}{suffix}" if "T" not in value else value


def _parse_date(value: str) -> date:
    return date.fromisoformat(value.split("T", 1)[0])


def _daily_slugs_for_date(day: date) -> list[str]:
    month_name = day.strftime("%B").lower()
    return [
        f"bitcoin-up-or-down-on-{month_name}-{day.day}-{day.year}",
        f"bitcoin-up-or-down-on-{month_name}-{day.day}",
    ]


def _date_range(start_date: str | None, end_date: str | None) -> list[date]:
    if not start_date or not end_date:
        return []
    current = _parse_date(start_date)
    final = _parse_date(end_date)
    days: list[date] = []
    while current <= final:
        days.append(current)
        current += timedelta(days=1)
    return days


def _dedupe_events(events: list[dict]) -> list[dict]:
    seen = set()
    deduped = []
    for event in events:
        event_id = str(event.get("id") or event.get("slug") or "")
        if event_id in seen:
            continue
        seen.add(event_id)
        deduped.append(event)
    return deduped


def _markets_from_events(events: list[dict]) -> list[dict]:
    markets: list[dict] = []
    for event in events:
        markets.extend(event.get("markets", []))
    return markets


def _daily_events_by_slug(
    series_slug: str,
    start_date: str | None,
    end_date: str | None,
    http=None,
) -> list[dict]:
    # The BTC daily series uses predictable event slugs. This fallback avoids
    # relying on Gamma's event-list filters, which currently ignore seriesSlug.
    if series_slug != "btc-up-or-down-daily":
        return []
    events: list[dict] = []
    for day in _date_range(start_date, end_date):
        for slug in _daily_slugs_for_date(day):
            try:
                content = _read_url(f"{GAMMA_EVENTS_URL}/slug/{slug}", http=http)
            except DownloadError:
                continue
            event = json.loads(content.decode("utf-8"))
            if not isinstance(event, dict):
                continue
            if not _event_belongs_to_series(event, series_slug):
                continue
            # Reject events whose endDate is more than one day away from the
            # target day. Non-year slugs (e.g. "bitcoin-up-or-down-on-november-1")
            # are reused each year; without this check they return the most recent
            # year's market instead of the historically requested one.
            event_end_str = event.get("endDate") or ""
            if event_end_str:
                try:
                    if abs((_parse_date(event_end_str) - day).days) > 1:
                        continue
                except (ValueError, AttributeError):
                    pass
            events.append(event)
            break
    return events


def download_polymarket_markets_for_series_slug(
    output_root: Path,
    series_slug: str,
    limit: int = 500,
    closed: bool = True,
    start_date: str | None = None,
    end_date: str | None = None,
    http=None,
) -> Path:
    # The /series payload is useful for discovering the slug, but its nested
    # event list is only a recent slice and does not contain nested markets.
    # /events is the correct historical container: it returns event rows with
    # nested market records, which we flatten into markets.json.

    offset = 0
    matched_events: list[dict] = []

    while True:
        params = {
            "limit": limit,
            "offset": offset,
            "closed": str(closed).lower(),
            "order": "end_date",
            "ascending": "false",
            "include_chat": "false",
        }
        start_bound = _date_bound(start_date)
        end_bound = _date_bound(end_date, end_of_day=True)
        if start_bound:
            params["end_date_min"] = start_bound
        if end_bound:
            params["end_date_max"] = end_bound

        content = _read_url(f"{GAMMA_EVENTS_URL}?{urlencode(params)}", http=http)
        events = _rows_from_payload(json.loads(content.decode("utf-8")), "events")
        for event in events:
            if not _event_belongs_to_series(event, series_slug):
                continue
            matched_events.append(event)

        if len(events) < limit:
            break
        offset += limit

    matched_events.extend(_daily_events_by_slug(series_slug, start_date, end_date, http=http))
    matched_events = _dedupe_events(matched_events)
    markets = _markets_from_events(matched_events)

    events_path = output_root / "polymarket" / "events.json"
    _write_bytes(events_path, json.dumps(matched_events).encode("utf-8"))
    output_path = output_root / "polymarket" / "markets.json"
    return _write_bytes(output_path, json.dumps(markets).encode("utf-8"))
