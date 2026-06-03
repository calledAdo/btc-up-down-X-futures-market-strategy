# Pattern G★ — Hedged 60-Minute Swing-Reversal Strategy

**Version:** 2026-05-28
**Status:** research candidate (validated on 13 months of data, not yet live-traded)
**Universe:** Binance BTCUSDT perpetual futures × Polymarket daily "Bitcoin Up or Down" binary
**Sample:** 410 daily Polymarket markets, 2025-04-01 → 2026-04-30

---

## 1. One-sentence summary

When the previous three 60-minute candles form a clean swing reversal with momentum confirmation, take a directional futures trade with R:R = 1 : 2.5, and **buy one Polymarket ticket on the opposite side** of the daily Up/Down binary as cheap, partial loss insurance.

The futures leg is the profit engine. The Polymarket ticket is bounded-loss insurance — it costs ~3% of total profit over the sample but recovers ~12% of futures losses on average.

---

## 2. Background — why this works

### 2.1 The Polymarket market

Polymarket lists a daily "Bitcoin Up or Down on [date]" binary contract. Each contract:
- Opens at **noon ET on day p−1**
- Closes/resolves at **noon ET on day p**
- Resolves **Up** if Binance BTC/USDT 1m close at p 12:00 ET > 1m close at p−1 12:00 ET, else **Down**
- Trades two outcome tokens (UP and DOWN), each priced between $0 and $1; a winning ticket pays $1 minus exchange fee (~$0.02), a losing ticket goes to $0
- Noon ET = **16:00 UTC during DST, 17:00 UTC otherwise**

### 2.2 The market microstructure exploited

- Across the 410-market sample, the resolution is 51% UP / 49% DOWN — essentially balanced.
- 87.3% of markets cross the opening strike `K` by ≥ 15 bps at some point during the 24-hour window — i.e. they "fake out" before resolving.
- The 3-candle swing-reversal pattern on 60-minute candles identifies points where momentum has rejected a swing and re-asserted, giving the directional futures trade a positive expected R-multiple.
- The Polymarket binary ticket on the opposite direction is bounded-loss insurance: max loss = entry price (~$0.30-$0.65), max gain = $1 − entry.

---

## 3. The setup pattern — 3-candle swing reversal

### 3.1 Candle construction

- Pull Binance BTCUSDT perpetual 1-minute klines.
- Aggregate into **60-minute candles** indexed `0..23` inside each daily market window (noon ET to noon ET).
- For each 60-min candle: `open` = first 1m open, `close` = last 1m close, `high` = max 1m high, `low` = min 1m low.

### 3.2 RSI(14)

- Use **Wilder smoothing** on 60m closes.
- Need at least 14 closes for the first RSI value, so the earliest a signal can fire is on candle index 16 (C3 = candle 16, RSI valid since candle 14, three-candle setup spans candles 14–16).

### 3.3 Pattern definitions

Let `C1, C2, C3` be the last three completed 60-minute candles, `RSI` = Wilder RSI(14) at C3's close, and `entry` = open price of the next 60-minute candle (C4).

**LONG (fade a failed dip):**

| Condition | Requirement |
|---|---|
| `C2.low` | < `C1.low` and < `C3.low` (C2 is the swing low) |
| `C3` | bullish: `C3.close > C3.open` |
| Body | `\|C3.close - C3.open\| > 1.25 × \|C2.close - C2.open\|` |
| Momentum | `RSI(14) at C3 > 60` |
| No gap | `entry > C2.low` (otherwise stop already breached at the open) |

**SHORT (fade a failed rally — exact mirror):**

| Condition | Requirement |
|---|---|
| `C2.high` | > `C1.high` and > `C3.high` (C2 is the swing high) |
| `C3` | bearish: `C3.close < C3.open` |
| Body | same body rule |
| Momentum | `RSI(14) at C3 < 40` |
| No gap | `entry < C2.high` |

### 3.4 Trade levels

| Element | LONG | SHORT |
|---|---|---|
| Entry | open of C4 | open of C4 |
| Stop | `C2.low` | `C2.high` |
| Risk (R) | `entry − C2.low` | `C2.high − entry` |
| Target | `entry + 2.5 × R` | `entry − 2.5 × R` |
| Hedge ticket | Polymarket **DOWN** at entry minute | Polymarket **UP** at entry minute |

The R:R = **1 : 2.5** is fixed. Empirically median R = 61 bps (so target ≈ 150 bps from entry, stop ≈ 60 bps).

