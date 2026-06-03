#!/usr/bin/env python3
"""Download one month of Binance USD-M funding history."""

from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from download_one_month_common import build_parser, downloader, month_key, print_success


def main(argv: list[str] | None = None) -> int:
    parser = build_parser("Download one month of Binance USD-M funding history.")
    args = parser.parse_args(argv)
    month = month_key(args.year, args.month)
    path = downloader.download_funding_history_range(
        Path(args.raw_dir),
        month,
        month,
        symbol=args.symbol,
        timeout_seconds=args.timeout_seconds,
    )
    return print_success(f"funding {args.symbol} {month}", path)


if __name__ == "__main__":
    raise SystemExit(main())
