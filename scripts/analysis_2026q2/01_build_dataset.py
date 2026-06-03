"""
Build a single tidy dataset of one row per market-day (410 rows) plus a
deep-dive minute frame for path-stat patterns.

Window: noon ET (p-1) -> noon ET (p)  (16:00 UTC under DST, 17:00 UTC otherwise)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
MERGED_DIR = ROOT / "data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair"
OUT_DIR = ROOT / "scripts/analysis_2026q2/out"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def load_one(csv_path: Path) -> tuple[pd.DataFrame, dict]:
    meta = json.loads(csv_path.with_suffix(".meta.json").read_text())
    df = pd.read_csv(csv_path, parse_dates=["timestamp_utc"])
    df = df.sort_values("timestamp_utc").reset_index(drop=True)
    return df, meta


def summarize_day(df: pd.DataFrame, meta: dict) -> dict:
    """Single-row summary for one market-day."""
    open_ts = pd.to_datetime(meta["open_time_utc"], utc=True)
    close_ts = pd.to_datetime(meta["close_time_utc"], utc=True)

    df = df.copy()
    df["timestamp_utc"] = pd.to_datetime(df["timestamp_utc"], utc=True)

    # Strike K = futures open at noon-ET open (use spot_close at t=0 as ref)
    row0 = df.iloc[0]
    rowT = df.iloc[-1]

    K_spot = row0["spot_close"]            # opening spot reference
    K_fut = row0["futures_close"]          # opening futures reference
    close_spot = rowT["spot_close"]
    close_fut = rowT["futures_close"]

    ret_spot = (close_spot / K_spot) - 1.0
    ret_fut = (close_fut / K_fut) - 1.0
    resolved_up = close_spot > K_spot

    # Path stats on futures
    fut_high = df["futures_high"].max()
    fut_low = df["futures_low"].min()
    max_up_excursion = (fut_high / K_fut) - 1.0
    max_dn_excursion = (fut_low / K_fut) - 1.0

    # Which side breached first?
    th = 0.0015  # 15 bps "fakeout" threshold from existing repo
    upper = K_fut * (1 + th)
    lower = K_fut * (1 - th)
    first_up_idx = (df["futures_high"] >= upper).idxmax() if (df["futures_high"] >= upper).any() else None
    first_dn_idx = (df["futures_low"] <= lower).idxmax() if (df["futures_low"] <= lower).any() else None
    first_up = df.iloc[first_up_idx]["timestamp_utc"] if first_up_idx is not None else pd.NaT
    first_dn = df.iloc[first_dn_idx]["timestamp_utc"] if first_dn_idx is not None else pd.NaT

    # Did it fake out one side and resolve the other? (the 87.3% pattern)
    breach_up = pd.notna(first_up)
    breach_dn = pd.notna(first_dn)
    fakeout_up_then_dn = (breach_up and first_up_idx is not None and not resolved_up)
    fakeout_dn_then_up = (breach_dn and first_dn_idx is not None and resolved_up)
    fakeout_either = fakeout_up_then_dn or fakeout_dn_then_up

    # Poly at t=0 — t=1 has the first observation (t=0 row has NaNs in poly_up sometimes)
    poly_open = df.iloc[1][["poly_up_price", "poly_down_price", "poly_sum"]].to_dict() if len(df) > 1 else {}
    poly_close = df.iloc[-2][["poly_up_price", "poly_down_price", "poly_sum"]].to_dict() if len(df) > 2 else {}

    # Funding accrual over the window (sum of funding_rate at funding bars × held side)
    fund_rate_sum = df["funding_rate"].fillna(0.0).sum()

    # Volatility (1m close-to-close stddev of log returns scaled)
    log_ret = np.log(df["futures_close"]).diff()
    vol_1d = float(log_ret.std() * np.sqrt(len(df)))

    return {
        "market_slug": meta["market_slug"],
        "open_utc": open_ts,
        "close_utc": close_ts,
        "K_spot": K_spot,
        "K_fut": K_fut,
        "close_spot": close_spot,
        "close_fut": close_fut,
        "ret_spot": ret_spot,
        "ret_fut": ret_fut,
        "resolved_up": resolved_up,
        "fut_high": fut_high,
        "fut_low": fut_low,
        "max_up_excursion": max_up_excursion,
        "max_dn_excursion": max_dn_excursion,
        "first_up_breach": first_up,
        "first_dn_breach": first_dn,
        "fakeout_up_then_dn": fakeout_up_then_dn,
        "fakeout_dn_then_up": fakeout_dn_then_up,
        "fakeout_either": fakeout_either,
        "poly_up_open": poly_open.get("poly_up_price"),
        "poly_down_open": poly_open.get("poly_down_price"),
        "poly_sum_open": poly_open.get("poly_sum"),
        "poly_up_close": poly_close.get("poly_up_price"),
        "poly_down_close": poly_close.get("poly_down_price"),
        "fund_rate_sum": fund_rate_sum,
        "vol_1d": vol_1d,
    }


def main() -> None:
    files = sorted(MERGED_DIR.rglob("*.csv"))
    print(f"Loading {len(files)} files...", file=sys.stderr)
    rows = []
    for i, f in enumerate(files):
        try:
            df, meta = load_one(f)
            rows.append(summarize_day(df, meta))
        except Exception as exc:
            print(f"  skip {f.name}: {exc}", file=sys.stderr)
    out = pd.DataFrame(rows).sort_values("open_utc").reset_index(drop=True)
    # Daily noon-ET candle: open=K_fut, close=close_fut, high=fut_high, low=fut_low
    out["d_open"] = out["K_fut"]
    out["d_close"] = out["close_fut"]
    out["d_high"] = out["fut_high"]
    out["d_low"] = out["fut_low"]
    out["d_color"] = np.where(out["d_close"] > out["d_open"], "G",
                              np.where(out["d_close"] < out["d_open"], "R", "D"))
    out["d_body"] = (out["d_close"] - out["d_open"]).abs()
    out["d_range"] = out["d_high"] - out["d_low"]
    out["d_log_ret"] = np.log(out["d_close"] / out["d_open"])
    out.to_csv(OUT_DIR / "daily.csv", index=False)
    print(f"wrote {OUT_DIR / 'daily.csv'} with {len(out)} rows")
    print(out.head().to_string())


if __name__ == "__main__":
    main()
