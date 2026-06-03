"""Path diagnostics for hedge-funded entries."""

from dataclasses import dataclass


OUTCOME_TARGET = "target"
OUTCOME_LIQUIDATION = "liquidation"
OUTCOME_NO_TARGET = "no_target"


@dataclass(frozen=True)
class PathBar:
    index: int
    futures_high: float
    futures_low: float
    mark_high: float
    mark_low: float


@dataclass(frozen=True)
class PathOutcome:
    reason: str
    bars_held: int
    exit_index: int | None
    liquidation_price: float


def liquidation_distance(*, leverage: float, maintenance_margin_rate: float = 0.004) -> float:
    if leverage <= 0:
        raise ValueError("leverage must be positive")
    if maintenance_margin_rate < 0:
        raise ValueError("maintenance_margin_rate must be non-negative")
    return max(0.0, 1.0 / leverage - maintenance_margin_rate)


def _liquidation_price(
    *,
    direction: str,
    entry_price: float,
    leverage: float,
    maintenance_margin_rate: float,
) -> float:
    distance = liquidation_distance(
        leverage=leverage,
        maintenance_margin_rate=maintenance_margin_rate,
    )
    if direction == "short":
        return entry_price * (1.0 + distance)
    if direction == "long":
        return entry_price * (1.0 - distance)
    raise ValueError("direction must be 'long' or 'short'")


def replay_to_strike(
    *,
    direction: str,
    entry_price: float,
    strike_price: float,
    leverage: float,
    bars: list[PathBar],
    maintenance_margin_rate: float = 0.004,
) -> PathOutcome:
    if entry_price <= 0:
        raise ValueError("entry_price must be positive")
    if strike_price <= 0:
        raise ValueError("strike_price must be positive")

    liq_price = _liquidation_price(
        direction=direction,
        entry_price=entry_price,
        leverage=leverage,
        maintenance_margin_rate=maintenance_margin_rate,
    )

    for held, bar in enumerate(bars, start=1):
        if direction == "short":
            if bar.mark_high >= liq_price:
                return PathOutcome(OUTCOME_LIQUIDATION, held, bar.index, liq_price)
            if bar.futures_low <= strike_price:
                return PathOutcome(OUTCOME_TARGET, held, bar.index, liq_price)
        elif direction == "long":
            if bar.mark_low <= liq_price:
                return PathOutcome(OUTCOME_LIQUIDATION, held, bar.index, liq_price)
            if bar.futures_high >= strike_price:
                return PathOutcome(OUTCOME_TARGET, held, bar.index, liq_price)
        else:
            raise ValueError("direction must be 'long' or 'short'")

    return PathOutcome(OUTCOME_NO_TARGET, len(bars), None, liq_price)
