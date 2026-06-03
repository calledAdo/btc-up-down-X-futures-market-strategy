#!/usr/bin/env python3
"""Fit the plain HAR-RV model on an explicit beta-fit window.

This is the single moment we are allowed to look at past daily RV to choose
coefficients. The fit consumes a pre-backtest beta-fit window only — never
backtest research, validation, or holdout — and writes
``data/processed/har_betas.json`` (or wherever ``--output`` points). From then
on, every consumer reads those frozen numbers. Re-running after seeing
backtest results is the lockbox failure mode.
"""

import argparse
import csv
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest.binance import parse_kline_row
from src.hca_backtest.har_rv import (
    DailyRV,
    aggregate_5min_closes,
    polymarket_window_realized_variance,
)
from src.hca_backtest.har_variants import HARVariantModel, fit_variant
from src.hca_backtest.models import Candle


def _csv_month_start(path: Path) -> date | None:
    prefix = "BTCUSDT-1m-"
    suffix = ".csv"
    name = path.name
    if not name.startswith(prefix) or not name.endswith(suffix):
        return None
    try:
        return date.fromisoformat(f"{name[len(prefix):-len(suffix)]}-01")
    except ValueError:
        return None


def select_source_csvs(futures_dir: Path, target_end: date) -> list[Path]:
    selected = []
    for path in sorted(futures_dir.glob("BTCUSDT-1m-*.csv")):
        month_start = _csv_month_start(path)
        if month_start is None or month_start <= target_end.replace(day=1):
            selected.append(path)
    return selected


def load_one_min_candles(csv_path: Path) -> list[Candle]:
    """Parse a Binance 1-min kline CSV (with or without a header row)."""
    candles: list[Candle] = []
    with csv_path.open(encoding="utf-8", newline="") as fp:
        reader = csv.reader(fp)
        for row in reader:
            if not row:
                continue
            if not row[0].lstrip("-").isdigit():
                continue  # header row
            candles.append(parse_kline_row(row))
    return candles


def filter_to_target_window(
    daily_rv: list[DailyRV],
    target_start: date,
    target_end: date,
) -> list[DailyRV]:
    return [row for row in daily_rv if target_start <= row.day <= target_end]


def filter_to_fit_history(daily_rv: list[DailyRV], target_end: date) -> list[DailyRV]:
    return [row for row in daily_rv if row.day <= target_end]


def filter_to_research(daily_rv: list[DailyRV], split) -> list[DailyRV]:
    """Backward-compatible alias for old tests/tools using SplitWindows."""
    return filter_to_target_window(daily_rv, split.start, split.research_end)


def count_5min_gaps(
    closes_5m: list[tuple[datetime, float]],
    *,
    tolerance_minutes: int = 5,
) -> int:
    """Count consecutive 5-min close pairs whose spacing exceeds tolerance.

    ``daily_realized_variance`` zips consecutive available closes, so a missing
    5-min boundary causes one squared log-return to span more than 5 minutes —
    that contribution is *not* dropped, it's silently larger than expected for
    the target sampling cadence. This counter surfaces those gaps so the
    operator can decide whether the affected days still produce a trustworthy
    RV.

    Default tolerance is 5 minutes: a regular grid has every pair separated by
    exactly 5.0 minutes (``delta == tolerance``, not greater), so any single
    missing boundary — which produces a 10-minute span — is flagged.
    """
    if len(closes_5m) < 2:
        return 0
    sorted_closes = sorted(closes_5m, key=lambda item: item[0])
    gaps = 0
    for (prev_ts, _), (curr_ts, _) in zip(sorted_closes, sorted_closes[1:]):
        delta_min = (curr_ts - prev_ts).total_seconds() / 60.0
        if delta_min > tolerance_minutes:
            gaps += 1
    return gaps


