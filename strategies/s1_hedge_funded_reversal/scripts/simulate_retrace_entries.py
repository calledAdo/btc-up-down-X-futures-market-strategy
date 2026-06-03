#!/usr/bin/env python3
"""Simulate early fakeout plus retrace entries."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
import sys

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
from src.hca_backtest.retrace_entry import RetraceBar, RetraceEntry, find_retrace_entry


@dataclass(frozen=True)
class LoadedRetraceMarket:
    path: Path
    start_price: float
    retrace_bars: list[RetraceBar]
    path_bars: list[PathBar]


@dataclass(frozen=True)
class RetraceBucketStats:
    setups: int
    entered: int
    target_hits: int
    liquidations: int
    no_targets: int
    median_extreme_to_entry: float
    median_entry_to_target: float


@dataclass(frozen=True)
class RetraceSimulationSummary:
    counts: dict[tuple[float, float], RetraceBucketStats]


def _float(row: dict[str, str], key: str) -> float:
    return float(row[key])


def _start_price(row: dict[str, str]) -> float:
    denominator = 1.0 + _float(row, "displacement_pct")
    if denominator <= 0:
        raise ValueError("1 + displacement_pct must be positive")
    return _float(row, "spot_close") / denominator


def _load_one(path: Path) -> LoadedRetraceMarket:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError(f"{path} has no rows")
    start = _start_price(rows[0])
    retrace_bars = []
    path_bars = []
    for index, row in enumerate(rows):
        retrace_bars.append(
            RetraceBar(
                index=index,
                timestamp=row["timestamp_utc"],
                high=_float(row, "spot_high"),
                low=_float(row, "spot_low"),
                close=_float(row, "spot_close"),
            )
        )
        path_bars.append(
            PathBar(
                index=index,
                futures_high=_float(row, "futures_high"),
                futures_low=_float(row, "futures_low"),
                mark_high=_float(row, "mark_high"),
                mark_low=_float(row, "mark_low"),
            )
        )
    return LoadedRetraceMarket(
        path=path,
        start_price=start,
        retrace_bars=retrace_bars,
        path_bars=path_bars,
    )


def load_markets(root: Path) -> list[LoadedRetraceMarket]:
    markets = []
    for path in sorted(root.glob("*/*.csv")):
        try:
            markets.append(_load_one(path))
        except (KeyError, ValueError):
            continue
    return markets


def _median(values: list[int]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _entry_candidates(
    market: LoadedRetraceMarket,
    *,
    fakeout_threshold: float,
    fakeout_window: int,
    retrace_fraction: float,
) -> list[RetraceEntry]:
    out = []
    for side in ("up", "down"):
        entry = find_retrace_entry(
            bars=market.retrace_bars,
            start_price=market.start_price,
            fakeout_threshold=fakeout_threshold,
            fakeout_window_minutes=fakeout_window,
            retrace_fraction=retrace_fraction,
            side=side,
        )
        if entry is not None:
            out.append(entry)
    return out


def simulate_retrace_entries(
    markets: list[LoadedRetraceMarket],
    *,
    fakeout_threshold: float,
    fakeout_window: int,
    retrace_fractions: list[float],
    leverages: list[float],
) -> RetraceSimulationSummary:
    counts: dict[tuple[float, float], RetraceBucketStats] = {}
    for retrace_fraction in retrace_fractions:
        entries_by_market = [
            (market, _entry_candidates(
                market,
                fakeout_threshold=fakeout_threshold,
                fakeout_window=fakeout_window,
                retrace_fraction=retrace_fraction,
            ))
            for market in markets
        ]
        setup_count = sum(1 for _, entries in entries_by_market if entries)

        for leverage in leverages:
            reasons = []
            extreme_to_entry = []
            entry_to_target = []
            for market, entries in entries_by_market:
                for entry in entries:
                    suffix = [bar for bar in market.path_bars if bar.index >= entry.entry_index]
                    outcome = replay_to_strike(
                        direction=entry.direction,
                        entry_price=entry.trigger_price,
                        strike_price=market.start_price,
                        leverage=leverage,
                        bars=suffix,
                    )
                    reasons.append(outcome.reason)
                    extreme_to_entry.append(entry.minutes_extreme_to_entry)
                    if outcome.reason == OUTCOME_TARGET:
                        entry_to_target.append(outcome.bars_held)
            counts[(retrace_fraction, leverage)] = RetraceBucketStats(
                setups=setup_count,
                entered=len(reasons),
                target_hits=sum(1 for reason in reasons if reason == OUTCOME_TARGET),
                liquidations=sum(1 for reason in reasons if reason == OUTCOME_LIQUIDATION),
                no_targets=sum(1 for reason in reasons if reason == OUTCOME_NO_TARGET),
                median_extreme_to_entry=_median(extreme_to_entry),
                median_entry_to_target=_median(entry_to_target),
            )
    return RetraceSimulationSummary(counts=counts)


def _pct(numer: int, denom: int) -> float:
    return 0.0 if denom == 0 else 100.0 * numer / denom


def format_summary(
    summary: RetraceSimulationSummary,
    *,
    retrace_fractions: list[float],
    leverages: list[float],
) -> str:
    lines = ["early fakeout retrace simulation:"]
    for retrace_fraction in retrace_fractions:
        lines.append(f"  retrace={retrace_fraction:.2f}")
        for leverage in leverages:
            stats = summary.counts[(retrace_fraction, leverage)]
            denom = stats.entered
            lines.append(
                f"    lev={leverage:>6.1f}x setups={stats.setups:>4} entries={denom:>4} "
                f"target={stats.target_hits:>4} ({_pct(stats.target_hits, denom):>5.1f}%) "
                f"liq={stats.liquidations:>4} ({_pct(stats.liquidations, denom):>5.1f}%) "
                f"no_target={stats.no_targets:>4} ({_pct(stats.no_targets, denom):>5.1f}%) "
                f"med_extreme_to_entry={stats.median_extreme_to_entry:.1f}m "
                f"med_entry_to_target={stats.median_entry_to_target:.1f}m"
            )
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--fakeout-threshold", type=float, default=0.0015)
    parser.add_argument("--fakeout-window", type=int, default=300)
    parser.add_argument("--retrace-fractions", type=float, nargs="+", default=[0.25, 0.5, 0.75])
    parser.add_argument("--leverages", type=float, nargs="+", default=[25, 50, 75, 100])
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    summary = simulate_retrace_entries(
        load_markets(args.root),
        fakeout_threshold=args.fakeout_threshold,
        fakeout_window=args.fakeout_window,
        retrace_fractions=args.retrace_fractions,
        leverages=args.leverages,
    )
    print(format_summary(summary, retrace_fractions=args.retrace_fractions, leverages=args.leverages))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
