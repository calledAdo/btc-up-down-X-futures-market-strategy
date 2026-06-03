import json
import re
from datetime import datetime, timedelta, timezone

from src.hca_backtest.models import PolymarketMarket, PricePoint
from src.hca_backtest.time_utils import ET, DailyWindow


# Polymarket APIs commonly return ISO strings ending in "Z". Python's
# fromisoformat understands "+00:00", so we normalize the suffix first.
def _parse_iso_utc(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    return datetime.fromisoformat(normalized).astimezone(timezone.utc)


_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def _normalize_year(value: str | None, fallback_year: int) -> int:
    if not value:
        return fallback_year
    year = int(value.strip("'"))
    return 2000 + year if year < 100 else year


def _date_from_text(value: str, fallback_year: int) -> datetime | None:
    month_names = "|".join(sorted(_MONTHS, key=len, reverse=True))
    patterns = [
        rf"(?P<day>\d{{1,2}})\s+(?P<month>{month_names})(?:,?\s+'?(?P<year>\d{{2,4}}))?",
        rf"(?P<month>{month_names})\s+(?P<day>\d{{1,2}})(?:,?\s+'?(?P<year>\d{{2,4}}))?",
    ]
    for pattern in patterns:
        match = re.search(pattern, value, flags=re.IGNORECASE)
        if not match:
            continue
        month = _MONTHS[match.group("month").lower()]
        day = int(match.group("day"))
        year = _normalize_year(match.group("year"), fallback_year)
        return datetime(year, month, day, 12, 0, tzinfo=ET).astimezone(timezone.utc)
    return None


def rule_window_from_description(description: str, fallback_year: int) -> DailyWindow | None:
    """Parse the Binance 12:00 ET comparison window from a BTC Up/Down rule.

    Historical Gamma timestamps are wrong for some early daily markets. The
    market description itself names the two Binance 1-minute candles that
    define the baseline and resolution, e.g. "28 May '25 12:00 ... 29 May
    '25 12:00 ET". This parser extracts those two rule timestamps directly.
    """
    matches = list(
        re.finditer(
            r"((?:\d{1,2}\s+[A-Za-z]+|[A-Za-z]+\s+\d{1,2})(?:,?\s+'?\d{2,4})?)\s+12:00(?=\s+(?:in\b|ET\b))",
            description,
        )
    )
    if len(matches) < 2:
        return None
    open_time = _date_from_text(matches[0].group(1), fallback_year)
    close_time = _date_from_text(matches[1].group(1), fallback_year)
    if open_time is None or close_time is None:
        return None
    return DailyWindow(open_time_utc=open_time, close_time_utc=close_time)


# Different Polymarket endpoints and SDK versions have used slightly different
# token-id keys. This helper lets the normalizer accept the common variants.
def _token_id(token: dict) -> str | None:
    return token.get("token_id") or token.get("tokenId") or token.get("id")


# Token outcomes are matched case-insensitively because API payloads may use
# "Up", "UP", or similar human-facing labels.
def _token_outcome(token: dict) -> str:
    return str(token.get("outcome") or token.get("name") or "").strip().lower()


# Gamma often returns arrays as JSON-encoded strings, e.g. '["Up", "Down"]'.
# This helper makes both raw arrays and encoded arrays look the same to us.
def _coerce_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return []
    return []


# Real Gamma market payloads may expose outcomes and clobTokenIds as parallel
# arrays instead of token objects. Convert that shape into token-like dicts.
def _tokens_from_parallel_arrays(raw: dict) -> list[dict]:
    outcomes = _coerce_list(raw.get("outcomes"))
    token_ids = _coerce_list(raw.get("clobTokenIds") or raw.get("clob_token_ids"))
    if len(outcomes) != len(token_ids):
        return []
    return [
        {"outcome": str(outcome), "token_id": str(token_id)}
        for outcome, token_id in zip(outcomes, token_ids)
    ]


def is_daily_btc_updown_candidate(raw: dict) -> bool:
    searchable = " ".join(
        str(raw.get(key, "")) for key in ("slug", "question", "title", "description")
    ).lower()
    if "bitcoin" not in searchable and "btc" not in searchable:
        return False
    if "up" not in searchable or "down" not in searchable:
        return False
    if "updown-5m" in searchable or "updown-15m" in searchable:
        return False
    if "5m-" in searchable or "15m-" in searchable:
        return False
    if re.search(r"\d{1,2}:\d{2}\s*(am|pm)\s*-\s*\d{1,2}:\d{2}\s*(am|pm)", searchable):
        return False
    return True


# Convert one Gamma-style market payload into our normalized market model. If
# the payload is not a BTC Up/Down market, or does not expose both outcome token
# IDs, we return None so the caller can safely filter it out.
def extract_btc_daily_market(raw: dict) -> PolymarketMarket | None:
    # Keep only the daily-style BTC Up/Down family. This avoids accidentally
    # mixing 5-minute and 15-minute markets into the daily backtest.
    if not is_daily_btc_updown_candidate(raw):
        return None

    # Extract the two tradable outcome token IDs. These are what the CLOB price
    # history endpoint uses, not merely the human-readable outcome names.
    tokens = raw.get("tokens") or raw.get("outcomeTokens") or _tokens_from_parallel_arrays(raw)
    up_token_id = None
    down_token_id = None
    for token in tokens:
        outcome = _token_outcome(token)
        if outcome == "up":
            up_token_id = _token_id(token)
        elif outcome == "down":
            down_token_id = _token_id(token)

    # Without both tokens, the market cannot be priced or hedged by this
    # backtester, so it is safer to drop the record.
    if not up_token_id or not down_token_id:
        return None

    # Market open/close timestamps anchor the Binance reference candles. Missing
    # timestamps mean we cannot reconstruct K or resolution.
    close_value = raw.get("endDate") or raw.get("endDateIso") or raw.get("end_date_iso")
    if not close_value:
        return None

    # Resolution may be absent for unresolved markets. The joined dataset still
    # permits None, but historical backtests should prefer resolved markets.
    resolution = raw.get("outcome") or raw.get("resolution") or raw.get("winningOutcome")
    close_time_utc = _parse_iso_utc(close_value)
    reference_open_utc = close_time_utc - timedelta(hours=24)
    rule_window = rule_window_from_description(
        str(raw.get("description") or ""),
        fallback_year=close_time_utc.year,
    )
    if rule_window is not None:
        reference_open_utc = rule_window.open_time_utc
        close_time_utc = rule_window.close_time_utc

    return PolymarketMarket(
        market_id=str(raw.get("id") or raw.get("conditionId") or raw.get("condition_id")),
        market_slug=str(raw.get("slug") or ""),
        open_time_utc=reference_open_utc,
        close_time_utc=close_time_utc,
        up_token_id=str(up_token_id),
        down_token_id=str(down_token_id),
        resolved=bool(raw.get("resolved", False)),
        resolution=str(resolution).lower() if resolution else None,
    )


# Normalize one Polymarket price-history point. We support both terse CLOB
# shapes like {"t": ..., "p": ...} and more explicit shapes like
# {"timestamp": ..., "price": ...}.
def parse_price_history_point(point: dict) -> PricePoint:
    timestamp = point.get("t") or point.get("timestamp") or point.get("time")
    price = point.get("p") if "p" in point else point.get("price")
    return PricePoint(
        timestamp=datetime.fromtimestamp(int(timestamp), tz=timezone.utc),
        price=float(price),
    )
