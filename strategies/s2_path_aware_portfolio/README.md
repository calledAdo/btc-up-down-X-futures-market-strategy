# Strategy 2 — Path-Aware 7-Signal Hedged Portfolio

**Status:** ✅ Positive — robust in/out-of-sample.
**Code home:** `strategies/s2_path_aware_portfolio/scripts/`.
**Dataset:** `data/processed/binance_polymarket/20260521Tmarket-files-z025-plain-har-fair/`
**Window:** 12 ET (p−1) → 12 ET (p), Mar 2025 → Apr 2026 (410 daily markets, ~14 months).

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

**The single biggest uplift — path-aware close-out.** When the futures stop hits,
the poly hedge is *closed at its minute-level price* (`poly_{up,down}_price`),
not held to resolution. Because price just moved against the futures direction,
the hedge ticket has appreciated, so the realized hedge PnL is positive even when
the day later reverses against the hedge. Holding to resolution is the naive,
dominated alternative.

### Framing

- Futures (5× leverage, 80 bps stop) = leveraged profit leg.
- Polymarket ticket on **opposite** side of futures direction = bounded-loss hedge.
- Hedge size `Q` chosen so worst-case fut stop-loss ≈ hedge max payoff.
- Path-aware hedge close-out at the futures-stop minute is the dominant exit.

---

## 2. The 7 signals

S7 (fade +80…+150bps move at 240m) was the only consistent loser and is dropped.

| Signal | T (min) | Fut bps from K | Side | Hedge | Why it works |
|---|---|---|---|---|---|
| **S1 — late mild down** | 1080 | [−30, −5) | SHORT fut | UP | 18h-in slight loss continues to resolve DOWN ~62% |
| **S2 — quiet midday** | 240 | [−5, +5) | SHORT fut | UP | 4h flat range → 63% DOWN drift |
| **S3 — early modest up** | 240 | [+5, +30) | LONG fut | DOWN | early up holds, ~60% UP |
| **S4 — mid-day modest up** | 540 | [+5, +30) | LONG fut | DOWN | 9h-in modest up rides through close, 66% UP |
| **S5 — morning dump** | 60 | [−80, −30) | SHORT fut | UP | −30/−80bps in first hour, 70% DOWN follow-through |
| **S6 — mid dump** | 540 | [−150, −80) | SHORT fut | UP | −80/−150bps by 9h, 85% DOWN |
| **S8 — late dump** | 1080 | [−150, −80) | SHORT fut | UP | −80/−150bps with 6h left, 97% DOWN |

For each signal: observe futures return at minute T from noon-ET open. If it
falls in the bucket, open the position at `futures_close[T]` with the stated
hedge ticket bought at the same minute.

---

## 3. Verdict — trade the 7 signals as a portfolio, not individually

- **310 trades over 14 months (~22/mo).** Mean **+0.88% / trade**, σ = 5.32%.
- **Worst trade −5.70%** — bounded by construction (the hedge caps the downside).
  Best trade **+27.38%** — the leveraged futures carry the upside.
- Cumulative sum = **+265%** on the $1-per-trade convention.

### Per-signal PnL (5× leverage, 80 bps stop, path-aware close-out)

Per $1 capital, % returns:

| Signal | n  | mean    | std   | worst   | best    | win%  | Sharpe |
|---|----|---------|-------|---------|---------|-------|--------|
| S1 | 35 | +0.27%  | 3.59% | −3.23%  | +13.63% | 37.1% | +0.07  |
| S2 | 35 | +1.94%  | 5.80% | −3.92%  | +15.43% | 45.7% | +0.33  |
| S3 | 64 | +0.37%  | 5.03% | −4.01%  | +27.38% | 31.2% | +0.07  |
| S4 | 41 | +1.31%  | 4.78% | −2.86%  | +19.15% | 53.7% | +0.27  |
| S5 | 60 | +0.72%  | 6.42% | −5.70%  | +24.86% | 30.0% | +0.11  |
| S6 | 41 | +0.51%  | 5.23% | −4.63%  | +17.32% | 39.0% | +0.10  |
| S8 | 34 | +1.65%  | 5.61% | −3.64%  | +15.89% | 38.2% | +0.29  |

Several signals look weak individually (S1 / S3 / S5 / S6 have win% < 40%) but
the leveraged futures upside on the wins compensates. Trade them **as a
portfolio**; individual n per signal is 34–64.

### IS / OOS robustness

Split at 2026-01-09 (~75% in-sample, ~25% out-of-sample). The OOS quarter
outperformed in-sample on the mean (the opposite of what curve-fitting would
predict), and the worst-case is stable across splits — consistent with a real
edge:

| Slice | mean / trade | worst trade |
|---|---|---|
| In-sample (Mar 2025 → Jan 2026) | +0.77% | −4.63% |
| Out-of-sample (Jan 2026 → Apr 2026) | +1.27% | −5.70% |

---

## 4. What is NOT an edge (negative results worth remembering)

1. **Poly opening price.** 386/410 markets open with `poly_up ∈ [0.45, 0.55]` and
   resolve UP 50.78% — the open is already well-calibrated.
