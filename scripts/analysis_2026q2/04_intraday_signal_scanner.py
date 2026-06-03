"""
For every market-day, sample intraday "checkpoints" at minutes  T ∈ {30, 60, 120, 240, 360, 540, 720}
relative to noon-ET open.  At each T we observe:

  signal_dir       : sign of (futures_close[T] - K_fut) / K_fut
  signal_pct       : magnitude in bps
  poly_up[T]       : polymarket UP price
  poly_down[T]     : polymarket DOWN price
  poly_implied_p   : poly_up(T)  (their estimate of P(resolved up))
  fair_implied_p   : we can compute a fair p using realized vol — but skip for now
  resolved_up      : terminal outcome (label)

Then we slice by signal_pct buckets and compute:
  P(resolved == signal_dir | bucket)     # does the move continue?
  poly_implied_p in that bucket           # what does the market think?
  edge = realized - implied               # is the market underpricing the continuation?

For two of the most promising buckets we then build a *hedged-futures* trade:
  - if signal_dir == +1  (market is up by X bps at T):
        BUY futures at futures_close[T] for "ride the momentum",
        BUY poly DOWN ticket at poly_down(T) as insurance,
        Stop loss = max(0.5%, X bps) below entry (configurable),
        Exit at 16:00 UTC or stop.
  - mirror for signal_dir == -1.

We simulate ALL such checkpoints across all 410 days and report combined PnL.
"""
from __future__ import annotations
from pathlib import Path
import pandas as pd

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
OUT = ROOT / "scripts/analysis_2026q2/out"
MERGED = ROOT / "data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair"

CHECKPOINTS = [30, 60, 120, 240, 360, 540, 720, 1080, 1320]  # minutes from open
BPS_BUCKETS = [(-1e9,-300),(-300,-150),(-150,-80),(-80,-30),(-30,-5),(-5,5),(5,30),(30,80),(80,150),(150,300),(300,1e9)]

def load_market(slug, yyyymm):
    fp = MERGED / yyyymm / f"{slug}.csv"
    m = pd.read_csv(fp, parse_dates=["timestamp_utc"]).sort_values("timestamp_utc").reset_index(drop=True)
    return m

def bucket_label(v):
    for lo, hi in BPS_BUCKETS:
        if lo <= v < hi:
            return f"[{lo:+.0f},{hi:+.0f})"
    return "?"

def main():
    daily = pd.read_csv(OUT / "daily.csv", parse_dates=["open_utc","close_utc"])
    rows = []
    for _, day in daily.iterrows():
        yyyymm = day["open_utc"].strftime("%Y-%m")
        try:
            m = load_market(day["market_slug"], yyyymm)
        except Exception:
            continue
        K = float(m.iloc[0]["futures_close"])
        terminal_close = float(m.iloc[-1]["futures_close"])
        resolved_up = terminal_close > K
        for cp in CHECKPOINTS:
            if cp >= len(m): continue
            r = m.iloc[cp]
            f_cp = float(r["futures_close"])
            ret_cp = (f_cp/K)-1
            bps = ret_cp * 10000
            pu = r["poly_up_price"]
            pd_ = r["poly_down_price"]
            rows.append({
                "open_utc": day["open_utc"],
                "slug": day["market_slug"],
                "cp_min": cp,
                "bps": bps,
                "bucket": bucket_label(bps),
                "poly_up": pu,
                "poly_down": pd_,
                "resolved_up": resolved_up,
                "K": K,
                "f_cp": f_cp,
                "terminal_close": terminal_close,
                "term_ret": (terminal_close/f_cp)-1,
            })
    cps = pd.DataFrame(rows)
    cps.to_csv(OUT / "checkpoints.csv", index=False)
    print(f"wrote checkpoints.csv with {len(cps)} rows")

    # --- summary by (cp_min, bucket) ---
    print("\n" + "="*110)
    print("CONDITIONAL CONTINUATION  P(resolved_up=True | bucket of intraday signal at cp_min)")
    print("vs poly_up at that minute. EV(buy UP @ poly_up) = P(up) - poly_up.")
    print("="*110)
    for cp in CHECKPOINTS:
        sub = cps[cps["cp_min"] == cp]
        agg = (sub.groupby("bucket", sort=False)
                  .agg(n=("resolved_up","size"),
                       p_up=("resolved_up","mean"),
                       poly_up=("poly_up","mean"),
                       poly_down=("poly_down","mean")))
        agg["ev_buy_up"] = agg["p_up"] - agg["poly_up"]
        agg["ev_buy_dn"] = (1-agg["p_up"]) - agg["poly_down"]
        # only buckets with n>=10
        agg = agg[agg["n"] >= 10].copy()
        if agg.empty: continue
        print(f"\n--- cp={cp:>4}m ---")
        print(agg.to_string(float_format=lambda x: f"{x:+.4f}"))


if __name__ == "__main__":
    main()
