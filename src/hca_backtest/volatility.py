import math


# Compute annualized EWMA volatility from a sequence of prices. The latest
# returns receive the largest weights, which is useful for BTC because volatility
# clusters and recent movement matters more than old movement.
def ewma_annualized_volatility(
    prices: list[float], lambda_: float = 0.94, periods_per_year: int = 365 * 24 * 6
) -> float:
    # Need at least two prices to form one return.
    if len(prices) < 2:
        return 0.0

    # Log returns are additive over time and standard in volatility estimation.
    returns = []
    for previous, current in zip(prices, prices[1:]):
        if previous <= 0 or current <= 0:
            raise ValueError("prices must be positive")
        returns.append(math.log(current / previous))

    # Apply exponentially decaying weights from newest return backward.
    variance = 0.0
    weight_sum = 0.0
    for age, value in enumerate(reversed(returns)):
        weight = (1.0 - lambda_) * (lambda_**age)
        variance += weight * value * value
        weight_sum += weight

    # Normalize by the sum of weights, then scale one-period volatility to an
    # annualized number using sqrt(periods per year).
    if weight_sum == 0:
        return 0.0
    period_vol = math.sqrt(variance / weight_sum)
    return period_vol * math.sqrt(periods_per_year)
