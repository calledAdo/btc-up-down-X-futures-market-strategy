import argparse
from bisect import bisect_left
from datetime import datetime, timezone
from pathlib import Path

from src.hca_backtest.downloader import (
    download_polymarket_market_search,
    download_polymarket_markets_for_series_slug,
    download_polymarket_prices_for_markets,
    download_polymarket_series,
)
from src.hca_backtest.backtest import BacktestParams, run_candidates
from src.hca_backtest.backtest_io import write_backtest_rows_csv
from src.hca_backtest.data_window import build_trade_context
from src.hca_backtest.io import (
    load_candles_csv,
    load_entry_candidates_csv,
    load_funding_csv,
    load_funding_json,
    load_joined_snapshots_csv,
    load_markets_json,
    load_markets_union,
    load_price_history_json,
)
from src.hca_backtest.joiner import build_joined_snapshots, write_snapshots_csv
from src.hca_backtest.har_forecast import forecast_sigma_by_day, load_har_model_json
from src.hca_backtest.har_variant_audit import run_har_variant_audit
from src.hca_backtest.intraday_curve import load_intraday_curve_shares
from src.hca_backtest.har_rv import (
    MONTHLY_LOOKBACK,
    aggregate_5min_closes,
    build_feature_context,
    daily_realized_variance,
    polymarket_window_realized_variance,
)
from src.hca_backtest.lockbox import V41_SPLIT, compute_split
from src.hca_backtest.market_files import build_market_metadata, build_market_rows, write_market_csv, write_market_metadata
from src.hca_backtest.models import PolymarketMarket
from src.hca_backtest.reporter import bucket_results, format_report
from src.hca_backtest.risk_envelope import RiskEnvelopeConfig
from src.hca_backtest.scanner import scan_entry_candidates, write_entry_candidates_csv
from src.hca_backtest.entry_timing import EntryTimingConfig, select_entries, write_selected_entries_csv
from src.hca_backtest.volatility_audit import (
    build_ai_multiplier_sensitivity,
    build_volatility_audit,
    summarize_volatility_audit,
    write_ai_multiplier_sensitivity_csv,
    write_volatility_audit_csv,
)
from src.hca_backtest.z_audit import (
    build_checkpoint_z_audit_rows,
    build_daily_z_audit_rows,
    load_z_audit_model_json,
    summarize_daily_z_audit,
    write_config_json,
    write_checkpoint_z_audit_csv,
    write_daily_z_audit_csv,
    write_summary_csv,
    z_to_filename,
)
from src.hca_backtest.time_utils import ET


# The CLI currently consumes local files only. Separate downloader commands will
# be added later so we can keep fetching, normalization, and joining testable.
RAW_DATA_HELP = """Expected raw Binance and Polymarket files:
  data/raw/binance/spot/BTCUSDT-1m-YYYY-MM.csv
  data/raw/binance/futures_um/BTCUSDT-1m-YYYY-MM.csv
  data/raw/binance/funding/BTCUSDT-funding.csv
  data/raw/polymarket/markets.json
  data/raw/polymarket/prices/<market_id>-up.json
  data/raw/polymarket/prices/<market_id>-down.json
"""


