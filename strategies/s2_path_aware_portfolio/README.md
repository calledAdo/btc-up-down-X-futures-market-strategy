# Strategy 2 — Path-Aware 7-Signal Hedged Portfolio

**Status:** ✅ Positive — robust in/out-of-sample.
**Code home:** `strategies/s2_path_aware_portfolio/scripts/`.
**Dataset:** `data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair/`

---

## 1. The idea

At a fixed checkpoint `T` minutes into the noon-ET window, observe the futures
return from the open. If it lands in a calibrated displacement bucket, open a
**5× futures** position with an **80 bps stop**, and buy a Polymarket ticket on
the **opposite** side as a bounded-loss hedge, sized so the worst-case stop loss
≈ the hedge's max payoff:

```
Q = L·SL / (1 − p_h + L·SL·p_h)
```

**The single biggest uplift — path-aware close-out:** when the futures stop hits,
the poly hedge is *closed at its minute-level price* (`poly_{up,down}_price`),
not held to resolution. Because price just moved against the futures direction,
the hedge ticket has appreciated, so the realized hedge PnL is positive even when
the day later reverses against the hedge. Holding to resolution is the naive,
dominated alternative.

The 7 signals (S7 dropped — the only consistent loser):

| Signal | T (min) | Fut bps from K | Side | Hedge |
|---|---|---|---|---|
| S1 late mild down | 1080 | [−30, −5) | SHORT | UP |
| S2 quiet midday | 240 | [−5, +5) | SHORT | UP |
| S3 early modest up | 240 | [+5, +30) | LONG | DOWN |
| S4 mid-day modest up | 540 | [+5, +30) | LONG | DOWN |
| S5 morning dump | 60 | [−80, −30) | SHORT | UP |
| S6 mid dump | 540 | [−150, −80) | SHORT | UP |
| S8 late dump | 1080 | [−150, −80) | SHORT | UP |

## 2. Verdict

**A real, bounded-loss edge — trade the 7 signals as a portfolio, not individually.**

- 310 trades over 14 months (~22/mo). **Mean +0.88%/trade, σ = 5.32%.**
- **Worst trade −5.70% — bounded by construction** (the hedge caps the downside).
  Best trade +27.38% — the leveraged futures carry the upside.
- IS/OOS split at 2026-01-09: mean stays positive (+0.77% IS, +1.27% OOS), worst
  case stable — the OOS quarter outperformed, consistent with a real edge.

**Caveats:** assumes clean fills at minute-bar `futures_close`; live poly bid/ask
(1–2¢) and futures slippage will eat into the edge; funding over 24h (~1–3 bps)
is unmodeled; single asset; n per signal is 34–64.

## 3. Data this strategy uses

It consumes the **lean** "fair" build (29 columns) + its `.meta.json` sidecars:
minute OHLC (spot/futures/mark), funding, `poly_up_price`/`poly_down_price`/`poly_sum`,
and the HAR fair-value overlay. It does **not** use precomputed signals — it
derives its own checkpoint/bucket signals from the futures path, and reads the
`.meta.json` for `K`, `open_time_utc`, `close_time_utc`.

- **How the data is built:** see [`../../data/README.md`](../../data/README.md).
- **How it is used:** `build_dataset.py` collapses each market-day to a summary
  row; `intraday_signal_scanner.py` builds the checkpoint × bucket P(up) grid;
  the simulators read the minute tape for entry price (`futures_close[T]`), stop
  replay, and the path-aware hedge close-out price.

## 4. Reproduce — step by step

```bash
make setup && source .venv/bin/activate
DATA=data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair
```

Run the analysis pipeline in order (each writes into
`strategies/s2_path_aware_portfolio/out/`):

```bash
python strategies/s2_path_aware_portfolio/scripts/build_dataset.py            # out/daily.csv (410 rows)
python strategies/s2_path_aware_portfolio/scripts/base_rates.py               # base rates, fakeout taxonomy, poly calibration
python strategies/s2_path_aware_portfolio/scripts/intraday_signal_scanner.py  # out/checkpoints.csv (cp × bucket P(up) grid)
python strategies/s2_path_aware_portfolio/scripts/robust_pattern_simulator.py # IS/OOS split of every (cp, bucket) edge
python strategies/s2_path_aware_portfolio/scripts/hedged_strategy_sim.py      # three hedge structures compared
python strategies/s2_path_aware_portfolio/scripts/capped_hedge_sim.py         # out/capped_hedge_sim.csv (sized-to-cap-stop)
python strategies/s2_path_aware_portfolio/scripts/path_aware_hedge.py         # out/path_aware_sim.csv (the key uplift)
python strategies/s2_path_aware_portfolio/scripts/final_summary.py            # monthly PnL + per-signal tables (headline numbers)
python strategies/s2_path_aware_portfolio/scripts/march_2026_focus.py         # optional: March-2026 deep dive
```

The headline per-signal and portfolio tables come from
`final_summary.py`; compare them against [`FINDINGS.md`](FINDINGS.md).

To regenerate the productionized fixed-time signal files directly from the merged
dataset (used by the verification suite):

```bash
python strategies/s2_path_aware_portfolio/scripts/fixed_time_hedged_signals.py "$DATA" \
  --output-dir data/processed-plain-har-intraday-curve/hedged_signal_verification/$(date +%Y%m%d)Tfixed-time
```

## 5. Key files

| File | Role |
|---|---|
| `strategies/s2_path_aware_portfolio/scripts/build_dataset.py` | Per-day summary frame |
| `strategies/s2_path_aware_portfolio/scripts/intraday_signal_scanner.py` | Checkpoint × bucket P(up) grid |
| `strategies/s2_path_aware_portfolio/scripts/robust_pattern_simulator.py` | IS/OOS robustness of each edge |
| `strategies/s2_path_aware_portfolio/scripts/path_aware_hedge.py` | Path-aware hedge close-out (the uplift) |
| `strategies/s2_path_aware_portfolio/scripts/final_summary.py` | Headline per-signal + portfolio tables |
| `strategies/s2_path_aware_portfolio/scripts/fixed_time_hedged_signals.py` | Productionized fixed-time signal builder |
| `strategies/s2_path_aware_portfolio/FINDINGS.md` | Full write-up |
