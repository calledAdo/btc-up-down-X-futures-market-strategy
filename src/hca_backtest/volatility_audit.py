import bisect
import csv
import math
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path
from statistics import median

from src.hca_backtest.models import Candle, JoinedSnapshot


@dataclass(frozen=True)
class VolatilityAuditRow:
    market_id: str
    market_slug: str
    open_time_utc: datetime
    close_time_utc: datetime
    k_spot: float
    resolution_price_spot: float
    sigma_final: float
    sigma_min: float
    sigma_max: float
    horizon_hours: float
    model_1sigma_terminal_pct: float
    model_95_terminal_pct: float
    model_99_terminal_pct: float
    model_expected_max_abs_displacement_pct: float
    model_95_max_abs_displacement_pct: float
    model_99_max_abs_displacement_pct: float
    actual_close_displacement_pct: float
    actual_high_displacement_pct: float
    actual_low_displacement_pct: float
    actual_max_abs_displacement_pct: float
    actual_max_abs_to_1sigma: float
    actual_max_abs_to_95: float
    actual_max_abs_to_99: float
    actual_max_abs_to_expected_max: float
    actual_max_abs_to_95_max: float
    actual_max_abs_to_99_max: float
    model_expected_max_to_actual_max_abs: float
    model_95_max_to_actual_max_abs: float
    model_99_max_to_actual_max_abs: float


@dataclass(frozen=True)
class AIMultiplierSensitivityRow:
    ai_multiplier: float
    rows: int
    breach_expected_max: int
    breach_95_max: int
    breach_99_max: int
    coverage_expected_max: float
    coverage_95_max: float
    coverage_99_max: float
    median_actual_max_abs_displacement_pct: float
    median_model_expected_max_abs_displacement_pct: float
    median_model_95_max_abs_displacement_pct: float
    median_model_99_max_abs_displacement_pct: float
    max_actual_max_abs_to_expected_max: float
    max_actual_max_abs_to_95_max: float
    max_actual_max_abs_to_99_max: float


def _group_snapshots_by_market(snapshots: list[JoinedSnapshot]) -> list[list[JoinedSnapshot]]:
    groups: dict[str, list[JoinedSnapshot]] = {}
    for snapshot in snapshots:
        groups.setdefault(snapshot.market_id, []).append(snapshot)
    return [
        sorted(group, key=lambda row: row.timestamp_utc)
        for group in sorted(groups.values(), key=lambda rows: min(row.open_time_utc for row in rows))
    ]


def _ratio(numerator: float, denominator: float) -> float:
    if denominator <= 0:
        return math.inf
    return numerator / denominator


def build_volatility_audit(
    snapshots: list[JoinedSnapshot], spot_candles: list[Candle]
) -> list[VolatilityAuditRow]:
    """Compare σ_final terminal bands with realized daily spot displacement.

    This is a volatility-model audit only. It measures endpoint and intraday
    high/low displacement around the Polymarket daily K; it deliberately does
    not compute max-drawdown/excursion survival quantities.
    """
    sorted_spot = sorted(spot_candles, key=lambda candle: candle.open_time)
    spot_times = [candle.open_time for candle in sorted_spot]
    rows: list[VolatilityAuditRow] = []

    for market_rows in _group_snapshots_by_market(snapshots):
        first = market_rows[0]
        start = first.open_time_utc
        end = first.close_time_utc
        lo = bisect.bisect_left(spot_times, start)
        hi = bisect.bisect_left(spot_times, end)
        window = sorted_spot[lo:hi]
        if not window:
            raise ValueError(f"no spot candles for market {first.market_id} in [{start}, {end})")

        sigmas = [row.sigma_har for row in market_rows]
        sigma_final = first.sigma_har
        horizon_hours = (end - start).total_seconds() / 3600
        horizon_years = horizon_hours / 8760
        one_sigma = sigma_final * math.sqrt(horizon_years)
        model_95 = 1.645 * one_sigma
        model_99 = 2.33 * one_sigma
        expected_max_abs = math.sqrt(math.pi / 2) * one_sigma
        model_95_max_abs = 1.645 * expected_max_abs
        model_99_max_abs = 2.33 * expected_max_abs

        max_high = max(candle.high for candle in window)
        min_low = min(candle.low for candle in window)
        high_displacement = (max_high - first.k_spot) / first.k_spot
        low_displacement = (min_low - first.k_spot) / first.k_spot
        max_abs = max(abs(high_displacement), abs(low_displacement))
        close_displacement = (first.resolution_price_spot - first.k_spot) / first.k_spot

        rows.append(
            VolatilityAuditRow(
                market_id=first.market_id,
                market_slug=first.market_slug,
                open_time_utc=start,
                close_time_utc=end,
                k_spot=first.k_spot,
                resolution_price_spot=first.resolution_price_spot,
                sigma_final=sigma_final,
                sigma_min=min(sigmas),
                sigma_max=max(sigmas),
                horizon_hours=horizon_hours,
                model_1sigma_terminal_pct=one_sigma,
                model_95_terminal_pct=model_95,
                model_99_terminal_pct=model_99,
                model_expected_max_abs_displacement_pct=expected_max_abs,
                model_95_max_abs_displacement_pct=model_95_max_abs,
                model_99_max_abs_displacement_pct=model_99_max_abs,
                actual_close_displacement_pct=close_displacement,
                actual_high_displacement_pct=high_displacement,
                actual_low_displacement_pct=low_displacement,
                actual_max_abs_displacement_pct=max_abs,
                actual_max_abs_to_1sigma=_ratio(max_abs, one_sigma),
                actual_max_abs_to_95=_ratio(max_abs, model_95),
                actual_max_abs_to_99=_ratio(max_abs, model_99),
                actual_max_abs_to_expected_max=_ratio(max_abs, expected_max_abs),
                actual_max_abs_to_95_max=_ratio(max_abs, model_95_max_abs),
                actual_max_abs_to_99_max=_ratio(max_abs, model_99_max_abs),
                model_expected_max_to_actual_max_abs=_ratio(expected_max_abs, max_abs),
                model_95_max_to_actual_max_abs=_ratio(model_95_max_abs, max_abs),
                model_99_max_to_actual_max_abs=_ratio(model_99_max_abs, max_abs),
            )
        )
    return rows