# Construct the top-level argument parser. Keeping this in a function makes the
# CLI easy to test without spawning a subprocess.
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hca-backtest",
        description="Build and analyze HCA strategy historical research datasets.",
        epilog=RAW_DATA_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command")
    build = subparsers.add_parser(
        "build-snapshots",
        help="Join raw Binance and Polymarket files into research snapshots.",
        description="Join raw Binance and Polymarket files into one snapshot CSV.",
    )
    build.add_argument("--raw-dir", default="data/raw", help="Directory containing raw input files.")
    build.add_argument(
        "--output",
        default="data/processed/joined_snapshots.csv",
        help="Output CSV path for joined snapshots.",
    )
    build.add_argument(
        "--har-betas",
        default="data/processed/har_betas.json",
        help="Frozen HAR-RV beta JSON used for snapshot volatility.",
    )
    build.add_argument(
        "--sigma-z",
        type=float,
        default=1.0,
        help="Conservative σ band z-multiplier (spec §4.4). 1.0 is the default.",
    )
    build.add_argument(
        "--ai-multiplier",
        type=float,
        default=1.0,
        help=(
            "AI regime σ multiplier (spec §4.4). 1.0 = normal trading day and is "
            "the right default for historical backtests where the live AI gate "
            "cannot actually be queried. Use 1.5–2.0 for event-driven stress, "
            "3.0–4.0 for crisis stress."
        ),
    )
    market_files = subparsers.add_parser(
        "build-market-files",
        help="Write one Binance/Polymarket per-minute CSV per daily market.",
        description=(
            "Build market_slug.csv files containing one row per Binance 1-minute "
            "candle from the market's ET-noon open through, but not including, "
            "its ET-noon resolution candle."
        ),
    )
    market_files.add_argument("--raw-dir", default="data/raw", help="Directory containing raw input files.")
    market_files.add_argument(
        "--output-dir",
        default="data/processed/binance_polymarket",
        help="Processed output root. Files are written under <output-dir>/<run-id>/<YYYY-MM>/.",
    )
    market_files.add_argument(
        "--run-id",
        help="Optional run folder name. Defaults to the current UTC timestamp.",
    )
    market_files.add_argument(
        "--har-betas",
        default="data/processed/har_betas.json",
        help="Frozen HAR beta JSON used for per-row volatility displacement bands.",
    )
    market_files.add_argument(
        "--sigma-z",
        type=float,
        default=0.25,
        help="Conservative z multiplier for per-row volatility displacement bands.",
    )
    market_files.add_argument(
        "--intraday-curve",
        help=(
            "Optional intraday_variance_curve.json. When set, sigma_remaining "
            "uses the empirical remaining variance share instead of uniform sqrt-time scaling."
        ),
    )
    scan = subparsers.add_parser(
        "scan-candidates",
        help="Scan joined snapshots into candidate trade entries.",
        description="Compute Source 2 signals and write entry candidate CSV rows.",
    )
    scan.add_argument("--raw-dir", default="data/raw", help="Directory containing raw Binance files.")
    scan.add_argument(
        "--snapshots",
        default="data/processed/joined_snapshots.csv",
        help="Joined snapshots CSV to scan.",
    )
    scan.add_argument(
        "--output",
        default="data/processed/entry_candidates.csv",
        help="Output CSV path for candidate entries.",
    )
    scan.add_argument("--source1-edge-threshold", type=float, default=0.0)
    scan.add_argument("--excursion-threshold-pct", type=float, default=0.0)
    scan.add_argument("--signal-c-window", type=int, default=20)
    scan.add_argument("--rsi-period", type=int, default=14)
    scan.add_argument("--funding-window", type=int, default=30)
    select = subparsers.add_parser(
        "select-entries",
        help="Select one timed entry per market from broad candidate moments.",
        description=(
            "Apply the entry-timing boundary to scanner candidates. This keeps "
            "the raw entry_candidates.csv broad, then writes selected_entries.csv "
            "with at most one entry per market. No maximum-stretch cutoff is used."
        ),
    )
    select.add_argument(
        "--candidates",
        default="data/processed/entry_candidates.csv",
        help="Candidate CSV from scan-candidates.",
    )
    select.add_argument(
        "--output",
        default="data/processed/selected_entries.csv",
        help="Output CSV path for selected entries.",
    )
    select.add_argument("--min-stretch", type=float, default=1.0)
    select.add_argument("--hedge-price-cap", type=float, default=0.95)
    select.add_argument("--selection-mode", choices=["first", "best"], default="first")
    select.add_argument("--budget", type=float, default=1000.0)
    select.add_argument("--excursion-quantile", type=float, default=0.95)
    select.add_argument("--excursion-paths", type=int, default=2000)
    select.add_argument("--excursion-steps-per-hour", type=int, default=12)
    select.add_argument("--max-leverage", type=float, default=20.0)
    select.add_argument("--min-leverage", type=float, default=2.0)
    select.add_argument("--liq-buffer", type=float, default=1.2)
    select.add_argument("--stop-buffer", type=float, default=1.1)
    select.add_argument("--maintenance-margin-rate", type=float, default=0.004)
    audit_vol = subparsers.add_parser(
        "volatility-audit",
        help="Compare frozen HAR σ bands with realized daily BTC movement.",
        description=(
            "Build a per-market volatility audit from joined snapshots and raw "
            "spot 1-minute candles. This is descriptive only; it does not run "
            "the Stage 4 excursion/survival gate."
        ),
    )
    audit_vol.add_argument("--raw-dir", default="data/raw", help="Directory containing raw Binance files.")
    audit_vol.add_argument(
        "--snapshots",
        default="data/processed/joined_snapshots.csv",
        help="Joined snapshots CSV to audit.",
    )
    audit_vol.add_argument(
        "--output",
        default="data/processed/volatility_audit.csv",
        help="Output CSV path for volatility-audit rows.",
    )
    audit_vol.add_argument(
        "--sensitivity-output",
        help=(
            "Output CSV path for hypothetical AI-multiplier sensitivity. "
            "Defaults to <output stem>_ai_sensitivity.csv."
        ),
    )
    audit_vol.add_argument(
        "--ai-multipliers",
        default="1.0,1.5,2.0,3.0,4.0",
        help=(
            "Comma-separated hypothetical AI σ multipliers for sensitivity only. "
            "These do not claim the live AI gate knew those regimes historically."
        ),
    )
    z_audit = subparsers.add_parser(
        "z-audit",
        help="Audit candidate HAR z values against futures noon-to-noon max displacement.",
        description=(
            "Write one daily CSV per z plus a summary CSV under "
            "data/processed/z_audit/<run-id>. The default target period is the "
            "v4.1 research window after beta fitting: 2025-04-01 through 2025-11-30."
        ),
    )
    z_audit.add_argument("--raw-dir", default="data/raw", help="Directory containing raw Binance files.")
    z_audit.add_argument(
        "--har-betas",
        default="data/processed/har_betas.json",
        help="Frozen HAR-RV beta JSON.",
    )
    z_audit.add_argument(
        "--output-dir",
        default="data/processed/z_audit",
        help="Processed output root. Files are written under <output-dir>/<run-id>/.",
    )
    z_audit.add_argument("--run-id", help="Optional run folder name. Defaults to current UTC timestamp.")
    z_audit.add_argument("--start", default="2025-04-01", help="Target market-day start YYYY-MM-DD.")
    z_audit.add_argument("--end", default="2025-11-30", help="Target market-day end YYYY-MM-DD.")
    z_audit.add_argument("--z-values", default="0,0.25,0.5,0.75,1.0,1.25,1.5")
    z_audit.add_argument(
        "--checkpoint-minutes-to-resolution",
        default="1440,1200,600,360,180,60,15",
        help=(
            "Comma-separated checkpoint minutes remaining to resolution. "
            "Default covers 24h, 20h, 10h, 6h, 3h, 1h, and 15m."
        ),
    )
    har_variant_audit = subparsers.add_parser(
        "har-variant-audit",
        help="Compare plain/asymmetric/split HAR-RV variants on forecast loss and displacement bands.",
    )
    har_variant_audit.add_argument("--raw-dir", default="data/raw", help="Directory containing raw Binance files.")
    har_variant_audit.add_argument(
        "--output-dir",
        default="data/processed/har_variant_audit",
        help="Processed output root. Files are written under <output-dir>/<run-id>/.",
    )
    har_variant_audit.add_argument("--run-id", help="Optional run folder name. Defaults to current UTC timestamp.")
    har_variant_audit.add_argument("--fit-start", default="2021-11-02")
    har_variant_audit.add_argument("--fit-end", default="2025-03-31")
    har_variant_audit.add_argument("--research-start", default="2025-04-01")
    har_variant_audit.add_argument("--research-end", default="2025-11-30")
    har_variant_audit.add_argument("--validation-start", default="2025-12-01")
    har_variant_audit.add_argument("--validation-end", default="2026-02-21")
    har_variant_audit.add_argument("--z-values", default="0.25")
    download_poly = subparsers.add_parser(
        "download-polymarket",
        help="Download Polymarket BTC Up/Down metadata and price history.",
        description="Use Gamma search to find BTC Up/Down markets and CLOB price history.",
    )
    download_poly.add_argument("--raw-dir", default="data/raw", help="Directory to write raw files.")
    download_poly.add_argument(
        "--query",
        default="bitcoin up down",
        help="Gamma search query used to find the market family.",
    )
    download_poly.add_argument("--limit", type=int, default=500, help="Gamma search result limit.")
    download_poly.add_argument(
        "--max-markets",
        type=int,
        default=10,
        help="Maximum normalized BTC Up/Down markets to fetch price history for.",
    )
    download_poly.add_argument(
        "--download-all-prices",
        action="store_true",
        help="Fetch price history for every normalized market after date filtering.",
    )
    download_poly.add_argument("--start-date", help="Keep markets closing on/after YYYY-MM-DD.")
    download_poly.add_argument("--end-date", help="Keep markets opening on/before YYYY-MM-DD.")
    download_poly.add_argument(
        "--month-key",
        help="Optional YYYY-MM key for writing monthly metadata and price folders.",
    )
    download_poly.add_argument(
        "--price-fidelity",
        type=int,
        default=15,
        help="Polymarket price-history fidelity in minutes. Use 1 for minute-level histories.",
    )
    download_poly.add_argument(
        "--series-slug",
        help="Prefer exact Gamma series discovery, e.g. btc-up-or-down-daily.",
    )
    download_poly.add_argument(
        "--closed-events",
        "--closed",
        action="store_true",
        dest="closed_events",
        help="Fetch closed historical events for a series. Use this for backtesting old date ranges.",
    )
    backtest = subparsers.add_parser(
        "backtest-trades",
        help="Run sizing + excursion gate + path simulator on scanner candidates.",
        description="Walk each candidate through sizing, the excursion gate, and the path simulator, then write a result CSV and a per-split survival report.",
    )
    backtest.add_argument("--raw-dir", default="data/raw", help="Raw Binance file root.")
    backtest.add_argument(
        "--candidates",
        default="data/processed/entry_candidates.csv",
        help="Entry-candidate CSV from scan-candidates.",
    )
    backtest.add_argument(
        "--output",
        default="data/processed/backtest_rows.csv",
        help="Output CSV for BacktestRow records.",
    )
    backtest.add_argument("--budget", type=float, default=1000.0)
    backtest.add_argument("--leverage", type=float, default=10.0)
    backtest.add_argument("--stop-distance", type=float, default=0.02)
    backtest.add_argument("--leverage-mode", choices=["fixed", "derived"], default="fixed")
    backtest.add_argument("--max-leverage", type=float, default=20.0)
    backtest.add_argument("--min-leverage", type=float, default=2.0)
    backtest.add_argument("--liq-buffer", type=float, default=1.2)
    backtest.add_argument("--stop-buffer", type=float, default=1.1)
    backtest.add_argument("--excursion-quantile", type=float, default=0.95)
    backtest.add_argument("--excursion-paths", type=int, default=2000)
    backtest.add_argument("--danger-from", default="source2",
                          help="'source2' to use the candidate's score, or 'fixed:<v>'.")
    backtest.add_argument("--split-start", help="Split window start YYYY-MM-DD (for report).")
    backtest.add_argument("--split-end", help="Split window end YYYY-MM-DD (for report).")
    backtest.add_argument(
        "--split-preset",
        choices=["v4.1", "ratio"],
        default="v4.1",
        help=(
            "Report split calendar. v4.1 uses the fixed analyst-approved "
            "lockbox calendar; ratio computes 60/20/20 over the candidate date range."
        ),
    )
    backtest.add_argument("--unlock-holdout", action="store_true",
                          help="Reveal the locked holdout column. Use only after lockbox.open_holdout_once.")
    download_series = subparsers.add_parser(
        "download-series",
        help="Download Polymarket series metadata for inspection.",
        description="Fetch Gamma /series metadata so we can identify the official BTC Up/Down series slug.",
    )
    download_series.add_argument("--raw-dir", default="data/raw", help="Directory to write raw files.")
    download_series.add_argument("--limit", type=int, default=500, help="Series result limit.")
    download_series.add_argument("--closed", action="store_true", help="Fetch closed series instead of open series.")
    download_series.add_argument("--slug", help="Optional exact series slug filter.")
    return parser


