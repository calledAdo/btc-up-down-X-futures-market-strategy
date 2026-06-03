#!/usr/bin/env python3
"""Print commands needed to expand the historical HCA dataset.

This script intentionally does not download anything. It emits terminal
commands for the operator to run manually, grouped by data source.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from src.hca_backtest.lockbox import V41_BETA_FIT_END, V41_BETA_FIT_START


@dataclass(frozen=True)
class MonthRange:
    start_year: int
    start_month: int
    end_year: int
    end_month: int


def iter_months(month_range: MonthRange):
    year = month_range.start_year
    month = month_range.start_month
    while (year, month) <= (month_range.end_year, month_range.end_month):
        yield year, month
        month += 1
        if month == 13:
            month = 1
            year += 1


def print_binance(label: str, script: str, month_range: MonthRange) -> None:
    print(f"\n# {label}")
    for year, month in iter_months(month_range):
        print(f"python3 {script} --raw-dir data/raw --year {year} --month {month}")


def print_polymarket(month_range: MonthRange) -> None:
    print("\n# Polymarket BTC daily Up/Down metadata + prices")
    for year, month in iter_months(month_range):
        first = f"{year:04d}-{month:02d}-01"
        if month == 12:
            next_year, next_month = year + 1, 1
        else:
            next_year, next_month = year, month + 1
        # The daily-series slug loop treats end-date inclusively, so use the
        # actual last day of the month. Using the first day of the next month
        # would download that next month's first market into this month folder.
        end = str(date(next_year, next_month, 1) - timedelta(days=1))
        print(
            "python3 hca_backtest.py download-polymarket "
            f"--raw-dir data/raw --series-slug btc-up-or-down-daily "
            f"--start-date {first} --end-date {end} --month-key {year:04d}-{month:02d} "
            "--closed --download-all-prices --price-fidelity 1"
        )


def main() -> int:
    # Stronger 3-year HAR fit window plus the existing post-2025-04 futures data.
    print_binance(
        "Binance futures 1m for HAR beta-fit warmup/window gap",
        "scripts/download_futures_month.py",
        MonthRange(2021, 11, 2025, 3),
    )
    print_binance(
        "Binance spot 1m for expanded backtest",
        "scripts/download_spot_month.py",
        MonthRange(2024, 11, 2025, 7),
    )
    print_binance(
        "Binance mark-price 1m for expanded backtest simulator",
        "scripts/download_mark_price_month.py",
        MonthRange(2024, 11, 2025, 8),
    )
    print_binance(
        "Binance funding for expanded backtest",
        "scripts/download_funding_month.py",
        MonthRange(2024, 11, 2025, 8),
    )
    # Polymarket: Nov 2024 – Mar 15 2025 data is permanently unavailable from
    # the Gamma API (those event records no longer exist). The earliest
    # accessible data is March 16, 2025 (markets-2025-03.json contains March
    # 16-30 only). Jan/Feb 2025 monthly files are absent entirely. Re-running
    # 2024-11 or 2024-12 downloads returns 0 markets.
    # This command is for months not yet downloaded or if re-fetching is needed:
    print_polymarket(MonthRange(2025, 3, 2025, 8))
    print("\n# After downloads complete, fit HAR betas only. Do not rebuild processed CSVs yet:")
    print(
        "python3 scripts/fit_har_betas.py "
        "--futures-dir data/raw/binance/futures_um "
        f"--start {V41_BETA_FIT_START} --end {V41_BETA_FIT_END} "
        "--output data/processed/har_betas.json --force"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
