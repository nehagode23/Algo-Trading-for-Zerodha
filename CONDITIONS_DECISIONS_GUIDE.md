# Conditions & Decisions Reference Guide

Full walkthrough of every condition evaluated by the trading engine, and the exact decision / signal each one produces.

---

## Table of Contents

1. [System 1 — SMA Crossover Scanner (Signals Tab)](#system-1--sma-crossover-scanner-signals-tab)
   - [Condition 1 — SMA Crossover (base signal)](#condition-1--sma-crossover-base-signal)
   - [Condition 2 — RSI(14) confirmation or warning](#condition-2--rsi14-confirmation-or-warning)
   - [Condition 3 — MACD Line vs Signal Line](#condition-3--macd-line-vs-signal-line)
   - [Condition 4 — MACD Histogram Zero Flip](#condition-4--macd-histogram-zero-flip)
   - [Condition 5 — Price vs SMA 50 (major trend filter)](#condition-5--price-vs-sma-50-major-trend-filter)
   - [Condition 6 — SMA50 slope (rising vs falling)](#condition-6--sma50-slope-rising-vs-falling)
   - [Condition 7 — Bollinger Band location](#condition-7--bollinger-band-location)
   - [Condition 8 — Volume Confirmation / Conviction](#condition-8--volume-confirmation--conviction)
   - [How decisions combine → Signal Strength + Next Step](#how-decisions-combine--signal-strength--next-step)

2. [System 2 — Nifty Volatility Regime Model (NVRM Tab)](#system-2--nifty-volatility-regime-model-nvrm-tab)
   - [Step 1 — Trend Determination (3-point score + ADX)](#step-1--trend-determination-3-point-score--adx)
   - [Step 2 — Implied Volatility (IV Rank)](#step-2--implied-volatility-iv-rank)
   - [Step 3 — Compare IV to Realized Volatility (VR)](#step-3--compare-iv-to-realized-volatility-vr)
   - [Step 4 — Regime Matrix (Strategy selection)](#step-4--regime-matrix-strategy-selection)
   - [Entry Filter Gates (per-strategy ✓/✗)](#entry-filter-gates-per-strategy-)
   - [Strike Selection decisions](#strike-selection-decisions)
   - [Position Sizing decisions (most important rule)](#position-sizing-decisions-most-important-rule)
   - [Capital Allocation](#capital-allocation)
   - [Exit Rules](#exit-rules)
   - [Rolling Rules](#rolling-rules)
   - [Hedge Rules (non-negotiable)](#hedge-rules-non-negotiable)
   - [Market Internals Layer](#market-internals-layer)
   - [Final `next_step` assembly](#final-next_step-assembly)

3. [Appendix — Why Kite Symbols Must Be Mapped to Instrument Tokens](#appendix--why-kite-symbols-must-be-mapped-to-instrument-tokens)
   - [Symbol vs Token — Quick Example](#symbol-vs-token--quick-example)
   - [3 Reasons the Mapping Is Required](#3-reasons-the-mapping-is-required)
   - [Where the Mapping Is Built in Code](#where-the-mapping-is-built-in-code)

---

## System 1 — SMA Crossover Scanner (Signals Tab)

Core logic: [`latest_crossover_with_indicators()`](backend/main.py#L221-L456). Evaluated only on the exact day an SMA crossover fires; 8 rule families are then layered onto that single event.

### Condition 1 — SMA Crossover (base signal)

Lines: [`main.py#L249-L260`](backend/main.py#L249-L260)

| Condition on day `i`                                              | Decision                                                                  |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------- |
| `SMA_short[i-1] ≤ SMA_long[i-1]` AND `SMA_short[i] > SMA_long[i]` | ✅ **Bullish crossover** — SHORT-term trend crossed ABOVE LONG-term trend |
| `SMA_short[i-1] ≥ SMA_long[i-1]` AND `SMA_short[i] < SMA_long[i]` | ✅ **Bearish crossover** — SHORT-term trend crossed BELOW LONG-term trend |
| Neither                                                           | ❌ No signal — skip this day                                              |

### Condition 2 — RSI(14) confirmation or warning

Lines: [`main.py#L270-L288`](backend/main.py#L270-L288)

#### If crossover is Bullish:

| RSI value         | Decision                                                                                                                  |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------- |
| < 30 (oversold)   | ✅ "RSI Oversold" — strong buy confirmation. Stock washed out + turning. Adds bullish point.                              |
| 30–50             | ✅ "RSI Bullish Zone" — room to run. Mild confirmation.                                                                   |
| 50–70             | Neutral. Still okay, no extra point, no warning.                                                                          |
| > 70 (overbought) | ⚠ **WARNING** — "RSI Overbought Warning". Buying into an already stretched stock → reduce confidence / wait for pullback. |

#### If crossover is Bearish (symmetric):

| RSI value | Decision                                                                     |
| --------- | ---------------------------------------------------------------------------- |
| > 70      | ✅ "RSI Overbought" — strong sell confirmation. Stock topped, now reversing. |
| 50–70     | ✅ "RSI Bearish Zone" — room to fall.                                        |
| 30–50     | Neutral.                                                                     |
| < 30      | ⚠ WARNING — "RSI Oversold Warning". Don't short a panic-sold stock.          |

### Condition 3 — MACD Line vs Signal Line

Lines: [`main.py#L290-L308`](backend/main.py#L290-L308)

Tests whether momentum (MACD histogram) agrees with the crossover direction.

| Condition                                  | Decision                                                                                                 |
| ------------------------------------------ | -------------------------------------------------------------------------------------------------------- |
| Bullish crossover AND `MACD > Signal line` | ✅ "MACD Bullish Alignment" — momentum is up → adds bull strength                                        |
| Bullish crossover AND `MACD < Signal line` | ⚠ WARNING — "MACD Bearish Divergence": price crossed up but momentum hasn't. Reduce confidence.          |
| Bearish crossover AND `MACD < Signal line` | ✅ "MACD Bearish Alignment"                                                                              |
| Bearish crossover AND `MACD > Signal line` | ⚠ WARNING — "MACD Bullish Divergence": price crossed down but momentum still up. Reduce bear confidence. |

### Condition 4 — MACD Histogram Zero Flip

Lines: [`main.py#L310-L320`](backend/main.py#L310-L320)

| Condition                                               | Decision                                                                                     |
| ------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| Bullish crossover AND `hist[i-1] ≤ 0` AND `hist[i] > 0` | ✅ "MACD Histogram Bullish Flip" — the day momentum crossed zero. Strong confirmation. +bull |
| Bearish crossover AND `hist[i-1] ≥ 0` AND `hist[i] < 0` | ✅ "MACD Histogram Bearish Flip" — bear momentum just turned on. +bear                       |

### Condition 5 — Price vs SMA 50 (major trend filter)

Lines: [`main.py#L322-L342`](backend/main.py#L322-L342)

| Condition                             | Decision                                                                                       |
| ------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Bullish crossover AND `Price > SMA50` | ✅ "Price Above SMA50" — aligns with the bigger trend. +bull                                   |
| Bullish crossover AND `Price < SMA50` | ⚠ WARNING — "Price Below SMA50 Warning": buying against the 50-day trend → swim with the tide. |
| Bearish crossover AND `Price < SMA50` | ✅ "Price Below SMA50" +bear                                                                   |
| Bearish crossover AND `Price > SMA50` | ⚠ WARNING — fighting the trend                                                                 |

### Condition 6 — SMA50 slope (rising vs falling)

Lines: [`main.py#L343-L351`](backend/main.py#L343-L351)

| Condition                               | Decision                                                       |
| --------------------------------------- | -------------------------------------------------------------- |
| `SMA50[i] > SMA50[i-1]` + bullish cross | ✅ "SMA50 Rising Slope" — medium-term trend is accelerating UP |
| `SMA50[i] < SMA50[i-1]` + bearish cross | ✅ "SMA50 Falling Slope" — acceleration DOWN                   |

### Condition 7 — Bollinger Band location

Lines: [`main.py#L353-L385`](backend/main.py#L353-L385)

#### Bullish crossover case:

| Where price sits         | Decision                                                                                       |
| ------------------------ | ---------------------------------------------------------------------------------------------- |
| `Price ≤ BB Lower`       | ✅ "Bollinger Lower Band Touch Bullish" — classic washout reversal zone; great buy setup       |
| Between Lower and Mid BB | ✅ "Bollinger Lower Half Bullish" — reasonable                                                 |
| `Price ≥ BB Upper`       | ⚠ WARNING — "Bollinger Upper Band Warning": already extended 2σ; better to wait for a pullback |

Bearish crossover case is symmetric (touching Upper BB → good reversal short; at Lower BB → warning).

### Condition 8 — Volume Confirmation / Conviction

Lines: [`main.py#L387-L404`](backend/main.py#L387-L404)

`Volume Ratio = today_volume / 20-day avg_volume`

| Ratio    | Decision                                                                                  |
| -------- | ----------------------------------------------------------------------------------------- |
| ≥ 1.5×   | ✅ "Volume Spike" — institutions are participating; conviction in the move                |
| 1.0–1.5× | ✅ "Volume Confirms" — healthy participation                                              |
| < 1.0×   | ⚠ "Volume Low Warning" — crossover on quiet days; retail may be chasing. WEAK conviction. |

### How decisions combine → Signal Strength + Next Step

Lines: [`main.py#L406-L454`](backend/main.py#L406-L454)

1. Each ✅ bull condition → `bullish_strength += 1`
2. Each ✅ bear condition → `bearish_strength += 1`
3. Each ⚠ warning or divergence → `warnings += 1`
4. **Confidence score** = `(bull_strength × 18) − (warnings × 15) + 30` (clamped 0–100)

#### Threshold mapping → Next Step column (Bullish crossover):

| Confidence | Signal Strength      | Next Step decision                                                     |
| ---------- | -------------------- | ---------------------------------------------------------------------- |
| ≥ 75%      | **STRONG BUY**       | Enter immediately. Stop-loss below recent low or SMA50.                |
| ≥ 55%      | **BUY / MODERATE**   | Enter next open or pullback. Stop under crossover candle low.          |
| ≥ 35%      | **WATCHLIST / WEAK** | Add to watchlist. Wait for RSI < 50 or price above SMA50 confirmation. |
| < 35%      | **MIXED / AVOID**    | Multiple warnings + divergences → do not enter.                        |

Bearish crossovers use identical thresholds with SELL / REDUCE LONG / EXIT LONG language.

---

## System 2 — Nifty Volatility Regime Model (NVRM Tab)

Core logic: [`nvrm_analyze_index()`](backend/main.py#L378-L778). Regime is computed for **Nifty 50** and **Nifty 100** indexes (not individual stocks).

### Step 1 — Trend Determination (3-point score + ADX)

Lines: [`main.py#L466-L522`](backend/main.py#L466-L522)

| Condition                                         | Score   | Decision                                                                             |
| ------------------------------------------------- | ------- | ------------------------------------------------------------------------------------ |
| **Price ABOVE 200 DMA** (long-term secular trend) | +1 Bull | "→ +1 Bull"                                                                          |
| **Price BELOW 200 DMA**                           | 0       | "→ Bear tilt"                                                                        |
| **Price ABOVE 50 DMA** (medium-term trend)        | +1 Bull | "→ +1 Bull"                                                                          |
| **Price BELOW 50 DMA**                            | 0       | "→ Bear tilt"                                                                        |
| **20 EMA slope > 0** (very short-term momentum)   | +1 Bull | +1                                                                                   |
| **20 EMA slope < 0**                              | 0       | Tilt bear                                                                            |
| ADX(14) > 25                                      | —       | Classifies market as **TRENDING** — avoid short-option range strategies              |
| ADX(14) < 20                                      | —       | Classifies market as **RANGE-BOUND** — good for Calendars / Iron Condors / Strangles |
| ADX 20–25                                         | —       | "Mixed / Transitioning"                                                              |
| 50 EMA > 200 EMA                                  | —       | **Golden Cross** → Bull bias                                                         |
| 50 EMA < 200 EMA                                  | —       | **Death Cross** → Bear bias                                                          |

#### Strict Triad Classification (L501):

| Exact combination                               | Trend Class                                                                                   |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------- |
| Price above 50DMA AND above 200DMA AND ADX > 25 | 🟢 **Bullish**                                                                                |
| Price below 50DMA AND below 200DMA AND ADX > 25 | 🔴 **Bearish**                                                                                |
| Everything else                                 | 🟡 **Neutral / Mixed** (with "Bullish Lean" / "Bearish Lean" sub-labels based on score + ADX) |

### Step 2 — Implied Volatility (IV Rank)

Lines: [`main.py#L426-L458`](backend/main.py#L426-L458)

**IV Rank = percentile of today's VIX reading over the last 252 trading days.**

- 0 = cheapest IV of the year
- 100 = most expensive IV of the year

| IV Rank Percentile | Decision → IV Regime                                                                          |
| ------------------ | --------------------------------------------------------------------------------------------- |
| 0 – 20%            | 🔵 **Low IV** → premium is cheap → do NOT SELL premium → go long Vega → Calendars / Diagonals |
| 20 – 50%           | 🟢 **Medium IV** → balanced → Credit spreads, hedged strangles                                |
| 50 – 80%           | 🟡 **High IV** → rich option premiums → Iron Condors (collect the juicy decay)                |
| > 80%              | 🔴 **Extreme IV** → fear-level VIX → reduce size, wait for IV crush; DO NOT sell naked        |

If VIX history is unavailable, the code falls back to HV (historical volatility) percentile as a proxy.

### Step 3 — Compare IV to Realized Volatility (VR)

Lines: [`main.py#L533-L549`](backend/main.py#L533-L549)

**This is the critical check** that prevents selling expensive-looking premium when the market itself is actually whipsawing:

`VR = VIX (IV) / 20-day Annualized Historical Volatility`

| Vol Ratio (VR) | Decision                                                                                                                                   |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| **< 1**        | ❌ **Options CHEAP** — implied vol LOWER than what's _actually_ happening. AVOID selling premium. You'll get crushed by the realized move. |
| **1.0 – 1.3**  | 🟰 **Fair value** — okay to trade, no particular edge on IV alone                                                                          |
| **> 1.3**      | ✅ **Rich premium** — options price in MORE fear than reality; selling (Iron Condor / spreads) has edge                                    |
| **> 1.6**      | 💰 **Very rich premium** — excellent odds for premium sellers                                                                              |

Also calculates:
`Premium available = VIX% − HV20%` → the raw annualized edge available (if positive, you're "selling volatility" above realized).

### Step 4 — Regime Matrix (Strategy selection)

Lines: [`main.py#L553-L587`](backend/main.py#L553-L587)

Uses Steps 1–3 as a look-up table: `IV Regime × Trend/Sideways`.

| IV Regime \ Market        | Sideways (ADX<25 / Range)                                                                                       | Trending UP (Bull)                                                                                         | Trending DOWN (Bear)                                  |
| ------------------------- | --------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- | ----------------------------------------------------- |
| 🟦 Low IV                 | **Calendar Spread** (long Vega; short front ATM / long back ATM — wins when IV rises or price stays in range)   | **Call Calendar** (same structure on CALL side — bullish low-IV play)                                      | **Put Calendar** (same structure on PUT side)         |
| 🟩 Medium IV              | **Hedged Short Strangle** (sell 15Δ C + 15Δ P, buy 5Δ wings — classic income trade)                             | **Put Credit Spread** (bull put spread; collect credit if uptrend holds)                                   | **Call Credit Spread** (bear call spread — symmetric) |
| 🟨 High IV                | **Iron Condor** (sell 20Δ strangle + buy 10Δ wings on both sides — capped risk, high win rate when range holds) | **Broken Wing Butterfly** (unbalanced R/R; skip the long wing you don't think you'll need → higher credit) | **Broken Wing Butterfly** (tilted opposite direction) |
| 🟥 Extreme IV (>80% rank) | **Reduce Size / Wait for IV Crush** — don't initiate big short-gamma; market will pop or crush violently        | Same                                                                                                       | Same                                                  |

---

### Entry Filter Gates (per-strategy ✓/✗)

Stored in `entry_filters` on the response.

#### Calendar Spread (all conditions mandatory) — Lines: [`main.py#L601-L634`](backend/main.py#L601-L634)

| Condition                          | If fails → Decision                                                                        |
| ---------------------------------- | ------------------------------------------------------------------------------------------ |
| IV Rank < 20                       | ✗ Calendars need cheap IV — no edge with expensive front-month                             |
| ADX < 20                           | ✗ If trending, calendar short leg gets blown up                                            |
| HV20 RISING                        | ✗ You want IV to expand (long Vega). Rising HV → IV should follow. Flat/falling → skip     |
| Price INSIDE Bollinger Bands       | ✗ Outside BB = breakout / trend → calendar loses                                           |
| No RBI/Budget/Fed event in ~5 days | ✗ Never initiate a spread position the week of MPC / FOMC / Budget — IV gaps unpredictably |

#### Hedged Short Strangle — Lines: [`main.py#L636-L657`](backend/main.py#L636-L657)

| Condition                                    | Fail reason                                                            |
| -------------------------------------------- | ---------------------------------------------------------------------- |
| IV Rank between 20–50                        | ✗ If <20: not enough premium to collect. If >50: switch to Iron Condor |
| ADX below 25                                 | ✗ ADX >25 = trending market → short gamma pain                         |
| Expected move (1σ ≈ ATR or HV-derived) known | Sanity check — need ATR/HV to choose correct delta wings               |
| No major macro event in next 5 days          | ✗ No premium-selling initiations into known events                     |

#### Iron Condor — Lines: [`main.py#L659-L682`](backend/main.py#L659-L682)

| Condition       | Fail reason                                                  |
| --------------- | ------------------------------------------------------------ |
| IV Rank ≥ 50    | ✗ Low IV Rank = credit too small for risk                    |
| India VIX ≥ 18% | ✗ VIX < 18 = sleepy market; credit not worth tying up margin |
| ADX < 20        | ✗ ADX trending = range strategy will be broken               |
| No macro event  | ✗ Same as strangle                                           |

#### Avoid Trading Flags (additional hard stops):

| Flag                                         | Decision                                                                     |
| -------------------------------------------- | ---------------------------------------------------------------------------- |
| **Macro event window = ON**                  | "Wait until uncertainty subsides"                                            |
| **VR < 1 (options cheap; IV < HV realized)** | Don't sell premium                                                           |
| **ADX > 30 + Low IV regime simultaneously**  | Strong trend + low option premium = trap; stay out of short-naked structures |

---

### Strike Selection decisions

Returned verbatim from user specification:

| Strategy       | Exact strikes chosen                                                                                  |
| -------------- | ----------------------------------------------------------------------------------------------------- |
| Calendar       | ATM or 0.30Δ. **Long** NEXT month, **Short** CURRENT month, same strike.                              |
| Short Strangle | **Sell** 15Δ Call, **Sell** 15Δ Put, **Buy** 5Δ wings (protective). No naked short options overnight. |
| Iron Condor    | **Sell** 20Δ, **Buy** 10Δ. Wing width 300–500 points. Widen when VIX > 20.                            |

### Position Sizing decisions (most important rule)

> Never size by margin. **Always size by MAX ACCEPTABLE LOSS.**

Applied values in code:
| Parameter | Formula / Value | Example (₹1 Cr portfolio) |
|---|---|---|
| Portfolio risk per trade | 0.5% | ₹50,000 max loss/trade |
| Daily stop loss | 1% of portfolio | ₹1 Lakh — if hit, stop trading for the day |
| Weekly max drawdown | 2% | ₹2 Lakh — pause if hit |
| Monthly max drawdown | 4% | ₹4 Lakh — stop trading, review system, restart next month |

### Capital Allocation

Returned in `capital_allocation` field:
| Bucket | Allocation |
|---|---|
| Long Equity | 60% |
| Cash | 10% |
| Calendar | 10% |
| Premium Selling | 15% |
| Hedge Budget | 5% |

(Always keep the 5% hedge budget aside for far OTM protective puts / debits.)

### Exit Rules

| Strategy       | Exit trigger                                                                             |
| -------------- | ---------------------------------------------------------------------------------------- |
| Calendar       | At **50% of max profit** reached, OR **10 calendar days to expiry** (whichever first)    |
| Iron Condor    | Exit when **50% premium captured** — never hold to expiration (gamma explodes last week) |
| Short Strangle | Close at **50–60% profit**; if delta on any short leg **doubles**, it's time to ROLL     |

### Rolling Rules

| Condition                                         | Decision                                                                                      |
| ------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| Short option reaches **0.35 delta**               | ROLL out (farther month) and/or away (wider strikes)                                          |
| Gamma becomes "excessive" (wild daily P&L swings) | ROLL to safety                                                                                |
| IV suddenly **collapses** (VIX drops many %)      | **Book profits** — the volatility edge has been realized; don't stay for tiny remaining theta |

### Hedge Rules (non-negotiable)

- **ALWAYS** own the far OTM 5Δ protective wing on ALL short premium trades.
- **NEVER** leave a naked short option overnight. Naked = gap risk = margin call potential. The 5Δ wing costs ~10% of collected premium but caps loss at a known value.

### Market Internals Layer

- **Breadth filter**: % of Nifty constituents above their own 50 DMA. >70% = strong breadth (safe for premium-selling strategies); <40% = deteriorating → caution.
- **Trend filter**: Enforced via 50 vs 200 EMA (Golden/Death Cross).
- **Volatility filter**: IV Rank + VR together (never just one alone).
- **Momentum filter**: ADX regime thresholded.
- **Event filter**: `macro_event_alert()` blocks all three strategy gates on RBI / Fed / Budget / monthly expiry week.

### Final `next_step` assembly

Lines: [`main.py#L736-L778`](backend/main.py#L736-L778)

The `next_step` column is built as natural-language summary concatenating **every decision above**, including:

1. Recommended structure name
2. If entry filters failed → exactly which ones (✗ reasons listed inline)
3. ₹ max loss/trade figure
4. Any Avoid-Trading flags appended at end after `| AVOID FLAGS: ...`

So you can trace every single wording in the `Next Step` column back through one (or more) of the condition→decision rows above.

---

## Appendix — Why Kite Symbols Must Be Mapped to Instrument Tokens

### Symbol vs Token — Quick Example

| Human NSE "symbol"               | Kite's internal `instrument_token` (integer) |
| -------------------------------- | -------------------------------------------- |
| `"RELIANCE"` (NSE)               | `738561`                                     |
| `"INFY"` (NSE)                   | `408065`                                     |
| `"HDFCBANK"` (NSE)               | `341249`                                     |
| `"NIFTY 50"` (index)             | `256265`                                     |
| `"INDIA VIX"` (volatility index) | `264969`                                     |

Every stock/option/future/index on Kite has a unique integer ID. Whenever you call Kite Connect APIs (historical data, quotes, order placement, positions, holdings, LTP…), you **must** pass the integer token — Kite's servers do **not** resolve the trading symbol name for you.

### 3 Reasons the Mapping Is Required

#### Reason 1: Kite historical_data() only accepts `instrument_token`

See scanner call site — [`main.py#L724-L732`](backend/main.py#L724-L732):

```python
candles = kite.historical_data(token, start, end, "day")
```

If you instead wrote `kite.historical_data("RELIANCE", ...)`, Kite Connect raises **APIError: "Invalid `instrument_token` provided"**. Same for the NVRM engine fetching NIFTY 50 / NIFTY 100 / INDIA VIX daily candles.

#### Reason 2: NSE tickers are ambiguous across segments

Without the integer token there is no way to disambiguate:

- Same name on NSE Equity vs NSE F&O vs BSE vs MCX — each has a different token.
- All Nifty option contracts share "NIFTY" as a prefix. Only the integer token identifies the exact expiry + strike + CE/PE combination needed for options strategy execution (Calendars, Strangles, Iron Condors).

#### Reason 3: Order placement & portfolio APIs use tokens too

Not just historical data. Future extension to auto-ordering (placing Iron Condors, Strangles etc.) will need instrument tokens to confirm execution and track P&L per position.

### Where the Mapping Is Built in Code

#### Step 1 — Fetch full NSE instrument dump

Lines: [`main.py#L676-L687`](backend/main.py#L676-L687) and repeated analogously in signals/NVRM endpoints.

```python
instruments = kite.instruments("NSE")   # All NSE instruments (thousands of rows)

tokens: dict[str, int] = {}
for item in instruments:
    if item.get("exchange") != "NSE":
        continue
    ts = item.get("tradingsymbol", "")
    tokens[ts] = item["instrument_token"]   # Builds map["INFY"] = 408065
```

Each instrument object returned by Kite looks like:

```python
{
  "instrument_token": 408065,
  "tradingsymbol":    "INFY",
  "name":             "Infosys Limited",
  "exchange":         "NSE",
  ...
}
```

#### Step 2 — Use the map on every stock/index lookup

Signals scanner loop pattern:

```python
token = tokens.get(constituent["symbol"])
if not token:
    skipped += 1    # Ticker not found in dump → skip safely
    continue
candles = kite.historical_data(token, start, end, "day")
```

Same for NIFTY 50 / 100 / INDIA VIX and NVRM breadth constituents.

#### Step 3 — Graceful skip if not found

The `skipped` counter is returned in the `/signals` API response so the UI can report the count of constituents skipped. We deliberately re-download the instrument dump on every scan (rather than caching) to avoid stale tokens from corporate actions, index rebalancing, and NSE ticker renames.