# Read every CSV in a kline directory and combine them into one candle list.
# Monthly Binance archives should be converted/unzipped into this folder first.
def _load_all_candles(directory: Path):
    candles = []
    for path in sorted(directory.glob("*.csv")):
        candles.extend(load_candles_csv(path))
    return candles


# Locate the funding history file. JSON is preferred because it mirrors the
# Binance API response, but CSV is supported for manually exported data.
def _funding_files(raw_dir: Path) -> list[Path]:
    funding_dir = raw_dir / "binance" / "funding"
    files = sorted(funding_dir.glob("*.json")) + sorted(funding_dir.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"no funding JSON or CSV found in {funding_dir}")
    return files


# Dispatch funding parsing by file extension and concatenate all monthly files
# under the funding directory. Earlier code returned only the first file, which
# silently dropped 7/8ths of the funding history at the current data scope.
def _load_funding(paths):
    if isinstance(paths, Path):
        paths = [paths]
    rates = []
    for path in paths:
        if path.suffix == ".csv":
            rates.extend(load_funding_csv(path))
        else:
            rates.extend(load_funding_json(path))
    return sorted(rates, key=lambda r: r.funding_time)


def _month_key_for_market(market: PolymarketMarket) -> str:
    return market.close_time_utc.strftime("%Y-%m")


