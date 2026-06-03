"""Classify daily start-price fakeout reversals."""

from dataclasses import dataclass


REVERSAL_UP_THEN_DOWN = "up_then_down"
REVERSAL_DOWN_THEN_UP = "down_then_up"


@dataclass(frozen=True)
class MarketBar:
    index: int
    timestamp: str
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class ReversalDay:
    reversal_type: str
    final_side: str
    start_price: float
    final_close: float
    extreme_index: int
    extreme_timestamp: str
    extreme_price: float
    extreme_move_pct: float
    first_final_side_index: int
    first_final_side_timestamp: str
    settled_index: int
    settled_timestamp: str
    minutes_extreme_to_settled: int


def _final_side(final_close: float, start_price: float) -> str | None:
    if final_close > start_price:
        return "up"
    if final_close < start_price:
        return "down"
    return None


def _first_final_side_after_extreme(
    bars: list[MarketBar],
    *,
    start_price: float,
    final_side: str,
    start_index: int,
) -> MarketBar | None:
    for bar in bars:
        if bar.index <= start_index:
            continue
        if final_side == "up" and bar.close > start_price:
            return bar
        if final_side == "down" and bar.close < start_price:
            return bar
    return None


def _is_final_side_close(close: float, *, start_price: float, final_side: str) -> bool:
    if final_side == "up":
        return close > start_price
    if final_side == "down":
        return close < start_price
    raise ValueError("final_side must be 'up' or 'down'")


def _settled_bar(
    bars: list[MarketBar],
    *,
    start_price: float,
    final_side: str,
    start_index: int,
) -> MarketBar | None:
    for pos, bar in enumerate(bars):
        if bar.index < start_index:
            continue
        if not _is_final_side_close(bar.close, start_price=start_price, final_side=final_side):
            continue
        later = bars[pos + 1:]
        if all(_is_final_side_close(x.close, start_price=start_price, final_side=final_side) for x in later):
            return bar
    return None


def classify_reversal_day(
    *,
    bars: list[MarketBar],
    start_price: float,
    threshold: float,
) -> ReversalDay | None:
    if not bars:
        return None
    if start_price <= 0:
        raise ValueError("start_price must be positive")
    if threshold <= 0:
        raise ValueError("threshold must be positive")

    final_close = bars[-1].close
    side = _final_side(final_close, start_price)
    if side is None:
        return None

    if side == "down":
        extreme = max(bars, key=lambda bar: bar.high)
        extreme_move = (extreme.high - start_price) / start_price
        if extreme_move < threshold:
            return None
        reversal_type = REVERSAL_UP_THEN_DOWN
        extreme_price = extreme.high
    else:
        extreme = min(bars, key=lambda bar: bar.low)
        extreme_move = (start_price - extreme.low) / start_price
        if extreme_move < threshold:
            return None
        reversal_type = REVERSAL_DOWN_THEN_UP
        extreme_price = extreme.low

    first_final = _first_final_side_after_extreme(
        bars,
        start_price=start_price,
        final_side=side,
        start_index=extreme.index,
    )
    if first_final is None:
        return None
    settled = _settled_bar(
        bars,
        start_price=start_price,
        final_side=side,
        start_index=first_final.index,
    )
    if settled is None:
        return None

    return ReversalDay(
        reversal_type=reversal_type,
        final_side=side,
        start_price=start_price,
        final_close=final_close,
        extreme_index=extreme.index,
        extreme_timestamp=extreme.timestamp,
        extreme_price=extreme_price,
        extreme_move_pct=extreme_move,
        first_final_side_index=first_final.index,
        first_final_side_timestamp=first_final.timestamp,
        settled_index=settled.index,
        settled_timestamp=settled.timestamp,
        minutes_extreme_to_settled=settled.index - extreme.index,
    )
