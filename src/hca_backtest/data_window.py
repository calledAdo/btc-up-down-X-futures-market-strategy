"""Per-candidate data slicing for the path simulator.

The simulator wants four windowed inputs per trade — futures, mark, funding,
and the spot close at resolution. This module slices those out of the full
on-disk series once they are pre-loaded.
"""

from datetime import datetime
from typing import Iterable

from src.hca_backtest.backtest import TradeContext
from src.hca_backtest.models import Candle, FundingRate
from src.hca_backtest.scanner import EntryCandidate


def _slice_candles(candles: list[Candle], start: datetime, end: datetime) -> list[Candle]:
    return [c for c in candles if start <= c.open_time < end]


def _slice_funding(rates: Iterable[FundingRate], start: datetime, end: datetime) -> list[FundingRate]:
    return [r for r in rates if start < r.funding_time <= end]


def find_resolution_spot_price(
    candidate: EntryCandidate,
    spot_candles_by_time: dict[datetime, Candle],
) -> float | None:
    """Return the Binance BTC/USDT spot 1-min close at the resolution minute.

    The Polymarket Up/Down market resolves on exactly this close (spec §3.1),
    so this single value drives the hedge payout. If the minute is missing
    from our data — typically when the resolution time falls past the last
    downloaded month — we return None and the orchestrator drops the trade.
    """
    candle = spot_candles_by_time.get(candidate.resolution_time_utc)
    if candle is None:
        return None
    return candle.close


def build_trade_context(
    candidate: EntryCandidate,
    *,
    futures_candles: list[Candle],
    mark_candles: list[Candle],
    funding: list[FundingRate],
    spot_candles_by_time: dict[datetime, Candle],
) -> TradeContext | None:
    """Slice the per-trade window from pre-loaded series. Returns None if the
    resolution spot close is unavailable, which is the only fatal gap."""
    resolution_spot = find_resolution_spot_price(candidate, spot_candles_by_time)
    if resolution_spot is None:
        return None

    entry = candidate.timestamp_utc
    resolution = candidate.resolution_time_utc
    return TradeContext(
        futures_candles=_slice_candles(futures_candles, entry, resolution),
        mark_candles=_slice_candles(mark_candles, entry, resolution),
        funding=_slice_funding(funding, entry, resolution),
        resolution_spot_price=resolution_spot,
    )