def _price_history_path(raw_dir: Path, market: PolymarketMarket, side: str) -> Path:
    filename = f"{market.market_id}-{side}.json"
    month_scoped = raw_dir / "polymarket" / "prices" / _month_key_for_market(market) / filename
    if month_scoped.exists():
        return month_scoped
    return raw_dir / "polymarket" / "prices" / filename


def _date_start(value: str):
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def _date_end(value: str):
    return datetime.fromisoformat(value).replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)


def filter_markets_by_date_range(
    markets: list[PolymarketMarket], start_date: str | None, end_date: str | None
) -> list[PolymarketMarket]:
    start = _date_start(start_date) if start_date else None
    end = _date_end(end_date) if end_date else None
    filtered = []
    for market in markets:
        if start and market.close_time_utc < start:
            continue
        if end and market.open_time_utc > end:
            continue
        filtered.append(market)
    return filtered


# Build all joined snapshots from the expected local raw-data directory layout.
# The function returns the number of rows written so command-line users can
# immediately see whether data was actually joined.
def build_snapshots(
    raw_dir: Path,
    output: Path,
    snapshot_minutes: int = 15,
    har_betas_path: Path | None = None,
    sigma_z: float = 1.0,
    ai_multiplier: float = 1.0,
) -> int:
    # Spot candles drive Polymarket K/resolution; futures candles drive the
    # simulated leveraged leg. They must remain separate inputs.
    spot_candles = _load_all_candles(raw_dir / "binance" / "spot")
    futures_candles = _load_all_candles(raw_dir / "binance" / "futures_um")

    # Funding and market metadata are much smaller datasets, so loading them
    # fully into memory is fine for the MVP.
    funding_rates = _load_funding(_funding_files(raw_dir))

    # Prefer the monthly-union of market metadata when present (covers all
    # ~242 markets across the data window); fall back to the top-level
    # markets.json (which only carries ~30 entries) when monthly downloads
    # have not been done yet.
    monthly_dir = raw_dir / "polymarket" / "monthly"
    monthly_markets_files = sorted(monthly_dir.glob("markets-*.json"))
    if monthly_markets_files:
        markets = load_markets_union(monthly_markets_files)
    else:
        markets = load_markets_json(raw_dir / "polymarket" / "markets.json")

    har_model = load_har_model_json(har_betas_path or Path("data/processed/har_betas.json"))

    # Pre-compute σ_final per UTC date ONCE across the full futures series.
    # Previously the joiner recomputed this per-market — pure waste with ~242
    # markets. Now we pass the table in and the joiner just reads it.
    daily_rv = daily_realized_variance(aggregate_5min_closes(futures_candles))
    sigma_by_day = forecast_sigma_by_day(
        daily_rv, har_model, z=sigma_z, ai_multiplier=ai_multiplier,
    )

    snapshots = []
    skipped_missing_prices = 0
    for market in markets:
        # Price history filenames are keyed by our normalized market_id, with
        # one file per outcome. Prefer month-scoped folders, with a fallback to
        # the original shared cache layout for already-downloaded data.
        up_path = _price_history_path(raw_dir, market, "up")
        down_path = _price_history_path(raw_dir, market, "down")
        if not up_path.exists() or not down_path.exists():
            skipped_missing_prices += 1
            continue

        snapshots.extend(
            build_joined_snapshots(
                market=market,
                spot_candles=spot_candles,
                futures_candles=futures_candles,
                funding_rates=funding_rates,
                up_prices=load_price_history_json(up_path),
                down_prices=load_price_history_json(down_path),
                har_model=har_model,
                snapshot_minutes=snapshot_minutes,
                sigma_z=sigma_z,
                ai_multiplier=ai_multiplier,
                sigma_by_day=sigma_by_day,
            )
        )
    print(f"markets considered: {len(markets)}; "
          f"skipped (missing price files): {skipped_missing_prices}; "
          f"snapshots generated: {len(snapshots)}")

    # Create the processed output folder on demand so first-time users can run
    # the command without manual directory setup.
    output.parent.mkdir(parents=True, exist_ok=True)
    write_snapshots_csv(str(output), snapshots)
    return len(snapshots)


