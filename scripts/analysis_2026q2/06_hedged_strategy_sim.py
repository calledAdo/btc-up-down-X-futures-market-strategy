"""
Path-aware simulator for HEDGED FUTURES strategies that use the IS+OOS-robust
checkpoint signals.

Setup convention (capital normalization):
  Futures notional:   1 unit  (i.e. 1 dollar of BTC exposure)
  Poly ticket count:  Q dollars worth of poly tickets bought at poly price p_h
  Total capital out:  ~ |entry leverage cost|  +  Q*p_h    (we treat futures margin
                      separately; PnL reported as $ per $1 futures notional + $Q poly)

Three strategies tested per signal:

  A) Futures only.
  B) Futures + opposite-side poly hedge (Q matched to make worst-case fut loss = poly payoff).
  C) Stacked: Futures + same-side poly ticket (no hedge; double-bet, max profit).

Signals scanned (IS+OOS stable from analysis 05):

  S1  cp=1080m, fut ∈ [-30,-5) bps from K        -> SHORT futures + BUY poly DOWN (stacked)
                                                     or  LONG futures + BUY poly UP (hedge)
  S2  cp= 240m, fut ∈ [-5,+5) bps from K          -> SHORT + DOWN stacked
  S3  cp= 240m, fut ∈ [+5,+30) bps from K         -> LONG + UP stacked
  S4  cp= 540m, fut ∈ [+5,+30) bps from K         -> LONG + UP stacked
  S5  cp=  60m, fut ∈ [-80,-30) bps from K        -> SHORT + DOWN stacked
  S6  cp= 540m, fut ∈ [-150,-80) bps from K       -> SHORT + DOWN stacked
  S7  cp= 240m, fut ∈ [+80,+150) bps from K       -> SHORT + DOWN ANTI-momentum

For each trigger we replay the remainder of the window minute-by-minute and report:
  - futures PnL with stop and TP
  - poly hedge PnL (always held to resolution since poly resolves at window close)
  - combined PnL (per $1 futures notional + Q dollars poly)

Stop loss: 0.5% below entry for LONG, 0.5% above for SHORT (configurable).
Target: window close (no TP).
"""
from __future__ import annotations
from pathlib import Path
import pandas as pd

ROOT = Path("/home/destiny/strategies/btc-up-down-X -futures-market-strategy")
OUT = ROOT / "scripts/analysis_2026q2/out"
MERGED = ROOT / "data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair"

SL_BPS = 80   # 80 bps stop loss
TP_BPS = None # no TP, hold to window close

# Signal definitions: (cp_min, lo_bps, hi_bps, fut_dir, poly_side, label)
SIGNALS = [
    ("S1_late_down",     1080, -30,   -5,  "SHORT", "DOWN"),
    ("S2_quiet_240",      240,  -5,    5,  "SHORT", "DOWN"),
    ("S3_modest_up_240",  240,   5,   30,  "LONG",  "UP"),
    ("S4_modest_up_540",  540,   5,   30,  "LONG",  "UP"),
    ("S5_morning_dump",    60, -80,  -30,  "SHORT", "DOWN"),
    ("S6_mid_dump_540",   540,-150,  -80,  "SHORT", "DOWN"),
    ("S7_fade_240up",     240,  80,  150,  "SHORT", "DOWN"),   # anti-momentum
    ("S8_late_dump_1080",1080,-150,  -80,  "SHORT", "DOWN"),
    ("S9_late_mild_up",  1080,   5,   30,  "LONG",  "UP"),
]

# Hedge: opposite-side poly bought to cap worst-case futures loss
HEDGE_MAP = {"LONG": "DOWN", "SHORT": "UP"}


def replay_trade(m: pd.DataFrame, cp: int, side: str, sl_bps: int) -> dict:
    """Replay from minute cp to end of window."""
    if cp >= len(m):
        return {"reject": True, "reason": "cp_past_end"}
    entry = float(m.iloc[cp]["futures_close"])
    rest = m.iloc[cp + 1 :].reset_index(drop=True)
    if side == "LONG":
        stop = entry * (1 - sl_bps / 10000)
        for _, b in rest.iterrows():
            if b["futures_low"] <= stop:
                return {"exit": "stop", "exit_px": stop, "ret": (stop / entry) - 1,
                        "stop_time": b["timestamp_utc"], "entry": entry, "stop": stop}
        exit_px = float(rest.iloc[-1]["futures_close"])
        return {"exit": "eod", "exit_px": exit_px, "ret": (exit_px / entry) - 1,
                "stop_time": None, "entry": entry, "stop": stop}
    else:  # SHORT
        stop = entry * (1 + sl_bps / 10000)
        for _, b in rest.iterrows():
            if b["futures_high"] >= stop:
                return {"exit": "stop", "exit_px": stop, "ret": -((stop / entry) - 1),
                        "stop_time": b["timestamp_utc"], "entry": entry, "stop": stop}
        exit_px = float(rest.iloc[-1]["futures_close"])
        return {"exit": "eod", "exit_px": exit_px, "ret": -((exit_px / entry) - 1),
                "stop_time": None, "entry": entry, "stop": stop}


