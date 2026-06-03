from collections.abc import Sequence
from math import exp, tanh

from src.hca_backtest.models import Candle

SOURCE2_CONFIRM_THRESHOLD = 0.15
SOURCE2_WEIGHTS = {
    "sig_a": 0.25,
    "sig_b": 0.20,
    "sig_c": 0.15,
    "sig_d": 0.40,
}


def _clamp(value: float, lower: float, upper: float) -> float:
    return min(max(value, lower), upper)


def signal_a(rsi: float, intended_direction: str) -> float:
    if intended_direction == "long":
        return _clamp((50.0 - rsi) / 50.0, -1.0, 1.0)
    if intended_direction == "short":
        return _clamp((rsi - 50.0) / 50.0, -1.0, 1.0)
    raise ValueError("intended_direction must be 'long' or 'short'")


def signal_b(
    current_funding: float,
    trailing_funding: Sequence[float],
    intended_direction: str,
) -> float:
    if intended_direction not in {"long", "short"}:
        raise ValueError("intended_direction must be 'long' or 'short'")
    if not trailing_funding:
        return 0.0

    mean = sum(trailing_funding) / len(trailing_funding)
    variance = sum((value - mean) ** 2 for value in trailing_funding) / len(trailing_funding)
    std = variance ** 0.5
    if std == 0:
        return 0.0

    fz = (current_funding - mean) / std
    return tanh(fz / 2.0) if intended_direction == "short" else tanh(-fz / 2.0)


def signal_c(klines_window: Sequence[Candle], intended_direction: str) -> float:
    if intended_direction not in {"long", "short"}:
        raise ValueError("intended_direction must be 'long' or 'short'")

    buy_vol = 0.0
    sell_vol = 0.0
    for candle in klines_window:
        if candle.taker_buy_volume is None:
            raise ValueError("Signal C requires futures klines with taker_buy_volume")
        buy_vol += candle.taker_buy_volume
        sell_vol += candle.volume - candle.taker_buy_volume

    denom = buy_vol + sell_vol
    if denom == 0:
        return 0.0

    flow = (buy_vol - sell_vol) / denom
    return flow if intended_direction == "long" else -flow


def signal_d(
    displacement_pct: float,
    sigma_annual: float,
    elapsed_hours: float,
    *,
    k: float = 1.5,
) -> float:
    if sigma_annual <= 0 or elapsed_hours <= 0:
        return 0.0

    expected_move = sigma_annual * (elapsed_hours / 8760.0) ** 0.5
    if expected_move <= 0:
        return 0.0

    stretch = abs(displacement_pct) / expected_move
    if stretch <= 1.0:
        return 0.0
    return _clamp(1.0 - exp(-(stretch - 1.0) / k), 0.0, 1.0)


def source2_score(sig_a: float, sig_b: float, sig_c: float, sig_d: float) -> float:
    signals = {
        "sig_a": sig_a,
        "sig_b": sig_b,
        "sig_c": sig_c,
        "sig_d": sig_d,
    }
    n_confirm = sum(1 for value in signals.values() if value > SOURCE2_CONFIRM_THRESHOLD)
    if n_confirm < 2:
        return 0.0

    raw_score = sum(SOURCE2_WEIGHTS[name] * value for name, value in signals.items())
    return _clamp(raw_score, 0.0, 1.0)
