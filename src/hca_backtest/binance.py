from datetime import datetime, timezone
from typing import Iterable

from src.hca_backtest.models import Candle, FundingRate

# Binance Data Vision exposes public ZIP archives under this root. We build
# URLs here instead of hardcoding download paths in scripts, so the same logic
# can be reused by a future downloader.
DATA_VISION_BASE = "https://data.binance.vision/data"


# Binance archives may use milliseconds or microseconds since Unix epoch,
# depending on venue/date. Normalize by digit length so both parse correctly.
def _timestamp_to_utc(timestamp: int | str) -> datetime:
    value = int(timestamp)
    divisor = 1_000_000 if len(str(abs(value))) >= 16 else 1_000
    return datetime.fromtimestamp(value / divisor, tz=timezone.utc)


# Convert one Binance kline CSV row into our normalized Candle model. Binance
# rows include more fields after close_time. For futures rows, column 9 is the
# taker-buy base volume used by v4.1 Signal C.
def parse_kline_row(row: list[str]) -> Candle:
    return Candle(
        open_time=_timestamp_to_utc(row[0]),
        open=float(row[1]),
        high=float(row[2]),
        low=float(row[3]),
        close=float(row[4]),
        volume=float(row[5]),
        close_time=_timestamp_to_utc(row[6]),
        taker_buy_volume=float(row[9]) if len(row) > 9 and row[9] != "" else None,
    )


# Build the public monthly archive URL for either spot or USD-M futures klines.
# Spot candles are used for Polymarket resolution; futures candles are used for
# simulated leveraged P&L, so both venues must be fetched separately.
def build_monthly_kline_url(venue: str, symbol: str, interval: str, year: int, month: int) -> str:
    if venue == "spot":
        prefix = "spot/monthly/klines"
    elif venue == "futures_um":
        prefix = "futures/um/monthly/klines"
    else:
        raise ValueError(f"unsupported Binance venue: {venue}")

    month_key = f"{year:04d}-{month:02d}"
    return f"{DATA_VISION_BASE}/{prefix}/{symbol}/{interval}/{symbol}-{interval}-{month_key}.zip"


def build_monthly_mark_price_kline_url(symbol: str, interval: str, year: int, month: int) -> str:
    month_key = f"{year:04d}-{month:02d}"
    return (
        f"{DATA_VISION_BASE}/futures/um/monthly/markPriceKlines/"
        f"{symbol}/{interval}/{symbol}-{interval}-{month_key}.zip"
    )


# Normalize one funding-rate item from Binance's futures API. Positive funding
# means longs pay shorts; negative funding means shorts pay longs.
def parse_funding_rate(item: dict) -> FundingRate:
    return FundingRate(
        funding_time=_timestamp_to_utc(item["fundingTime"]),
        rate=float(item["fundingRate"]),
    )


# Return the most recent funding rate known at a snapshot timestamp. We do not
# look forward, because that would leak future information into the backtest.
def nearest_funding_at_or_before(
    rates: Iterable[FundingRate], snapshot_time: datetime
) -> FundingRate | None:
    candidates = [rate for rate in rates if rate.funding_time <= snapshot_time]
    if not candidates:
        return None
    return max(candidates, key=lambda rate: rate.funding_time)