def main():
    cps = pd.read_csv(OUT / "checkpoints.csv", parse_dates=["open_utc"])
    cps["yyyymm"] = pd.to_datetime(cps["open_utc"]).dt.strftime("%Y-%m")

    all_results = []
    for sig_name, cp, lo, hi, side, poly_side in SIGNALS:
        sel = cps[(cps["cp_min"] == cp) & (cps["bps"] >= lo) & (cps["bps"] < hi)].copy()
        for _, r in sel.iterrows():
            yyyymm = r["yyyymm"]
            slug = r["slug"]
            fp = MERGED / yyyymm / f"{slug}.csv"
            m = pd.read_csv(fp, parse_dates=["timestamp_utc"]).sort_values("timestamp_utc").reset_index(drop=True)
            sim = replay_trade(m, cp, side, SL_BPS)
            if sim.get("reject"):
                continue
            # Poly: BUY side `poly_side` at minute cp's poly price
            if poly_side == "UP":
                p_buy = float(m.iloc[cp]["poly_up_price"])
                hit = bool(r["resolved_up"])
            else:
                p_buy = float(m.iloc[cp]["poly_down_price"])
                hit = not bool(r["resolved_up"])
            poly_pnl_per_dollar = (1.0 - p_buy) if hit else (-p_buy)

            # Hedge poly bought = opposite side of futures direction
            hedge_side = HEDGE_MAP[side]
            if hedge_side == "UP":
                h_buy = float(m.iloc[cp]["poly_up_price"])
                hedge_hit = bool(r["resolved_up"])
            else:
                h_buy = float(m.iloc[cp]["poly_down_price"])
                hedge_hit = not bool(r["resolved_up"])
            hedge_pnl_per_dollar = (1.0 - h_buy) if hedge_hit else (-h_buy)

            all_results.append({
                "signal": sig_name,
                "cp": cp, "side": side, "open_utc": r["open_utc"], "slug": slug,
                "K": r["K"], "f_cp": r["f_cp"], "bps_at_cp": r["bps"],
                "fut_exit": sim["exit"], "fut_ret": sim["ret"], "fut_entry": sim["entry"], "fut_stop": sim["stop"],
                "stacked_poly_side": poly_side, "stacked_p_buy": p_buy, "stacked_pnl_per_$": poly_pnl_per_dollar,
                "hedge_poly_side": hedge_side, "hedge_p_buy": h_buy, "hedge_pnl_per_$": hedge_pnl_per_dollar,
                "resolved_up": bool(r["resolved_up"]),
            })

    res = pd.DataFrame(all_results)
    res.to_csv(OUT / "hedged_sim.csv", index=False)
    print(f"wrote hedged_sim.csv ({len(res)} rows)")

    def block(s, n, label):
        s = s.astype(float)
        win = (s > 0).mean()
        print(f"  {label:>50}  n={n:>3}  mean={s.mean()*100:+6.2f}%  median={s.median()*100:+6.2f}%  win={win*100:5.1f}%  sum={s.sum()*100:+7.1f}%  best={s.max()*100:+5.1f}%  worst={s.min()*100:+5.1f}%  sharpe={(s.mean()/s.std() if s.std()>0 else 0):+.2f}")

    print()
    print("="*120)
    print(f"PER-SIGNAL RESULTS (futures stop = {SL_BPS} bps)  — PnL as % of $1 futures notional / $1 poly stake")
    print("="*120)
    for sig_name, cp, lo, hi, side, poly_side in SIGNALS:
        sub = res[res["signal"] == sig_name]
        n = len(sub)
        if n == 0:
            print(f"\n[{sig_name}] no triggers"); continue
        print(f"\n[{sig_name}]  cp={cp}m  fut={side}  poly={poly_side}  bps∈[{lo},{hi})  triggers={n}")
        block(sub["fut_ret"],          n, "futures only")
        block(sub["stacked_pnl_per_$"],n, f"poly STACKED ({poly_side}) only")
        # Hedge cost analysis: futures wins -> hedge usually loses; futures loses -> hedge usually wins
        # Sized 1:1 (1 unit futures notional + $1 hedge poly):
        combined_hedge_1to1 = sub["fut_ret"] + sub["hedge_pnl_per_$"]
        block(combined_hedge_1to1, n, f"COMBINED 1:1 (fut + ${1} {HEDGE_MAP[side]} hedge)")
        # Combined: Stacked
        combined_stacked = sub["fut_ret"] + sub["stacked_pnl_per_$"]
        block(combined_stacked, n, f"COMBINED STACKED (fut + ${1} same-side poly)")
        # Sized so worst-case futures loss == hedge max payoff
        # If fut stop at SL_BPS, worst-case fut PnL = -SL_BPS/10000 = -0.008 for 80bps
        # Hedge max payoff = (1 - h_buy). Equate: Q * (1 - h_buy_avg) = 0.008 ⇒ Q = 0.008 / (1 - h_buy_avg)
        h_buy_avg = sub["hedge_p_buy"].mean()
        Q = (SL_BPS/10000) / (1 - h_buy_avg + 1e-9)
        sub_q = sub.copy()
        sub_q["combined_q"] = sub_q["fut_ret"] + Q * sub_q["hedge_pnl_per_$"]
        block(sub_q["combined_q"], n, f"COMBINED HEDGE-Q ({Q:.3f} hedge per fut) | h_avg={h_buy_avg:.3f}")

    print()
    print("="*120)
    print("ROW COUNT BY YEAR-MONTH (sanity)")
    print("="*120)
    print(res.assign(ym=res["open_utc"].astype(str).str[:7]).groupby(["ym","signal"]).size().unstack(fill_value=0))


if __name__ == "__main__":
    main()
