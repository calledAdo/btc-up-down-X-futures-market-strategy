"""CSV writer for BacktestRow output. Flattens the candidate + plan + result
into a single wide row so downstream analysis can consume it like a normal
trade ledger."""

import csv
from pathlib import Path

from src.hca_backtest.backtest import BacktestRow, VERDICT_ACCEPTED


FIELDS = [
    # Candidate identity
    "market_id", "market_slug", "timestamp_utc", "resolution_time_utc",
    "intended_direction", "polymarket_side",
    "futures_entry_price", "spot_price", "reference_price", "hedge_market_price",
    "sigma_final", "time_remaining_hours", "source2_score",
    # Verdict
    "verdict", "reject_reason",
    # Plan (when sized)
    "alpha", "hedge_shares", "floor_shares",
    "futures_notional", "futures_margin", "leverage",
    "stop_distance_fraction", "stop_price",
    "liquidation_price", "liquidation_distance_fraction",
    "bound_by",
    # Excursion gate
    "e_max",
    # Result (when simulated)
    "exit_reason", "exit_time", "exit_price",
    "futures_gross_pnl", "futures_funding_cost", "futures_fees",
    "hedge_cost", "hedge_payout_gross", "hedge_winner_fee",
    "net_pnl",
    "mae_fraction", "mfe_fraction",
    "min_distance_to_liquidation", "time_underwater_minutes", "minutes_held",
]


def _row_dict(row: BacktestRow) -> dict[str, object]:
    c = row.candidate
    d: dict[str, object] = {
        "market_id": c.market_id, "market_slug": c.market_slug,
        "timestamp_utc": c.timestamp_utc.isoformat(),
        "resolution_time_utc": c.resolution_time_utc.isoformat(),
        "intended_direction": c.intended_direction,
        "polymarket_side": c.polymarket_side,
        "futures_entry_price": c.futures_entry_price,
        "spot_price": c.spot_price,
        "reference_price": c.reference_price,
        "hedge_market_price": c.hedge_market_price,
        "sigma_final": c.sigma_final,
        "time_remaining_hours": c.time_remaining_hours,
        "source2_score": c.source2_score,
        "verdict": row.verdict,
        "reject_reason": row.reject_reason or "",
        "e_max": row.e_max if row.e_max is not None else "",
    }
    if row.plan is not None:
        p = row.plan
        d.update(
            alpha=p.alpha, hedge_shares=p.hedge_shares, floor_shares=p.floor_shares,
            futures_notional=p.futures_notional, futures_margin=p.futures_margin,
            leverage=p.leverage,
            stop_distance_fraction=p.stop_distance_fraction, stop_price=p.stop_price,
            liquidation_price=p.liquidation_price,
            liquidation_distance_fraction=p.liquidation_distance_fraction,
            bound_by=p.bound_by,
        )
    if row.result is not None and row.verdict == VERDICT_ACCEPTED:
        r = row.result
        d.update(
            exit_reason=r.exit_reason, exit_time=r.exit_time.isoformat(),
            exit_price=r.exit_price,
            futures_gross_pnl=r.futures_gross_pnl,
            futures_funding_cost=r.futures_funding_cost,
            futures_fees=r.futures_fees,
            hedge_cost=r.hedge_cost,
            hedge_payout_gross=r.hedge_payout_gross,
            hedge_winner_fee=r.hedge_winner_fee,
            net_pnl=r.net_pnl,
            mae_fraction=r.mae_fraction, mfe_fraction=r.mfe_fraction,
            min_distance_to_liquidation=r.min_distance_to_liquidation,
            time_underwater_minutes=r.time_underwater_minutes,
            minutes_held=r.minutes_held,
        )
    return d


def write_backtest_rows_csv(path: str | Path, rows: list[BacktestRow]) -> None:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(_row_dict(row))
