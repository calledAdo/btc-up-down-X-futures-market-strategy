"""Hedge-funded futures entry math.

This module models the research variant where the hedge's potential profit is
the futures margin. The futures leg must be able to reverse from entry back to
the Polymarket strike and cover the hedge cost.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class HedgeFundedEntry:
    hedge_price: float
    entry_price: float
    strike_price: float
    intended_direction: str
    distance_to_strike: float
    required_leverage: float
    actual_leverage: float
    leverage_cap: float
    safety_markup: float
    cover_ratio_at_required: float
    cover_ratio_at_actual: float
    geometry_valid: bool
    accepted_by_cap: bool


def _validate_hedge_price(hedge_price: float) -> None:
    if not 0.0 < hedge_price < 1.0:
        raise ValueError("hedge_price must be in (0, 1)")


def distance_to_strike(*, entry_price: float, strike_price: float) -> float:
    if entry_price <= 0:
        raise ValueError("entry_price must be positive")
    if strike_price <= 0:
        raise ValueError("strike_price must be positive")
    distance = abs(entry_price - strike_price) / entry_price
    if distance <= 0:
        raise ValueError("entry_price and strike_price must differ")
    return distance


def required_leverage_to_cover_hedge(
    *,
    hedge_price: float,
    distance_to_strike: float,
) -> float:
    _validate_hedge_price(hedge_price)
    if distance_to_strike <= 0:
        raise ValueError("distance_to_strike must be positive")
    return hedge_price / ((1.0 - hedge_price) * distance_to_strike)


def cover_ratio(
    *,
    hedge_price: float,
    distance_to_strike: float,
    leverage: float,
) -> float:
    _validate_hedge_price(hedge_price)
    if distance_to_strike <= 0:
        raise ValueError("distance_to_strike must be positive")
    if leverage <= 0:
        raise ValueError("leverage must be positive")
    return leverage * distance_to_strike * (1.0 - hedge_price) / hedge_price


def geometry_is_valid(
    *,
    intended_direction: str,
    entry_price: float,
    strike_price: float,
) -> bool:
    if intended_direction == "short":
        return entry_price > strike_price
    if intended_direction == "long":
        return entry_price < strike_price
    raise ValueError("intended_direction must be 'long' or 'short'")


def evaluate_hedge_funded_entry(
    *,
    hedge_price: float,
    entry_price: float,
    strike_price: float,
    intended_direction: str,
    safety_markup: float,
    leverage_cap: float,
) -> HedgeFundedEntry:
    if safety_markup <= 0:
        raise ValueError("safety_markup must be positive")
    if leverage_cap <= 0:
        raise ValueError("leverage_cap must be positive")

    distance = distance_to_strike(entry_price=entry_price, strike_price=strike_price)
    required = required_leverage_to_cover_hedge(
        hedge_price=hedge_price,
        distance_to_strike=distance,
    )
    actual = required * safety_markup
    valid_geometry = geometry_is_valid(
        intended_direction=intended_direction,
        entry_price=entry_price,
        strike_price=strike_price,
    )

    return HedgeFundedEntry(
        hedge_price=hedge_price,
        entry_price=entry_price,
        strike_price=strike_price,
        intended_direction=intended_direction,
        distance_to_strike=distance,
        required_leverage=required,
        actual_leverage=actual,
        leverage_cap=leverage_cap,
        safety_markup=safety_markup,
        cover_ratio_at_required=cover_ratio(
            hedge_price=hedge_price,
            distance_to_strike=distance,
            leverage=required,
        ),
        cover_ratio_at_actual=cover_ratio(
            hedge_price=hedge_price,
            distance_to_strike=distance,
            leverage=actual,
        ),
        geometry_valid=valid_geometry,
        accepted_by_cap=valid_geometry and actual <= leverage_cap,
    )
