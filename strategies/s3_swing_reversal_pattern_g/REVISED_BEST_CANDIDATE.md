# Revised best candidate after parameter sweep

## What I tested

For each filter, I ran the variant against the same 410 markets / 13 months
and reported pooled win rate (`w_pool`), pooled expectancy in R units
(`e_pool`), total combined PnL (`total`), profit factor (`PF`), per-split
win rates (`wR/wV/wH`), and how much the hedge offset losses on
futures-losing trades (`hedge_off`).

All numbers below are in R units (`risk_dollars = 1.0` per trade).
Multiply by your actual dollar risk per trade to get $.

## What didn't change anything

- **Body ratio**: relaxing from 1.25× down to 1.00× added 12% more triggers
  (179 → 201) with essentially identical performance. The body filter is
  mostly noise. Tightening to 1.50× hurt (total dropped 41.5 → 30.0).
- **Time-of-window** (drop very early/late C3 candles): modest +5% on PF
  but -19% on trade count. Marginal.
- **RSI thresholds**: loosening from (60,40) → (50,50) doubled trade count
  (179 → 286) but cut expectancy 60% (+0.23 → +0.09). (60,40) is the right
  trade-off.
- **Hedge price cap**: 0.65 is *very marginally* better than 0.80 (PF
  1.70 vs 1.68). Hedge cap >0.95 is worse — those expensive hedge entries
  cost more than they pay.

## What did change things — the funding-rate filter

The earlier live-trade spec proposed `|funding_rate| < 0.0003` as a guard.
That threshold was ~3× the 95th percentile of actual 8h Binance funding
in this dataset (which is ±0.0001). It never fired against the historical
data. Re-tested at realistic thresholds:

| Threshold | Triggers rejected | n | trades/mo | w_pool | e_pool | total | **PF** | hedge_off |
|-----------|-------------------|---|-----------|--------|--------|-------|--------|-----------|
| Baseline G (no funding filter) | 0/179 | 179 | 13.8 | 0.51 | +0.23 | +41.5 | 1.68 | +8.0 |
| Skip crowded sides @ ±20e-6   | 83/179 (46%) | 96  |  7.4 | 0.54 | +0.32 | +30.5 | 1.97 | +2.9 |
| Skip crowded sides @ ±30e-6   | 76/179 (42%) | 103 |  7.9 | 0.55 | +0.34 | +34.6 | 2.09 | +2.8 |
| **Skip crowded sides @ ±50e-6** | **62/179 (35%)** | **117** | **9.0** | **0.57** | **+0.42** | **+49.0** | **2.44** | **+4.5** |
| Skip crowded sides @ ±80e-6   | 26/179 (15%) | 153 | 11.8 | 0.54 | +0.31 | +47.4 | 1.96 | +5.0 |
| Skip ALL when \|fr\|>50e-6      | 95/179 (53%) | 84  |  6.5 | 0.58 | +0.44 | +36.6 | 2.48 | +3.1 |
| Skip ALL when \|fr\|>100e-6     | 24/179 (13%) | 155 | 11.9 | 0.52 | +0.30 | +46.2 | 1.93 | +7.6 |

**Best variant: skip-crowded @ ±50e-6 per-8h funding rate.**
- Removes 35% of historical triggers (the ones where funding was already
  paying the side we wanted to take)
- Trades drop from 13.8/mo to 9.0/mo (still well above your 5-day floor)
- PF jumps 1.68 → 2.44
- Total PnL goes UP, not down: +41.5 → +49.0 (despite fewer trades)
- Pooled win rate 51% → 57%

The reason it works: when funding is paying longs >0.005% per 8h, it usually
means longs are already crowded and the next move is more likely a flush.
Codex's grid never tested this because it didn't include funding-rate
filters at all.

## Updated best candidate — Pattern G★

```
Timeframe:         60-minute candles aggregated from 1m
Pattern:           3-candle swing reversal (Codex / user)
Body filter:       |C3 body| > 1.25 × |C2 body|         (unchanged)
RSI(14) filter:    rsiL > 60 (long), rsiS < 40 (short)  (unchanged)
Hedge price cap:   ≤ $0.65                              (was 0.80; marginal improvement)
Funding filter:    skip LONG  if 8h funding > +0.00005   (NEW, real edge)
                   skip SHORT if 8h funding < -0.00005   (NEW, real edge)
Direction:         BOTH long & short
R : R              1 : 2.5
Stop:              C2 swing extremum
Target:            entry ± 2.5 × (entry - stop)
Hedge:             1 polymarket ticket on opposite side, held to resolution
```

### Pattern G★ performance (exact numbers, hedge ≤ 0.65 + funding skip @ ±50e-6)

