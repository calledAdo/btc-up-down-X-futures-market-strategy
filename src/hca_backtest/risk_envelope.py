from dataclasses import dataclass
from math import floor


class RiskEnvelopeError(ValueError):
    """Raised when no safe leverage/stop geometry exists for the projected E_max."""


@dataclass(frozen=True)
class RiskEnvelopeConfig:
    max_leverage: float = 20.0
    min_leverage: float = 2.0
    liq_buffer: float = 1.2
    stop_buffer: float = 1.1
    maintenance_margin_rate: float = 0.004

    def __post_init__(self):
        if self.max_leverage < self.min_leverage:
            raise ValueError("max_leverage must be >= min_leverage")
        if self.min_leverage <= 1.0:
            raise ValueError("min_leverage must be > 1")
        if self.stop_buffer <= 1.0:
            raise ValueError("stop_buffer must be > 1")
        if self.liq_buffer <= self.stop_buffer:
            raise ValueError("liq_buffer must be > stop_buffer")
        if self.maintenance_margin_rate < 0:
            raise ValueError("maintenance_margin_rate must be non-negative")


@dataclass(frozen=True)
class RiskEnvelope:
    e_max: float
    leverage: float
    stop_distance_fraction: float
    liquidation_distance_fraction: float
    liq_buffer: float
    stop_buffer: float


def derive_risk_envelope(e_max: float, config: RiskEnvelopeConfig = RiskEnvelopeConfig()) -> RiskEnvelope:
    """Derive leverage and stop so E_max < stop < liquidation.

    Leverage is the highest integer leverage, capped by ``max_leverage``, whose
    approximate liquidation distance remains outside the buffered adverse
    excursion. The stop is placed just beyond E_max via ``stop_buffer``.
    """
    if e_max < 0:
        raise ValueError("e_max must be non-negative")

    stop_distance = config.stop_buffer * e_max
    minimum_liq_distance = config.liq_buffer * e_max
    denominator = minimum_liq_distance + config.maintenance_margin_rate
    if denominator <= 0:
        raw_leverage = config.max_leverage
    else:
        raw_leverage = floor(1.0 / denominator)
    leverage = min(float(raw_leverage), config.max_leverage)
    if leverage < config.min_leverage:
        raise RiskEnvelopeError(
            f"no leverage >= {config.min_leverage} keeps liquidation outside E_max={e_max:.4f}"
        )

    liquidation_distance = 1.0 / leverage - config.maintenance_margin_rate
    if stop_distance >= liquidation_distance:
        raise RiskEnvelopeError(
            f"derived stop {stop_distance:.4f} is not inside liquidation "
            f"distance {liquidation_distance:.4f}"
        )

    return RiskEnvelope(
        e_max=e_max,
        leverage=leverage,
        stop_distance_fraction=stop_distance,
        liquidation_distance_fraction=liquidation_distance,
        liq_buffer=config.liq_buffer,
        stop_buffer=config.stop_buffer,
    )
