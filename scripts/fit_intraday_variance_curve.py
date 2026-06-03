#!/usr/bin/env python3
"""Fit the empirical intraday variance-share curve on a pre-backtest window."""

import argparse
import csv
import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.fit_har_betas import select_source_csvs
from src.hca_backtest.binance import parse_kline_row
from src.hca_backtest.intraday_curve import build_intraday_variance_curve, write_intraday_variance_curve
from src.hca_backtest.models import Candle


def load_one_min_candles(csv_path: Path) -> list[Candle]:
    candles: list[Candle] = []
    with csv_path.open(encoding="utf-8", newline="") as fp:
        reader = csv.reader(fp)
        for row in reader:
            if not row:
                continue
            if not row[0].lstrip("-").isdigit():
                continue
            candles.append(parse_kline_row(row))
    return candles


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fit empirical intraday variance-share curve.")
    parser.add_argument("--futures-dir", default="data/raw/binance/futures_um")
    parser.add_argument("--output", default="data/processed-plain-har-intraday-curve/intraday_variance_curve.json")
    parser.add_argument("--start", required=True, help="YYYY-MM-DD fit-window start.")
    parser.add_argument("--end", required=True, help="YYYY-MM-DD fit-window end inclusive.")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing output file.")
    args = parser.parse_args(argv)

    fit_start = date.fromisoformat(args.start)
    fit_end = date.fromisoformat(args.end)
    if fit_end < fit_start:
        raise ValueError("--end must be on or after --start")

    output = Path(args.output)
    if output.exists() and not args.force:
        print(f"refusing to overwrite {output}; pass --force", file=sys.stderr)
        return 1

    csv_files = select_source_csvs(Path(args.futures_dir), fit_end)
    candles: list[Candle] = []
    for path in csv_files:
        month_candles = load_one_min_candles(path)
        candles.extend(month_candles)
        print(f"  {path.name}: {len(month_candles)} 1-min rows")

    payload = build_intraday_variance_curve(candles, fit_start=fit_start, fit_end=fit_end)
    write_intraday_variance_curve(output, payload)
    print(f"wrote {output}")
    print(f"days_used: {payload['diagnostics']['days_used']}")
    print(f"curve_sum: {payload['diagnostics']['curve_sum']:.12f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

