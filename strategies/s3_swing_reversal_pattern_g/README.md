# Strategy 3 — Pattern G★: Hedged 60-Minute Swing-Reversal

**Status:** 🧪 Research candidate — validated on 13 months, not yet live-traded.
**Code home:** `strategies/s3_swing_reversal_pattern_g/scripts/` (mining engine + ranking).
**Dataset:** `data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees/`
**Full spec:** [`SWING_STRATEGY.md`](SWING_STRATEGY.md)

---

## 1. The idea

On **60-minute candles** inside each noon-ET window, detect a 3-candle swing
reversal and trade it directionally with a fixed R:R, hedged with one Polymarket
ticket on the opposite side.

**LONG** (fade a failed dip): C2 is the swing low (`C2.low < C1.low, C3.low`),
C3 is bullish, `|C3 body| > 1.25 × |C2 body|`, Wilder **RSI(14) > 60**, and the
C4 open hasn't gapped through `C2.low`. **SHORT** is the exact mirror with
RSI < 40. Entry = C4 open, stop = C2 extremum, target = entry ± **2.5R**. Buy the
Polymarket **DOWN** ticket for longs / **UP** for shorts as bounded-loss insurance.

Two edge filters matter most:
- **Funding-rate guard** (±50e-6 per 8h): skip when funding already pays our side.
  Lifts PF **1.68 → 2.47**.
- **Hedge-price cap** ≤ 0.65.

Futures held to stop/target; the hedge rides to noon-ET resolution.

## 2. Verdict

**A promising, well-behaved candidate — but treat the thin holdout with caution.**

| Split | Trades | Win% | PF |
|---|---|---|---|
| Research (2025-04 → 2025-11) | 69 | 53.6% | 1.65 |
| Validation (2025-12 → 2026-02) | 29 | 58.6% | 3.49 |
| Holdout (2026-02 → 2026-04) | 17 | 70.6% | 5.04 |
| **All** | **115** | **57.4%** | **2.47** |

Futures are the profit engine (+52.25R); the hedge costs ~3% of profit but
recovers ~12% of futures losses. **Use the pooled 57.4% win rate for
expectations** — the 70.6% holdout (n=17) is likely sample-noise high. No
slippage/fees modeled (haircut ~10–15%). Single asset, single regime.

## 3. Data this strategy uses

It consumes the **rich** processed build (same as Strategy 1) because it needs:
`funding_rate` (the ±50e-6 guard), `poly_up_price`/`poly_down_price` (hedge
pricing + the 0.05–0.65 cap), `source1_edge` (an optional size-up overlay), and
futures OHLC (60-min candle aggregation + R levels). The lean "fair" build lacks
these columns.

- **How the data is built:** see [`../../data/README.md`](../../data/README.md).
- **How it is used:** `mine_hedged_patterns.py` aggregates the 1-minute futures
  tape into N-minute candles, computes Wilder RSI(14), detects the 3-candle
  pattern per variant, and replays each trade (stop / target / resolution exit)
  while pricing the hedge from the poly columns.

## 4. Reproduce — step by step

```bash
make setup && source .venv/bin/activate
DATA=data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees
```

**Step 1 — Mine the full parameter grid** (timeframe × R × body ratio × RSI pair
× hedge cap × filters → ~thousands of variants), writing the summary + top trades:
```bash
python strategies/s3_swing_reversal_pattern_g/scripts/mine_hedged_patterns.py "$DATA" \
  --start-date 2025-04-01 --end-date 2026-04-30 \
  --timeframes 5,15,30,60 --reward-rs 1,2,3,4 \
  --body-ratios 1,1.25,1.5 --hedge-price-caps 0.35,0.5,0.65,0.8,1.0 \
  --output-dir data/processed-plain-har-intraday-curve/hedged_pattern_mining/$(date +%Y%m%d)Trepro
```
This produces `pattern_summary.csv` and `top_trades.csv` in `--output-dir`.

**Step 2 — Rank the mined variants by win rate** (verifies the original mining):
```bash
python strategies/s3_swing_reversal_pattern_g/scripts/rank_codex_variants.py
```

**Step 3 — Rank per-R / per-timeframe** (why 60-min + R=2.5 wins):
```bash
python strategies/s3_swing_reversal_pattern_g/scripts/rank_by_R.py
```

**Step 4 — Individual parameter-tweak sweep** (body ratio, RSI, hedge cap):
```bash
python strategies/s3_swing_reversal_pattern_g/scripts/param_tweaks.py
```

**Step 5 — Apply the realistic funding guard + extras** (this produces the
headline "hedge≤0.65 + funding-skip" → PF 2.47 row):
```bash
python strategies/s3_swing_reversal_pattern_g/scripts/funding_realistic_and_extras.py
```

> Note: steps 2–4 read the committed mining summary at
> `data/processed-plain-har-intraday-curve/hedged_pattern_mining/20260527Tapr2025-apr2026/pattern_summary.csv`.
> Either rebuild that path in Step 1 (`--output-dir …/20260527Tapr2025-apr2026`)
> or point the scripts at your fresh `--output-dir`.

Cross-check results against [`SWING_STRATEGY.md`](SWING_STRATEGY.md)
§7 (performance) and the reference notes
[`CODEX_VERIFICATION.md`](CODEX_VERIFICATION.md) and [`REVISED_BEST_CANDIDATE.md`](REVISED_BEST_CANDIDATE.md).

## 5. Key files

| File | Role |
|---|---|
| `strategies/s3_swing_reversal_pattern_g/scripts/mine_hedged_patterns.py` | Candle aggregation, Wilder RSI, 3-candle detector, exit replay, grid sweep |
| `strategies/s3_swing_reversal_pattern_g/tests/test_mine_hedged_patterns.py` | Unit tests for the engine |
| `strategies/s3_swing_reversal_pattern_g/scripts/param_tweaks.py` | Parameter-tweak sweep |
| `strategies/s3_swing_reversal_pattern_g/scripts/funding_realistic_and_extras.py` | Funding guard + headline row |
| `strategies/s3_swing_reversal_pattern_g/SWING_STRATEGY.md` | Full strategy spec (entry, sizing, lifecycle, pseudo-code) |
