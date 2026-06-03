#!/usr/bin/env python3
"""Download missing raw Binance data for the existing HCA backtest window."""

import argparse
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest import downloader


def _month_key(month: tuple[int, int]) -> str:
    return f"{month[0]:04d}-{month[1]:02d}"


def select_months(
    inferred_months: list[tuple[int, int]],
    start_month: str | None,
    end_month: str | None,
) -> list[tuple[int, int]]:
    if start_month or end_month:
        if not start_month or not end_month:
            raise ValueError("--start-month and --end-month must be provided together")
        return downloader.month_range(start_month, end_month)
    return inferred_months


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Download missing Binance mark-price and funding data for HCA backtests."
    )
    parser.add_argument("--raw-dir", default="data/raw", help="Raw data root.")
    parser.add_argument("--start-month", help="Explicit start month, YYYY-MM.")
    parser.add_argument("--end-month", help="Explicit end month, YYYY-MM.")
    parser.add_argument("--force", action="store_true", help="Re-download files that already exist.")
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=120,
        help="Per-request network timeout.",
    )
    args = parser.parse_args(argv)

    raw_dir = Path(args.raw_dir)
    try:
        months = select_months(
            downloader.infer_polymarket_months(raw_dir),
            args.start_month,
            args.end_month,
        )
    except ValueError as exc:
        print(str(exc))
        return 1

    if not months:
        print(f"no months found under {raw_dir / 'polymarket' / 'monthly'}")
        return 1

    print("months:", ", ".join(_month_key(month) for month in months))
    downloaded = []
    skipped = []
    failed = []

    for year, month in months:
        label = f"{year:04d}-{month:02d}"
        try:
            path, did_download = downloader.download_mark_price_month_if_needed(
                year,
                month,
                raw_dir,
                force=args.force,
                timeout_seconds=args.timeout_seconds,
            )
        except Exception as exc:
            failed.append(("mark-price", label, str(exc)))
            print(f"FAILED mark-price {label}: {exc}")
            continue
        if did_download:
            downloaded.append(path)
            print(f"downloaded mark-price {label}: {path}")
        else:
            skipped.append(path)
            print(f"skipped existing mark-price {label}: {path}")

    start = _month_key(months[0])
    end = _month_key(months[-1])
    try:
        funding_path = downloader.download_funding_history_range(
            raw_dir,
            start,
            end,
            timeout_seconds=args.timeout_seconds,
        )
        downloaded.append(funding_path)
        print(f"downloaded funding {start} to {end}: {funding_path}")
    except Exception as exc:
        failed.append(("funding", f"{start}-to-{end}", str(exc)))
        print(f"FAILED funding {start} to {end}: {exc}")

    print(f"summary: downloaded={len(downloaded)} skipped={len(skipped)} failed={len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
