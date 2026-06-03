"""Early fakeout plus partial retrace entry detection."""

from dataclasses import dataclass


DIRECTION_SHORT = "short"
DIRECTION_LONG = "long"


@dataclass(frozen=True)
class RetraceBar:
    index: int
    timestamp: str
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class RetraceEntry:
    direction: str
    hedge_side: str
    extreme_index: int
    extreme_timestamp: str
    extreme_price: float
    entry_index: int
    entry_timestamp: str
    trigger_price: float
    minutes_extreme_to_entry: int


def _validate_common(
    *,
    start_price: float,
    fakeout_threshold: float,
    fakeout_window_minutes: int,
    retrace_fraction: float,
) -> None:
    if start_price <= 0:
        raise ValueError("start_price must be positive")
    if fakeout_threshold <= 0:
        raise ValueError("fakeout_threshold must be positive")
    if fakeout_window_minutes < 0:
        raise ValueError("fakeout_window_minutes must be non-negative")
    if not 0.0 < retrace_fraction <= 1.0:
        raise ValueError("retrace_fraction must be in (0, 1]")


def _early_bars(bars: list[RetraceBar], window: int) -> list[RetraceBar]:
    return [bar for bar in bars if bar.index <= window]


def find_retrace_entry(
    *,
    bars: list[RetraceBar],
    start_price: float,
    fakeout_threshold: float,
    fakeout_window_minutes: int,
    retrace_fraction: float,
    side: str,
) -> RetraceEntry | None:
    _validate_common(
        start_price=start_price,
        fakeout_threshold=fakeout_threshold,
        fakeout_window_minutes=fakeout_window_minutes,
        retrace_fraction=retrace_fraction,
    )
    early = _early_bars(bars, fakeout_window_minutes)
    if not early:
        return None

    if side == "up":
        candidates = [
            bar for bar in early
            if (bar.high - start_price) / start_price >= fakeout_threshold
        ]
        if not candidates:
            return None
        extreme = max(candidates, key=lambda bar: bar.high)
        trigger = extreme.high - retrace_fraction * (extreme.high - start_price)
        for bar in bars:
            if bar.index <= extreme.index:
                continue
            if bar.low <= trigger:
                return RetraceEntry(
                    direction=DIRECTION_SHORT,
                    hedge_side="up",
                    extreme_index=extreme.index,
                    extreme_timestamp=extreme.timestamp,
                    extreme_price=extreme.high,
                    entry_index=bar.index,
                    entry_timestamp=bar.timestamp,
                    trigger_price=trigger,
                    minutes_extreme_to_entry=bar.index - extreme.index,
                )
        return None

    if side == "down":
        candidates = [
            bar for bar in early
            if (start_price - bar.low) / start_price >= fakeout_threshold
        ]
        if not candidates:
            return None
        extreme = min(candidates, key=lambda bar: bar.low)
        trigger = extreme.low + retrace_fraction * (start_price - extreme.low)
        for bar in bars:
            if bar.index <= extreme.index:
                continue
            if bar.high >= trigger:
                return RetraceEntry(
                    direction=DIRECTION_LONG,
                    hedge_side="down",
                    extreme_index=extreme.index,
                    extreme_timestamp=extreme.timestamp,
                    extreme_price=extreme.low,
                    entry_index=bar.index,
                    entry_timestamp=bar.timestamp,
                    trigger_price=trigger,
                    minutes_extreme_to_entry=bar.index - extreme.index,
                )
        return None

    raise ValueError("side must be 'up' or 'down'")