def _load_polymarket_markets(raw_dir: Path) -> list[PolymarketMarket]:
    monthly_dir = raw_dir / "polymarket" / "monthly"
    monthly_markets_files = sorted(monthly_dir.glob("markets-*.json"))
    if monthly_markets_files:
        return load_markets_union(monthly_markets_files)
    return load_markets_json(raw_dir / "polymarket" / "markets.json")


def _window_candles(candles, candle_times, market: PolymarketMarket):
    start = bisect_left(candle_times, market.open_time_utc)
    end = bisect_left(candle_times, market.close_time_utc)
    return candles[start:end]


def _window_candles_with_lookback(candles, candle_times, market: PolymarketMarket, lookback_minutes: int):
    from datetime import timedelta

    lookback_start = market.open_time_utc - timedelta(minutes=lookback_minutes)
    start = bisect_left(candle_times, lookback_start)
    end = bisect_left(candle_times, market.close_time_utc)
    return candles[start:end]


def _window_funding(rates, funding_times, market: PolymarketMarket):
    start = max(0, bisect_left(funding_times, market.open_time_utc) - 1)
    end = bisect_left(funding_times, market.close_time_utc)
    return rates[start:end]


def _window_funding_with_lookback(rates, funding_times, market: PolymarketMarket, lookback_prints: int):
    start = max(0, bisect_left(funding_times, market.open_time_utc) - lookback_prints)
    end = bisect_left(funding_times, market.close_time_utc)
    return rates[start:end]


def build_market_files(
    raw_dir: Path,
    output_dir: Path,
    run_id: str | None = None,
    har_betas_path: Path | None = None,
    sigma_z: float = 0.25,
    intraday_curve_path: Path | None = None,
) -> dict[str, int | Path]:
    spot_candles = sorted(_load_all_candles(raw_dir / "binance" / "spot"), key=lambda candle: candle.open_time)
    futures_candles = sorted(
        _load_all_candles(raw_dir / "binance" / "futures_um"),
        key=lambda candle: candle.open_time,
    )
    mark_candles = sorted(_load_all_candles(raw_dir / "binance" / "mark_price"), key=lambda candle: candle.open_time)
    spot_times = [candle.open_time for candle in spot_candles]
    futures_times = [candle.open_time for candle in futures_candles]
    mark_times = [candle.open_time for candle in mark_candles]
    funding_rates = _load_funding(_funding_files(raw_dir))
    funding_times = [rate.funding_time for rate in funding_rates]
    markets = _load_polymarket_markets(raw_dir)
    har_model = load_z_audit_model_json(har_betas_path or Path("data/processed/har_betas.json"))
    intraday_curve_shares = (
        load_intraday_curve_shares(intraday_curve_path)
        if intraday_curve_path is not None
        else None
    )
    daily_rv = polymarket_window_realized_variance(aggregate_5min_closes(futures_candles))
    ordered_rv = sorted(daily_rv, key=lambda row: row.day)
    rv_index = {row.day: index for index, row in enumerate(ordered_rv)}

    def volatility_for_market(market: PolymarketMarket):
        market_day = market.close_time_utc.astimezone(ET).date()
        index = rv_index.get(market_day)
        if index is None or index < MONTHLY_LOOKBACK:
            return None
        reference_idx = bisect_left(spot_times, market.open_time_utc)
        if reference_idx >= len(spot_candles) or spot_candles[reference_idx].open_time != market.open_time_utc:
            return None
        feature_context = build_feature_context(ordered_rv, index)
        args = (
            feature_context.rv_daily,
            feature_context.rv_weekly,
            feature_context.rv_monthly,
            feature_context.rv_minus_daily,
        )
        try:
            rv_forecast = max(
                har_model.forecast(
                    *args,
                    feature_context.realized_quarticity_daily,
                    feature_context.continuous_variance_daily,
                    feature_context.jump_variance_daily,
                ),
                0.0,
            )
        except TypeError:
            try:
                rv_forecast = max(har_model.forecast(*args, feature_context.realized_quarticity_daily), 0.0)
            except TypeError:
                rv_forecast = max(har_model.forecast(*args), 0.0)
        sigma_daily = (max(rv_forecast + sigma_z * har_model.residual_rmse, 0.0)) ** 0.5
        return {
            "rv_forecast": rv_forecast,
            "residual_rmse_variance_units": har_model.residual_rmse,
            "z": sigma_z,
            "sigma_daily": sigma_daily,
            "har_model": getattr(har_model, "model_name", "plain_har"),
            "har_betas_path": str(har_betas_path or Path("data/processed/har_betas.json")),
            "start_reference_price": spot_candles[reference_idx].close,
            "intraday_curve_path": str(intraday_curve_path) if intraday_curve_path else None,
            "intraday_curve_shares": intraday_curve_shares,
        }

    run_name = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output_root = output_dir / run_name
    written = 0
    skipped_missing_prices = 0
    skipped_empty = 0
    total_rows = 0

    for market in markets:
        up_path = _price_history_path(raw_dir, market, "up")
        down_path = _price_history_path(raw_dir, market, "down")
        if not up_path.exists() or not down_path.exists():
            skipped_missing_prices += 1
            continue
        volatility_forecast = volatility_for_market(market)
        rows = build_market_rows(
            market,
            spot_candles=_window_candles(spot_candles, spot_times, market),
            futures_candles=_window_candles_with_lookback(futures_candles, futures_times, market, 90),
            mark_candles=_window_candles(mark_candles, mark_times, market),
            funding_rates=_window_funding_with_lookback(funding_rates, funding_times, market, 30),
            up_prices=load_price_history_json(up_path),
            down_prices=load_price_history_json(down_path),
            volatility_forecast=volatility_forecast,
        )
        if not rows:
            skipped_empty += 1
            continue
        output_path = output_root / _month_key_for_market(market) / f"{market.market_slug}.csv"
        write_market_csv(output_path, rows)
        write_market_metadata(output_path.with_suffix(".meta.json"), build_market_metadata(market, volatility_forecast))
        written += 1
        total_rows += len(rows)

    return {
        "markets_considered": len(markets),
        "files_written": written,
        "rows_written": total_rows,
        "skipped_missing_prices": skipped_missing_prices,
        "skipped_empty": skipped_empty,
        "output_root": output_root,
    }


