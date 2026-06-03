#!/usr/bin/env python3
"""Simulate retrace entries and ask whether beyond-K continuation covers hedge cost."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest.cover_target import required_cover_target_price
from src.hca_backtest.hedge_path import (
    OUTCOME_LIQUIDATION,
    OUTCOME_NO_TARGET,
    OUTCOME_TARGET,
    PathBar,
    replay_to_strike,
)
from src.hca_backtest.retrace_entry import RetraceBar, RetraceEntry, find_retrace_entry


@dataclass(frozen=True)
class LoadedCoverMarket:
    path: Path
    start_price: float
    retrace_bars: list[RetraceBar]
    path_bars: list[PathBar]
    hedge_prices: dict[int, tuple[float, float]]


@dataclass(frozen=True)
class CoverBucketStats:
    setups: int
    entered: int
    k_hits: int
    cover_hits: int
    liquidations: int
    no_targets: int
    median_extreme_to_entry: float
    median_entry_to_k: float
    median_entry_to_cover: float
    median_hedge_price: float
    median_required_beyond_k_pct: float


@dataclass(frozen=True)
class RetraceCoverSummary:
    counts: dict[tuple[float, float], CoverBucketStats]


def _float(row: dict[str, str], key: str) -> float:
    value = row[key]
    if value == "":
        raise ValueError(f"{key} is empty")
    return float(value)


def _start_price(row: dict[str, str]) -> float:
    denominator = 1.0 + _float(row, "displacement_pct")
    if denominator <= 0:
        raise ValueError("1 + displacement_pct must be positive")
    return _float(row, "spot_close") / denominator


def _load_one(path: Path) -> LoadedCoverMarket:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError(f"{path} has no rows")

    start = _start_price(rows[0])
    retrace_bars = []
    path_bars = []
    hedge_prices = {}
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
        hedge_prices[index] = (
            _float(row, "poly_up_price"),
            _float(row, "poly_down_price"),
        )

    return LoadedCoverMarket(
        path=path,
        start_price=start,
        retrace_bars=retrace_bars,
        path_bars=path_bars,
        hedge_prices=hedge_prices,
    )


def load_markets(root: Path) -> list[LoadedCoverMarket]:
    markets = []
    for path in sorted(root.glob("*/*.csv")):
        try:
            markets.append(_load_one(path))
        except (KeyError, ValueError):
            continue
    return markets


def _median(values: list[float | int]) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _entry_candidates(
    market: LoadedCoverMarket,
    *,
    fakeout_threshold: float,
    fakeout_window: int,
    entry_window: int | None,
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
        if entry is None:
            continue
        if entry_window is not None and entry.entry_index > entry_window:
            continue
        out.append(entry)
    return out


def _hedge_price(market: LoadedCoverMarket, entry: RetraceEntry) -> float:
    up_price, down_price = market.hedge_prices[entry.entry_index]
    if entry.hedge_side == "up":
        return up_price
    if entry.hedge_side == "down":
        return down_price
    raise ValueError("hedge_side must be 'up' or 'down'")


def _required_beyond_k_pct(*, direction: str, target_price: float, start_price: float) -> float:
    if direction == "short":
        return max(0.0, (start_price - target_price) / start_price * 100.0)
    if direction == "long":
        return max(0.0, (target_price - start_price) / start_price * 100.0)
    raise ValueError("direction must be 'long' or 'short'")


def simulate_retrace_cover_targets(
    markets: list[LoadedCoverMarket],
    *,
    fakeout_threshold: float,
    fakeout_window: int,
    entry_window: int | None,
    retrace_fractions: list[float],
    leverages: list[float],
) -> RetraceCoverSummary:
    counts: dict[tuple[float, float], CoverBucketStats] = {}
    for retrace_fraction in retrace_fractions:
        entries_by_market = [
            (
                market,
                _entry_candidates(
                    market,
                    fakeout_threshold=fakeout_threshold,
                    fakeout_window=fakeout_window,
                    entry_window=entry_window,
                    retrace_fraction=retrace_fraction,
                ),
            )
            for market in markets
        ]
        setup_count = sum(1 for _, entries in entries_by_market if entries)

        for leverage in leverages:
            k_reasons = []
            cover_reasons = []
            extreme_to_entry = []
            entry_to_k = []
            entry_to_cover = []
            hedge_prices = []
            beyond_k_pct = []

            for market, entries in entries_by_market:
                for entry in entries:
                    hedge_price = _hedge_price(market, entry)
                    cover_target = required_cover_target_price(
                        direction=entry.direction,
                        entry_price=entry.trigger_price,
                        hedge_price=hedge_price,
                        leverage=leverage,
                    )
                    suffix = [bar for bar in market.path_bars if bar.index >= entry.entry_index]
                    k_outcome = replay_to_strike(
                        direction=entry.direction,
                        entry_price=entry.trigger_price,
                        strike_price=market.start_price,
                        leverage=leverage,
                        bars=suffix,
                    )
                    cover_outcome = replay_to_strike(
                        direction=entry.direction,
                        entry_price=entry.trigger_price,
                        strike_price=cover_target,
                        leverage=leverage,
                        bars=suffix,
                    )

                    k_reasons.append(k_outcome.reason)
                    cover_reasons.append(cover_outcome.reason)
                    extreme_to_entry.append(entry.minutes_extreme_to_entry)
                    hedge_prices.append(hedge_price)
                    beyond_k_pct.append(
                        _required_beyond_k_pct(
                            direction=entry.direction,
                            target_price=cover_target,
                            start_price=market.start_price,
                        )
                    )
                    if k_outcome.reason == OUTCOME_TARGET:
                        entry_to_k.append(k_outcome.bars_held)
                    if cover_outcome.reason == OUTCOME_TARGET:
                        entry_to_cover.append(cover_outcome.bars_held)

            counts[(retrace_fraction, leverage)] = CoverBucketStats(
                setups=setup_count,
                entered=len(cover_reasons),
                k_hits=sum(1 for reason in k_reasons if reason == OUTCOME_TARGET),
                cover_hits=sum(1 for reason in cover_reasons if reason == OUTCOME_TARGET),
                liquidations=sum(1 for reason in cover_reasons if reason == OUTCOME_LIQUIDATION),
                no_targets=sum(1 for reason in cover_reasons if reason == OUTCOME_NO_TARGET),
                median_extreme_to_entry=_median(extreme_to_entry),
                median_entry_to_k=_median(entry_to_k),
                median_entry_to_cover=_median(entry_to_cover),
                median_hedge_price=_median(hedge_prices),
                median_required_beyond_k_pct=_median(beyond_k_pct),
            )
    return RetraceCoverSummary(counts=counts)


def _pct(numer: int, denom: int) -> float:
    return 0.0 if denom == 0 else 100.0 * numer / denom


def format_summary(
    summary: RetraceCoverSummary,
    *,
    retrace_fractions: list[float],
    leverages: list[float],
) -> str:
    lines = ["early fakeout retrace cover-target simulation:"]
    for retrace_fraction in retrace_fractions:
        lines.append(f"  retrace={retrace_fraction:.2f}")
        for leverage in leverages:
            stats = summary.counts[(retrace_fraction, leverage)]
            denom = stats.entered
            lines.append(
                f"    lev={leverage:>6.1f}x setups={stats.setups:>4} entries={denom:>4} "
                f"k_hit={stats.k_hits:>4} ({_pct(stats.k_hits, denom):>5.1f}%) "
                f"cover={stats.cover_hits:>4} ({_pct(stats.cover_hits, denom):>5.1f}%) "
                f"liq={stats.liquidations:>4} ({_pct(stats.liquidations, denom):>5.1f}%) "
                f"no_cover={stats.no_targets:>4} ({_pct(stats.no_targets, denom):>5.1f}%) "
                f"hedge_med={stats.median_hedge_price:.3f} "
                f"med_beyond_k={stats.median_required_beyond_k_pct:.3f}% "
                f"med_entry_to_k={stats.median_entry_to_k:.1f}m "
                f"med_entry_to_cover={stats.median_entry_to_cover:.1f}m"
            )
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--fakeout-threshold", type=float, default=0.0015)
    parser.add_argument("--fakeout-window", type=int, default=300)
    parser.add_argument("--entry-window", type=int, default=None)
    parser.add_argument("--retrace-fractions", type=float, nargs="+", default=[0.25, 0.5, 0.75])
    parser.add_argument("--leverages", type=float, nargs="+", default=[25, 50, 75, 100])
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    summary = simulate_retrace_cover_targets(
        load_markets(args.root),
        fakeout_threshold=args.fakeout_threshold,
        fakeout_window=args.fakeout_window,
        entry_window=args.entry_window,
        retrace_fractions=args.retrace_fractions,
        leverages=args.leverages,
    )
    print(format_summary(summary, retrace_fractions=args.retrace_fractions, leverages=args.leverages))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
