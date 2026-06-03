"""Orchestrator that fuses scanner → sizing → excursion gate → simulator.

For each ``EntryCandidate`` the scanner produced, this module:

1. Asks the sizing module to build a frozen ``TradePlan``. If the entry geometry
   is inconsistent (long with E≥K, short with E≤K) or the stop sits at/beyond
   the liquidation barrier, the candidate is rejected with the corresponding
   structural verdict.
2. Runs the excursion gate against the produced ``stop_distance_fraction``. If
   the high-quantile entry-adverse excursion exceeds the stop, the candidate is
   rejected.
3. Otherwise runs the path simulator on the per-candidate context window and
   records the full ``TradeResult``.

The output is a ``BacktestRow`` per candidate that carries the verdict and,
where applicable, the plan / e_max / simulator result. Downstream the reporter
buckets these by research/validation/holdout split.
"""

from dataclasses import dataclass
from typing import Iterable

from src.hca_backtest.excursion import excursion_gate_passes
from src.hca_backtest.models import Candle, FundingRate
from src.hca_backtest.risk_envelope import (
    RiskEnvelopeConfig,
    RiskEnvelopeError,
    derive_risk_envelope,
)
from src.hca_backtest.scanner import EntryCandidate
from src.hca_backtest.simulator import SimConfig, TradeResult, simulate_trade
from src.hca_backtest.sizing import (
    GeometryError,
    SizingConfig,
    StopInsideLiquidationError,
    TradePlan,
    size_trade,
)


VERDICT_ACCEPTED = "simulated"
VERDICT_REJECT_GEOMETRY = "reject_geometry"
VERDICT_REJECT_STOP_VS_LIQ = "reject_stop_vs_liq"
VERDICT_REJECT_EXCURSION = "reject_excursion"
VERDICT_REJECT_SIZING = "reject_sizing"


@dataclass(frozen=True)
class BacktestParams:
    budget: float = 1000.0
    leverage: float = 10.0
    stop_distance_fraction: float = 0.02
    leverage_mode: str = "fixed"  # "fixed" or "derived"
    excursion_quantile: float = 0.95
    excursion_n_paths: int = 2000
    excursion_steps_per_hour: int = 12
    # "source2" uses the scanner's source2 score; "fixed:<v>" pins danger to v.
    danger_from: str = "source2"
    risk_envelope_config: RiskEnvelopeConfig = RiskEnvelopeConfig()
    sizing_config: SizingConfig = SizingConfig()
    sim_config: SimConfig = SimConfig()


@dataclass(frozen=True)
class TradeContext:
    futures_candles: list[Candle]
    mark_candles: list[Candle]
    funding: list[FundingRate]
    resolution_spot_price: float


@dataclass(frozen=True)
class BacktestRow:
    candidate: EntryCandidate
    verdict: str
    plan: TradePlan | None
    e_max: float | None
    result: TradeResult | None
    reject_reason: str | None


def _danger_for(candidate: EntryCandidate, params: BacktestParams) -> float:
    if params.danger_from == "source2":
        return max(0.0, min(1.0, candidate.source2_score))
    if params.danger_from.startswith("fixed:"):
        return max(0.0, min(1.0, float(params.danger_from.split(":", 1)[1])))
    raise ValueError(f"unsupported danger_from {params.danger_from!r}")


def _seed_for(candidate: EntryCandidate) -> int:
    raw = hash((candidate.market_id, int(candidate.timestamp_utc.timestamp())))
    return raw & 0x7FFFFFFF


def run_candidate(
    candidate: EntryCandidate,
    context: TradeContext,
    params: BacktestParams = BacktestParams(),
) -> BacktestRow:
    danger = _danger_for(candidate, params)

    ex_result = None
    leverage = params.leverage
    stop_distance_fraction = params.stop_distance_fraction
    if params.leverage_mode == "derived":
        _, ex_result = excursion_gate_passes(
            sigma_annual=candidate.sigma_final,
            T_hours=candidate.time_remaining_hours,
            side=candidate.intended_direction,
            stop_distance_fraction=1.0,
            quantile=params.excursion_quantile,
            n_paths=params.excursion_n_paths,
            steps_per_hour=params.excursion_steps_per_hour,
            seed=_seed_for(candidate),
        )
        try:
            envelope = derive_risk_envelope(ex_result.e_max, params.risk_envelope_config)
        except RiskEnvelopeError as exc:
            return BacktestRow(candidate, VERDICT_REJECT_EXCURSION, None, ex_result.e_max, None, str(exc))
        leverage = envelope.leverage
        stop_distance_fraction = envelope.stop_distance_fraction
    elif params.leverage_mode != "fixed":
        raise ValueError("leverage_mode must be 'fixed' or 'derived'")

    try:
        plan = size_trade(
            budget=params.budget,
            intended_direction=candidate.intended_direction,
            futures_reference_price=candidate.futures_entry_price,
            reference_price=candidate.reference_price,
            hedge_market_price=candidate.hedge_market_price,
            danger=danger,
            leverage=leverage,
            stop_distance_fraction=stop_distance_fraction,
            config=params.sizing_config,
        )
    except GeometryError as exc:
        return BacktestRow(candidate, VERDICT_REJECT_GEOMETRY, None, None, None, str(exc))
    except StopInsideLiquidationError as exc:
        return BacktestRow(candidate, VERDICT_REJECT_STOP_VS_LIQ, None, None, None, str(exc))
    except ValueError as exc:
        return BacktestRow(candidate, VERDICT_REJECT_SIZING, None, None, None, str(exc))

    if ex_result is None:
        passes, ex_result = excursion_gate_passes(
            sigma_annual=candidate.sigma_final,
            T_hours=candidate.time_remaining_hours,
            side=candidate.intended_direction,
            stop_distance_fraction=plan.stop_distance_fraction,
            quantile=params.excursion_quantile,
            n_paths=params.excursion_n_paths,
            steps_per_hour=params.excursion_steps_per_hour,
            seed=_seed_for(candidate),
        )
    else:
        passes = plan.stop_distance_fraction > ex_result.e_max
    if not passes:
        return BacktestRow(
            candidate,
            VERDICT_REJECT_EXCURSION,
            plan,
            ex_result.e_max,
            None,
            f"E_max={ex_result.e_max:.4f} >= stop {plan.stop_distance_fraction:.4f}",
        )

    sim_result = simulate_trade(
        plan,
        entry_time=candidate.timestamp_utc,
        resolution_time=candidate.resolution_time_utc,
        futures_candles=context.futures_candles,
        mark_candles=context.mark_candles,
        funding=context.funding,
        resolution_spot_price=context.resolution_spot_price,
        config=params.sim_config,
    )
    return BacktestRow(candidate, VERDICT_ACCEPTED, plan, ex_result.e_max, sim_result, None)


def run_candidates(
    candidates: Iterable[EntryCandidate],
    context_for: callable,
    params: BacktestParams = BacktestParams(),
) -> list[BacktestRow]:
    """Run every candidate through the gate stack.

    ``context_for(candidate) -> TradeContext`` supplies the per-candidate data
    window. Returning ``None`` from it drops the candidate silently (typical
    when the resolution price is unavailable, e.g. resolution falls outside
    our data window).
    """
    rows: list[BacktestRow] = []
    for candidate in candidates:
        context = context_for(candidate)
        if context is None:
            continue
        rows.append(run_candidate(candidate, context, params))
    return rows