def summarize_volatility_audit(rows: list[VolatilityAuditRow]) -> dict[str, int]:
    return {
        "rows": len(rows),
        "breach_1sigma": sum(
            1 for row in rows if row.actual_max_abs_displacement_pct > row.model_1sigma_terminal_pct
        ),
        "breach_95": sum(
            1 for row in rows if row.actual_max_abs_displacement_pct > row.model_95_terminal_pct
        ),
        "breach_99": sum(
            1 for row in rows if row.actual_max_abs_displacement_pct > row.model_99_terminal_pct
        ),
        "breach_expected_max": sum(
            1
            for row in rows
            if row.actual_max_abs_displacement_pct > row.model_expected_max_abs_displacement_pct
        ),
        "breach_95_max": sum(
            1 for row in rows if row.actual_max_abs_displacement_pct > row.model_95_max_abs_displacement_pct
        ),
        "breach_99_max": sum(
            1 for row in rows if row.actual_max_abs_displacement_pct > row.model_99_max_abs_displacement_pct
        ),
    }


def _coverage(rows_count: int, breaches: int) -> float:
    if rows_count == 0:
        return math.nan
    return (rows_count - breaches) / rows_count


def build_ai_multiplier_sensitivity(
    rows: list[VolatilityAuditRow], multipliers: list[float]
) -> list[AIMultiplierSensitivityRow]:
    """Stress the audit bands under hypothetical AI σ multipliers.

    This does not assert that the AI gate knew those regimes historically. It
    simply shows how many realized max-day moves would remain uncovered if the
    model bands had been inflated by each multiplier.
    """
    sensitivity: list[AIMultiplierSensitivityRow] = []
    actuals = [row.actual_max_abs_displacement_pct for row in rows]
    rows_count = len(rows)

    for multiplier in multipliers:
        if multiplier <= 0:
            raise ValueError("AI multipliers must be positive")

        expected_bands = [
            row.model_expected_max_abs_displacement_pct * multiplier for row in rows
        ]
        bands_95 = [row.model_95_max_abs_displacement_pct * multiplier for row in rows]
        bands_99 = [row.model_99_max_abs_displacement_pct * multiplier for row in rows]

        breach_expected = sum(1 for actual, band in zip(actuals, expected_bands) if actual > band)
        breach_95 = sum(1 for actual, band in zip(actuals, bands_95) if actual > band)
        breach_99 = sum(1 for actual, band in zip(actuals, bands_99) if actual > band)

        sensitivity.append(
            AIMultiplierSensitivityRow(
                ai_multiplier=multiplier,
                rows=rows_count,
                breach_expected_max=breach_expected,
                breach_95_max=breach_95,
                breach_99_max=breach_99,
                coverage_expected_max=_coverage(rows_count, breach_expected),
                coverage_95_max=_coverage(rows_count, breach_95),
                coverage_99_max=_coverage(rows_count, breach_99),
                median_actual_max_abs_displacement_pct=median(actuals) if actuals else math.nan,
                median_model_expected_max_abs_displacement_pct=(
                    median(expected_bands) if expected_bands else math.nan
                ),
                median_model_95_max_abs_displacement_pct=median(bands_95) if bands_95 else math.nan,
                median_model_99_max_abs_displacement_pct=median(bands_99) if bands_99 else math.nan,
                max_actual_max_abs_to_expected_max=(
                    max(_ratio(actual, band) for actual, band in zip(actuals, expected_bands))
                    if actuals
                    else math.nan
                ),
                max_actual_max_abs_to_95_max=(
                    max(_ratio(actual, band) for actual, band in zip(actuals, bands_95))
                    if actuals
                    else math.nan
                ),
                max_actual_max_abs_to_99_max=(
                    max(_ratio(actual, band) for actual, band in zip(actuals, bands_99))
                    if actuals
                    else math.nan
                ),
            )
        )
    return sensitivity


def write_volatility_audit_csv(path: str | Path, rows: list[VolatilityAuditRow]) -> None:
    fieldnames = [field.name for field in fields(VolatilityAuditRow)]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))


def write_ai_multiplier_sensitivity_csv(
    path: str | Path, rows: list[AIMultiplierSensitivityRow]
) -> None:
    fieldnames = [field.name for field in fields(AIMultiplierSensitivityRow)]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(asdict(row))
