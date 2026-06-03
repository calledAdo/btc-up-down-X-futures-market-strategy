"""Excursion-gate math (spec §7.1) — the sole survival veto.

The strategy's signals can be perfectly right and we can still lose: if too
much time remains to resolution, ordinary noise can dip price past the stop
before the predicted mean reversion arrives. The gate answers a single
question: given our volatility forecast and the time still on the clock, how
deep is the worst plausible adverse excursion from our entry price, and does
it fit inside our stop?

What we actually compute
------------------------
The quantity here is **entry-adverse excursion**: starting from a fixed entry
log-price L=0, the worst (max for short, min for long) value of L_t over the
remaining horizon T, expressed as a positive fraction of entry price. This is
*not* the classical Magdon-Ismail (MMAP, 2004) max drawdown, which measures
peak-to-trough decline relative to a running peak. For a fixed-entry stop-loss
trade — which is the only situation this gate is asked about — entry-adverse
excursion is the directly applicable survival quantity.

We retain the MMAP closed-form (E[entry-adverse-excursion] = sigma*sqrt(2T/pi)
for zero-drift Brownian motion) only as a validation target in the tests.

    E_max = quantile_q( EntryAdverseExcursion | sigma_final, drift, T )
    gate passes  ⇐⇒  stop_distance > E_max

Quantile, not mean: the literature is explicit that the *mean* of either MMAP
max-drawdown or entry-adverse excursion is an average, not a worst case.

Implementation: Monte Carlo on log-price Brownian motion. Pure stdlib so the
module stays seedable and dependency-free.
"""

from dataclasses import dataclass
import math
import random

HOURS_PER_YEAR = 24 * 365


@dataclass(frozen=True)
class ExcursionResult:
    e_max: float            # quantile-q adverse-excursion fraction of entry price
    mean_excursion: float   # mean over the simulated paths (for MMAP validation)
    n_paths: int
    quantile: float


def _simulate_log_extrema(
    sigma_annual: float,
    drift_annual: float,
    T_hours: float,
    n_steps: int,
    rng: random.Random,
) -> tuple[float, float]:
    """Walk one log-price path from L=0 and return (L_min, L_max)."""
    T = T_hours / HOURS_PER_YEAR
    dt = T / n_steps
    drift_term = (drift_annual - 0.5 * sigma_annual * sigma_annual) * dt
    diffusion_term = sigma_annual * math.sqrt(dt)
    L = 0.0
    L_min = 0.0
    L_max = 0.0
    for _ in range(n_steps):
        L += drift_term + diffusion_term * rng.gauss(0.0, 1.0)
        if L < L_min:
            L_min = L
        elif L > L_max:
            L_max = L
    return L_min, L_max


def adverse_excursion(
    *,
    sigma_annual: float,
    T_hours: float,
    side: str,
    quantile: float = 0.95,
    drift_annual: float = 0.0,
    n_paths: int = 4000,
    steps_per_hour: int = 12,
    seed: int = 0,
) -> ExcursionResult:
    """Monte-Carlo estimate of the adverse-excursion fraction from entry.

    Returns the quantile-q fraction of entry price that price moves against us
    at the worst point of the simulated remaining-horizon path. For a long,
    that's the largest drop; for a short, the largest rise. Both are reported
    as a non-negative fraction in [0, ~1).
    """
    if side not in {"long", "short"}:
        raise ValueError("side must be 'long' or 'short'")
    if not 0.0 < quantile < 1.0:
        raise ValueError("quantile must be in (0, 1)")
    if T_hours <= 0 or sigma_annual <= 0:
        return ExcursionResult(e_max=0.0, mean_excursion=0.0, n_paths=0, quantile=quantile)

    rng = random.Random(seed)
    n_steps = max(1, int(round(T_hours * steps_per_hour)))
    fractions: list[float] = []
    total = 0.0
    for _ in range(n_paths):
        L_min, L_max = _simulate_log_extrema(
            sigma_annual, drift_annual, T_hours, n_steps, rng
        )
        if side == "long":
            frac = max(0.0, 1.0 - math.exp(L_min))
        else:
            frac = max(0.0, math.exp(L_max) - 1.0)
        fractions.append(frac)
        total += frac

    fractions.sort()
    idx = min(n_paths - 1, int(math.ceil(quantile * n_paths)) - 1)
    idx = max(0, idx)
    return ExcursionResult(
        e_max=fractions[idx],
        mean_excursion=total / n_paths,
        n_paths=n_paths,
        quantile=quantile,
    )


def excursion_gate_passes(
    *,
    sigma_annual: float,
    T_hours: float,
    side: str,
    stop_distance_fraction: float,
    quantile: float = 0.95,
    drift_annual: float = 0.0,
    n_paths: int = 4000,
    steps_per_hour: int = 12,
    seed: int = 0,
) -> tuple[bool, ExcursionResult]:
    """Return (passes, result). Passes iff stop_distance strictly exceeds E_max."""
    if stop_distance_fraction <= 0:
        raise ValueError("stop_distance_fraction must be positive")
    result = adverse_excursion(
        sigma_annual=sigma_annual,
        T_hours=T_hours,
        side=side,
        quantile=quantile,
        drift_annual=drift_annual,
        n_paths=n_paths,
        steps_per_hour=steps_per_hour,
        seed=seed,
    )
    return stop_distance_fraction > result.e_max, result
