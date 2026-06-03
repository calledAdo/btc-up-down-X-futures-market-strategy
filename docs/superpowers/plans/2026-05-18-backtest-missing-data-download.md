# Backtest Missing Data Download Implementation Plan

> Superseded note, 2026-05-18: Aggregate-trade downloads were later removed from scope because BTCUSDT monthly files are very large. Current downloader scope is mark-price klines plus funding history.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a downloader that completes the missing raw Binance data for the existing HCA backtest window, September 2025 through April 2026.

**Architecture:** Extend existing Binance/downloader helpers with URL builders and download functions for mark-price klines, aggregate trades, and funding range pagination. Add one dedicated script that infers months from existing Polymarket monthly metadata and orchestrates the downloads with skip/force behavior and a clear summary.

**Tech Stack:** Python 3.12 standard library, `unittest`, existing `urllib.request`-based HTTP helper, CSV/JSON/ZIP raw data files.

---

## File Structure

- Modify `src/hca_backtest/binance.py`: add URL builders for USD-M mark-price klines and aggregate trades.
- Modify `src/hca_backtest/downloader.py`: add ZIP archive helper reuse, mark-price download, aggregate-trade download, funding range pagination, month utilities, and skip behavior.
- Create `scripts/download_backtest_missing_data.py`: command-line orchestration for the existing Polymarket window.
- Modify `tests/test_binance.py`: cover the new Binance URL builders.
- Modify `tests/test_downloader.py`: cover new download functions, funding pagination, and month inference.
- Create `tests/test_download_backtest_missing_data.py`: cover script orchestration with mocked downloader calls.

### Task 1: Binance URL Builders

**Files:**
- Modify: `src/hca_backtest/binance.py`
- Modify: `tests/test_binance.py`

- [ ] **Step 1: Write failing URL-builder tests**

Append these tests to `tests/test_binance.py` inside `BinanceTest`:

```python
    def test_build_monthly_mark_price_kline_url(self):
        from src.hca_backtest.binance import build_monthly_mark_price_kline_url

        url = build_monthly_mark_price_kline_url("BTCUSDT", "1m", 2026, 4)

        self.assertEqual(
            url,
            "https://data.binance.vision/data/futures/um/monthly/markPriceKlines/"
            "BTCUSDT/1m/BTCUSDT-1m-2026-04.zip",
        )

    def test_build_monthly_agg_trades_url(self):
        from src.hca_backtest.binance import build_monthly_agg_trades_url

        url = build_monthly_agg_trades_url("BTCUSDT", 2026, 4)

        self.assertEqual(
            url,
            "https://data.binance.vision/data/futures/um/monthly/aggTrades/"
            "BTCUSDT/BTCUSDT-aggTrades-2026-04.zip",
        )
```

- [ ] **Step 2: Run tests to verify failure**

Run: `python3 -m unittest tests.test_binance.BinanceTest -v`

Expected: FAIL with import errors for `build_monthly_mark_price_kline_url` and `build_monthly_agg_trades_url`.

- [ ] **Step 3: Implement URL builders**

Add to `src/hca_backtest/binance.py` after `build_monthly_kline_url`:

```python
def build_monthly_mark_price_kline_url(symbol: str, interval: str, year: int, month: int) -> str:
    month_key = f"{year:04d}-{month:02d}"
    return (
        f"{DATA_VISION_BASE}/futures/um/monthly/markPriceKlines/"
        f"{symbol}/{interval}/{symbol}-{interval}-{month_key}.zip"
    )


def build_monthly_agg_trades_url(symbol: str, year: int, month: int) -> str:
    month_key = f"{year:04d}-{month:02d}"
    return (
        f"{DATA_VISION_BASE}/futures/um/monthly/aggTrades/"
        f"{symbol}/{symbol}-aggTrades-{month_key}.zip"
    )
```

- [ ] **Step 4: Run tests to verify pass**

Run: `python3 -m unittest tests.test_binance.BinanceTest -v`

Expected: PASS.

### Task 2: Archive Download Helpers

**Files:**
- Modify: `src/hca_backtest/downloader.py`
- Modify: `tests/test_downloader.py`

- [ ] **Step 1: Write failing tests for mark-price and aggregate-trade downloads**

Append these tests to `tests/test_downloader.py` inside `DownloaderTest`:

```python
    def test_download_mark_price_month_unzips_csv_to_expected_directory(self):
        with TemporaryDirectory() as tmp:
            archive = make_zip_bytes("BTCUSDT-1m-2026-04.csv", b"open_time,open,high,low,close\n")
            http = FakeHTTP(
                {
                    "https://data.binance.vision/data/futures/um/monthly/markPriceKlines/"
                    "BTCUSDT/1m/BTCUSDT-1m-2026-04.zip": archive
                }
            )

            path = downloader.download_mark_price_month(2026, 4, Path(tmp), http=http)

            self.assertEqual(path, Path(tmp) / "binance" / "mark_price" / "BTCUSDT-1m-2026-04.csv")
            self.assertEqual(path.read_bytes(), b"open_time,open,high,low,close\n")

    def test_download_agg_trades_month_unzips_csv_to_expected_directory(self):
        with TemporaryDirectory() as tmp:
            archive = make_zip_bytes("BTCUSDT-aggTrades-2026-04.csv", b"agg_trade_id,price,quantity\n")
            http = FakeHTTP(
                {
                    "https://data.binance.vision/data/futures/um/monthly/aggTrades/"
                    "BTCUSDT/BTCUSDT-aggTrades-2026-04.zip": archive
                }
            )

            path = downloader.download_agg_trades_month(2026, 4, Path(tmp), http=http)

            self.assertEqual(path, Path(tmp) / "binance" / "agg_trades" / "BTCUSDT-aggTrades-2026-04.csv")
            self.assertEqual(path.read_bytes(), b"agg_trade_id,price,quantity\n")
```

- [ ] **Step 2: Run tests to verify failure**

Run: `python3 -m unittest tests.test_downloader.DownloaderTest -v`

Expected: FAIL because `download_mark_price_month` and `download_agg_trades_month` do not exist.

- [ ] **Step 3: Refactor ZIP extraction and implement downloads**

Modify imports in `src/hca_backtest/downloader.py`:

```python
from src.hca_backtest.binance import (
    build_monthly_agg_trades_url,
    build_monthly_kline_url,
    build_monthly_mark_price_kline_url,
)
```

Add helper above `download_binance_month`:

```python
def _read_first_zip_member(content: bytes) -> bytes:
    with NamedTemporaryFile(suffix=".zip") as tmp:
        tmp.write(content)
        tmp.flush()
        with zipfile.ZipFile(tmp.name) as archive:
            member = archive.namelist()[0]
            return archive.read(member)
```

Change `download_binance_month` to use the helper:

```python
    csv_bytes = _read_first_zip_member(content)
```

Add new functions after `download_binance_month`:

```python
def download_mark_price_month(
    year: int,
    month: int,
    output_root: Path,
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    http=None,
) -> Path:
    url = build_monthly_mark_price_kline_url(symbol, interval, year, month)
    content = _read_url(url, http=http)
    csv_bytes = _read_first_zip_member(content)
    output_path = output_root / "binance" / "mark_price" / f"{symbol}-{interval}-{year:04d}-{month:02d}.csv"
    return _write_bytes(output_path, csv_bytes)


def download_agg_trades_month(
    year: int,
    month: int,
    output_root: Path,
    symbol: str = "BTCUSDT",
    http=None,
) -> Path:
    url = build_monthly_agg_trades_url(symbol, year, month)
    content = _read_url(url, http=http)
    csv_bytes = _read_first_zip_member(content)
    output_path = output_root / "binance" / "agg_trades" / f"{symbol}-aggTrades-{year:04d}-{month:02d}.csv"
    return _write_bytes(output_path, csv_bytes)
```

- [ ] **Step 4: Run tests to verify pass**

Run: `python3 -m unittest tests.test_downloader.DownloaderTest -v`

Expected: PASS.

### Task 3: Month Inference And Skip Behavior

**Files:**
- Modify: `src/hca_backtest/downloader.py`
- Modify: `tests/test_downloader.py`

- [ ] **Step 1: Write failing tests**

Append these tests to `tests/test_downloader.py` inside `DownloaderTest`:

```python
    def test_infer_polymarket_months_from_monthly_market_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            monthly = root / "polymarket" / "monthly"
            monthly.mkdir(parents=True)
            (monthly / "markets-2026-04.json").write_text("[]", encoding="utf-8")
            (monthly / "markets-2025-09.json").write_text("[]", encoding="utf-8")
            (monthly / "events-2025-09.json").write_text("[]", encoding="utf-8")

            months = downloader.infer_polymarket_months(root)

            self.assertEqual(months, [(2025, 9), (2026, 4)])

    def test_month_range_is_inclusive(self):
        months = downloader.month_range("2025-12", "2026-02")

        self.assertEqual(months, [(2025, 12), (2026, 1), (2026, 2)])

    def test_download_monthly_file_skips_existing_file_without_force(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = root / "binance" / "mark_price" / "BTCUSDT-1m-2026-04.csv"
            existing.parent.mkdir(parents=True)
            existing.write_text("already here", encoding="utf-8")

            path, downloaded = downloader.download_mark_price_month_if_needed(
                2026,
                4,
                root,
                force=False,
                http=FakeHTTP({}),
            )

            self.assertEqual(path, existing)
            self.assertFalse(downloaded)
            self.assertEqual(existing.read_text(encoding="utf-8"), "already here")
```

- [ ] **Step 2: Run tests to verify failure**

Run: `python3 -m unittest tests.test_downloader.DownloaderTest -v`

Expected: FAIL because month and skip helper functions do not exist.

- [ ] **Step 3: Implement month and skip helpers**

Add imports:

```python
import re
```

Add functions near other helpers in `src/hca_backtest/downloader.py`:

```python
def month_range(start_month: str, end_month: str) -> list[tuple[int, int]]:
    start_year, start_mon = [int(part) for part in start_month.split("-")]
    end_year, end_mon = [int(part) for part in end_month.split("-")]
    months: list[tuple[int, int]] = []
    year, month = start_year, start_mon
    while (year, month) <= (end_year, end_mon):
        months.append((year, month))
        month += 1
        if month == 13:
            year += 1
            month = 1
    return months


def infer_polymarket_months(output_root: Path) -> list[tuple[int, int]]:
    monthly_dir = output_root / "polymarket" / "monthly"
    months: list[tuple[int, int]] = []
    for path in monthly_dir.glob("markets-*.json"):
        match = re.fullmatch(r"markets-(\d{4})-(\d{2})\.json", path.name)
        if match:
            months.append((int(match.group(1)), int(match.group(2))))
    return sorted(set(months))


def _mark_price_output_path(output_root: Path, symbol: str, interval: str, year: int, month: int) -> Path:
    return output_root / "binance" / "mark_price" / f"{symbol}-{interval}-{year:04d}-{month:02d}.csv"


def _agg_trades_output_path(output_root: Path, symbol: str, year: int, month: int) -> Path:
    return output_root / "binance" / "agg_trades" / f"{symbol}-aggTrades-{year:04d}-{month:02d}.csv"


def download_mark_price_month_if_needed(
    year: int,
    month: int,
    output_root: Path,
    symbol: str = "BTCUSDT",
    interval: str = "1m",
    force: bool = False,
    http=None,
) -> tuple[Path, bool]:
    output_path = _mark_price_output_path(output_root, symbol, interval, year, month)
    if output_path.exists() and not force:
        return output_path, False
    return download_mark_price_month(year, month, output_root, symbol=symbol, interval=interval, http=http), True


def download_agg_trades_month_if_needed(
    year: int,
    month: int,
    output_root: Path,
    symbol: str = "BTCUSDT",
    force: bool = False,
    http=None,
) -> tuple[Path, bool]:
    output_path = _agg_trades_output_path(output_root, symbol, year, month)
    if output_path.exists() and not force:
        return output_path, False
    return download_agg_trades_month(year, month, output_root, symbol=symbol, http=http), True
```

Update `download_mark_price_month` and `download_agg_trades_month` to use `_mark_price_output_path` and `_agg_trades_output_path`.

- [ ] **Step 4: Run tests to verify pass**

Run: `python3 -m unittest tests.test_downloader.DownloaderTest -v`

Expected: PASS.

### Task 4: Funding Range Pagination

**Files:**
- Modify: `src/hca_backtest/downloader.py`
- Modify: `tests/test_downloader.py`

- [ ] **Step 1: Write failing funding-range test**

Append this test to `tests/test_downloader.py` inside `DownloaderTest`:

```python
    def test_download_funding_history_range_paginates_and_dedupes(self):
        with TemporaryDirectory() as tmp:
            first_url = (
                "https://fapi.binance.com/fapi/v1/fundingRate?"
                "symbol=BTCUSDT&startTime=1756684800000&endTime=1756944000000&limit=2"
            )
            second_url = (
                "https://fapi.binance.com/fapi/v1/fundingRate?"
                "symbol=BTCUSDT&startTime=1756742400001&endTime=1756944000000&limit=2"
            )
            http = FakeHTTP(
                {
                    first_url: json.dumps(
                        [
                            {"fundingTime": 1756684800000, "fundingRate": "0.0001"},
                            {"fundingTime": 1756742400000, "fundingRate": "0.0002"},
                        ]
                    ).encode(),
                    second_url: json.dumps(
                        [
                            {"fundingTime": 1756742400000, "fundingRate": "0.0002"},
                            {"fundingTime": 1756771200000, "fundingRate": "0.0003"},
                        ]
                    ).encode(),
                }
            )

            path = downloader.download_funding_history_range(
                Path(tmp),
                "2025-09",
                "2025-09",
                symbol="BTCUSDT",
                limit=2,
                http=http,
            )

            rows = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(path.name, "BTCUSDT-funding-2025-09-to-2025-09.json")
            self.assertEqual([row["fundingTime"] for row in rows], [1756684800000, 1756742400000, 1756771200000])
```

- [ ] **Step 2: Run tests to verify failure**

Run: `python3 -m unittest tests.test_downloader.DownloaderTest -v`

Expected: FAIL because `download_funding_history_range` does not exist.

- [ ] **Step 3: Implement funding pagination**

Add import:

```python
from datetime import date, datetime, timedelta, timezone
```

If `date` and `timedelta` are already imported, expand the existing import line.

Add helpers:

```python
def _month_start_ms(month_key: str) -> int:
    year, month = [int(part) for part in month_key.split("-")]
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp() * 1000)


def _month_after_ms(month_key: str) -> int:
    year, month = [int(part) for part in month_key.split("-")]
    if month == 12:
        year += 1
        month = 1
    else:
        month += 1
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp() * 1000)
```

Add function:

```python
def download_funding_history_range(
    output_root: Path,
    start_month: str,
    end_month: str,
    symbol: str = "BTCUSDT",
    limit: int = 1000,
    http=None,
) -> Path:
    start_ms = _month_start_ms(start_month)
    end_ms = _month_after_ms(end_month)
    cursor = start_ms
    rows_by_time: dict[int, dict] = {}

    while cursor < end_ms:
        query = urlencode({"symbol": symbol, "startTime": cursor, "endTime": end_ms, "limit": limit})
        content = _read_url(f"{BINANCE_FUNDING_URL}?{query}", http=http)
        page = json.loads(content.decode("utf-8"))
        if not page:
            break
        for row in page:
            funding_time = int(row["fundingTime"])
            if start_ms <= funding_time < end_ms:
                rows_by_time[funding_time] = row
        max_time = max(int(row["fundingTime"]) for row in page)
        next_cursor = max_time + 1
        if next_cursor <= cursor:
            break
        cursor = next_cursor
        if len(page) < limit:
            break

    rows = [rows_by_time[key] for key in sorted(rows_by_time)]
    output_path = output_root / "binance" / "funding" / f"{symbol}-funding-{start_month}-to-{end_month}.json"
    return _write_bytes(output_path, json.dumps(rows).encode("utf-8"))
```

- [ ] **Step 4: Run tests to verify pass**

Run: `python3 -m unittest tests.test_downloader.DownloaderTest -v`

Expected: PASS.

### Task 5: Orchestration Script

**Files:**
- Create: `scripts/download_backtest_missing_data.py`
- Create: `tests/test_download_backtest_missing_data.py`

- [ ] **Step 1: Write failing script tests**

Create `tests/test_download_backtest_missing_data.py`:

```python
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts import download_backtest_missing_data as script


class DownloadBacktestMissingDataScriptTest(unittest.TestCase):
    def test_main_downloads_inferred_months_and_funding_range(self):
        calls = []

        def mark(year, month, raw_dir, force=False):
            calls.append(("mark", year, month, raw_dir, force))
            return raw_dir / "binance" / "mark_price" / f"BTCUSDT-1m-{year:04d}-{month:02d}.csv", True

        def agg(year, month, raw_dir, force=False):
            calls.append(("agg", year, month, raw_dir, force))
            return raw_dir / "binance" / "agg_trades" / f"BTCUSDT-aggTrades-{year:04d}-{month:02d}.csv", False

        with TemporaryDirectory() as tmp:
            raw_dir = Path(tmp)
            with patch.object(script.downloader, "infer_polymarket_months", return_value=[(2025, 9), (2025, 10)]), \
                patch.object(script.downloader, "download_mark_price_month_if_needed", side_effect=mark), \
                patch.object(script.downloader, "download_agg_trades_month_if_needed", side_effect=agg), \
                patch.object(script.downloader, "download_funding_history_range", return_value=raw_dir / "funding.json"):
                code = script.main(["--raw-dir", str(raw_dir)])

        self.assertEqual(code, 0)
        self.assertEqual(calls[0][:3], ("mark", 2025, 9))
        self.assertEqual(calls[1][:3], ("agg", 2025, 9))
        self.assertEqual(calls[2][:3], ("mark", 2025, 10))
        self.assertEqual(calls[3][:3], ("agg", 2025, 10))

    def test_select_months_from_explicit_range(self):
        months = script.select_months([(2025, 9)], "2025-12", "2026-02")

        self.assertEqual(months, [(2025, 12), (2026, 1), (2026, 2)])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run tests to verify failure**

Run: `python3 -m unittest tests.test_download_backtest_missing_data -v`

Expected: FAIL because `scripts/download_backtest_missing_data.py` does not exist.

- [ ] **Step 3: Implement the script**

Create `scripts/download_backtest_missing_data.py`:

```python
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
        description="Download missing Binance mark-price, aggTrades, and funding data for HCA backtests."
    )
    parser.add_argument("--raw-dir", default="data/raw", help="Raw data root.")
    parser.add_argument("--start-month", help="Explicit start month, YYYY-MM.")
    parser.add_argument("--end-month", help="Explicit end month, YYYY-MM.")
    parser.add_argument("--force", action="store_true", help="Re-download files that already exist.")
    args = parser.parse_args(argv)

    raw_dir = Path(args.raw_dir)
    months = select_months(
        downloader.infer_polymarket_months(raw_dir),
        args.start_month,
        args.end_month,
    )
    if not months:
        print(f"no months found under {raw_dir / 'polymarket' / 'monthly'}")
        return 1

    print("months:", ", ".join(_month_key(month) for month in months))
    downloaded = []
    skipped = []
    failed = []

    for year, month in months:
        label = f"{year:04d}-{month:02d}"
        for kind, func in (
            ("mark-price", downloader.download_mark_price_month_if_needed),
            ("aggTrades", downloader.download_agg_trades_month_if_needed),
        ):
            try:
                path, did_download = func(year, month, raw_dir, force=args.force)
            except Exception as exc:
                failed.append((kind, label, str(exc)))
                print(f"FAILED {kind} {label}: {exc}")
                continue
            if did_download:
                downloaded.append(path)
                print(f"downloaded {kind} {label}: {path}")
            else:
                skipped.append(path)
                print(f"skipped existing {kind} {label}: {path}")

    start = _month_key(months[0])
    end = _month_key(months[-1])
    try:
        funding_path = downloader.download_funding_history_range(raw_dir, start, end)
        downloaded.append(funding_path)
        print(f"downloaded funding {start} to {end}: {funding_path}")
    except Exception as exc:
        failed.append(("funding", f"{start}-to-{end}", str(exc)))
        print(f"FAILED funding {start} to {end}: {exc}")

    print(f"summary: downloaded={len(downloaded)} skipped={len(skipped)} failed={len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run script tests to verify pass**

Run: `python3 -m unittest tests.test_download_backtest_missing_data -v`

Expected: PASS.

### Task 6: Full Verification

**Files:**
- No new files.

- [ ] **Step 1: Run focused downloader tests**

Run: `python3 -m unittest tests.test_binance tests.test_downloader tests.test_download_backtest_missing_data -v`

Expected: PASS.

- [ ] **Step 2: Run full test suite**

Run: `python3 -m unittest discover -v`

Expected: PASS.

- [ ] **Step 3: Run script help smoke test**

Run: `python3 scripts/download_backtest_missing_data.py --help`

Expected: Shows options for `--raw-dir`, `--start-month`, `--end-month`, and `--force`.

- [ ] **Step 4: Optional real download command**

Run only when network access is approved:

```bash
python3 scripts/download_backtest_missing_data.py --raw-dir data/raw
```

Expected: downloads or skips mark-price and aggregate-trade files for September 2025 through April 2026, writes `data/raw/binance/funding/BTCUSDT-funding-2025-09-to-2026-04.json`, and exits with status 0.

## Plan Self-Review

- Spec coverage: The plan covers mark-price archives, aggTrades archives, full-window funding, month inference, skip/force behavior, summary output, and tests.
- Placeholder scan: No placeholders or vague implementation steps remain.
- Type consistency: Month tuples use `tuple[int, int]`; downloader skip helpers return `tuple[Path, bool]`; script orchestration uses those signatures consistently.