def backtest_trades(raw_dir: Path, candidates_path: Path, output: Path, args) -> int:
    """Run sizing + excursion + simulator over each candidate, write CSV, print report."""
    candidates = load_entry_candidates_csv(candidates_path)
    if not candidates:
        print("no candidates found")
        return 0

    print(f"loading futures, mark-price, spot, and funding from {raw_dir}")
    futures_candles = _load_all_candles(raw_dir / "binance" / "futures_um")
    mark_candles = _load_all_candles(raw_dir / "binance" / "mark_price")
    spot_candles = _load_all_candles(raw_dir / "binance" / "spot")
    funding = _load_funding(_funding_files(raw_dir))
    spot_by_time = {candle.open_time: candle for candle in spot_candles}
    print(f"loaded: {len(futures_candles)} futures, {len(mark_candles)} mark, "
          f"{len(spot_candles)} spot, {len(funding)} funding rows")

    params = BacktestParams(
        budget=args.budget,
        leverage=args.leverage,
        stop_distance_fraction=args.stop_distance,
        leverage_mode=args.leverage_mode,
        excursion_quantile=args.excursion_quantile,
        excursion_n_paths=args.excursion_paths,
        danger_from=args.danger_from,
        risk_envelope_config=RiskEnvelopeConfig(
            max_leverage=args.max_leverage,
            min_leverage=args.min_leverage,
            liq_buffer=args.liq_buffer,
            stop_buffer=args.stop_buffer,
        ),
    )

    def context_for(candidate):
        return build_trade_context(
            candidate,
            futures_candles=futures_candles,
            mark_candles=mark_candles,
            funding=funding,
            spot_candles_by_time=spot_by_time,
        )

    rows = run_candidates(candidates, context_for, params)
    write_backtest_rows_csv(output, rows)

    split = resolve_report_split(args, candidates)
    buckets = bucket_results(rows, split, holdout_unlocked=args.unlock_holdout)
    print()
    print(format_report(buckets))
    return len(rows)


def scan_candidates(raw_dir: Path, snapshots_path: Path, output: Path, args) -> int:
    snapshots = load_joined_snapshots_csv(snapshots_path)
    futures_candles = _load_all_candles(raw_dir / "binance" / "futures_um")
    funding_rates = _load_funding(_funding_files(raw_dir))
    candidates = scan_entry_candidates(
        snapshots,
        futures_candles,
        funding_rates=funding_rates,
        source1_edge_threshold=args.source1_edge_threshold,
        excursion_threshold_pct=args.excursion_threshold_pct,
        signal_c_window=args.signal_c_window,
        rsi_period=args.rsi_period,
        funding_window=args.funding_window,
    )
    write_entry_candidates_csv(output, candidates)
    return len(candidates)


def _parse_float_list(value: str) -> list[float]:
    parsed = []
    for item in value.split(","):
        stripped = item.strip()
        if stripped:
            parsed.append(float(stripped))
    if not parsed:
        raise ValueError("expected at least one numeric value")
    return parsed


def _parse_int_list(value: str) -> list[int]:
    parsed = []
    for item in value.split(","):
        stripped = item.strip()
        if stripped:
            parsed.append(int(stripped))
    if not parsed:
        raise ValueError("expected at least one integer value")
    return parsed


def _default_sensitivity_output(output: Path) -> Path:
    return output.with_name(f"{output.stem}_ai_sensitivity{output.suffix}")


def resolve_report_split(args, candidates):
    from datetime import date

    if args.split_start and args.split_end:
        return compute_split(date.fromisoformat(args.split_start), date.fromisoformat(args.split_end))
    if args.split_preset == "v4.1":
        return V41_SPLIT
    days = sorted({c.timestamp_utc.date() for c in candidates})
    return compute_split(days[0], days[-1])


