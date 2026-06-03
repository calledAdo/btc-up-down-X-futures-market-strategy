#!/usr/bin/env python3
"""Report missing Binance raw files for the existing HCA backtest window."""

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest import downloader


def _month_key(month: tuple[int, int]) -> str:
    return f"{month[0]:04d}-{month[1]:02d}"


def _select_months(raw_dir: Path, start_month: str | None, end_month: str | None) -> list[tuple[int, int]]:
    if start_month or end_month:
        if not start_month or not end_month:
            raise ValueError("--start-month and --end-month must be provided together")
        return downloader.month_range(start_month, end_month)
    return downloader.infer_polymarket_months(raw_dir)


def _funding_file(raw_dir: Path, start_month: str, end_month: str, symbol: str) -> Path:
    return raw_dir / "binance" / "funding" / f"{symbol}-funding-{start_month}-to-{end_month}.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit missing HCA backtest raw Binance files.")
    parser.add_argument("--raw-dir", default="data/raw", help="Raw data root.")
    parser.add_argument("--start-month", help="Explicit start month, YYYY-MM.")
    parser.add_argument("--end-month", help="Explicit end month, YYYY-MM.")
    parser.add_argument("--symbol", default="BTCUSDT", help="Binance symbol.")
    args = parser.parse_args(argv)

    raw_dir = Path(args.raw_dir)
    try:
        months = _select_months(raw_dir, args.start_month, args.end_month)
    except ValueError as exc:
        print(str(exc))
        return 1

    if not months:
        print(f"no months found under {raw_dir / 'polymarket' / 'monthly'}")
        return 1

    missing = []
    print("months:", ", ".join(_month_key(month) for month in months))
    for year, month in months:
        month_key = f"{year:04d}-{month:02d}"
        mark_path = raw_dir / "binance" / "mark_price" / f"{args.symbol}-1m-{month_key}.csv"
        if mark_path.exists() and mark_path.stat().st_size > 0:
            print(f"ok      mark_price {month_key}: {mark_path}")
        else:
            print(f"missing mark_price {month_key}: {mark_path}")
            missing.append(mark_path)

    start = _month_key(months[0])
    end = _month_key(months[-1])
    funding_path = _funding_file(raw_dir, start, end, args.symbol)
    if funding_path.exists() and funding_path.stat().st_size > 0:
        try:
            rows = json.loads(funding_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            rows = []
        print(f"ok      funding {start} to {end}: {funding_path} rows={len(rows)}")
    else:
        print(f"missing funding {start} to {end}: {funding_path}")
        missing.append(funding_path)

    print(f"summary: missing={len(missing)}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
