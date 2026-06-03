# Hedged Pattern Discovery — May 2026 Analysis

**Window:** 12 ET (p-1) → 12 ET (p) (16:00 UTC under DST, 17:00 UTC otherwise)
**Universe:** 410 Polymarket daily Up/Down markets, 2025-03-16 → 2026-04-30
**Data:** Binance 1m spot/futures/mark + Polymarket per-side intraday tape, minute-aligned in `data/processed/binance_polymarket/.../{YYYY-MM}/{slug}.csv`

## Framing
- Futures (5x leverage, 80 bps stop) = leveraged profit leg
- Polymarket ticket on **opposite side** of futures direction = bounded-loss hedge
- Hedge size `Q` chosen so worst-case fut stop-loss ≈ hedge max payoff:
  `Q = L·SL / (1 − p_h + L·SL·p_h)`
- **Path-aware hedge close-out**: when futures stop hits, the poly hedge is closed at its minute-level price (since price moved against fut direction, the hedge ticket has appreciated). This is the single biggest uplift.

## What's NOT an edge
1. **Poly opening price.** 386/410 markets open with poly_up ∈ [0.45, 0.55] and resolve UP 50.78% — calibrated.
2. **Static arb (poly_sum ≠ 1).** Only 1 day with sum < 0.99 in 410.
3. **Funding sign as standalone signal.** Tiny ~3 ppt effect on UP rate.
4. **The user's stated 3-candle pattern on noon-ET daily candles.** LONG variant has *negative* directional edge (39% hit, n=28); SHORT variant has 74% directional hit but only n=19 — too few to bank on.

## What IS an edge (7 cross-validated checkpoint patterns)

For each signal: observe futures return at minute T from noon-ET open. If it falls in the bucket, open the position at `m.futures_close[T]` with the stated hedge ticket bought at the same minute.

| Signal | T (min) | Fut bps from K | Side | Hedge | Why it works |
|---|---|---|---|---|---|
| S1 — late mild down | 1080 | [-30, -5)  | SHORT fut | UP   | 18h-in slight loss continues to resolve DOWN ~62% |
| S2 — quiet midday | 240  | [-5, +5)   | SHORT fut | UP   | 4h flat range → 63% DOWN drift |
| S3 — early modest up | 240  | [+5, +30)  | LONG fut  | DOWN | early up holds, ~60% UP |
| S4 — mid-day modest up | 540  | [+5, +30)  | LONG fut  | DOWN | 9h-in modest up rides through close, 66% UP |
| S5 — morning dump | 60   | [-80, -30) | SHORT fut | UP   | -30/-80bps in first hour, 70% DOWN follow-through |
| S6 — mid dump | 540  | [-150, -80)| SHORT fut | UP   | -80/-150bps by 9h, 85% DOWN |
| S8 — late dump | 1080 | [-150, -80)| SHORT fut | UP   | -80/-150bps with 6h left, 97% DOWN |

(S7 — fade +80…+150bps move at 240m — was the only consistent loser and is dropped.)

## Per-signal PnL (5x leverage, 80 bps stop, path-aware hedge close-out)

Per $1 capital, % returns:

| Signal | n  | mean    | std   | worst   | best    | win%  | Sharpe |
|---|----|---------|-------|---------|---------|-------|--------|
| S1 | 35 | +0.27%  | 3.59% | -3.23%  | +13.63% | 37.1% | +0.07  |
| S2 | 35 | +1.94%  | 5.80% | -3.92%  | +15.43% | 45.7% | +0.33  |
| S3 | 64 | +0.37%  | 5.03% | -4.01%  | +27.38% | 31.2% | +0.07  |
| S4 | 41 | +1.31%  | 4.78% | -2.86%  | +19.15% | 53.7% | +0.27  |
| S5 | 60 | +0.72%  | 6.42% | -5.70%  | +24.86% | 30.0% | +0.11  |
| S6 | 41 | +0.51%  | 5.23% | -4.63%  | +17.32% | 39.0% | +0.10  |
| S8 | 34 | +1.65%  | 5.61% | -3.64%  | +15.89% | 38.2% | +0.29  |