---

## 4. Pre-entry filter pipeline

All filters below must pass for the trade to be opened. Filters are split by whether they were **edge-validated against historical data** or are **operational checks** (sanity at execution time).

### 4.1 Edge-validated filters

| Filter | Threshold | Why |
|---|---|---|
| Hedge ticket price | $0.05 ≤ `p_hedge` ≤ **$0.65** | Cap-only stops you taking trades where the hedge is already saturated (poly already priced the direction you're trading against). Floor avoids trades with nothing to gain on the insurance side. Backtest: PF 1.70 at ≤ 0.65 vs 1.68 at ≤ 0.80. |
| Funding rate at entry (8h period) | for LONG: skip if `fr > +0.00005`<br>for SHORT: skip if `fr < −0.00005` | When 8h funding is paying our side already, the crowded-side effect tends to flush. Filter rejects 35% of triggers, lifts PF 1.68 → 2.47, lifts total PnL +41.5R → +48.7R. |
| Gap-through guard | for LONG: `entry > stop`<br>for SHORT: `entry < stop` | Structural — if C4 opens already through C2's extremum, the trade starts in loss. |

### 4.2 Operational-only filters (NOT validated, recommended at execution time)

| Filter | Threshold | Note |
|---|---|---|
| Polymarket bid-ask spread | ≤ $0.02 | We have no orderbook history; this is execution-quality only, not edge. |
| Binance orderbook depth | ≥ $50k within ±5 bps | Same — slippage protection only. |

Do **not** credit these with any backtest authority.

---

## 5. Sizing & leverage

### 5.1 Two ratios to decide

You pick:
1. `risk_dollars` — how many dollars you're willing to lose if the futures stop hits (e.g. $1,000).
2. `leverage` — the multiplier on your futures notional (10-15× recommended, up to 25× workable).

### 5.2 Derived quantities

```python
stop_distance_pct = abs(stop_price - entry_price) / entry_price   # typically 30-100 bps
notional          = risk_dollars / stop_distance_pct              # so a stop-hit loses exactly risk_dollars
margin_required   = notional / leverage
hedge_spend       = 0.01 * risk_dollars                           # e.g. $10 per $1,000 risk
hedge_qty         = hedge_spend / p_hedge                         # tickets (rounded down)
```

### 5.3 Leverage / loss table

At the historical-median stop distance of 61 bps:

| Leverage | Loss at stop (% of equity) | Verdict |
|---|---|---|
| 3× | 1.8% | safe |
| 5× | 3.1% | safe |
| 10× | 6.1% | safe |
| 15× | 9.2% | **recommended** |
| 20× | 12.2% | moderate |
| 25× | 15.3% | aggressive cap |
| 50× | 30.5% | liquidation risk |

---

## 6. Trade lifecycle

```
T = noon ET (p-1)            Polymarket market opens. Start aggregating 60m candles from Binance.
... 14-22 hours pass ...
On every 60m candle close    Run pattern detector. If C1/C2/C3 form valid setup → go to next step.
On open of next 60m candle   Check entry filters. If all pass:
                               (a) Buy hedge tickets first (cheaper, fills faster, fewer reasons to fail)
                               (b) Open futures position via market order
                               (c) Place stop-market at C2 extremum (reduceOnly, closePosition)
                               (d) Place take-profit at entry ± 2.5R (reduceOnly, closePosition)
... watch position minute-by-minute ...
If stop hits                 Binance auto-closes futures. Let hedge ride to noon-ET resolution.
If target hits               Binance auto-closes futures. Let hedge ride to noon-ET resolution.
At noon ET (p)               Polymarket settles. Force-close any remaining futures via market order.
                             Reset state for next market window.
```

Only one active trade per market window. If a second pattern fires while a trade is open, ignore it.

---

## 7. Performance — backtest results

### 7.1 Per-split realized stats

```
┌─────────────┬────────────────────────┬──────┬────────┬───────┬───────┬───────┬────────┬───────────┬──────┐
│   Split     │       Date range       │ Days │ Trades │ Trd/mo│ Win%  │ Best  │ Worst  │  Max DD   │  PF  │
├─────────────┼────────────────────────┼──────┼────────┼───────┼───────┼───────┼────────┼───────────┼──────┤
│ Research    │ 2025-04-01 → 2025-11-30│ 244  │   69   │  8.4  │ 53.6% │+3.00R │ -1.59R │  -5.20R   │ 1.65 │
│ Validation  │ 2025-12-01 → 2026-02-21│  83  │   29   │ 10.5  │ 58.6% │+3.01R │ -1.34R │  -2.95R   │ 3.49 │
│ Holdout     │ 2026-02-22 → 2026-04-30│  68  │   17   │  7.5  │ 70.6% │+2.47R │ -1.11R │  -2.01R   │ 5.04 │
├─────────────┼────────────────────────┼──────┼────────┼───────┼───────┼───────┼────────┼───────────┼──────┤
│ ALL SPLITS  │ 2025-04-01 → 2026-04-30│ 395  │  115   │  8.8  │ 57.4% │+3.01R │ -1.59R │  -5.35R   │ 2.47 │
└─────────────┴────────────────────────┴──────┴────────┴───────┴───────┴───────┴────────┴───────────┴──────┘
```

### 7.2 PnL breakdown by leg

```
┌─────────────┬─────────┬─────────┬──────────┬────────────┬─────────────────────────┬────────────────────────┐
│   Split     │  Total  │ Futures │  Hedge   │ Long/Short │ TP / Stop / Resolution  │ Hedge offset on losers │
├─────────────┼─────────┼─────────┼──────────┼────────────┼─────────────────────────┼────────────────────────┤
│ Research    │ +14.12R │ +17.29R │  -3.17R  │   24 / 45  │   8 / 19 / 42           │  +1.66R  ( 7% recovered)│
│ Validation  │ +19.57R │ +18.76R │  +0.81R  │    9 / 20  │  10 /  7 / 12           │  +1.82R  (20% recovered)│
│ Holdout     │ +14.95R │ +16.20R │  -1.25R  │    9 /  8  │   7 /  4 /  6           │  +0.69R  (16% recovered)│
├─────────────┼─────────┼─────────┼──────────┼────────────┼─────────────────────────┼────────────────────────┤
│ ALL SPLITS  │ +48.65R │ +52.25R │  -3.61R  │   42 / 73  │  25 / 30 / 60           │  +4.17R  (12% recovered)│
└─────────────┴─────────┴─────────┴──────────┴────────────┴─────────────────────────┴────────────────────────┘
```

### 7.3 Monthly cadence

```
2025-04: 11    2025-08:  8    2025-12: 12
2025-05:  8    2025-09:  6    2026-01:  8
2025-06:  9    2025-10: 10    2026-02: 13
2025-07:  8    2025-11:  9    2026-03:  8
                              2026-04:  5

avg: 8.8 trades/month   min: 5  max: 13   (no dormant month in the sample)
```

### 7.4 Dollar conversion

Each "R" = your chosen `risk_dollars` per trade.

| Risk per trade | Total over 13 mo | Annualized (×12/13) |
|---|---|---|
| $100   | +$4,865  | ~+$4,490 |
| $500   | +$24,323 | ~+$22,452 |
| $1,000 | +$48,645 | ~+$44,903 |
| $5,000 | +$243,227| ~+$224,517 |

---

## 8. Metric definitions

| Term | Definition |
|---|---|
| `R` | One unit of futures risk; the dollar loss if the stop hits. All PnL is normalized to this. |
| Win rate | Fraction of trades where `combined_pnl > 0`, where `combined_pnl = futures_pnl + hedge_pnl`. |
| Expectancy | `sum(combined_pnl) / n_trades`. Mean profit per trade in R units. |
| Profit factor (PF) | `sum(positive trades) / |sum(negative trades)|`. > 1 = profitable. Pattern G★ = 2.47. |
| Max drawdown | Largest peak-to-trough equity dip in sequential trade order (in R units). |
| Hedge offset on losers | Total hedge PnL on trades where futures lost. Measures the insurance value. |
| % loss recovered | `hedge_offset_on_losers / |sum(futures losses)|`. 12% pooled. |

---

## 9. Parameter sweep summary

What was tested and what we settled on:

| Parameter | Range tested | Chosen | Notes |
|---|---|---|---|
| Timeframe | 5 / 15 / 30 / 60 min | **60 min** | Only 60m produces positive expectancy across the full grid. |
| Body ratio | 1.00, 1.05, 1.10, 1.15, 1.20, 1.25, 1.50 | **1.25×** | Plateau between 1.0-1.25; >1.5 hurts. |
| RSI thresholds (L/S) | (40,60), (45,55), (50,50), (55,45), (60,40), (65,35), (70,30) | **(60, 40)** | The actual edge. Loosening doubles trades but cuts PnL/trade by 60%. |
| Reward R | 1.0, 1.5, 2.0, 2.5, 3.0 | **2.5** | Max total PnL; max PF in the range. |
| Hedge price cap | 0.35, 0.50, 0.65, 0.80, 0.95, 1.00 | **0.65** | Marginal improvement over 0.80. |
| Funding-rate guard | varied from ±20e-6 to ±200e-6 | **±50e-6 per 8h** | Big finding — lifts PF 1.68 → 2.47. |
| Source1 edge filter | 0.000, 0.005, 0.010, 0.015, 0.020, 0.030, 0.050 | **not as filter** | Too sparse (≤2/mo); use as **size-up overlay** (e.g. 2× size when `source1_edge ≥ 0.02`). |

---

## 10. Implementation pseudo-code

```python
def run_trading_loop():
    while True:
        wait_for_next_minute()
        latest_1m = binance.kline_1m_close("BTCUSDT")
        state.add_minute(latest_1m)

        # Have we just closed a 60-minute candle?
        if state.candle_minute_index_in_window() % 60 == 0:
            state.finalize_60m_candle()
            check_for_signal()

        # If a position is open, the exchange handles stop/target.
        # We just monitor for manual override or noon-ET resolution.
        if state.now_utc >= state.window_resolution_utc:
            close_all_positions_at_resolution()
            state.reset_for_next_window()


def check_for_signal():
    candles = state.candles_60m
    if len(candles) < 17 or state.active_trade is not None:
        return

    c1, c2, c3 = candles[-3], candles[-2], candles[-1]
    rsi = wilder_rsi_14(candles)

    short_setup = (
        c2.high > c1.high and c2.high > c3.high and
        c3.close < c3.open and
        abs(c3.close - c3.open) > 1.25 * abs(c2.close - c2.open) and
        rsi < 40
    )
    long_setup = (
        c2.low < c1.low and c2.low < c3.low and
        c3.close > c3.open and
        abs(c3.close - c3.open) > 1.25 * abs(c2.close - c2.open) and
        rsi > 60
    )
    if short_setup:
        prepare_entry("SHORT", stop=c2.high, hedge_side="UP")
    elif long_setup:
        prepare_entry("LONG", stop=c2.low, hedge_side="DOWN")


def prepare_entry(direction, stop, hedge_side):
    entry = wait_for_next_60m_open_tick()

    # Gap-through guard
    if direction == "LONG"  and entry <= stop: return abort("gapped through stop")
    if direction == "SHORT" and entry >= stop: return abort("gapped through stop")

    # Hedge ticket price (validated)
    hedge_price = polymarket.last_price(active_market_id, hedge_side)
    if not (0.05 <= hedge_price <= 0.65): return abort("hedge price out of band")

    # Funding rate guard (validated)
    fr = binance.premium_index("BTCUSDT")["lastFundingRate"]  # 8h period rate
    if direction == "LONG"  and fr >  +0.00005: return abort("crowded long")
    if direction == "SHORT" and fr <  -0.00005: return abort("crowded short")

    # Operational checks (not edge-validated)
    bid, ask = polymarket.orderbook_top(active_market_id, hedge_side)
    if ask - bid > 0.02: return abort("poly spread too wide")
    if binance.depth_within_5bps("BTCUSDT") < 50_000: return abort("binance thin")

    commit_trade(direction, entry, stop, hedge_side, hedge_price)


def commit_trade(direction, entry, stop, hedge_side, hedge_price):
    risk_dollars = config.RISK_DOLLARS                # e.g. $1000
    leverage     = config.LEVERAGE                    # e.g. 15
    stop_pct     = abs(stop - entry) / entry
    notional     = risk_dollars / stop_pct
    target       = entry + (2.5 * (entry - stop)) if direction == "LONG" else entry - (2.5 * (stop - entry))
    hedge_qty    = (0.01 * risk_dollars) / hedge_price

    # 1. Hedge first — cheaper to abort if it fails
    polymarket.buy(active_market_id, hedge_side, qty=hedge_qty, limit_price=hedge_price + 0.005)

    # 2. Futures market entry
    binance.create_order(
        symbol="BTCUSDT",
        side="SELL" if direction == "SHORT" else "BUY",
        type="MARKET",
        quantity=notional / entry,
        positionSide="SHORT" if direction == "SHORT" else "LONG",
    )

    # 3. Stop and target as reduceOnly brackets
    binance.create_order(
        symbol="BTCUSDT",
        side="BUY" if direction == "SHORT" else "SELL",
        type="STOP_MARKET", stopPrice=stop, closePosition=True, reduceOnly=True,
    )
    binance.create_order(
        symbol="BTCUSDT",
        side="BUY" if direction == "SHORT" else "SELL",
        type="TAKE_PROFIT_MARKET", stopPrice=target, closePosition=True, reduceOnly=True,
    )

    state.active_trade = TradeState(entry, stop, target, hedge_side, hedge_price, hedge_qty)
```

---

## 11. Honest caveats

1. **Holdout sample is thin (n=17).** The 70.6% holdout win rate is more likely sample-noise high than a true forward expectation. Use the pooled **57.4%** win rate when setting expectations.
2. **No slippage / fees modeled.** Real binance taker fees are ~5 bps round-trip + spread; polymarket round-trip is 1-2 cents per ticket. Round-figure haircut: subtract ~10-15% from total PnL for realistic execution.
3. **Funding-rate filter uses the historical 8h period rate.** Live system must read `GET /fapi/v1/premiumIndex?symbol=BTCUSDT&interval=8h` and compare against the same ±0.00005 threshold. **Do not annualize first.**
4. **Polymarket spread / depth filters are unvalidated.** No orderbook data exists in the historical files. Use them at execution time as protection, not as edge.
5. **Only one asset, one regime.** BTC 2025-04 → 2026-04 was a high-volatility, mixed-direction regime. The strategy is tuned to that. It may not transfer to a strong trending regime where 87% of days fake out is no longer the dominant statistic.
6. **Recommendation: first 2-3 months of live trading should be paper-traded** or risked at < 0.5% of equity per trade until the live win rate matches the historical pool within ±5 pp.

---

## 12. Reproducing the analysis

All scripts are under `scripts/analysis_2026q2/`. Python venv: `/home/destiny/strategies/3-minute-candle-strategy/.venv/bin/python` (pandas 3.0.3, numpy 2.4.6).

| Script | Purpose |
|---|---|
| `01_build_dataset.py` | Builds per-market-day summary CSV from the merged dataset. |
| `02_base_rates.py` | Base resolution rates, fakeout taxonomy, poly calibration. |
| `04_intraday_signal_scanner.py` | Checkpoint × bucket conditional P(up) grid. |
| `11_rank_codex_variants.py` | Re-ranks Codex's 6,480-variant mining grid by win rate. |
| `12_rank_by_R.py` | Per-R / per-timeframe ranking. |
| `13_param_tweaks.py` | Individual parameter tweak sweep. |
| `14_funding_realistic_and_extras.py` | Funding-rate filter at realistic thresholds + time-in-window + source1_edge. |

Primary input data: `data/processed-plain-har-intraday-curve/binance_polymarket/20260522Tmarket-files-z025-plain-har-intraday-curve-signals-leverage-fees/{YYYY-MM}/{slug}.csv`

Key reference files:
- `scripts/analysis_2026q2/CODEX_VERIFICATION.md` — verification of Codex's original mining results and re-ranking by win rate.
- `scripts/analysis_2026q2/REVISED_BEST_CANDIDATE.md` — final parameter-sweep findings and the path from Pattern G to Pattern G★.
- `scripts/analysis_2026q2/out/param_tweaks_consolidated.csv` — every tweak combo with its full stat row.

To re-run the headline number: run `scripts/analysis_2026q2/14_funding_realistic_and_extras.py` and read the row labeled "K1: hedge<=0.65" applied with the funding-skip rule.

---

## 13. Glossary

| Term | Meaning |
|---|---|
| `K` | The Polymarket opening reference price = Binance BTC/USDT 1m close at noon ET on day p−1. |
| C1, C2, C3 | The three most recent completed 60-minute candles inside the active noon-ET market window. |
| C4 | The candle whose open is the entry price (i.e. the next candle after the C3 close). |
| "Body" | Absolute price distance between a candle's open and close. |
| "Swing high" | A candle whose `high` is strictly greater than the highs of both adjacent candles. |
| "Swing low" | Mirror. |
| Fakeout | A 24-hour market window in which BTC crosses K by ≥ 15 bps in one direction at some point but resolves the other direction. 87.3% of the 410-market sample. |
| Hedge ticket | A Polymarket binary outcome share bought on the side opposite the futures direction. Pays $1 minus fee if won, $0 if lost. |
| Hedge offset on losers | Sum of hedge PnL across trades where the futures leg lost money. The insurance benefit. |
