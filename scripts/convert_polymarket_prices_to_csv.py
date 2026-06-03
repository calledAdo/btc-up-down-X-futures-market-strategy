"""Convert raw Polymarket price-history JSON files to CSV."""

import argparse
import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


CSV_COLUMNS = ["timestamp_utc", "timestamp_epoch", "price"]


@dataclass(frozen=True)
class ConversionSummary:
    converted: int = 0
    skipped: int = 0


def _history_rows(payload) -> list:
    if isinstance(payload, dict):
        rows = payload.get("history", payload.get("data", []))
    else:
        rows = payload
    return rows if isinstance(rows, list) else []


def _timestamp_value(row: dict) -> int:
    timestamp = row.get("t") or row.get("timestamp") or row.get("time")
    return int(timestamp)


def _price_value(row: dict) -> str:
    price = row.get("p") if "p" in row else row.get("price")
    return str(price)


def _csv_path_for(source: Path, input_dir: Path, output_dir: Path | None) -> Path:
    if output_dir is None:
        return source.with_suffix(".csv")
    return (output_dir / source.relative_to(input_dir)).with_suffix(".csv")


def convert_file(source: Path, destination: Path) -> None:
    payload = json.loads(source.read_text(encoding="utf-8"))
    rows = _history_rows(payload)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for row in rows:
            if not isinstance(row, dict):
                continue
            timestamp = _timestamp_value(row)
            writer.writerow(
                {
                    "timestamp_utc": datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat(),
                    "timestamp_epoch": str(timestamp),
                    "price": _price_value(row),
                }
            )


def convert_tree(input_dir: Path, output_dir: Path | None = None, force: bool = False) -> ConversionSummary:
    converted = 0
    skipped = 0
    for source in sorted(input_dir.rglob("*.json")):
        destination = _csv_path_for(source, input_dir, output_dir)
        if destination.exists() and not force:
            skipped += 1
            continue
        convert_file(source, destination)
        converted += 1
    return ConversionSummary(converted=converted, skipped=skipped)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Convert Polymarket price-history JSON files to CSV.")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("data/raw/polymarket/prices"),
        help="Directory containing Polymarket price JSON files.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Optional output root. Defaults to writing CSVs beside the JSON files.",
    )
    parser.add_argument("--force", action="store_true", help="Overwrite existing CSV files.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    summary = convert_tree(args.input_dir, output_dir=args.output_dir, force=args.force)
    print(f"converted={summary.converted} skipped={summary.skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
