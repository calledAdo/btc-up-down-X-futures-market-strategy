import math


# Standard normal cumulative distribution function. We use math.erf so the MVP
# has no SciPy dependency, while still computing the N(d2) digital option price.
def normal_cdf(value: float) -> float:
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


# Risk-neutral fair probability that BTC finishes above the Polymarket opening
# reference price. This is the baseline model for comparing Polymarket's price
# to the derivatives-implied fair value.
def binary_fair_probability(
    forward: float, strike: float, sigma: float, years_to_expiry: float
) -> float:
    # Prices must be positive because the d2 formula uses log(forward / strike).
    if forward <= 0 or strike <= 0:
        raise ValueError("forward and strike must be positive")

    # Degenerate cases are handled explicitly so the function is stable near
    # expiry or before volatility has enough observations.
    if sigma <= 0 or years_to_expiry <= 0:
        return 1.0 if forward > strike else 0.5 if forward == strike else 0.0

    # Black-Scholes digital option probability term. For the Down probability,
    # downstream code should use 1 - binary_fair_probability(...).
    d2 = (math.log(forward / strike) - 0.5 * sigma * sigma * years_to_expiry) / (
        sigma * math.sqrt(years_to_expiry)
    )
    return normal_cdf(d2)


# Futures basis in basis points. Positive means the perpetual/futures price is
# above spot; negative means it is below spot.
def compute_basis_bps(futures_price: float, spot_price: float) -> float:
    if spot_price == 0:
        raise ValueError("spot_price must be non-zero")
    return ((futures_price - spot_price) / spot_price) * 10_000
