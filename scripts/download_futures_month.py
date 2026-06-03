#!/usr/bin/env python3
"""Download one month of Binance USD-M futures klines."""

from pathlib import Path
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from download_one_month_common import build_parser, downloader, month_key, print_success


def main(argv: list[str] | None = None) -> int:
    parser = build_parser("Download one month of Binance USD-M futures klines.")
    args = parser.parse_args(argv)
    path = downloader.download_binance_month(
        "futures_um",
        args.year,
        args.month,
        Path(args.raw_dir),
        symbol=args.symbol,
        interval=args.interval,
        timeout_seconds=args.timeout_seconds,
    )
    return print_success(f"futures {args.symbol} {args.interval} {month_key(args.year, args.month)}", path)


if __name__ == "__main__":
    raise SystemExit(main())
