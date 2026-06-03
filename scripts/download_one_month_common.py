"""Shared helpers for one-month Binance download scripts."""

import argparse
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest import downloader


def build_parser(description: str, default_timeout: int = 120) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--raw-dir", default="data/raw", help="Raw data root.")
    parser.add_argument("--year", type=int, required=True, help="Archive year, e.g. 2025.")
    parser.add_argument("--month", type=int, required=True, help="Archive month number, e.g. 9.")
    parser.add_argument("--symbol", default="BTCUSDT", help="Binance symbol.")
    parser.add_argument("--interval", default="1m", help="Kline interval for kline-style datasets.")
    parser.add_argument(
        "--timeout-seconds",
        type=int,
        default=default_timeout,
        help="Per-request network timeout.",
    )
    return parser


def month_key(year: int, month: int) -> str:
    return f"{year:04d}-{month:02d}"


def print_success(label: str, path: Path) -> int:
    print(f"downloaded {label}: {path}")
    return 0


__all__ = ["build_parser", "downloader", "month_key", "print_success"]