2. **Static arb (`poly_sum ≠ 1`).** Only 1 day with sum < 0.99 in 410.
3. **Funding sign as standalone signal.** Tiny ~3 ppt effect on UP rate.
4. **The 3-candle pattern on noon-ET *daily* candles.** LONG variant has
   *negative* directional edge (39% hit, n=28); SHORT variant has 74%
   directional hit but only n=19 — too few to bank on at the daily timeframe.
   (60-minute version of the same pattern lives in
   [Strategy 3](../s3_swing_reversal_pattern_g/).)

---

## 5. Hedge mechanics on a representative trade

Worked example for **S4** ($1 capital):

| Quantity | Value |
|---|---|
| Hedge price `p_h` (DOWN ticket at 240m) | ~0.413 |
| Hedge quantity `Q = 5·0.008 / (1 − 0.413 + 5·0.008·0.413)` | ~0.067 tickets |
| Hedge cost (entry) `H = Q·p_h` | ~0.028 (2.8% of capital) |
| Futures notional after hedge cost | `5 · (1 − 0.028)` ≈ 4.86× |
| Max hedge payoff at resolution `Q·(1 − p_h)` | ~0.039 |
| Futures stop loss `4.86 · 0.008` | ~0.039 ✓ |

The hedge payoff caps the futures stop loss exactly by construction.

---

## 6. March 2026 deep-dive (explicit user-focus month)

- 32 markets; resolved UP 17/32 (53%); fakeout-either rate 87.5%.
- 23 hedged-strategy triggers across the 7 signals.
- Cumulative **+20.2%** on $1 / trade.
- Best day **2026-03-05** — S2_quiet_240 fired and the day dropped 4%: **+15.4%**.
- Worst day **2026-03-25** — S2_quiet_240 stopped out then day resolved against
  hedge: −7.9% with naive hold-to-resolution exit, only **−3.9%** with the
  path-aware close-out. This is the single clearest illustration of the
  close-out value.

---

## 7. Data this strategy uses

Strategy 2 consumes the **lean** "fair" build (29 columns) + its `.meta.json`
sidecars: minute OHLC (spot/futures/mark), funding,
`poly_up_price`/`poly_down_price`/`poly_sum`, and the HAR fair-value overlay.
It does **not** use precomputed signals — it derives its own checkpoint/bucket
signals from the futures path, and reads the `.meta.json` for `K`,
`open_time_utc`, `close_time_utc`.

How the data is built: see [`../../data/README.md`](../../data/README.md).

How it is used:
- `build_dataset.py` collapses each market-day to a summary row.
- `intraday_signal_scanner.py` builds the checkpoint × bucket P(up) grid.
- The simulators read the minute tape for entry price (`futures_close[T]`),
  stop replay, and the path-aware hedge close-out price.

---

## 8. Reproduce — step by step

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
python strategies/s2_path_aware_portfolio/scripts/march_2026_focus.py         # March-2026 deep dive
```

To regenerate the productionized fixed-time signal files directly from the
merged dataset (used by the verification suite):

```bash
python strategies/s2_path_aware_portfolio/scripts/fixed_time_hedged_signals.py "$DATA" \
  --output-dir data/processed-plain-har-intraday-curve/hedged_signal_verification/$(date +%Y%m%d)Tfixed-time
```

The headline per-signal and portfolio tables come from `final_summary.py`.
Outputs land under `strategies/s2_path_aware_portfolio/out/` — that folder is
gitignored, so the CSVs are regenerated every time you run the pipeline.

---

## 9. Honest caveats

- **Execution assumed clean fills at minute-bar `futures_close`.** Live
  slippage on futures + poly bid/ask spread (often 1–2¢ wide) will eat into
  the +0.88%/trade edge. If entry is at the ask and exit at the bid, that's
  1–2% drag on hedge PnL per round-trip.
- **Funding accrual over the 24h window (~1–3 bps) is not modeled** in the
  futures PnL above.
- **Single asset (BTC).** The patterns assume BTC's specific microstructure;
  no transferability claim to other tickers.
- **n per signal is 34–64** — robust as a portfolio but each individual
  signal is one strike away from being noise. Trade them collectively.
- **The 87.3% fakeout rate is a strong intraday property.** The path-aware
  close-out leans heavily on it. If BTC enters a regime with cleaner trends,
  the hedge close-out gain compresses.

---

## 10. Key files

| File | Role |
|---|---|
| `strategies/s2_path_aware_portfolio/scripts/build_dataset.py` | Per-day summary frame |
| `strategies/s2_path_aware_portfolio/scripts/intraday_signal_scanner.py` | Checkpoint × bucket P(up) grid |
| `strategies/s2_path_aware_portfolio/scripts/robust_pattern_simulator.py` | IS/OOS robustness of each edge |
| `strategies/s2_path_aware_portfolio/scripts/path_aware_hedge.py` | Path-aware hedge close-out (the uplift) |
| `strategies/s2_path_aware_portfolio/scripts/final_summary.py` | Headline per-signal + portfolio tables |
| `strategies/s2_path_aware_portfolio/scripts/fixed_time_hedged_signals.py` | Productionized fixed-time signal builder |
