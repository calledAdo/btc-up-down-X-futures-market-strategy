"""Two-layer hedge + insured-loss futures sizing (spec §9).

Produces a frozen ``TradePlan`` that the path simulator consumes verbatim:
hedge shares (Polymarket), futures notional and margin (Binance), the stop
price, and the liquidation price. Every survival guarantee in the strategy is
anchored here — sigma-independent floor, geometry assertion, mandatory stop
strictly inside liquidation.

Key spec invariants enforced at construction:
1. Entry geometry: long ⇒ E < K, short ⇒ E > K. Without this the both-lose
   zone overlaps the most likely resolution and the trade is structurally
   wrong. We refuse, not warn.
2. The stop must sit strictly inside the liquidation price. The old "no stop
   close to resolution" exemption is deleted in v4.
3. Futures notional is sized so its stop-out loss is covered by the *floor*
   slice of the hedge payout, scaled by a frozen safety discount (PATH * FILL
   * FEE). The adaptive hedge layer is upside only — never load-bearing.
"""

from dataclasses import dataclass


class GeometryError(ValueError):
    """Raised when the entry direction conflicts with E vs K geometry."""


class StopInsideLiquidationError(ValueError):
    """Raised when the configured stop sits at or beyond the liquidation price."""


@dataclass(frozen=True)
class SizingConfig:
    # Two-layer hedge.
    alpha_floor: float = 0.35
    # PATH * FILL * FEE ≈ 0.80 * 0.95 * 0.98 ≈ 0.745 (spec §9.2). Frozen.
    safety_discount: float = 0.745
    # Frozen fill slippage (spec §10).
    poly_slippage: float = 0.005
    futures_slippage: float = 0.0003
    # Polymarket 2% winner fee — applies only when the hedge pays.
    poly_winner_fee: float = 0.02
    # Approximate Binance USD-M maintenance-margin rate for small positions.
    maintenance_margin_rate: float = 0.004


@dataclass(frozen=True)
class TradePlan:
    intended_direction: str          # "long" or "short"
    hedge_side: str                  # "down" for long, "up" for short
    futures_entry_price: float       # E, after futures slippage
    reference_price: float           # K (Polymarket opening reference)
    hedge_price_effective: float     # P * (1 + poly_slippage)

    hedge_shares: float              # total (floor + adaptive) shares bought
    floor_shares: float              # the survival-floor slice only
    alpha: float                     # fraction of budget spent on hedge

    futures_notional: float          # USD notional of the perp position
    futures_margin: float            # USD margin posted
    leverage: float
    stop_distance_fraction: float    # |stop - E| / E
    stop_price: float
    liquidation_price: float
    liquidation_distance_fraction: float

    bound_by: str                    # "HEDGE_COVERAGE" or "CASH_CAP"


def _validate_geometry(intended_direction: str, E: float, K: float) -> str:
    if intended_direction == "long":
        if E >= K:
            raise GeometryError(f"long requires E < K (got E={E}, K={K})")
        return "down"
    if intended_direction == "short":
        if E <= K:
            raise GeometryError(f"short requires E > K (got E={E}, K={K})")
        return "up"
    raise ValueError("intended_direction must be 'long' or 'short'")


def size_trade(
    *,
    budget: float,
    intended_direction: str,
    futures_reference_price: float,
    reference_price: float,
    hedge_market_price: float,
    danger: float,
    leverage: float,
    stop_distance_fraction: float,
    config: SizingConfig = SizingConfig(),
) -> TradePlan:
    """Build a frozen TradePlan from a candidate row.

    ``futures_reference_price`` is the pre-slippage perp price the scanner
    observed; we apply ``futures_slippage`` here so ``futures_entry_price``
    in the plan is the price the path simulator should treat as the fill.
    ``hedge_market_price`` is the Polymarket mid on the *insurance* side.
    """
    if budget <= 0:
        raise ValueError("budget must be positive")
    if leverage <= 1:
        raise ValueError("leverage must be > 1")
    if not 0.0 < hedge_market_price < 1.0:
        raise ValueError("hedge_market_price must be in (0, 1)")
    if stop_distance_fraction <= 0:
        raise ValueError("stop_distance_fraction must be positive")

    hedge_side = _validate_geometry(intended_direction, futures_reference_price, reference_price)

    # Mandatory: stop strictly inside the liquidation price (spec §9.3).
    liquidation_distance_fraction = 1.0 / leverage - config.maintenance_margin_rate
    if liquidation_distance_fraction <= 0:
        raise StopInsideLiquidationError(
            f"leverage {leverage} leaves no room above maintenance margin"
        )
    if stop_distance_fraction >= liquidation_distance_fraction:
        raise StopInsideLiquidationError(
            f"stop {stop_distance_fraction:.4f} must be strictly less than "
            f"liquidation distance {liquidation_distance_fraction:.4f}"
        )

    # Apply slippage to both legs.
    futures_entry_price = futures_reference_price * (
        1.0 + config.futures_slippage if intended_direction == "long"
        else 1.0 - config.futures_slippage
    )
    hedge_price_effective = hedge_market_price * (1.0 + config.poly_slippage)
    if hedge_price_effective >= 1.0:
        raise ValueError("hedge_price_effective is >= 1 after slippage; refuse")

    # Two-layer hedge (spec §9.1).
    danger_clamped = max(0.0, min(1.0, danger))
    alpha_floor = config.alpha_floor
    alpha_adaptive = danger_clamped * max(0.0, hedge_market_price - alpha_floor)
    alpha = min(alpha_floor + alpha_adaptive, hedge_market_price)

    hedge_dollars = alpha * budget
    hedge_shares = hedge_dollars / hedge_price_effective
    floor_dollars = alpha_floor * budget
    floor_shares = floor_dollars / hedge_price_effective

    # Insured-loss futures sizing (spec §9.2). Floor payout net of winner fee.
    per_share_net_payout = (1.0 - hedge_price_effective) * (1.0 - config.poly_winner_fee)
    floor_payout = floor_shares * per_share_net_payout
    max_futures_loss = floor_payout * config.safety_discount
    notional_from_coverage = max_futures_loss / stop_distance_fraction

    cash_after_hedge = budget - hedge_dollars
    if cash_after_hedge <= 0:
        raise ValueError("hedge consumed entire budget — no cash for futures margin")
    notional_from_cash = cash_after_hedge * leverage

    if notional_from_coverage <= notional_from_cash:
        futures_notional = notional_from_coverage
        bound_by = "HEDGE_COVERAGE"
    else:
        futures_notional = notional_from_cash
        bound_by = "CASH_CAP"

    futures_margin = futures_notional / leverage

    if intended_direction == "long":
        stop_price = futures_entry_price * (1.0 - stop_distance_fraction)
        liquidation_price = futures_entry_price * (1.0 - liquidation_distance_fraction)
    else:
        stop_price = futures_entry_price * (1.0 + stop_distance_fraction)
        liquidation_price = futures_entry_price * (1.0 + liquidation_distance_fraction)

    return TradePlan(
        intended_direction=intended_direction,
        hedge_side=hedge_side,
        futures_entry_price=futures_entry_price,
        reference_price=reference_price,
        hedge_price_effective=hedge_price_effective,
        hedge_shares=hedge_shares,
        floor_shares=floor_shares,
        alpha=alpha,
        futures_notional=futures_notional,
        futures_margin=futures_margin,
        leverage=leverage,
        stop_distance_fraction=stop_distance_fraction,
        stop_price=stop_price,
        liquidation_price=liquidation_price,
        liquidation_distance_fraction=liquidation_distance_fraction,
        bound_by=bound_by,
    )
