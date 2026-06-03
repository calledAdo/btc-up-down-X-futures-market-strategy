"""Profit target math for paying hedge cost from futures PnL."""


def _validate_hedge_price(hedge_price: float) -> None:
    if not 0.0 < hedge_price < 1.0:
        raise ValueError("hedge_price must be in (0, 1)")


def required_distance_to_cover_hedge(*, hedge_price: float, leverage: float) -> float:
    """Return entry-relative move needed for futures PnL to equal hedge cost.

    The futures margin is the hedge's net win per share, ``1 - hedge_price``.
    A move of ``distance`` at ``leverage`` earns
    ``(1 - hedge_price) * leverage * distance``. Setting that equal to the
    hedge cost gives ``hedge_price / ((1 - hedge_price) * leverage)``.
    """

    _validate_hedge_price(hedge_price)
    if leverage <= 0:
        raise ValueError("leverage must be positive")
    return hedge_price / ((1.0 - hedge_price) * leverage)


def required_cover_target_price(
    *,
    direction: str,
    entry_price: float,
    hedge_price: float,
    leverage: float,
) -> float:
    if entry_price <= 0:
        raise ValueError("entry_price must be positive")
    distance = required_distance_to_cover_hedge(
        hedge_price=hedge_price,
        leverage=leverage,
    )
    if direction == "short":
        return entry_price * (1.0 - distance)
    if direction == "long":
        return entry_price * (1.0 + distance)
    raise ValueError("direction must be 'long' or 'short'")