def volatility_audit(
    raw_dir: Path,
    snapshots_path: Path,
    output: Path,
    sensitivity_output: Path | None = None,
    ai_multipliers: list[float] | None = None,
) -> dict[str, int]:
    snapshots = load_joined_snapshots_csv(snapshots_path)
    spot_candles = _load_all_candles(raw_dir / "binance" / "spot")
    rows = build_volatility_audit(snapshots, spot_candles)
    write_volatility_audit_csv(output, rows)
    sensitivity_rows = build_ai_multiplier_sensitivity(
        rows, ai_multipliers or [1.0, 1.5, 2.0, 3.0, 4.0]
    )
    write_ai_multiplier_sensitivity_csv(
        sensitivity_output or _default_sensitivity_output(output),
        sensitivity_rows,
    )
    return summarize_volatility_audit(rows)


def run_z_audit(
    raw_dir: Path,
    har_betas_path: Path,
    output_dir: Path,
    *,
    run_id: str | None,
    start_date: str,
    end_date: str,
    z_values: list[float],
    checkpoint_minutes_to_resolution: list[int],
) -> dict:
    target_start = datetime.fromisoformat(start_date).date()
    target_end = datetime.fromisoformat(end_date).date()
    if target_end < target_start:
        raise ValueError("--end must be on or after --start")

    futures_candles = _load_all_candles(raw_dir / "binance" / "futures_um")
    daily_rv = polymarket_window_realized_variance(aggregate_5min_closes(futures_candles))
    model = load_z_audit_model_json(har_betas_path)

    rows = build_daily_z_audit_rows(
        daily_rv,
        futures_candles,
        model,
        start=target_start,
        end=target_end,
        z_values=z_values,
    )
    checkpoint_rows = build_checkpoint_z_audit_rows(
        daily_rv,
        futures_candles,
        model,
        start=target_start,
        end=target_end,
        z_values=z_values,
        checkpoint_minutes_to_resolution=checkpoint_minutes_to_resolution,
    )
    run_name = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    output_root = output_dir / run_name
    for z in z_values:
        write_daily_z_audit_csv(
            output_root / "daily" / z_to_filename(z),
            [row for row in rows if row.z == z],
        )
        write_checkpoint_z_audit_csv(
            output_root / "checkpoint" / z_to_filename(z),
            [row for row in checkpoint_rows if row.z == z],
        )
    summary = summarize_daily_z_audit(rows)
    write_summary_csv(output_root / "summary.csv", summary)
    write_config_json(
        output_root / "config.json",
        {
            "research_start": start_date,
            "research_end": end_date,
            "window_definition": "P-1 12:00 ET to P 12:00 ET",
            "har_betas_path": str(har_betas_path),
            "z_values": z_values,
            "checkpoint_minutes_to_resolution": checkpoint_minutes_to_resolution,
            "price_source": "Binance BTCUSDT USD-M futures 1m klines",
            "band_formula": "sigma_daily = sqrt(max(rv_forecast + z * residual_rmse_variance_units, 0))",
            "rows_written": len(rows),
            "checkpoint_rows_written": len(checkpoint_rows),
        },
    )
    return {
        "output_root": output_root,
        "rows_written": len(rows),
        "checkpoint_rows_written": len(checkpoint_rows),
        "days": len({row.market_day for row in rows}),
        "z_count": len(z_values),
    }


def select_entries_cli(candidates_path: Path, output: Path, args) -> int:
    candidates = load_entry_candidates_csv(candidates_path)
    selected = select_entries(
        candidates,
        EntryTimingConfig(
            min_stretch=args.min_stretch,
            hedge_price_cap=args.hedge_price_cap,
            selection_mode=args.selection_mode,
            budget=args.budget,
            excursion_quantile=args.excursion_quantile,
            excursion_n_paths=args.excursion_paths,
            excursion_steps_per_hour=args.excursion_steps_per_hour,
            risk_envelope_config=RiskEnvelopeConfig(
                max_leverage=args.max_leverage,
                min_leverage=args.min_leverage,
                liq_buffer=args.liq_buffer,
                stop_buffer=args.stop_buffer,
                maintenance_margin_rate=args.maintenance_margin_rate,
            ),
        ),
    )
    write_selected_entries_csv(output, selected)
    return len(selected)