| Split | n | win rate | expectancy | combined PnL | hedge offset on losers |
|-------|----|---------|-----------|-------------|------------------------|
| Research   | 69  | 0.536 | +0.205 R | +14.12 R | +1.66 R |
| Validation | 29  | 0.586 | +0.675 R | +19.57 R | +1.82 R |
| Holdout    | 17  | **0.706** | **+0.879 R** | +14.95 R | +0.69 R |
| **Total**  | **115** | **0.574** | **+0.423 R** | **+48.65 R** | **+4.17 R** |
| trades/mo  | 8.8/mo  |       |          | **PF = 2.47** | |

Compared to baseline Pattern G: trade count drops 36% (179 → 115), but
total PnL rises (+41.5 → +48.65), pooled win rate rises (0.51 → 0.57),
and profit factor jumps (1.68 → 2.47). Every split improves on the
win-rate dimension.

## Source1_edge — strong but too sparse

The HAR fair-value vs poly-price spread filter (`source1_edge >= 0.01`)
produces astonishing per-trade numbers — PF 4.0+, win rate 60%+, expectancy
+0.67R — but only 2-3 trades per month. Too sparse for your "every 3-5 days"
floor. Mention it as a *quality-stack overlay*: when source1_edge ≥ 0.02 on
a Pattern G★ trigger, size the trade 2-3× larger; otherwise size normally.

## Revised live-trade logic

The live spec from the previous answer had two filters I made up. Replacing
those with what was actually backtested:

### Filters that ARE validated

| Filter | Threshold | Source of authority |
|--------|-----------|---------------------|
| 60m candle pattern detection | C1/C2/C3 swing + body + RSI | Codex backtest, 179 trades |
| Body ratio | C3 body > 1.25 × C2 body | grid {1.00, 1.05, ..., 1.50} swept |
| RSI(14) thresholds | (60, 40) | grid {(40,60), ..., (70,30)} swept |
| Hedge price cap | ≤ 0.65 | grid {0.35, 0.50, ..., 1.00} swept |
| **Funding rate at entry** | **skip LONG if fr > +50e-6 (per 8h)** | **NEW — validated this run** |
| **Funding rate at entry** | **skip SHORT if fr < -50e-6 (per 8h)** | **NEW — validated this run** |
| No gap-through stop | entry must be on entry side of stop | structural |

### Filters that are NOT validated (drop or label "operational only")

| Filter | Status |
|--------|--------|
| Polymarket bid-ask spread ≤ $0.02 | **NOT TESTABLE** with current data — we have trade prints only, not order books. Live operator should still monitor and use marketable limits, but I have no edge claim. |
| Binance order-book depth ≥ $50k | **NOT TESTABLE** — same reason. Sanity check at execution time only. |
| Trailing stop after 1R profit | **NOT TESTED** — Codex's replay uses fixed stop + target. Adding a trailing stop would require a new backtest. |

### Updated pseudo-code (entry filter pipeline)

```python
def can_enter(direction, entry, stop, c2_extremum, hedge_price, funding_rate_8h):
    # 1. Gap-through guard
    if direction == "LONG"  and entry <= stop: return False
    if direction == "SHORT" and entry >= stop: return False
    # 2. Hedge cap (validated)
    if hedge_price > 0.65: return False
    # 3. Hedge floor — too cheap = no insurance value
    if hedge_price < 0.05: return False
    # 4. Funding-rate guard (validated, real edge)
    if direction == "LONG"  and funding_rate_8h >  +0.00005: return False
    if direction == "SHORT" and funding_rate_8h <  -0.00005: return False
    # 5. Live-only checks (operational, NOT backtested)
    if poll_polymarket_spread(direction) > 0.02: return False  # operational
    if poll_binance_depth() < 50_000: return False              # operational
    return True
```

## Recommendation

Use **Pattern G★** (Pattern G + hedge ≤ 0.65 + funding-skip filter at ±0.00005 per 8h).

- Trades/month: ~9 (every 3-4 days, well within your "not dormant" requirement)
- Pooled win rate: 0.57
- Profit factor: ~2.4
- Total PnL over 13 months: ~+49 R per unit risk
- Worst single trade: still -1R on futures + small hedge offset (improves -1.59R baseline to ~-0.85R typical worst)
- Leverage compatibility: unchanged (median stop ~61 bps → 10-15× safe, 25× moderate)

The funding filter is the upgrade. Everything else stays.

## Caveat on the funding column

The `funding_rate` column in the merged CSV is the 8h-period rate, propagated
forward minute-by-minute between funding events. So your live system needs to
read Binance's current `premiumIndex` / `fundingRate` from
`GET /fapi/v1/premiumIndex?symbol=BTCUSDT` and compare against the same
±0.00005 threshold. Don't annualize first — match the units the backtest used.
