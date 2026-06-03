import csv
import json
from datetime import datetime
from pathlib import Path

from src.hca_backtest.binance import parse_funding_rate, parse_kline_row
from src.hca_backtest.models import Candle, FundingRate, JoinedSnapshot, PolymarketMarket, PricePoint
from src.hca_backtest.polymarket import extract_btc_daily_market, parse_price_history_point
from src.hca_backtest.scanner import EntryCandidate


def _market_rows_from_payload(payload) -> list[dict]:
    if isinstance(payload, list):
        if all(isinstance(item, dict) and "events" in item for item in payload):
            rows = []
            for series in payload:
                rows.extend(series.get("events", []))
            return rows
        return payload
    if not isinstance(payload, dict):
        return []
    if isinstance(payload.get("markets"), list):
        return payload["markets"]
    if isinstance(payload.get("data"), list):
        return payload["data"]
    if isinstance(payload.get("events"), list):
        rows = []
        for event in payload["events"]:
            markets = event.get("markets", [])
            if markets:
                rows.extend(markets)
            else:
                rows.append(event)
        return rows
    return []


# Load a Binance kline CSV that has either no header or the standard Binance
# header used by our tests/download conversion. Each row becomes a Candle.
def load_candles_csv(path: str | Path) -> list[Candle]:
    candles: list[Candle] = []

    # csv.reader is used instead of DictReader because Binance raw klines are
    # position-based arrays. This also keeps compatibility with headerless CSVs.
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        for row in reader:
            # Skip blank rows and common header names. Binance archives often do
            # not include headers, but our local converted files might.
            if not row or row[0] in {"open_time", "open_time_ms"}:
                continue
            candles.append(parse_kline_row(row))
    return candles


# Load funding data saved as JSON from Binance's public funding endpoint. Some
# tools save the raw list; others wrap it as {"data": [...]}, so both work.
def load_funding_json(path: str | Path) -> list[FundingRate]:
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)

    # Normalize wrapper shapes before parsing each funding item.
    rows = payload.get("data", payload) if isinstance(payload, dict) else payload
    return [parse_funding_rate(item) for item in rows]


# Load funding data saved as CSV. Required columns are fundingTime and
# fundingRate, matching Binance's JSON field names.
def load_funding_csv(path: str | Path) -> list[FundingRate]:
    rates: list[FundingRate] = []

    # DictReader gives parse_funding_rate the same key names as Binance JSON,
    # which keeps the normalization path shared.
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            rates.append(parse_funding_rate(row))
    return rates


# Load Gamma-style Polymarket market metadata and keep only BTC Up/Down markets
# that expose both Up and Down outcome token IDs.
def load_markets_json(path: str | Path) -> list[PolymarketMarket]:
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)

    # Accept raw lists plus common API wrapper objects. Gamma public-search
    # returns event objects containing nested markets, so those are flattened.
    rows = _market_rows_from_payload(payload)
    markets = []
    for row in rows:
        market = extract_btc_daily_market(row)
        if market is not None:
            markets.append(market)
    return markets


def load_markets_union(paths) -> list[PolymarketMarket]:
    """Load multiple Polymarket markets files and dedupe by market_id.

    The monthly downloads under ``data/raw/polymarket/monthly/markets-YYYY-MM.json``
    each contain ~30 markets, with the same market potentially appearing in
    adjacent months when its window straddles a boundary. This helper takes
    the union, preferring the earliest occurrence so timestamps stay stable.
    Markets are returned sorted by ``open_time_utc``.
    """
    seen: dict[str, PolymarketMarket] = {}
    for path in paths:
        for market in load_markets_json(path):
            if market.market_id not in seen:
                seen[market.market_id] = market
    return sorted(seen.values(), key=lambda m: m.open_time_utc)


# Load one Polymarket outcome token price-history file. The file should contain
# either a raw list of points or a wrapper such as {"history": [...]}.
def load_price_history_json(path: str | Path) -> list[PricePoint]:
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)

    # Support both CLOB-style history wrappers and generic data wrappers.
    rows = payload.get("history", payload.get("data", payload)) if isinstance(payload, dict) else payload
    return [parse_price_history_point(item) for item in rows]


def _optional_float(value: str) -> float | None:
    return None if value == "" else float(value)


def _optional_str(value: str) -> str | None:
    return None if value == "" else value


def load_entry_candidates_csv(path: str | Path) -> list[EntryCandidate]:
    candidates: list[EntryCandidate] = []
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            candidates.append(
                EntryCandidate(
                    market_id=row["market_id"],
                    market_slug=row["market_slug"],
                    timestamp_utc=datetime.fromisoformat(row["timestamp_utc"]),
                    resolution_time_utc=datetime.fromisoformat(row["resolution_time_utc"]),
                    intended_direction=row["intended_direction"],
                    polymarket_side=row["polymarket_side"],
                    futures_entry_price=float(row["futures_entry_price"]),
                    spot_price=float(row["spot_price"]),
                    reference_price=float(row["reference_price"]),
                    sigma_final=float(row["sigma_final"]),
                    hedge_market_price=float(row["hedge_market_price"]),
                    time_remaining_hours=float(row["time_remaining_hours"]),
                    source1_edge=float(row["source1_edge"]),
                    sig_a=float(row["sig_a"]),
                    sig_b=float(row["sig_b"]),
                    sig_c=float(row["sig_c"]),
                    sig_d=float(row["sig_d"]),
                    source2_score=float(row["source2_score"]),
                )
            )
    return candidates


def load_joined_snapshots_csv(path: str | Path) -> list[JoinedSnapshot]:
    snapshots: list[JoinedSnapshot] = []
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            snapshots.append(
                JoinedSnapshot(
                    market_id=row["market_id"],
                    market_slug=row["market_slug"],
                    open_time_utc=datetime.fromisoformat(row["open_time_utc"]),
                    close_time_utc=datetime.fromisoformat(row["close_time_utc"]),
                    k_spot=float(row["k_spot"]),
                    resolution_price_spot=float(row["resolution_price_spot"]),
                    resolution=_optional_str(row["resolution"]),
                    timestamp_utc=datetime.fromisoformat(row["timestamp_utc"]),
                    t_remaining_hours=float(row["t_remaining_hours"]),
                    btc_spot=float(row["btc_spot"]),
                    btc_futures=float(row["btc_futures"]),
                    basis_bps=float(row["basis_bps"]),
                    poly_up_mid=_optional_float(row["poly_up_mid"]),
                    poly_down_mid=_optional_float(row["poly_down_mid"]),
                    poly_sum=_optional_float(row["poly_sum"]),
                    funding_rate=_optional_float(row["funding_rate"]),
                    sigma_har=float(row["sigma_har"]),
                    displacement_pct=float(row["displacement_pct"]),
                )
            )
    return snapshots