def build_payload(
    model: HARVariantModel,
    target_start: date,
    target_end: date,
    fit_history: list[DailyRV],
    source_files: list[str],
) -> dict:
    target_rows = [row for row in fit_history if target_start <= row.day <= target_end]
    target_days = len(target_rows)
    warmup_days = sum(1 for row in fit_history if row.day < target_start)
    effective_target_start = min((row.day for row in target_rows), default=None)
    effective_target_end = max((row.day for row in target_rows), default=None)
    return {
        "schema_version": 1,
        "model": model.variant,
        "fit_on": {
            "fit_window_start": str(target_start),
            "fit_window_end": str(target_end),
            "warmup_days_used": warmup_days,
            "target_days_available": target_days,
            "fit_rows": model.fit_rows,
            "target_start": str(target_start),
            "target_end": str(target_end),
            "effective_target_start": str(effective_target_start) if effective_target_start else None,
            "effective_target_end": str(effective_target_end) if effective_target_end else None,
        },
        "source_files": source_files,
        "betas": model.betas,
        "residual_rmse_variance_units": model.residual_rmse,
        "fit_at_utc": datetime.now(timezone.utc).isoformat(),
        "notes": [
            "Fit once on a pre-backtest beta-fit window only. Re-running after "
            "seeing research/validation/holdout numbers is the failure mode the "
            "lockbox exists to prevent.",
            "Units: rv_forecast and residual_rmse are daily-variance units. "
            "Use sigma_final() to annualize, band, and apply the AI multiplier.",
            "Betas are ordinary least-squares coefficients fit on 5-minute "
            "realized variance aggregated from Binance 1-minute futures data.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fit HAR-RV betas on an explicit pre-backtest window.")
    parser.add_argument("--futures-dir", default="data/raw/binance/futures_um",
                        help="Directory containing BTCUSDT-1m-YYYY-MM.csv files.")
    parser.add_argument("--output", default="data/processed/har_betas.json",
                        help="Where to write the frozen-beta JSON.")
    parser.add_argument("--start", required=True, help="YYYY-MM-DD beta-fit target-window start.")
    parser.add_argument("--end", required=True, help="YYYY-MM-DD beta-fit target-window end (inclusive).")
    parser.add_argument(
        "--variant",
        default="plain_har",
        choices=["plain_har", "harq", "har_j"],
        help="HAR model variant to fit. Default: plain_har.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help=(
            "Overwrite an existing output file. Default is to refuse — the "
            "frozen betas are load-bearing across every downstream stage and "
            "re-fitting after peeking at validation/holdout burns the lockbox."
        ),
    )
    parser.add_argument(
        "--gap-tolerance-minutes",
        type=int,
        default=5,
        help=(
            "Print a warning for every consecutive pair of 5-minute closes "
            "whose spacing strictly exceeds this many minutes. Default 5 flags "
            "any missing 5-min boundary (a regular grid has exact 5.0-min "
            "spacing). Raise the value to ignore single-boundary skips."
        ),
    )
    args = parser.parse_args(argv)

    target_start = date.fromisoformat(args.start)
    target_end = date.fromisoformat(args.end)
    if target_end < target_start:
        raise ValueError("--end must be on or after --start")
    print(f"HAR beta-fit target window: [{target_start} .. {target_end}]")

    # Fast-fail before doing any data work: don't silently overwrite a frozen
    # beta file. Re-fitting after peeking at validation/holdout burns the
    # lockbox — make the user say so explicitly.
    output = Path(args.output)
    if output.exists() and not args.force:
        print(
            f"refusing to overwrite {output}; pass --force to re-fit "
            f"(remember: re-fitting after peeking at validation/holdout burns the lockbox)",
            file=sys.stderr,
        )
        return 1

    futures_dir = Path(args.futures_dir)
    csv_files = select_source_csvs(futures_dir, target_end)
    if not csv_files:
        print(f"no futures kline CSVs under {futures_dir}", file=sys.stderr)
        return 1

    closes_5m: list = []
    for path in csv_files:
        candles = load_one_min_candles(path)
        closes_5m.extend(aggregate_5min_closes(candles))
        print(f"  {path.name}: {len(candles)} 1-min rows")
    print(f"5-min closes (all months): {len(closes_5m)}")

    gaps = count_5min_gaps(closes_5m, tolerance_minutes=args.gap_tolerance_minutes)
    if gaps:
        print(f"WARNING: {gaps} consecutive 5-min gaps > {args.gap_tolerance_minutes} min "
              f"(returns over these gaps span more than 5 min and inflate RV for that day)")

    daily_rv = polymarket_window_realized_variance(closes_5m)
    print(f"daily RV rows: {len(daily_rv)}")

    fit_history = filter_to_fit_history(daily_rv, target_end)
    target_rv = filter_to_target_window(daily_rv, target_start, target_end)
    warmup_days = sum(1 for row in fit_history if row.day < target_start)
    print(f"fit history rows: {len(fit_history)} "
          f"(warmup={warmup_days}, beta-fit targets eligible={len(target_rv)})")

    model = fit_variant(args.variant, fit_history, target_start=target_start, target_end=target_end)
    print(f"{args.variant} fit rows (warmup feeds features, only beta-fit days are targets): {model.fit_rows}")
    payload = build_payload(model, target_start, target_end, fit_history, [path.name for path in csv_files])

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"wrote {output}")
    print(f"betas: {payload['betas']}")
    print(f"residual_rmse (variance units): {payload['residual_rmse_variance_units']:.3e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
