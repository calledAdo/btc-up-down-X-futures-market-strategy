#!/usr/bin/env python3
"""Path-check hedge-funded entries against target-to-strike and liquidation."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest.hedge_path import (
    OUTCOME_LIQUIDATION,
    OUTCOME_NO_TARGET,
    OUTCOME_TARGET,
    PathBar,
    replay_to_strike,
)
from src.hca_backtest.hedge_funded import evaluate_hedge_funded_entry


@dataclass(frozen=True)
class BucketPathStats:
    accepted_entries: int
    target_hits: int
    liquidations: int
    no_targets: int
    median_bars_to_target: float


@dataclass(frozen=True)
class PathCheckSummary:
    counts: dict[tuple[float, float, float], BucketPathStats]


@dataclass(frozen=True)
class CandidatePathResult:
    hedge_price: float
    required_leverage: float
    source_path: Path
    reason_by_markup: dict[float, str]
    bars_to_target_by_markup: dict[float, int]


def load_market_rows(root: Path) -> list[tuple[Path, list[dict[str, str]]]]:
    markets = []
    for path in sorted(root.glob("*/*.csv")):
        with path.open(newline="", encoding="utf-8") as handle:
            markets.append((path, list(csv.DictReader(handle))))
    return markets


def _float(row: dict[str, str], key: str) -> float:
    return float(row[key])


def _bar_from_row(index: int, row: dict[str, str]) -> PathBar:
    return PathBar(
        index=index,
        futures_high=_float(row, "futures_high"),
        futures_low=_float(row, "futures_low"),
        mark_high=_float(row, "mark_high"),
        mark_low=_float(row, "mark_low"),
    )


def _strike_from_row(row: dict[str, str]) -> float:
    displacement = _float(row, "displacement_pct")
    denominator = 1.0 + displacement
    if denominator <= 0:
        raise ValueError("1 + displacement_pct must be positive")
    return _float(row, "spot_close") / denominator


def _median(values: list[int]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _bucket_stats(reasons: list[str], bars_to_target: list[int]) -> BucketPathStats:
    return BucketPathStats(
        accepted_entries=len(reasons),
        target_hits=sum(1 for reason in reasons if reason == OUTCOME_TARGET),
        liquidations=sum(1 for reason in reasons if reason == OUTCOME_LIQUIDATION),
        no_targets=sum(1 for reason in reasons if reason == OUTCOME_NO_TARGET),
        median_bars_to_target=_median(bars_to_target),
    )


def path_check_entries(
    markets: Iterable[tuple[Path, list[dict[str, str]]]],
    *,
    hedge_price_caps: list[float],
    leverage_caps: list[float],
    safety_markups: list[float],
) -> PathCheckSummary:
    candidate_results: list[CandidatePathResult] = []
    max_cap = max(leverage_caps)
    max_markup = max(safety_markups)
    min_hedge_cap = max(hedge_price_caps)
    counts: dict[tuple[float, float, float], BucketPathStats] = {}
    market_list = list(markets)

    for path, rows in market_list:
        bars_by_index = []
        for index, row in enumerate(rows):
            try:
                bars_by_index.append(_bar_from_row(index, row))
            except (KeyError, ValueError):
                bars_by_index.append(None)

        for index, row in enumerate(rows):
            try:
                hedge_price = _float(row, "insurance_market_price")
                if hedge_price > min_hedge_cap:
                    continue
                strike = _strike_from_row(row)
                base_eval = evaluate_hedge_funded_entry(
                    hedge_price=hedge_price,
                    entry_price=_float(row, "futures_close"),
                    strike_price=strike,
                    intended_direction=row["intended_direction"],
                    safety_markup=1.0,
                    leverage_cap=max_cap,
                )
            except (KeyError, ValueError, ZeroDivisionError):
                continue
            if not base_eval.geometry_valid:
                continue
            if base_eval.required_leverage * max_markup > max_cap:
                continue

            suffix_bars = [bar for bar in bars_by_index[index:] if bar is not None]
            reason_by_markup = {}
            bars_to_target_by_markup = {}
            for markup in safety_markups:
                leverage = base_eval.required_leverage * markup
                outcome = replay_to_strike(
                    direction=base_eval.intended_direction,
                    entry_price=base_eval.entry_price,
                    strike_price=base_eval.strike_price,
                    leverage=leverage,
                    bars=suffix_bars,
                )
                reason_by_markup[markup] = outcome.reason
                if outcome.reason == OUTCOME_TARGET:
                    bars_to_target_by_markup[markup] = outcome.bars_held

            candidate_results.append(
                CandidatePathResult(
                    hedge_price=hedge_price,
                    required_leverage=base_eval.required_leverage,
                    source_path=path,
                    reason_by_markup=reason_by_markup,
                    bars_to_target_by_markup=bars_to_target_by_markup,
                )
            )

    for hedge_cap in hedge_price_caps:
        for leverage_cap in leverage_caps:
            for markup in safety_markups:
                reasons: list[str] = []
                bars_to_target: list[int] = []
                for candidate in candidate_results:
                    if candidate.hedge_price > hedge_cap:
                        continue
                    if candidate.required_leverage * markup > leverage_cap:
                        continue
                    reason = candidate.reason_by_markup[markup]
                    reasons.append(reason)
                    if reason == OUTCOME_TARGET:
                        bars_to_target.append(candidate.bars_to_target_by_markup[markup])
                counts[(hedge_cap, leverage_cap, markup)] = _bucket_stats(reasons, bars_to_target)

    return PathCheckSummary(counts=counts)


def _pct(numer: int, denom: int) -> float:
    return 0.0 if denom == 0 else 100.0 * numer / denom


def format_path_summary(
    summary: PathCheckSummary,
    *,
    hedge_price_caps: list[float],
    leverage_caps: list[float],
    safety_markups: list[float],
) -> str:
    lines = ["path-check counts:"]
    for hedge_cap in hedge_price_caps:
        for markup in safety_markups:
            lines.append(f"  hedge<={hedge_cap:.2f} markup={markup:.2f}")
            for leverage_cap in leverage_caps:
                stats = summary.counts[(hedge_cap, leverage_cap, markup)]
                denom = stats.accepted_entries
                lines.append(
                    f"    cap={leverage_cap:>6.1f}x "
                    f"entries={denom:>6} "
                    f"target={stats.target_hits:>6} ({_pct(stats.target_hits, denom):>5.1f}%) "
                    f"liq={stats.liquidations:>6} ({_pct(stats.liquidations, denom):>5.1f}%) "
                    f"no_target={stats.no_targets:>6} ({_pct(stats.no_targets, denom):>5.1f}%) "
                    f"med_bars_to_target={stats.median_bars_to_target:.1f}"
                )
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--hedge-price-caps", type=float, nargs="+", default=[0.65, 0.7, 0.8])
    parser.add_argument("--leverage-caps", type=float, nargs="+", default=[100, 150, 200])
    parser.add_argument("--safety-markups", type=float, nargs="+", default=[1.0, 1.15, 1.25])
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    summary = path_check_entries(
        load_market_rows(args.root),
        hedge_price_caps=args.hedge_price_caps,
        leverage_caps=args.leverage_caps,
        safety_markups=args.safety_markups,
    )
    print(
        format_path_summary(
            summary,
            hedge_price_caps=args.hedge_price_caps,
            leverage_caps=args.leverage_caps,
            safety_markups=args.safety_markups,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
