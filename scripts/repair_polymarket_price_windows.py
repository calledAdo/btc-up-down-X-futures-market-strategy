"""Refetch Polymarket BTC daily price histories with rule-derived ET-noon windows."""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from scripts.convert_polymarket_prices_to_csv import convert_file
from src.hca_backtest.io import load_markets_json
from src.hca_backtest.polymarket import rule_window_from_description


CLOB_PRICE_HISTORY_URL = "https://clob.polymarket.com/prices-history"
DEFAULT_AFFECTED_DAYS = {
    *(f"2025-03-{day:02d}" for day in range(16, 31)),
    *(f"2025-04-{day:02d}" for day in range(1, 31)),
    *(f"2025-05-{day:02d}" for day in range(1, 32)),
    *(f"2025-06-{day:02d}" for day in range(1, 8)),
    "2025-07-03",
    "2026-03-10",
    "2026-03-13",
    "2026-04-20",
    "2026-04-21",
}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) hca-backtest/0.1",
    "Accept": "application/json,*/*",
}


@dataclass(frozen=True)
class RepairSummary:
    markets_considered: int = 0
    markets_matched: int = 0
    refetched_files: int = 0
    skipped_no_rule_window: int = 0


def _client(http):
    return http if http is not None else type("UrllibClient", (), {"urlopen": staticmethod(urlopen)})


def _read_url(url: str, http=None) -> bytes:
    request = Request(url, headers=HEADERS)
    try:
        response_context = _client(http).urlopen(request, timeout=20)
    except TypeError:
        response_context = _client(http).urlopen(request)
    with response_context as response:
        return response.read()


def _token_ids(raw_market: dict) -> dict[str, str]:
    outcomes = raw_market.get("outcomes", [])
    token_ids = raw_market.get("clobTokenIds") or raw_market.get("clob_token_ids") or []
    if isinstance(outcomes, str):
        outcomes = json.loads(outcomes)
    if isinstance(token_ids, str):
        token_ids = json.loads(token_ids)
    result: dict[str, str] = {}
    for outcome, token_id in zip(outcomes, token_ids):
        result[str(outcome).strip().lower()] = str(token_id)
    return result


def _raw_rows(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        rows = payload.get("markets", payload.get("data", []))
        return rows if isinstance(rows, list) else []
    return []


def _fallback_year(month_key: str) -> int:
    return int(month_key.split("-", 1)[0])


def refetch_markets(raw_dir: Path, affected_days: set[str], http=None) -> RepairSummary:
    monthly_dir = raw_dir / "polymarket" / "monthly"
    considered = matched = refetched = skipped_no_rule = 0

    for markets_path in sorted(monthly_dir.glob("markets-*.json")):
        month_key = markets_path.name.removeprefix("markets-").removesuffix(".json")
        normalized = {market.market_id: market for market in load_markets_json(markets_path)}
        for raw_market in _raw_rows(markets_path):
            market_id = str(raw_market.get("id") or raw_market.get("conditionId") or raw_market.get("condition_id"))
            market = normalized.get(market_id)
            if market is None:
                continue
            considered += 1
            day = market.close_time_utc.date().isoformat()
            description = str(raw_market.get("description") or "")
            window = rule_window_from_description(description, fallback_year=_fallback_year(month_key))
            if window is not None:
                day = window.close_time_utc.date().isoformat()
            if day not in affected_days:
                continue
            matched += 1
            if window is None:
                skipped_no_rule += 1
                continue

            tokens = _token_ids(raw_market)
            for side in ("up", "down"):
                token_id = tokens.get(side)
                if not token_id:
                    continue
                params = {
                    "market": token_id,
                    "fidelity": 1,
                    "startTs": int(window.open_time_utc.timestamp()),
                    "endTs": int(window.close_time_utc.timestamp()),
                }
                content = _read_url(f"{CLOB_PRICE_HISTORY_URL}?{urlencode(params)}", http=http)
                output_path = raw_dir / "polymarket" / "prices" / month_key / f"{market_id}-{side}.json"
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(content)
                convert_file(output_path, output_path.with_suffix(".csv"))
                refetched += 1

    return RepairSummary(
        markets_considered=considered,
        markets_matched=matched,
        refetched_files=refetched,
        skipped_no_rule_window=skipped_no_rule,
    )


def _parse_days(value: str | None) -> set[str]:
    if not value:
        return set(DEFAULT_AFFECTED_DAYS)
    days: set[str] = set()
    for part in value.split(","):
        part = part.strip()
        if part:
            days.add(part)
    return days


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Repair selected Polymarket BTC daily price histories using 12:00 ET rule windows."
    )
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument(
        "--days",
        help="Comma-separated YYYY-MM-DD close/title days. Defaults to the audited affected days.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = refetch_markets(args.raw_dir, _parse_days(args.days))
    print(
        "markets_considered={0.markets_considered} markets_matched={0.markets_matched} "
        "refetched_files={0.refetched_files} skipped_no_rule_window={0.skipped_no_rule_window}".format(summary)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
