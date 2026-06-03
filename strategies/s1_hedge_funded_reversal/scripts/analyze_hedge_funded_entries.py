#!/usr/bin/env python3
"""Analyze hedge-funded futures entries from generated market CSV rows."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from pathlib import Path
from statistics import median
import sys
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest.hedge_funded import HedgeFundedEntry, evaluate_hedge_funded_entry


@dataclass(frozen=True)
class AnalyzedEntry:
    timestamp_utc: str
    source_path: Path
    minutes_to_resolution: float
    strike_price: float
    evaluation: HedgeFundedEntry


@dataclass(frozen=True)
class BucketCount:
    total_rows: int
    accepted_rows: int
    accepted_markets: int


@dataclass(frozen=True)
class Summary:
    total_rows: int
    geometry_valid_rows: int
    required_leverages: list[float]
    counts: dict[tuple[float, float, float], BucketCount]
    accepted_entries: list[AnalyzedEntry]


def iter_csv_rows(root: Path) -> Iterable[tuple[dict[str, str], Path]]:
    for path in sorted(root.glob("*/*.csv")):
        with path.open(newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                yield row, path


def _float(row: dict[str, str], key: str) -> float:
    return float(row[key])


def _strike_from_row(row: dict[str, str]) -> float:
    displacement = _float(row, "displacement_pct")
    denominator = 1.0 + displacement
    if denominator <= 0:
        raise ValueError("1 + displacement_pct must be positive")
    return _float(row, "spot_close") / denominator


def entry_from_row(
    row: dict[str, str],
    *,
    safety_markup: float,
    leverage_cap: float,
    source_path: Path,
) -> AnalyzedEntry | None:
    try:
        strike = _strike_from_row(row)
        evaluation = evaluate_hedge_funded_entry(
            hedge_price=_float(row, "insurance_market_price"),
            entry_price=_float(row, "futures_close"),
            strike_price=strike,
            intended_direction=row["intended_direction"],
            safety_markup=safety_markup,
            leverage_cap=leverage_cap,
        )
        minutes = _float(row, "minutes_to_resolution")
    except (KeyError, ValueError, ZeroDivisionError):
        return None

    return AnalyzedEntry(
        timestamp_utc=row.get("timestamp_utc", ""),
        source_path=source_path,
        minutes_to_resolution=minutes,
        strike_price=strike,
        evaluation=evaluation,
    )


def summarize_entries(
    rows: Iterable[tuple[dict[str, str], Path]],
    *,
    hedge_price_caps: list[float],
    leverage_caps: list[float],
    safety_markups: list[float],
) -> Summary:
    baseline_entries: list[AnalyzedEntry] = []
    total_rows = 0
    for row, path in rows:
        total_rows += 1
        entry = entry_from_row(
            row,
            safety_markup=1.0,
            leverage_cap=max(leverage_caps),
            source_path=path,
        )
        if entry is not None:
            baseline_entries.append(entry)

    geometry_valid_rows = sum(1 for entry in baseline_entries if entry.evaluation.geometry_valid)
    required_leverages = [
        entry.evaluation.required_leverage
        for entry in baseline_entries
        if entry.evaluation.geometry_valid
    ]

    counts: dict[tuple[float, float, float], BucketCount] = {}
    accepted_entries: list[AnalyzedEntry] = []
    for hedge_cap in hedge_price_caps:
        for leverage_cap in leverage_caps:
            for markup in safety_markups:
                bucket_entries = []
                for entry in baseline_entries:
                    if entry.evaluation.hedge_price > hedge_cap:
                        continue
                    if not entry.evaluation.geometry_valid:
                        continue
                    actual_leverage = entry.evaluation.required_leverage * markup
                    if actual_leverage <= leverage_cap:
                        bucket_entries.append(
                            AnalyzedEntry(
                                timestamp_utc=entry.timestamp_utc,
                                source_path=entry.source_path,
                                minutes_to_resolution=entry.minutes_to_resolution,
                                strike_price=entry.strike_price,
                                evaluation=evaluate_hedge_funded_entry(
                                    hedge_price=entry.evaluation.hedge_price,
                                    entry_price=entry.evaluation.entry_price,
                                    strike_price=entry.evaluation.strike_price,
                                    intended_direction=entry.evaluation.intended_direction,
                                    safety_markup=markup,
                                    leverage_cap=leverage_cap,
                                ),
                            )
                        )
                counts[(hedge_cap, leverage_cap, markup)] = BucketCount(
                    total_rows=total_rows,
                    accepted_rows=len(bucket_entries),
                    accepted_markets=len({entry.source_path.name for entry in bucket_entries}),
                )
                accepted_entries.extend(bucket_entries)

    return Summary(
        total_rows=total_rows,
        geometry_valid_rows=geometry_valid_rows,
        required_leverages=required_leverages,
        counts=counts,
        accepted_entries=accepted_entries,
    )


def _quantile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[int(fraction * (len(ordered) - 1))]


def _format_distribution(required_leverages: list[float]) -> list[str]:
    if not required_leverages:
        return ["required leverage distribution: no geometry-valid rows"]
    return [
        "required leverage distribution:",
        f"  min={min(required_leverages):.1f}",
        f"  p10={_quantile(required_leverages, 0.10):.1f}",
        f"  p25={_quantile(required_leverages, 0.25):.1f}",
        f"  median={median(required_leverages):.1f}",
        f"  p75={_quantile(required_leverages, 0.75):.1f}",
        f"  p90={_quantile(required_leverages, 0.90):.1f}",
    ]


def format_summary(
    summary: Summary,
    *,
    hedge_price_caps: list[float],
    leverage_caps: list[float],
    safety_markups: list[float],
    top: int,
) -> str:
    lines = [
        f"total rows: {summary.total_rows}",
        f"geometry-valid rows: {summary.geometry_valid_rows}",
        "",
        *_format_distribution(summary.required_leverages),
        "",
        "acceptance counts:",
    ]
    for hedge_cap in hedge_price_caps:
        for markup in safety_markups:
            lines.append(f"  hedge<={hedge_cap:.2f} markup={markup:.2f}")
            for leverage_cap in leverage_caps:
                count = summary.counts[(hedge_cap, leverage_cap, markup)]
                lines.append(
                    f"    cap={leverage_cap:>6.1f}x "
                    f"rows={count.accepted_rows:>6} "
                    f"markets={count.accepted_markets:>4}"
                )

    accepted_unique = {}
    for entry in summary.accepted_entries:
        key = (entry.timestamp_utc, entry.source_path)
        existing = accepted_unique.get(key)
        if existing is None or entry.evaluation.actual_leverage < existing.evaluation.actual_leverage:
            accepted_unique[key] = entry

    ranked = sorted(
        accepted_unique.values(),
        key=lambda entry: (
            entry.evaluation.actual_leverage,
            -entry.evaluation.distance_to_strike,
        ),
    )
    lines.extend(["", "top accepted rows:"])
    for entry in ranked[:top]:
        ev = entry.evaluation
        lines.append(
            f"  actual={ev.actual_leverage:>7.1f}x "
            f"required={ev.required_leverage:>7.1f}x "
            f"hedge={ev.hedge_price:.3f} "
            f"dist={ev.distance_to_strike*100:.2f}% "
            f"minutes={entry.minutes_to_resolution:.0f} "
            f"{ev.intended_direction} "
            f"{entry.timestamp_utc} "
            f"{entry.source_path.name}"
        )
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--hedge-price-caps", type=float, nargs="+", default=[0.5, 0.65, 0.7, 0.8])
    parser.add_argument("--leverage-caps", type=float, nargs="+", default=[50, 75, 100, 150, 200])
    parser.add_argument("--safety-markups", type=float, nargs="+", default=[1.0, 1.15, 1.25])
    parser.add_argument("--top", type=int, default=20)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    summary = summarize_entries(
        iter_csv_rows(args.root),
        hedge_price_caps=args.hedge_price_caps,
        leverage_caps=args.leverage_caps,
        safety_markups=args.safety_markups,
    )
    print(
        format_summary(
            summary,
            hedge_price_caps=args.hedge_price_caps,
            leverage_caps=args.leverage_caps,
            safety_markups=args.safety_markups,
            top=args.top,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
