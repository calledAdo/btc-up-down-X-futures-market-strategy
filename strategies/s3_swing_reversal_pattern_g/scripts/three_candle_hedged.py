"""
Apply the user's 3-candle swing pattern on NOON-ET daily candles (matched to
Polymarket window). Then overlay polymarket hedges to evaluate combined PnL.

Pattern (long, mirrored for short):
  C2 swing low: C2.low < C1.low AND C2.low < C3.low
  C3 bullish (close > open) with |C3 body| > |C2 body|
  RSI(14) at C3 close > 50
  Entry  = C4 open (open_utc[C4] = noon ET of day p)
  Stop   = C2 low
  Target = Entry + 3*(Entry - Stop)

For each trigger we ALSO observe (using the merged minute frame):
  poly_DOWN_open price at C4 open  (for long-trade hedge)
  poly_UP_open  price at C4 open  (for short-trade hedge)
  Resolution direction of the C4 day itself

We then simulate the futures leg path-aware: replay minute-by-minute through
the C4 24h window and check which of {stop, target} hits first.  If neither,
exit at C4 close.

Output: per-trade PnL with and without poly hedge.
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parents[1] / "out"
# daily.csv is produced by strategy 2's build_dataset.py (run it first).
S2_OUT = ROOT / "strategies/s2_path_aware_portfolio/out"
MERGED = ROOT / "data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair"

# --- 1. Daily noon-ET candles (we already have them) ----------------------
daily = pd.read_csv(S2_OUT / "daily.csv", parse_dates=["open_utc", "close_utc"]).sort_values("open_utc").reset_index(drop=True)

# Wilder RSI(14) on closes
def rsi_wilder(closes: pd.Series, n: int = 14) -> pd.Series:
    delta = closes.diff()
    up   = delta.clip(lower=0.0)
    dn   = (-delta).clip(lower=0.0)
    roll_up = up.ewm(alpha=1/n, adjust=False).mean()
    roll_dn = dn.ewm(alpha=1/n, adjust=False).mean()
    rs = roll_up / roll_dn.replace(0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))

daily["rsi14"] = rsi_wilder(daily["d_close"], 14)
daily["body"]  = (daily["d_close"] - daily["d_open"]).abs()
daily["is_green"] = daily["d_close"] > daily["d_open"]
daily["is_red"]   = daily["d_close"] < daily["d_open"]


def scan_triggers(df: pd.DataFrame) -> pd.DataFrame:
    """Return DataFrame of (side, c4_idx) triggers."""
    triggers = []
    for i in range(2, len(df) - 1):   # need C1=i-2, C2=i-1, C3=i, C4=i+1
        c1, c2, c3 = df.iloc[i-2], df.iloc[i-1], df.iloc[i]
        # LONG: C2 swing low
        if (c2["d_low"] < c1["d_low"]) and (c2["d_low"] < c3["d_low"]) and c3["is_green"] and (c3["body"] > c2["body"]) and (c3["rsi14"] > 50):
            triggers.append({"c4_idx": i+1, "side": "LONG", "c2_low": c2["d_low"], "c2_high": c2["d_high"], "c3_close": c3["d_close"], "c3_rsi": c3["rsi14"]})
        # SHORT: C2 swing high
        if (c2["d_high"] > c1["d_high"]) and (c2["d_high"] > c3["d_high"]) and c3["is_red"] and (c3["body"] > c2["body"]) and (c3["rsi14"] < 50):
            triggers.append({"c4_idx": i+1, "side": "SHORT", "c2_low": c2["d_low"], "c2_high": c2["d_high"], "c3_close": c3["d_close"], "c3_rsi": c3["rsi14"]})
    return pd.DataFrame(triggers)


def simulate_trade(c4_row, side, c2_low, c2_high) -> dict:
    """Replay C4 window minute-by-minute to find first hit of stop/TP."""
    slug = c4_row["market_slug"]
    # find the merged file
    yyyymm = c4_row["open_utc"].strftime("%Y-%m")
    fp = MERGED / yyyymm / f"{slug}.csv"
    if not fp.exists():
        return None
    m = pd.read_csv(fp, parse_dates=["timestamp_utc"]).sort_values("timestamp_utc").reset_index(drop=True)
    # Entry = futures_open at the FIRST bar (t=0) = C4 noon-ET open
    entry = float(m.iloc[0]["futures_open"])
    if side == "LONG":
        stop = c2_low
        # Reject if C4 gaps below C2 low (i.e. open <= stop)
        if entry <= stop:
            return {"reject": True}
        tp = entry + 3.0 * (entry - stop)
        # iterate bars
        for _, b in m.iterrows():
            if b["futures_low"] <= stop:
                return {"exit": "stop", "exit_px": stop, "ret": (stop/entry)-1, "entry": entry, "stop": stop, "tp": tp, "ts": b["timestamp_utc"]}
            if b["futures_high"] >= tp:
                return {"exit": "tp", "exit_px": tp, "ret": (tp/entry)-1, "entry": entry, "stop": stop, "tp": tp, "ts": b["timestamp_utc"]}
        exit_px = float(m.iloc[-1]["futures_close"])
        return {"exit": "eod", "exit_px": exit_px, "ret": (exit_px/entry)-1, "entry": entry, "stop": stop, "tp": tp, "ts": m.iloc[-1]["timestamp_utc"]}
    else:
        stop = c2_high
        if entry >= stop:
            return {"reject": True}
        tp = entry - 3.0 * (stop - entry)
        for _, b in m.iterrows():
            if b["futures_high"] >= stop:
                return {"exit": "stop", "exit_px": stop, "ret": -((stop/entry)-1), "entry": entry, "stop": stop, "tp": tp, "ts": b["timestamp_utc"]}
            if b["futures_low"] <= tp:
                return {"exit": "tp", "exit_px": tp, "ret": -((tp/entry)-1), "entry": entry, "stop": stop, "tp": tp, "ts": b["timestamp_utc"]}
        exit_px = float(m.iloc[-1]["futures_close"])
        return {"exit": "eod", "exit_px": exit_px, "ret": -((exit_px/entry)-1), "entry": entry, "stop": stop, "tp": tp, "ts": m.iloc[-1]["timestamp_utc"]}


def main() -> None:
    triggers = scan_triggers(daily)
    print(f"raw triggers: {len(triggers)}  (LONG={sum(triggers.side=='LONG')}  SHORT={sum(triggers.side=='SHORT')})")

    rows = []
    for _, t in triggers.iterrows():
        c4_row = daily.iloc[int(t["c4_idx"])]
        sim = simulate_trade(c4_row, t["side"], t["c2_low"], t["c2_high"])
        if sim is None: continue
        if sim.get("reject"):
            rows.append({**t.to_dict(), "exit": "REJECT", "ret": 0.0, "poly_hedge_px": np.nan, "poly_hedge_pnl": 0.0, "combined_ret": 0.0, "open_utc": c4_row["open_utc"], "slug": c4_row["market_slug"], "resolved_up": c4_row["resolved_up"]})
            continue
        # poly hedge: for LONG buy DOWN, for SHORT buy UP
        hedge_px = c4_row["poly_down_open"] if t["side"] == "LONG" else c4_row["poly_up_open"]
        # poly payoff: $1 if futures-leg-loses-direction (i.e. resolved opposite to our side)
        hedge_wins = (t["side"] == "LONG" and not c4_row["resolved_up"]) or (t["side"] == "SHORT" and c4_row["resolved_up"])
        hedge_payoff = (1.0 if hedge_wins else 0.0) - hedge_px
        rows.append({**t.to_dict(),
                     "open_utc": c4_row["open_utc"], "slug": c4_row["market_slug"],
                     "resolved_up": c4_row["resolved_up"],
                     "entry": sim.get("entry"), "stop": sim.get("stop"), "tp": sim.get("tp"),
                     "exit": sim["exit"], "ret": sim["ret"],
                     "poly_hedge_px": hedge_px,
                     "poly_hedge_pnl": hedge_payoff,
                     "combined_ret": sim["ret"] + hedge_payoff * 1.0})  # 1 hedge ticket per 1 unit futures notional
    out = pd.DataFrame(rows)
    out.to_csv(OUT / "three_candle_trades.csv", index=False)
    print(f"wrote {OUT / 'three_candle_trades.csv'} with {len(out)} rows")

    # Stats
    def stats(s: pd.Series, label: str):
        s = s.astype(float)
        win = (s > 0).mean()
        print(f"  {label:>26}  n={len(s):>3}  mean={s.mean()*100:+.2f}%  median={s.median()*100:+.2f}%  hit={win*100:.1f}%  sum={s.sum()*100:+.1f}%  min={s.min()*100:+.1f}%  max={s.max()*100:+.1f}%")

    print()
    print("="*70)
    print("THREE-CANDLE PATTERN — FUTURES ONLY")
    print("="*70)
    for side in ["LONG", "SHORT"]:
        sub = out[out["side"] == side]
        if sub.empty: continue
        stats(sub["ret"], f"{side} futures only")

    print()
    print("="*70)
    print("THREE-CANDLE PATTERN — WITH POLY HEDGE (1:1 notional)")
    print("="*70)
    print("Hedge: BUY 1 share of DOWN (for LONG trade) or UP (for SHORT trade) at C4 open.")
    print("Notional convention: 1 unit of futures = $1 of poly hedge (=> hedge_pnl scaled 1:1).")
    print("Realistically hedge is much smaller than futures notional but this isolates the hedge effect.")
    for side in ["LONG", "SHORT"]:
        sub = out[out["side"] == side]
        if sub.empty: continue
        stats(sub["ret"], f"{side} futures only")
        stats(sub["poly_hedge_pnl"], f"{side} poly hedge only")
        stats(sub["combined_ret"], f"{side} combined (1:1)")
    print()
    print("EXIT MIX:")
    print(out.groupby(["side","exit"]).size())


if __name__ == "__main__":
    main()
