"""Per-split survival/P&L reporter for BacktestRows.

Survival metrics come first (spec §13: stop-out/liquidation rate is the
headline). Holdout numbers are gated by the lockbox — by default the holdout
column shows only candidate count, never accepted-trade aggregates. Pass
``holdout_unlocked=True`` to reveal them; do so only after calling
``lockbox.open_holdout_once`` for the run.
"""

from collections import Counter
from dataclasses import dataclass
from statistics import mean, median

from src.hca_backtest.backtest import BacktestRow, VERDICT_ACCEPTED
from src.hca_backtest.lockbox import SplitWindows
from src.hca_backtest.simulator import (
    EXIT_LIQUIDATION,
    EXIT_RESOLUTION,
    EXIT_STOP_LOSS,
)


@dataclass(frozen=True)
class BucketStats:
    label: str
    candidates: int
    accepted: int
    rejects_by_reason: dict[str, int]
    exits_by_reason: dict[str, int]
    stop_out_rate: float
    liquidation_rate: float
    resolution_rate: float
    win_rate: float
    mean_net_pnl: float
    median_net_pnl: float
    mean_mae: float
    mean_min_dist_to_liq: float
    locked: bool = False


def _safe(values, fn, default: float = 0.0) -> float:
    return fn(values) if values else default


def _stats_for(label: str, rows: list[BacktestRow]) -> BucketStats:
    if not rows:
        return BucketStats(
            label=label, candidates=0, accepted=0, rejects_by_reason={},
            exits_by_reason={}, stop_out_rate=0.0, liquidation_rate=0.0,
            resolution_rate=0.0, win_rate=0.0, mean_net_pnl=0.0,
            median_net_pnl=0.0, mean_mae=0.0, mean_min_dist_to_liq=0.0,
        )

    rejects = Counter(r.verdict for r in rows if r.verdict != VERDICT_ACCEPTED)
    accepted = [r for r in rows if r.verdict == VERDICT_ACCEPTED and r.result is not None]
    n_acc = len(accepted)
    exits = Counter(r.result.exit_reason for r in accepted)
    pnls = [r.result.net_pnl for r in accepted]
    maes = [r.result.mae_fraction for r in accepted]
    dists = [r.result.min_distance_to_liquidation for r in accepted]

    return BucketStats(
        label=label,
        candidates=len(rows),
        accepted=n_acc,
        rejects_by_reason=dict(rejects),
        exits_by_reason=dict(exits),
        stop_out_rate=(exits.get(EXIT_STOP_LOSS, 0) / n_acc) if n_acc else 0.0,
        liquidation_rate=(exits.get(EXIT_LIQUIDATION, 0) / n_acc) if n_acc else 0.0,
        resolution_rate=(exits.get(EXIT_RESOLUTION, 0) / n_acc) if n_acc else 0.0,
        win_rate=(sum(1 for p in pnls if p > 0) / len(pnls)) if pnls else 0.0,
        mean_net_pnl=_safe(pnls, mean),
        median_net_pnl=_safe(pnls, median),
        mean_mae=_safe(maes, mean),
        mean_min_dist_to_liq=_safe(dists, mean),
    )


def bucket_results(
    rows: list[BacktestRow],
    split: SplitWindows,
    *,
    holdout_unlocked: bool = False,
) -> dict[str, BucketStats]:
    by_label: dict[str, list[BacktestRow]] = {
        "research": [], "validation": [], "holdout": [],
    }
    for row in rows:
        day = row.candidate.timestamp_utc.date()
        try:
            label = split.label(day)
        except ValueError:
            continue
        by_label[label].append(row)

    out: dict[str, BucketStats] = {}
    for label in ("research", "validation"):
        out[label] = _stats_for(label, by_label[label])

    if holdout_unlocked:
        out["holdout"] = _stats_for("holdout", by_label["holdout"])
    else:
        n = len(by_label["holdout"])
        out["holdout"] = BucketStats(
            label="holdout", candidates=n, accepted=0,
            rejects_by_reason={"locked": n} if n else {},
            exits_by_reason={}, stop_out_rate=0.0, liquidation_rate=0.0,
            resolution_rate=0.0, win_rate=0.0, mean_net_pnl=0.0,
            median_net_pnl=0.0, mean_mae=0.0, mean_min_dist_to_liq=0.0,
            locked=True,
        )
    return out


def format_report(buckets: dict[str, BucketStats]) -> str:
    header = (
        f"{'label':<11} {'cands':>6} {'sim':>5}  "
        f"{'stop%':>6} {'liq%':>6} {'res%':>6}  "
        f"{'win%':>5}  {'mean_pnl':>10} {'med_pnl':>9}  "
        f"{'MAE%':>6} {'minLiq%':>8}"
    )
    rule = "-" * len(header)
    lines = [header, rule]
    for label in ("research", "validation", "holdout"):
        s = buckets[label]
        if s.candidates == 0:
            lines.append(f"{label:<11} {0:>6} {'-':>5}  {'-':>6} {'-':>6} {'-':>6}  "
                         f"{'-':>5}  {'-':>10} {'-':>9}  {'-':>6} {'-':>8}")
            continue
        if s.locked:
            lines.append(f"{label:<11} {s.candidates:>6} {'LOCKED':>5}  "
                         f"{'-':>6} {'-':>6} {'-':>6}  {'-':>5}  "
                         f"{'-':>10} {'-':>9}  {'-':>6} {'-':>8}")
            continue
        lines.append(
            f"{label:<11} {s.candidates:>6} {s.accepted:>5}  "
            f"{s.stop_out_rate*100:>5.1f}% {s.liquidation_rate*100:>5.1f}% {s.resolution_rate*100:>5.1f}%  "
            f"{s.win_rate*100:>4.0f}%  {s.mean_net_pnl:>+10.2f} {s.median_net_pnl:>+9.2f}  "
            f"{s.mean_mae*100:>5.2f}% {s.mean_min_dist_to_liq*100:>7.2f}%"
        )
    return "\n".join(lines)
