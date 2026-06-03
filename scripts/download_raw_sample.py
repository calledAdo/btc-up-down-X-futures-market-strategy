#!/usr/bin/env python3
"""Download a small raw-data sample for the HCA backtest pipeline.

This script intentionally writes to data/raw, the exact folder layout consumed
by `python3 hca_backtest.py build-snapshots`.
"""

import argparse
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.hca_backtest.downloader import (
    download_binance_month,
    download_funding_history,
    download_polymarket_market_search,
    download_polymarket_prices_for_markets,
)
from src.hca_backtest.io import load_markets_json


def main() -> int:
    parser = argparse.ArgumentParser(description="Download public HCA raw backtest data.")
    parser.add_argument("--year", type=int, default=2026, help="Binance monthly archive year.")
    parser.add_argument(
        "--month",
        type=int,
        default=4,
        help="Binance monthly archive month. Use a completed month; current-month monthly archives may not exist yet.",
    )
    parser.add_argument("--raw-dir", default="data/raw", help="Output raw-data directory.")
    parser.add_argument(
        "--max-polymarket-markets",
        type=int,
        default=10,
        help="Maximum normalized BTC Up/Down markets to fetch price histories for.",
    )
    args = parser.parse_args()

    raw_dir = Path(args.raw_dir)
    print(f"writing raw data under {raw_dir}")

    spot_path = download_binance_month("spot", args.year, args.month, raw_dir)
    print(f"downloaded Binance spot klines: {spot_path}")

    futures_path = download_binance_month("futures_um", args.year, args.month, raw_dir)
    print(f"downloaded Binance futures klines: {futures_path}")

    funding_path = download_funding_history(raw_dir)
    print(f"downloaded Binance funding history: {funding_path}")

    if args.max_polymarket_markets <= 0:
        print("skipping Polymarket metadata and prices because --max-polymarket-markets is 0")
        return 0

    markets_path = download_polymarket_market_search(raw_dir)
    print(f"downloaded Polymarket market metadata: {markets_path}")

    markets = load_markets_json(markets_path)
    selected = markets[: args.max_polymarket_markets]
    print(f"normalized {len(markets)} BTC Up/Down markets; fetching prices for {len(selected)}")

    price_paths = download_polymarket_prices_for_markets(selected, raw_dir)
    print(f"downloaded {len(price_paths)} Polymarket price files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