# CLI entry point used by hca_backtest.py.
def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "build-snapshots":
        count = build_snapshots(
            Path(args.raw_dir),
            Path(args.output),
            har_betas_path=Path(args.har_betas),
            sigma_z=args.sigma_z,
            ai_multiplier=args.ai_multiplier,
        )
        print(f"wrote {count} snapshots to {args.output} "
              f"(σ z={args.sigma_z}, AI×{args.ai_multiplier})")
        return 0
    if args.command == "build-market-files":
        summary = build_market_files(
            Path(args.raw_dir),
            Path(args.output_dir),
            run_id=args.run_id,
            har_betas_path=Path(args.har_betas),
            sigma_z=args.sigma_z,
            intraday_curve_path=Path(args.intraday_curve) if args.intraday_curve else None,
        )
        print(
            f"markets considered: {summary['markets_considered']}; "
            f"files written: {summary['files_written']}; "
            f"rows written: {summary['rows_written']}; "
            f"skipped missing prices: {summary['skipped_missing_prices']}; "
            f"skipped empty joins: {summary['skipped_empty']}"
        )
        print(f"wrote market files under {summary['output_root']}")
        return 0
    if args.command == "scan-candidates":
        count = scan_candidates(Path(args.raw_dir), Path(args.snapshots), Path(args.output), args)
        print(f"wrote {count} entry candidates to {args.output}")
        return 0
    if args.command == "volatility-audit":
        sensitivity_output = Path(args.sensitivity_output) if args.sensitivity_output else None
        summary = volatility_audit(
            Path(args.raw_dir),
            Path(args.snapshots),
            Path(args.output),
            sensitivity_output=sensitivity_output,
            ai_multipliers=_parse_float_list(args.ai_multipliers),
        )
        print(
            f"wrote {summary['rows']} volatility audit rows to {args.output}; "
            f"terminal breaches: 1σ={summary['breach_1sigma']}, "
            f"95%={summary['breach_95']}, 99%={summary['breach_99']}; "
            f"max-day breaches: expected={summary['breach_expected_max']}, "
            f"95%={summary['breach_95_max']}, 99%={summary['breach_99_max']}"
        )
        return 0
    if args.command == "z-audit":
        summary = run_z_audit(
            Path(args.raw_dir),
            Path(args.har_betas),
            Path(args.output_dir),
            run_id=args.run_id,
            start_date=args.start,
            end_date=args.end,
            z_values=_parse_float_list(args.z_values),
            checkpoint_minutes_to_resolution=_parse_int_list(args.checkpoint_minutes_to_resolution),
        )
        print(
            f"wrote z-audit under {summary['output_root']}; "
            f"days={summary['days']}; z_count={summary['z_count']}; "
            f"daily_rows={summary['rows_written']}; "
            f"checkpoint_rows={summary['checkpoint_rows_written']}"
        )
        return 0
    if args.command == "har-variant-audit":
        futures_candles = _load_all_candles(Path(args.raw_dir) / "binance" / "futures_um")
        daily_rv = polymarket_window_realized_variance(aggregate_5min_closes(futures_candles))
        run_name = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        summary = run_har_variant_audit(
            daily_rv=daily_rv,
            futures_candles=futures_candles,
            output_root=Path(args.output_dir) / run_name,
            fit_start=datetime.fromisoformat(args.fit_start).date(),
            fit_end=datetime.fromisoformat(args.fit_end).date(),
            research_start=datetime.fromisoformat(args.research_start).date(),
            research_end=datetime.fromisoformat(args.research_end).date(),
            validation_start=datetime.fromisoformat(args.validation_start).date(),
            validation_end=datetime.fromisoformat(args.validation_end).date(),
            z_values=_parse_float_list(args.z_values),
        )
        print(
            f"wrote HAR variant audit under {summary['output_root']}; "
            f"variants={summary['variants']}; summary_rows={summary['summary_rows']}"
        )
        return 0
    if args.command == "select-entries":
        count = select_entries_cli(Path(args.candidates), Path(args.output), args)
        print(f"selected {count} entries to {args.output}")
        return 0
    if args.command == "backtest-trades":
        count = backtest_trades(Path(args.raw_dir), Path(args.candidates), Path(args.output), args)
        print(f"\nwrote {count} backtest rows to {args.output}")
        return 0
    if args.command == "download-polymarket":
        raw_dir = Path(args.raw_dir)
        month_key = args.month_key
        if not month_key and args.start_date and args.end_date and args.start_date[:7] == args.end_date[:7]:
            month_key = args.start_date[:7]
        if args.series_slug:
            markets_path = download_polymarket_markets_for_series_slug(
                raw_dir,
                args.series_slug,
                limit=args.limit,
                closed=args.closed_events,
                start_date=args.start_date,
                end_date=args.end_date,
            )
        else:
            markets_path = download_polymarket_market_search(raw_dir, args.query, args.limit)
        if month_key:
            monthly_dir = raw_dir / "polymarket" / "monthly"
            monthly_dir.mkdir(parents=True, exist_ok=True)
            target = monthly_dir / f"markets-{month_key}.json"
            target.write_bytes(markets_path.read_bytes())
            events = raw_dir / "polymarket" / "events.json"
            if events.exists():
                (monthly_dir / f"events-{month_key}.json").write_bytes(events.read_bytes())
            markets_path = target
        markets = load_markets_json(markets_path)
        markets = filter_markets_by_date_range(markets, args.start_date, args.end_date)
        selected = markets if args.download_all_prices else markets[: args.max_markets]
        def show_progress(market, side, token_id):
            print(f"fetching {side} price history for {market.market_id} {market.market_slug}")

        if month_key:
            paths = download_polymarket_prices_for_markets(
                selected,
                raw_dir,
                month_key=month_key,
                fidelity=args.price_fidelity,
                progress=show_progress,
            )
        else:
            paths = download_polymarket_prices_for_markets(
                selected,
                raw_dir,
                fidelity=args.price_fidelity,
                progress=show_progress,
            )
        print(f"downloaded metadata to {markets_path}")
        print(f"normalized {len(markets)} BTC Up/Down markets; downloaded {len(paths)} price files")
        return 0
    if args.command == "download-series":
        path = download_polymarket_series(
            Path(args.raw_dir),
            limit=args.limit,
            closed=args.closed,
            slug=args.slug,
        )
        print(f"downloaded Polymarket series metadata to {path}")
        return 0
    parser.print_help()
    return 0
