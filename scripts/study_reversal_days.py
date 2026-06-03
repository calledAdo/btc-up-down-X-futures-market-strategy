#!/usr/bin/env python3
"""Study daily fakeout reversals around the Polymarket starting price."""

from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import median
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest.reversal_days import (
    REVERSAL_DOWN_THEN_UP,
    REVERSAL_UP_THEN_DOWN,
    MarketBar,
    ReversalDay,
    classify_reversal_day,
)


@dataclass(frozen=True)
class LoadedMarket:
    path: Path
    start_price: float
    bars: list[MarketBar]


@dataclass(frozen=True)
class ReversalSummary:
    total_markets: int
    counts: dict[tuple[float, str], int]
    reversals: dict[tuple[float, str], list[tuple[Path, ReversalDay]]]


def _float(row: dict[str, str], key: str) -> float:
    return float(row[key])


def _start_price(row: dict[str, str]) -> float:
    denominator = 1.0 + _float(row, "displacement_pct")
    if denominator <= 0:
        raise ValueError("1 + displacement_pct must be positive")
    return _float(row, "spot_close") / denominator


def load_market(path: Path) -> LoadedMarket:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError(f"{path} has no rows")

    start = _start_price(rows[0])
    bars = [
        MarketBar(
            index=index,
            timestamp=row["timestamp_utc"],
            high=_float(row, "spot_high"),
            low=_float(row, "spot_low"),
            close=_float(row, "spot_close"),
        )
        for index, row in enumerate(rows)
    ]
    return LoadedMarket(path=path, start_price=start, bars=bars)


def _market_paths(root: Path) -> list[Path]:
    return sorted(root.glob("*/*.csv"))


def summarize_reversals(root: Path, *, thresholds: list[float]) -> ReversalSummary:
    counts: dict[tuple[float, str], int] = {}
    reversals: dict[tuple[float, str], list[tuple[Path, ReversalDay]]] = defaultdict(list)
    paths = _market_paths(root)

    for threshold in thresholds:
        for kind in (REVERSAL_UP_THEN_DOWN, REVERSAL_DOWN_THEN_UP):
            counts[(threshold, kind)] = 0

    for path in paths:
        try:
            market = load_market(path)
        except (KeyError, ValueError):
            continue
        for threshold in thresholds:
            reversal = classify_reversal_day(
                bars=market.bars,
                start_price=market.start_price,
                threshold=threshold,
            )
            if reversal is None:
                continue
            key = (threshold, reversal.reversal_type)
            counts[key] += 1
            reversals[key].append((path, reversal))

    return ReversalSummary(
        total_markets=len(paths),
        counts=counts,
        reversals=dict(reversals),
    )


def _q(values: list[int | float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return float(ordered[int(fraction * (len(ordered) - 1))])


def _timing_line(items: list[tuple[Path, ReversalDay]]) -> str:
    if not items:
        return "no reversals"
    extreme = [r.extreme_index for _, r in items]
    first = [r.first_final_side_index for _, r in items]
    settled = [r.settled_index for _, r in items]
    extreme_to_settled = [r.minutes_extreme_to_settled for _, r in items]
    moves = [r.extreme_move_pct * 100.0 for _, r in items]
    return (
        f"extreme_med={median(extreme):.0f}m p25/p75={_q(extreme, .25):.0f}/{_q(extreme, .75):.0f}m; "
        f"first_final_med={median(first):.0f}m; "
        f"settled_med={median(settled):.0f}m p25/p75={_q(settled, .25):.0f}/{_q(settled, .75):.0f}m; "
        f"extreme_to_settled_med={median(extreme_to_settled):.0f}m; "
        f"fakeout_med={median(moves):.2f}% p90={_q(moves, .90):.2f}%"
    )


def format_summary(summary: ReversalSummary, *, thresholds: list[float], top: int) -> str:
    lines = [f"total markets: {summary.total_markets}"]
    for threshold in thresholds:
        lines.append("")
        lines.append(f"threshold={threshold * 100:.3f}%")
        total_at_threshold = sum(
            summary.counts[(threshold, kind)]
            for kind in (REVERSAL_UP_THEN_DOWN, REVERSAL_DOWN_THEN_UP)
        )
        lines.append(
            f"  total reversals={total_at_threshold} "
            f"({(100.0 * total_at_threshold / summary.total_markets if summary.total_markets else 0.0):.1f}%)"
        )
        for kind in (REVERSAL_UP_THEN_DOWN, REVERSAL_DOWN_THEN_UP):
            items = summary.reversals.get((threshold, kind), [])
            count = summary.counts[(threshold, kind)]
            pct = 100.0 * count / summary.total_markets if summary.total_markets else 0.0
            lines.append(f"  {kind}: count={count} ({pct:.1f}%)")
            lines.append(f"    {_timing_line(items)}")
            strongest = sorted(items, key=lambda item: item[1].extreme_move_pct, reverse=True)[:top]
            for path, reversal in strongest:
                lines.append(
                    f"    example move={reversal.extreme_move_pct*100:.2f}% "
                    f"extreme={reversal.extreme_index}m settled={reversal.settled_index}m "
                    f"{path.name}"
                )
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--thresholds", type=float, nargs="+", default=[0.0015, 0.002])
    parser.add_argument("--top", type=int, default=5)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    summary = summarize_reversals(args.root, thresholds=args.thresholds)
    print(format_summary(summary, thresholds=args.thresholds, top=args.top))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
