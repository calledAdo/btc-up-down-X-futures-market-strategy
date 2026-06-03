import csv
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from src.hca_backtest.excursion import adverse_excursion
from src.hca_backtest.risk_envelope import (
    RiskEnvelopeConfig,
    RiskEnvelopeError,
    derive_risk_envelope,
)
from src.hca_backtest.scanner import EntryCandidate
from src.hca_backtest.sizing import (
    GeometryError,
    SizingConfig,
    StopInsideLiquidationError,
    size_trade,
)

DAILY_MARKET_HOURS = 24.0


@dataclass(frozen=True)
class EntryTimingConfig:
    min_stretch: float = 1.0
    hedge_price_cap: float = 0.95
    selection_mode: str = "first"  # "first" frontier crossing, or "best" objective
    budget: float = 1000.0
    excursion_quantile: float = 0.95
    excursion_n_paths: int = 2000
    excursion_steps_per_hour: int = 12
    risk_envelope_config: RiskEnvelopeConfig = RiskEnvelopeConfig()
    sizing_config: SizingConfig = SizingConfig()

    def __post_init__(self):
        if self.min_stretch < 0:
            raise ValueError("min_stretch must be non-negative")
        if not 0.0 < self.hedge_price_cap <= 1.0:
            raise ValueError("hedge_price_cap must be in (0, 1]")
        if self.selection_mode not in {"first", "best"}:
            raise ValueError("selection_mode must be 'first' or 'best'")
        if self.budget <= 0:
            raise ValueError("budget must be positive")
        if not 0.0 < self.excursion_quantile < 1.0:
            raise ValueError("excursion_quantile must be in (0, 1)")


@dataclass(frozen=True)
class SelectedEntry:
    market_id: str
    market_slug: str
    timestamp_utc: object
    resolution_time_utc: object
    intended_direction: str
    polymarket_side: str
    futures_entry_price: float
    spot_price: float
    reference_price: float
    sigma_final: float
    hedge_market_price: float
    time_remaining_hours: float
    source1_edge: float
    sig_a: float
    sig_b: float
    sig_c: float
    sig_d: float
    source2_score: float
    e_max: float
    leverage: float
    stop_distance_fraction: float
    liquidation_distance_fraction: float
    futures_notional: float
    futures_margin: float
    expected_value: float

    @property
    def candidate(self) -> EntryCandidate:
        return EntryCandidate(
            market_id=self.market_id,
            market_slug=self.market_slug,
            timestamp_utc=self.timestamp_utc,
            resolution_time_utc=self.resolution_time_utc,
            intended_direction=self.intended_direction,
            polymarket_side=self.polymarket_side,
            futures_entry_price=self.futures_entry_price,
            spot_price=self.spot_price,
            reference_price=self.reference_price,
            sigma_final=self.sigma_final,
            hedge_market_price=self.hedge_market_price,
            time_remaining_hours=self.time_remaining_hours,
            source1_edge=self.source1_edge,
            sig_a=self.sig_a,
            sig_b=self.sig_b,
            sig_c=self.sig_c,
            sig_d=self.sig_d,
            source2_score=self.source2_score,
        )


def candidate_displacement_pct(candidate: EntryCandidate) -> float:
    return (candidate.spot_price - candidate.reference_price) / candidate.reference_price


def candidate_elapsed_hours(candidate: EntryCandidate) -> float:
    return max(0.0, DAILY_MARKET_HOURS - candidate.time_remaining_hours)


def candidate_stretch(candidate: EntryCandidate) -> float:
    elapsed = candidate_elapsed_hours(candidate)
    if elapsed <= 0 or candidate.sigma_final <= 0:
        return math.inf if abs(candidate_displacement_pct(candidate)) > 0 else 0.0
    expected_move = candidate.sigma_final * math.sqrt(elapsed / 8760.0)
    if expected_move <= 0:
        return 0.0
    return abs(candidate_displacement_pct(candidate)) / expected_move


def timing_objective(candidate: EntryCandidate) -> float:
    return max(0.0, candidate.source2_score) * max(0.0, candidate.source1_edge)