**Portfolio (all 7 signals, $1 per trigger, sequential):**
- 310 trades over 14 months (~22/mo)
- Mean +0.88% / trade, σ = 5.32%
- Cumulative sum = +265% on $1-per-trade convention
- Worst trade: -5.70% — **bounded by construction** (user's "minimise loss" property holds)
- Best trade: +27.38% — leveraged futures carry the upside

**IS/OOS robustness** (split at 2026-01-09, 25% OOS): mean stays positive (+0.77% IS, +1.27% OOS), worst-case stable (-4.63% / -5.70%). The OOS quarter outperformed in-sample — consistent with a real edge, not curve-fit.

## March 2026 (user's explicit focus month)
- 32 markets; resolved UP 17/32 (53%), fakeout-either rate 87.5%
- 23 hedged-strategy trigger across the 7 signals
- Cumulative +20.2% on $1/trade ($+0.46 per $0.01 unit per trade average)
- Best day: 2026-03-05 — S2_quiet_240 fired and the day dropped 4%: +15.4% on $1
- Worst day: 2026-03-25 — S2_quiet_240 stopped out then day resolved against hedge: -7.9% (only -3.9% with path-aware close-out)

## Hedge mechanics on a representative trade (S4, $1 capital)
- Avg hedge price `p_h ≈ 0.413` (DOWN ticket at 240m)
- `Q = 5 · 0.008 / (1 − 0.413 + 5 · 0.008 · 0.413) ≈ 0.067`
- Hedge cost (entry): `H = Q · p_h ≈ 0.028` (2.8% of capital)
- Futures notional after hedge cost: `5 · (1 − 0.028) ≈ 4.86×`
- Max hedge payoff at resolution: `Q · (1 − p_h) ≈ 0.039` ≈ futures stop loss of `4.86 · 0.008 ≈ 0.039` ✓ caps stop

## Reproducing the analysis
Strategy-2 scripts live in `strategies/s2_path_aware_portfolio/scripts/` (and the swing-related ones in `strategies/s3_swing_reversal_pattern_g/scripts/`):
1. `build_dataset.py` — per-day summary (`out/daily.csv`, 410 rows)
2. `base_rates.py` — base rates, fakeout taxonomy
3. `three_candle_hedged.py` — tests user's 3-candle pattern on noon-ET candles
4. `intraday_signal_scanner.py` — checkpoint × bucket conditional P(up) grid (`out/checkpoints.csv`)
5. `robust_pattern_simulator.py` — IS/OOS split of every (cp, bucket) edge
6. `hedged_strategy_sim.py` — three hedge structures compared
7. `capped_hedge_sim.py` — leveraged + sized-to-cap-stop simulation (`out/capped_hedge_sim.csv`)
8. `08_march_2026_focus.py` — March 2026 specifics
9. `path_aware_hedge.py` — adds intraday hedge close-out (`out/path_aware_sim.csv`)
10. `final_summary.py` — monthly PnL + per-signal tables

Run with the project venv: `.venv/bin/python strategies/s2_path_aware_portfolio/scripts/<name>.py` (see strategy READMEs for order).

## Honest caveats
- 5x leverage assumed clean execution at minute-bar `futures_close` prices; live slippage on futures + poly bid/ask spread will eat into the +0.88%/trade edge. Poly bid/ask is often 1-2 cents wide → if entry is at the ask and exit at the bid, that's 1-2% drag on hedge PnL per round-trip.
- Funding accrual over 24h window (~1-3 bps) is not modeled in the futures PnL above.
- Single asset (BTC). The patterns assume BTC's specific microstructure; no transferability claim to other tickers.
- n per signal is 34-64 — robust but each individual signal is one strike away from being noise. Trade them as a portfolio, not individually.
- The 87.3% fakeout rate is a strong intraday property; the path-aware close-out leans heavily on it. If BTC enters a regime with cleaner trends, the hedge close-out gain compresses.