def _passes_timing(candidate: EntryCandidate, config: EntryTimingConfig) -> bool:
    if candidate.hedge_market_price > config.hedge_price_cap:
        return False
    return candidate_stretch(candidate) >= config.min_stretch


def _seed_for(candidate: EntryCandidate) -> int:
    raw = hash((candidate.market_id, int(candidate.timestamp_utc.timestamp())))
    return raw & 0x7FFFFFFF


def _reversion_payoff(candidate: EntryCandidate, futures_notional: float) -> float:
    if candidate.intended_direction == "long":
        return max(0.0, (candidate.reference_price - candidate.futures_entry_price) / candidate.futures_entry_price) * futures_notional
    if candidate.intended_direction == "short":
        return max(0.0, (candidate.futures_entry_price - candidate.reference_price) / candidate.futures_entry_price) * futures_notional
    raise ValueError("intended_direction must be 'long' or 'short'")


def _build_selected_entry(candidate: EntryCandidate, config: EntryTimingConfig) -> SelectedEntry | None:
    ex_result = adverse_excursion(
        sigma_annual=candidate.sigma_final,
        T_hours=candidate.time_remaining_hours,
        side=candidate.intended_direction,
        quantile=config.excursion_quantile,
        n_paths=config.excursion_n_paths,
        steps_per_hour=config.excursion_steps_per_hour,
        seed=_seed_for(candidate),
    )
    try:
        envelope = derive_risk_envelope(ex_result.e_max, config.risk_envelope_config)
        plan = size_trade(
            budget=config.budget,
            intended_direction=candidate.intended_direction,
            futures_reference_price=candidate.futures_entry_price,
            reference_price=candidate.reference_price,
            hedge_market_price=candidate.hedge_market_price,
            danger=candidate.source2_score,
            leverage=envelope.leverage,
            stop_distance_fraction=envelope.stop_distance_fraction,
            config=config.sizing_config,
        )
    except (RiskEnvelopeError, GeometryError, StopInsideLiquidationError, ValueError):
        return None

    futures_ev = max(0.0, candidate.source2_score) * _reversion_payoff(
        candidate, plan.futures_notional
    )
    hedge_edge_ev = max(0.0, candidate.source1_edge) * plan.hedge_shares
    expected_value = futures_ev + hedge_edge_ev
    if expected_value <= 0:
        return None

    return SelectedEntry(
        **asdict(candidate),
        e_max=ex_result.e_max,
        leverage=envelope.leverage,
        stop_distance_fraction=envelope.stop_distance_fraction,
        liquidation_distance_fraction=envelope.liquidation_distance_fraction,
        futures_notional=plan.futures_notional,
        futures_margin=plan.futures_margin,
        expected_value=expected_value,
    )


def select_entries(
    candidates: list[EntryCandidate],
    config: EntryTimingConfig = EntryTimingConfig(),
) -> list[SelectedEntry]:
    """Select one timed entry per market from broad scanner candidates.

    This approximates the optimal-stopping boundary as a first qualifying
    frontier crossing by default. It intentionally has no maximum-stretch
    cutoff; late/extreme candidates are left for the sizing/risk model to
    reject if their hedge price or risk envelope makes them uneconomic.
    """
    grouped: dict[str, list[EntryCandidate]] = {}
    for candidate in candidates:
        grouped.setdefault(candidate.market_id, []).append(candidate)

    selected: list[SelectedEntry] = []
    for market_id in sorted(grouped):
        valid: list[SelectedEntry] = []
        for candidate in sorted(grouped[market_id], key=lambda c: c.timestamp_utc):
            if not _passes_timing(candidate, config):
                continue
            selected_entry = _build_selected_entry(candidate, config)
            if selected_entry is not None:
                valid.append(selected_entry)
        if not valid:
            continue
        if config.selection_mode == "first":
            selected.append(valid[0])
        else:
            selected.append(max(valid, key=lambda entry: timing_objective(entry.candidate)))
    return sorted(selected, key=lambda c: c.timestamp_utc)


def write_selected_entries_csv(path: str | Path, entries: list[SelectedEntry]) -> None:
    fieldnames = list(asdict(entries[0]).keys()) if entries else list(SelectedEntry.__dataclass_fields__)
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for entry in entries:
            writer.writerow(asdict(entry))
