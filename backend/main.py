"""FastAPI server for a local Zerodha Kite Connect dashboard."""

from __future__ import annotations

import json
import csv
import io
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from kiteconnect import KiteConnect
import requests

APP_DIR = Path(__file__).resolve().parent
SESSION_FILE = APP_DIR / ".kite_session.json"
INDEX_CSV_URLS = {
    "nifty_50": "https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv",
    "nifty_100": "https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv",
}
INDEX_LABELS = {"nifty_50": "Nifty 50", "nifty_100": "Nifty 100"}

app = FastAPI(title="Kite Connect Local Dashboard")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LoginRequest(BaseModel):
    api_key: str = Field(min_length=1)
    api_secret: str = Field(min_length=1)
    request_token: str = Field(min_length=1)


class SignalRequest(BaseModel):
    index_name: Literal["nifty_50", "nifty_100"] = "nifty_50"
    short_sma: int = Field(default=6, ge=2, le=100)
    long_sma: int = Field(default=30, ge=3, le=250)
    lookback_days: int = Field(default=180, ge=35, le=1000)
    max_stocks: int = Field(default=30, ge=1, le=100)


class NvrmRequest(BaseModel):
    lookback_days: int = Field(default=365, ge=250, le=1500)
    portfolio_value: float = Field(default=10000000.0, ge=50000.0)


def load_session() -> dict[str, str] | None:
    """Return the local session, or None when no session has been created."""
    if not SESSION_FILE.exists():
        return None
    try:
        data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        if not data.get("api_key") or not data.get("access_token"):
            return None
        return data
    except (json.JSONDecodeError, OSError):
        return None


def save_session(api_key: str, access_token: str) -> None:
    """Save only what is required to resume a local development session."""
    SESSION_FILE.write_text(
        json.dumps(
            {
                "api_key": api_key,
                "access_token": access_token,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def authenticated_kite() -> KiteConnect:
    session = load_session()
    if not session:
        raise HTTPException(status_code=401, detail="No saved Kite session. Please log in.")
    kite = KiteConnect(api_key=session["api_key"])
    kite.set_access_token(session["access_token"])
    return kite


def index_constituents(index_name: str) -> list[dict[str, str]]:
    """Download a current Nifty constituent list published by Nifty Indices."""
    try:
        response = requests.get(
            INDEX_CSV_URLS[index_name],
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) KiteDashboard/1.0",
                "Accept": "text/csv,text/plain,*/*",
            },
            timeout=20,
        )
        response.raise_for_status()
        rows = list(csv.DictReader(io.StringIO(response.text.lstrip("\ufeff"))))
        constituents = []
        for row in rows:
            symbol = (row.get("Symbol") or row.get("SYMBOL") or "").strip()
            company = (row.get("Company Name") or row.get("Company") or symbol).strip()
            if symbol:
                constituents.append({"symbol": symbol, "company": company})
        if not constituents:
            raise ValueError(f"No {INDEX_LABELS[index_name]} symbols were found in the constituent CSV.")
        return constituents
    except (requests.RequestException, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Could not load the official Nifty constituent CSV.") from exc


def sma(values: list[float], window: int, index: int) -> float:
    return sum(values[index - window + 1 : index + 1]) / window


def latest_crossover(candles: list[dict[str, Any]], short_window: int, long_window: int) -> dict[str, Any] | None:
    closes = [float(candle["close"]) for candle in candles]
    if len(closes) < long_window + 1:
        return None
    latest = None
    for index in range(long_window, len(closes)):
        previous_short = sma(closes, short_window, index - 1)
        previous_long = sma(closes, long_window, index - 1)
        current_short = sma(closes, short_window, index)
        current_long = sma(closes, long_window, index)
        crossover_type = None
        if previous_short <= previous_long and current_short > current_long:
            crossover_type = "Bullish"
        elif previous_short >= previous_long and current_short < current_long:
            crossover_type = "Bearish"
        if crossover_type:
            latest = {
                "type": crossover_type,
                "date": candles[index]["date"].date().isoformat(),
                "close": round(closes[index], 2),
                "short_sma": round(current_short, 2),
                "long_sma": round(current_long, 2),
            }
    return latest


@app.get("/api/session")
def session_status() -> dict[str, bool]:
    """Tell the UI whether local development has a saved session (never return it)."""
    return {"authenticated": load_session() is not None}


@app.post("/api/login")
def login(payload: LoginRequest) -> dict[str, bool]:
    """Exchange a one-time request token and store the access token locally."""
    try:
        kite = KiteConnect(api_key=payload.api_key)
        session = kite.generate_session(payload.request_token, api_secret=payload.api_secret)
        save_session(payload.api_key, session["access_token"])
        return {"authenticated": True}
    except Exception as exc:
        # Kite errors are intentionally not returned verbatim: they may include sensitive data.
        raise HTTPException(status_code=401, detail="Kite login failed. Verify the API key, secret, and fresh request token.") from exc


@app.get("/api/profile")
def profile() -> dict[str, Any]:
    try:
        return authenticated_kite().profile()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Saved session is invalid or expired. Please log in again.") from exc


@app.post("/api/signals")
def signals(payload: SignalRequest) -> dict[str, Any]:
    """Scan selected Nifty NSE equities for their latest daily SMA crossover."""
    if payload.short_sma >= payload.long_sma:
        raise HTTPException(status_code=422, detail="Short SMA must be smaller than Long SMA.")

    kite = authenticated_kite()
    constituents = index_constituents(payload.index_name)
    try:
        instruments = kite.instruments("NSE")
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Could not load Kite instruments. Please log in again.") from exc

    tokens = {
        item["tradingsymbol"]: item["instrument_token"]
        for item in instruments
        if item.get("instrument_type") == "EQ" and item.get("exchange") == "NSE"
    }
    start = datetime.now() - timedelta(days=payload.lookback_days)
    end = datetime.now()
    results: list[dict[str, Any]] = []
    skipped = 0
    for constituent in constituents:
        token = tokens.get(constituent["symbol"])
        if not token:
            skipped += 1
            continue
        try:
            candles = kite.historical_data(token, start, end, "day")
            crossover = latest_crossover(candles, payload.short_sma, payload.long_sma)
            if crossover:
                results.append({**constituent, **crossover})
            # Historical-candle requests are rate-limited; keep this local scan polite.
            time.sleep(0.36)
        except Exception:
            skipped += 1

    results.sort(key=lambda item: item["date"], reverse=True)
    for rank, result in enumerate(results[: payload.max_stocks], start=1):
        result["rank"] = rank
    return {
        "signals": results[: payload.max_stocks],
        "scanned": len(constituents) - skipped,
        "skipped": skipped,
        "index_name": payload.index_name,
        "index_label": INDEX_LABELS[payload.index_name],
        "short_sma": payload.short_sma,
        "long_sma": payload.long_sma,
    }


def true_range(high: float, low: float, prev_close: float) -> float:
    return max(high - low, abs(high - prev_close), abs(low - prev_close))


def atr_and_adx(candles: list[dict[str, Any]], window: int = 14) -> dict[str, list[float | None]]:
    n = len(candles)
    tr_list: list[float] = [0.0] * n
    plus_dm: list[float] = [0.0] * n
    minus_dm: list[float] = [0.0] * n
    for i in range(1, n):
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        prev_high = float(candles[i - 1]["high"])
        prev_low = float(candles[i - 1]["low"])
        prev_close = float(candles[i - 1]["close"])
        tr_list[i] = true_range(high, low, prev_close)
        up = high - prev_high
        down = prev_low - low
        if up > down and up > 0:
            plus_dm[i] = up
        if down > up and down > 0:
            minus_dm[i] = down
    atr: list[float | None] = [None] * n
    plus_di: list[float | None] = [None] * n
    minus_di: list[float | None] = [None] * n
    adx: list[float | None] = [None] * n
    if n <= window:
        return {"atr": atr, "plus_di": plus_di, "minus_di": minus_di, "adx": adx}
    atr[window] = sum(tr_list[1 : window + 1]) / window
    pdi_s = sum(plus_dm[1 : window + 1]) / window
    mdi_s = sum(minus_dm[1 : window + 1]) / window
    for i in range(window + 1, n):
        atr[i] = (atr[i - 1] * (window - 1) + tr_list[i]) / window if atr[i - 1] else sum(tr_list[i - window : i + 1]) / window
        pdi_s = (pdi_s * (window - 1) + plus_dm[i]) / window
        mdi_s = (mdi_s * (window - 1) + minus_dm[i]) / window
    for i in range(window, n):
        a = atr[i]
        if a and a > 0:
            pdi = 100 * pdi_s / a if i >= window else None
            mdi = 100 * mdi_s / a if i >= window else None
            plus_di[i] = pdi
            minus_di[i] = mdi
    dx_list: list[float | None] = [None] * n
    for i in range(window, n):
        p, m = plus_di[i], minus_di[i]
        if p is not None and m is not None and (p + m) > 0:
            dx_list[i] = 100 * abs(p - m) / (p + m)
    start = window * 2 - 1
    if start < n and dx_list[start - 1] is not None:
        valid = [d for d in dx_list[window : start + 1] if d is not None]
        if valid:
            adx[start] = sum(valid) / len(valid)
            for i in range(start + 1, n):
                if adx[i - 1] is not None and dx_list[i] is not None:
                    adx[i] = (adx[i - 1] * (window - 1) + dx_list[i]) / window
    return {"atr": atr, "plus_di": plus_di, "minus_di": minus_di, "adx": adx}


def historical_volatility(closes: list[float], window: int = 20, annual_trading_days: int = 252) -> list[float | None]:
    n = len(closes)
    result: list[float | None] = [None] * n
    if n <= window:
        return result
    log_returns: list[float] = []
    for i in range(1, n):
        if closes[i - 1] > 0:
            log_returns.append(math.log(closes[i] / closes[i - 1]))
        else:
            log_returns.append(0.0)
    scale = math.sqrt(annual_trading_days) * 100
    for i in range(window, n):
        window_rets = log_returns[i - window : i]
        mean = sum(window_rets) / window
        var = sum((r - mean) ** 2 for r in window_rets) / window
        result[i] = math.sqrt(var) * scale
    return result


def percentile_rank(values: list[float], lookback: int, index: int) -> float | None:
    if index < lookback - 1:
        return None
    window = values[index - lookback + 1 : index + 1]
    if not window:
        return None
    current = window[-1]
    less_or_eq = sum(1 for v in window if v <= current)
    return (less_or_eq / len(window)) * 100.0


def slope(values: list[float | None], index: int, lookback: int = 5) -> float | None:
    if index < lookback:
        return None
    points = [values[index - lookback + 1 + k] for k in range(lookback)]
    if any(p is None for p in points):
        return None
    points_cast = [float(p) for p in points if p is not None]
    if len(points_cast) < 2:
        return None
    x_mean = (lookback - 1) / 2
    y_mean = sum(points_cast) / len(points_cast)
    num = 0.0
    den = 0.0
    for x, y in enumerate(points_cast):
        num += (x - x_mean) * (y - y_mean)
        den += (x - x_mean) ** 2
    if den == 0:
        return 0.0
    return num / den


def in_bollinger(value: float | None, upper: float | None, lower: float | None) -> bool | None:
    if value is None or upper is None or lower is None:
        return None
    return lower - 0.01 <= value <= upper + 0.01


UPCOMING_MACRO_EVENTS: list[dict[str, Any]] = [
    {"label": "RBI Policy / MPC Meeting", "months": [2, 4, 6, 8, 10, 12], "days_around": 5},
    {"label": "US FOMC / Fed Meeting", "months": [1, 3, 5, 6, 7, 9, 11, 12], "days_around": 3},
    {"label": "Union Budget", "months": [2], "days": [1], "days_around": 5},
    {"label": "Monthly Expiry Week", "expiry_week": True, "days_around": 3},
]


def macro_event_alert(current_date: datetime) -> tuple[bool, list[str]]:
    alerts: list[str] = []
    m = current_date.month
    d = current_date.day
    for evt in UPCOMING_MACRO_EVENTS:
        around = evt.get("days_around", 3)
        hit = False
        if "days" in evt:
            for ed in evt["days"]:
                if abs(d - ed) <= around and m in evt.get("months", [m]):
                    hit = True
        elif evt.get("expiry_week"):
            if 23 <= d <= 31:
                hit = True
                alerts.append(f"{evt['label']} ({d} - last week Thu) - avoid initiating new premium sales")
                continue
        else:
            if m in evt.get("months", []):
                hit = True
        if hit and not evt.get("expiry_week"):
            alerts.append(f"Near major event: {evt['label']} - reduce / wait for uncertainty to clear")
    return (len(alerts) > 0, alerts)


def nvrm_analyze_index(
    index_name: str,
    index_label: str,
    index_candles: list[dict[str, Any]],
    vix_candles: list[dict[str, Any]] | None,
    constituent_candles_map: dict[str, list[dict[str, Any]]],
    lookback_days: int,
    portfolio_value: float,
) -> dict[str, Any]:
    closes = [float(c["close"]) for c in index_candles]
    if len(closes) < 250:
        return {"error": f"Need at least 250 candles for NVRM; got {len(closes)}"}
    idx_last = len(closes) - 1
    last_date = index_candles[idx_last]["date"] if hasattr(index_candles[idx_last]["date"], "month") else datetime.now()
    if isinstance(last_date, str):
        last_date = datetime.fromisoformat(last_date)

    sma50_series = sma_series(closes, 50)
    sma200_series = sma_series(closes, 200)
    ema20_series = ema(closes, 20)
    ema50_series = ema(closes, 50)
    ema200_series = ema(closes, 200)

    close = closes[idx_last]
    sma50 = sma50_series[idx_last]
    sma200 = sma200_series[idx_last]
    ema20 = ema20_series[idx_last]
    ema50 = ema50_series[idx_last]
    ema200 = ema200_series[idx_last]
    ema20_slope = slope(ema20_series, idx_last, 5)

    adx_data = atr_and_adx(index_candles, 14)
    adx_last = adx_data["adx"][idx_last]
    plus_di = adx_data["plus_di"][idx_last]
    minus_di = adx_data["minus_di"][idx_last]
    atr14 = adx_data["atr"][idx_last]

    hv_series = historical_volatility(closes, 20)
    hv20 = hv_series[idx_last]
    hv_prev = hv_series[idx_last - 1] if idx_last >= 1 else None
    hv_rising = (hv_prev is not None and hv20 is not None and hv20 > hv_prev) if hv20 and hv_prev else None

    bb = bollinger_bands(closes, 20, 2.0)
    bb_up = bb["upper"][idx_last]
    bb_mid = bb["middle"][idx_last]
    bb_low = bb["lower"][idx_last]
    price_inside_bb = in_bollinger(close, bb_up, bb_low)

    iv_proxy_vix = None
    iv_rank_pct = None
    iv_regime = "N/A"
    if vix_candles and len(vix_candles) >= 250:
        vix_closes = [float(c["close"]) for c in vix_candles]
        iv_proxy_vix = vix_closes[-1]
        iv_rank_pct = percentile_rank(vix_closes, 252, len(vix_closes) - 1)
        if iv_rank_pct is not None:
            if iv_rank_pct < 20:
                iv_regime = "Low IV"
            elif iv_rank_pct < 50:
                iv_regime = "Medium IV"
            elif iv_rank_pct < 80:
                iv_regime = "High IV"
            else:
                iv_regime = "Extreme IV"
    if iv_rank_pct is None and hv20 is not None:
        hv_1year_vals = [v for v in hv_series[-252:] if v is not None]
        if len(hv_1year_vals) >= 120:
            iv_rank_pct = percentile_rank(hv_1year_vals + [0], len(hv_1year_vals), len(hv_1year_vals) - 1)
            if iv_rank_pct is not None:
                if iv_rank_pct < 20:
                    iv_regime = "Low IV (HV proxy)"
                elif iv_rank_pct < 50:
                    iv_regime = "Medium IV (HV proxy)"
                elif iv_rank_pct < 80:
                    iv_regime = "High IV (HV proxy)"
                else:
                    iv_regime = "Extreme IV (HV proxy)"

    vr_ratio = None
    vr_interpret = "N/A"
    premium_available = None
    if iv_proxy_vix is not None and hv20 is not None and hv20 > 0:
        vr_ratio = iv_proxy_vix / hv20
        premium_available = iv_proxy_vix - hv20
        if vr_ratio < 1:
            vr_interpret = "Options CHEAP (IV < HV realized)"
        elif vr_ratio < 1.3:
            vr_interpret = "Fair value"
        elif vr_ratio < 1.6:
            vr_interpret = "Rich premium - favorable for sellers"
        else:
            vr_interpret = "Very rich premium - excellent for sellers"

    trend_score = 0
    conditions: list[str] = []
    if sma200 is not None and close > sma200:
        trend_score += 1
        conditions.append(f"Price ({round(close, 2)}) ABOVE 200 DMA ({round(sma200, 2)}) → +1 Bull")
    elif sma200 is not None:
        conditions.append(f"Price ({round(close, 2)}) BELOW 200 DMA ({round(sma200, 2)}) → Bear tilt")
    if sma50 is not None and close > sma50:
        trend_score += 1
        conditions.append(f"Price ({round(close, 2)}) ABOVE 50 DMA ({round(sma50, 2)}) → +1 Bull")
    elif sma50 is not None:
        conditions.append(f"Price ({round(close, 2)}) BELOW 50 DMA ({round(sma50, 2)}) → Bear tilt")
    if ema20_slope is not None:
        if ema20_slope > 0:
            trend_score += 1
            conditions.append(f"20 EMA slope RISING ({round(ema20_slope, 3)}) → +1 Bull")
        elif ema20_slope < 0:
            conditions.append(f"20 EMA slope FALLING ({round(ema20_slope, 3)}) → Bear tilt")
        else:
            conditions.append("20 EMA flat → Neutral")

    trend_regime = "Trending" if (adx_last is not None and adx_last > 25) else (
        "Range-Bound" if (adx_last is not None and adx_last < 20) else "Mixed / Transitioning"
    )
    if adx_last is not None:
        conditions.append(f"ADX(14) = {round(adx_last, 1)} → {trend_regime.upper()}")
    else:
        conditions.append("ADX not yet computed - need more data")

    trend_class = "Neutral"
    bull_triad = (sma50 is not None and close > sma50 and sma200 is not None and close > sma200 and adx_last is not None and adx_last > 25)
    bear_triad = (sma50 is not None and close < sma50 and sma200 is not None and close < sma200 and adx_last is not None and adx_last > 25)
    if bull_triad:
        trend_class = "Bullish"
    elif bear_triad:
        trend_class = "Bearish"
    else:
        if trend_score >= 2 and adx_last is not None and adx_last > 20:
            trend_class = "Bullish Lean"
        elif trend_score <= 0 and adx_last is not None and adx_last > 20:
            trend_class = "Bearish Lean"
        else:
            trend_class = "Neutral / Mixed"

    golden_death = None
    if ema50 is not None and ema200 is not None:
        if ema50 > ema200:
            golden_death = "Golden Cross (50 EMA > 200 EMA) — bull bias"
            conditions.append(golden_death)
        else:
            golden_death = "Death Cross (50 EMA < 200 EMA) — bear bias"
            conditions.append(golden_death)

    breadth_above_50dma = None
    if constituent_candles_map:
        total = 0
        above = 0
        for sym, c_candles in constituent_candles_map.items():
            if not c_candles or len(c_candles) < 50:
                continue
            c_closes = [float(c["close"]) for c in c_candles]
            last50 = sma(c_closes, 50, len(c_closes) - 1) if len(c_closes) >= 50 else None
            if last50 is not None:
                total += 1
                if c_closes[-1] > last50:
                    above += 1
        if total > 0:
            breadth_above_50dma = round(100 * above / total, 1)
            if breadth_above_50dma > 70:
                conditions.append(f"Market Breadth: {breadth_above_50dma}% of constituents > 50 DMA → STRONG breadth")
            elif breadth_above_50dma < 40:
                conditions.append(f"Market Breadth: {breadth_above_50dma}% of constituents > 50 DMA → WEAK / deteriorating, caution premium selling")
            else:
                conditions.append(f"Market Breadth: {breadth_above_50dma}% of constituents > 50 DMA → Stable")

    expected_move_1sd = None
    if atr14 is not None:
        expected_move_1sd = atr14
    elif hv20 is not None:
        expected_move_1sd = close * (hv20 / 100) / math.sqrt(252)

    regime_strategy = "Reduce Size / Wait"
    regime_strategy_detail = ""
    trend_up = trend_class.lower().startswith("bull") or (plus_di is not None and minus_di is not None and plus_di > minus_di)
    trend_sideways = trend_regime.startswith("Range") or (adx_last is not None and adx_last < 25)
    if iv_regime.startswith("Low"):
        if trend_sideways:
            regime_strategy = "Calendar Spread"
            regime_strategy_detail = "Long Vega in a Low-Vol range: buy back-month ATM, sell front-month ATM. Time decay on short leg finances the long."
        elif trend_up:
            regime_strategy = "Call Calendar Spread"
            regime_strategy_detail = "Bullish low-Vol setup: long next-month OTM Call (0.30 delta), short current-month same strike."
        else:
            regime_strategy = "Put Calendar Spread"
            regime_strategy_detail = "Bearish low-Vol setup: long next-month OTM Put (0.30 delta), short current-month same strike."
    elif iv_regime.startswith("Medium"):
        if trend_sideways:
            regime_strategy = "Hedged Short Strangle"
            regime_strategy_detail = "Sell 15 delta Call + 15 delta Put; protect with 5 delta wings. Target: 50-60% of max credit."
        else:
            if trend_up:
                regime_strategy = "Put Credit Spread (Bull Put)"
                regime_strategy_detail = "Medium IV + uptrend: sell OTM Put (20 delta), buy further OTM Put (10 delta). Collect 1/3 width."
            else:
                regime_strategy = "Call Credit Spread (Bear Call)"
                regime_strategy_detail = "Medium IV + downtrend: sell OTM Call (20 delta), buy further OTM Call (10 delta). Collect 1/3 width."
    elif iv_regime.startswith("High"):
        if trend_sideways:
            regime_strategy = "Iron Condor"
            regime_strategy_detail = "High IV + sideways: sell 20 delta strangle, buy 10 delta wings (wing width 300-500 pts depending on VIX). Close at 50%."
        else:
            regime_strategy = "Broken Wing Butterfly"
            regime_strategy_detail = "High IV + trending: unbalanced butterfly (wider loss side away from trend). Profit from time decay + IV contraction."
    elif iv_regime.startswith("Extreme"):
        regime_strategy = "Reduce Size / Wait for IV Crush"
        regime_strategy_detail = "Extreme IV (IV Rank > 80): Don't sell naked. Cut position sizes to 50% or wait. Hedge with long options if directional."

    conditions.append(f"IV Regime: {iv_regime} (IV Rank = {round(iv_rank_pct, 1) if iv_rank_pct is not None else 'N/A'}%)")
    if vr_ratio is not None:
        conditions.append(f"Vol Ratio (IV/HV20) = {round(vr_ratio, 2)} → {vr_interpret}")
        if premium_available is not None:
            conditions.append(f"Implied premium available = {round(premium_available, 2)}% (VIX proxy {round(iv_proxy_vix, 1)}% - HV20 {round(hv20, 1)}%)")
    conditions.append(f"Regime Matrix Output → {regime_strategy}: {regime_strategy_detail}")

    macro_hit, macro_alerts = macro_event_alert(last_date if isinstance(last_date, datetime) else datetime.now())
    if macro_hit:
        for a in macro_alerts:
            conditions.append(a)

    calendar_conditions = []
    cal_ok = True
    if iv_rank_pct is not None and iv_rank_pct < 20:
        calendar_conditions.append("✓ IV Rank < 20")
    else:
        calendar_conditions.append("✗ IV Rank NOT < 20")
        cal_ok = False
    if adx_last is not None and adx_last < 20:
        calendar_conditions.append("✓ ADX < 20 (Range-bound, good for calendars)")
    else:
        calendar_conditions.append(f"✗ ADX NOT < 20 (ADX = {round(adx_last, 1) if adx_last else 'N/A'})")
        cal_ok = False
    if hv_rising:
        calendar_conditions.append("✓ 20-day HV is RISING (good for long-Vega calendar)")
    elif hv_rising is None:
        calendar_conditions.append("? HV rising unknown")
        cal_ok = False
    else:
        calendar_conditions.append("✗ HV NOT rising")
        cal_ok = False
    if price_inside_bb:
        calendar_conditions.append("✓ Price within Bollinger Bands (range)")
    elif price_inside_bb is False:
        calendar_conditions.append("✗ Price OUTSIDE Bollinger Bands - extended, avoid calendar")
        cal_ok = False
    else:
        calendar_conditions.append("? Bollinger status unknown")
        cal_ok = False
    if cal_ok and not macro_hit:
        calendar_conditions.append("✓ No major macro event in next ~5 days")
    else:
        if macro_hit:
            calendar_conditions.append("✗ Macro event window - do NOT initiate calendars")
            cal_ok = False

    strangle_conditions = []
    strang_ok = True
    if iv_rank_pct is not None and 20 <= iv_rank_pct < 50:
        strangle_conditions.append("✓ IV Rank 20–50 (ideal for Short Strangle)")
    else:
        strangle_conditions.append(f"✗ IV Rank NOT 20–50 (IV Rank = {round(iv_rank_pct, 1) if iv_rank_pct else 'N/A'}%)")
        strang_ok = False
    if adx_last is not None and adx_last < 25:
        strangle_conditions.append("✓ ADX < 25 (non-trending, favorable)")
    else:
        strangle_conditions.append(f"✗ ADX NOT < 25 (ADX = {round(adx_last, 1) if adx_last else 'N/A'})")
        strang_ok = False
    if expected_move_1sd is not None:
        strangle_conditions.append(f"✓ Expected move (1σ ≈ ATR): ₹{round(expected_move_1sd, 1)} — sell 15 delta strikes wider than this")
    else:
        strangle_conditions.append("? Expected move unknown")
        strang_ok = False
    if not macro_hit:
        strangle_conditions.append("✓ No RBI/Budget/Fed event window next 5 days")
    else:
        strangle_conditions.append("✗ Avoid — major macro event window (no premium-selling initiations)")
        strang_ok = False

    condor_conditions = []
    condor_ok = True
    if iv_rank_pct is not None and iv_rank_pct >= 50:
        condor_conditions.append("✓ IV Rank > 50 (ideal for Iron Condor)")
    else:
        condor_conditions.append(f"✗ IV Rank NOT >= 50 (IV Rank = {round(iv_rank_pct, 1) if iv_rank_pct else 'N/A'}%)")
        condor_ok = False
    if iv_proxy_vix is not None and iv_proxy_vix >= 18:
        condor_conditions.append(f"✓ India VIX ({round(iv_proxy_vix, 1)}) >= 18%")
    elif iv_proxy_vix is None:
        condor_conditions.append("? VIX unavailable - skip VIX gate if using proxy")
    else:
        condor_conditions.append(f"✗ VIX < 18% ({round(iv_proxy_vix, 1)}) - skip Iron Condor unless range holds")
        condor_ok = False
    if adx_last is not None and adx_last < 20:
        condor_conditions.append("✓ ADX < 20 (range-bound, perfect for IC)")
    else:
        condor_conditions.append(f"✗ ADX NOT < 20 (ADX = {round(adx_last, 1) if adx_last else 'N/A'})")
        condor_ok = False
    if not macro_hit:
        condor_conditions.append("✓ No earnings / macro event window")
    else:
        condor_conditions.append("✗ Avoid — major macro event window (no premium-selling initiations)")
        condor_ok = False

    avoid_trade_reasons = []
    if macro_hit:
        avoid_trade_reasons.extend(macro_alerts)
    if vr_ratio is not None and vr_ratio < 1:
        avoid_trade_reasons.append("VR < 1 — options are CHEAP (IV < HV); avoid selling premium")
    if adx_last is not None and adx_last > 30 and iv_regime.startswith("Low"):
        avoid_trade_reasons.append("Strong trend (ADX > 30) + Low IV — avoid naked short options, risk of adverse moves")

    strike_selection = {
        "calendar": "ATM or 0.30 delta. LONG next month, SHORT current month (same strike).",
        "short_strangle": "Sell 15Δ Call + Sell 15Δ Put; BUY 5Δ wings (far OTM) — NEVER naked overnight.",
        "iron_condor": "Sell 20Δ, Buy 10Δ; wing width 300-500 points (widen when VIX > 20).",
    }
    max_loss_pct_per_trade = 0.5
    max_loss_rupee = portfolio_value * (max_loss_pct_per_trade / 100.0)
    monthly_max_loss_rupee = portfolio_value * 0.04
    daily_stop_rupee = portfolio_value * 0.01
    position_sizing = {
        "portfolio_value": portfolio_value,
        "max_portfolio_risk_pct": 2.0,
        "max_monthly_loss_pct": 4.0,
        "max_risk_per_trade_pct": max_loss_pct_per_trade,
        "max_loss_rupee_per_trade": round(max_loss_rupee, 0),
        "monthly_stop_rupee": round(monthly_max_loss_rupee, 0),
        "daily_stop_rupee": round(daily_stop_rupee, 0),
        "note": "Never size by margin. Always size by maximum acceptable loss.",
    }
    capital_allocation = {
        "long_equity_pct": 60,
        "cash_pct": 10,
        "calendar_pct": 10,
        "premium_selling_pct": 15,
        "hedge_budget_pct": 5,
    }
    risk_limits = {
        "daily": "Stop after 1% portfolio loss",
        "weekly": "Max 2% drawdown, pause if hit",
        "monthly": "Max 4% drawdown, stop trading, review system, restart next month",
    }
    exit_rules = {
        "calendar": "Exit at 50% max profit OR 10 calendar days to expiry (whichever first).",
        "iron_condor": "Exit at 50% premium captured. Do NOT wait until expiry.",
        "strangle": "Close at 50-60% profit. If delta of any short leg doubles, roll.",
    }
    rolling_rules = {
        "delta_threshold": "If short option reaches 0.35 delta → ROLL away from price",
        "gamma_threshold": "If gamma becomes excessive (huge daily P&L swings) → ROLL",
        "iv_collapse": "If IV suddenly collapses, book profits early (the edge is gone)",
    }
    hedge_rules = {
        "mandatory": "ALWAYS own far OTM protective wing (5 delta Call + 5 delta Put) on ALL short-premium trades.",
        "forbidden": "NEVER leave naked short options overnight.",
        "example": "Sell 15Δ Put → Buy 5Δ Put. Sell 15Δ Call → Buy 5Δ Call. Always.",
    }
    performance_targets = {
        "win_rate": ">65%",
        "avg_winner_vs_loser": "1.2x",
        "monthly_return": "1.5-2.5%",
        "max_drawdown": "<10%",
        "sharpe_ratio": ">1.5",
        "sortino_ratio": ">2",
        "return_on_margin_annual": ">18%",
    }

    if iv_regime.startswith("Low") and not macro_hit:
        if cal_ok:
            next_step = f"CALENDAR — All entry conditions passed. {strike_selection['calendar']} Risk max ₹{round(max_loss_rupee):,} per trade (0.5% portfolio)."
        else:
            next_step = f"Low IV regime but Calendar conditions FAIL: {' | '.join([c for c in calendar_conditions if c.startswith('✗')])}. Paper trade only or upgrade to directional calendar if ADX > 25."
    elif iv_regime.startswith("Medium") and not macro_hit:
        if trend_sideways and strang_ok:
            next_step = f"HEDGED SHORT STRANGLE — 15Δ wings + 5Δ protection. Risk max ₹{round(max_loss_rupee):,} per trade. Take profit at 50-60%."
        elif not trend_sideways:
            if trend_up:
                next_step = f"PUT CREDIT SPREAD — Bull Put, sell 20Δ / buy 10Δ. Collect ≥ 1/3 width. Risk ₹{round(max_loss_rupee):,} max."
            else:
                next_step = f"CALL CREDIT SPREAD — Bear Call, sell 20Δ / buy 10Δ. Collect ≥ 1/3 width. Risk ₹{round(max_loss_rupee):,} max."
        else:
            next_step = f"Medium IV but Strangle gate FAIL: {' | '.join([c for c in strangle_conditions if c.startswith('✗')])}. Skip or size 50%."
    elif iv_regime.startswith("High") and not macro_hit:
        if trend_sideways and condor_ok:
            next_step = f"IRON CONDOR — 20Δ short / 10Δ wings, wing width 300-500 pts. Risk max ₹{round(max_loss_rupee):,}; close at 50% profit."
        elif not trend_sideways:
            next_step = f"BROKEN WING BUTTERFLY — tilt safe side away from trend. Risk capped ₹{round(max_loss_rupee):,}."
        else:
            next_step = f"High IV but Iron Condor gate FAIL: {' | '.join([c for c in condor_conditions if c.startswith('✗')])}. HALVE POSITION SIZE or wait."
    elif iv_regime.startswith("Extreme") or macro_hit:
        reason_first = (macro_alerts[0] if macro_alerts else "IV Rank > 80")
        next_step = f"NO NEW TRADES — {reason_first}. Reduce position sizes, hold cash (allocation: 10% cash + 5% hedge). Wait for uncertainty / IV crush."
    else:
        next_step = "STAND ASIDE — regime unclear. No edge → do not force trade."

    if avoid_trade_reasons:
        next_step += " | AVOID FLAGS: " + "; ".join(avoid_trade_reasons)

    return {
        "index_name": index_name,
        "index_label": index_label,
        "as_of_date": last_date.isoformat() if hasattr(last_date, "isoformat") else str(last_date),
        # Step 1 indicators
        "close": round(close, 2),
        "sma_50": round(sma50, 2) if sma50 else None,
        "sma_200": round(sma200, 2) if sma200 else None,
        "ema_20": round(ema20, 2) if ema20 else None,
        "ema_50": round(ema50, 2) if ema50 else None,
        "ema_200": round(ema200, 2) if ema200 else None,
        "ema20_slope": round(ema20_slope, 4) if ema20_slope is not None else None,
        "price_vs_50dma": "ABOVE" if (sma50 and close > sma50) else ("BELOW" if sma50 else None),
        "price_vs_200dma": "ABOVE" if (sma200 and close > sma200) else ("BELOW" if sma200 else None),
        "trend_score": trend_score,
        "adx_14": round(adx_last, 2) if adx_last else None,
        "plus_di_14": round(plus_di, 2) if plus_di else None,
        "minus_di_14": round(minus_di, 2) if minus_di else None,
        "atr_14": round(atr14, 2) if atr14 else None,
        "trend_regime": trend_regime,
        "trend_classification": trend_class,
        "golden_or_death_cross": golden_death,
        # Step 2-3 Volatility
        "vix_close_proxy": round(iv_proxy_vix, 2) if iv_proxy_vix else None,
        "iv_rank_pct": round(iv_rank_pct, 2) if iv_rank_pct is not None else None,
        "iv_regime": iv_regime,
        "hv20_annualized": round(hv20, 2) if hv20 else None,
        "hv20_rising": hv_rising,
        "volatility_ratio_iv_by_hv": round(vr_ratio, 2) if vr_ratio else None,
        "vol_ratio_interpretation": vr_interpret,
        "premium_available_pct": round(premium_available, 2) if premium_available is not None else None,
        # Bollinger
        "bb_upper_20_2s": round(bb_up, 2) if bb_up else None,
        "bb_middle_20": round(bb_mid, 2) if bb_mid else None,
        "bb_lower_20_2s": round(bb_low, 2) if bb_low else None,
        "price_inside_bollinger": price_inside_bb,
        "expected_move_1sd": round(expected_move_1sd, 2) if expected_move_1sd else None,
        # Breadth
        "breadth_pct_above_50dma": breadth_above_50dma,
        # Step 4 Regime
        "recommended_strategy": regime_strategy,
        "recommended_strategy_detail": regime_strategy_detail,
        # Entry Filters (4 tables)
        "entry_filters": {
            "calendar": {
                "passed": cal_ok,
                "conditions": calendar_conditions,
                "strikes": strike_selection["calendar"],
                "exit": exit_rules["calendar"],
            },
            "hedged_short_strangle": {
                "passed": strang_ok,
                "conditions": strangle_conditions,
                "strikes": strike_selection["short_strangle"],
                "exit": exit_rules["strangle"],
            },
            "iron_condor": {
                "passed": condor_ok,
                "conditions": condor_conditions,
                "strikes": strike_selection["iron_condor"],
                "exit": exit_rules["iron_condor"],
            },
            "avoid_trading_reasons": avoid_trade_reasons,
        },
        # Risk
        "strike_selection_guide": strike_selection,
        "position_sizing": position_sizing,
        "capital_allocation": capital_allocation,
        "risk_limits": risk_limits,
        "exit_rules": exit_rules,
        "rolling_rules": rolling_rules,
        "hedge_rules": hedge_rules,
        "performance_targets": performance_targets,
        # Final
        "all_conditions_list": conditions,
        "macro_event_flag": macro_hit,
        "macro_alerts": macro_alerts,
        "next_step": next_step,
    }


@app.post("/api/nvrm")
def nvrm(payload: NvrmRequest) -> dict[str, Any]:
    """Nifty Volatility Regime Model — full 4-step regime + strategy + entry/risk framework."""
    kite = authenticated_kite()
    try:
        instruments = kite.instruments("NSE")
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Could not load Kite instruments. Please log in again.") from exc

    tokens: dict[str, int] = {}
    for item in instruments:
        if item.get("exchange") != "NSE":
            continue
        ts = item.get("tradingsymbol", "")
        tokens[ts] = item["instrument_token"]

    index_tokens = {"nifty_50": "NIFTY 50", "nifty_100": "NIFTY 100"}
    vix_symbol = "INDIA VIX"
    start = datetime.now() - timedelta(days=payload.lookback_days)
    end = datetime.now()

    results = []
    constituent_candles_map_cache: dict[str, dict[str, list[dict[str, Any]]]] = {}

    vix_candles = None
    vix_tok = tokens.get(vix_symbol)
    if vix_tok:
        try:
            vix_candles = kite.historical_data(vix_tok, start, end, "day")
            time.sleep(0.25)
        except Exception:
            vix_candles = None

    for index_key, index_tradable in [("nifty_50", "NIFTY 50"), ("nifty_100", "NIFTY 100")]:
        index_tok = tokens.get(index_tradable)
        if not index_tok:
            continue
        try:
            index_candles = kite.historical_data(index_tok, start, end, "day")
            time.sleep(0.25)
        except Exception:
            continue

        constituents = index_constituents(index_key)
        c_map: dict[str, list[dict[str, Any]]] = {}
        if index_key in constituent_candles_map_cache:
            c_map = constituent_candles_map_cache[index_key]
        else:
            for c in constituents[:60]:
                sym = c["symbol"]
                tok = tokens.get(sym)
                if not tok:
                    continue
                try:
                    cs = kite.historical_data(tok, start, end, "day")
                    if cs:
                        c_map[sym] = cs
                    time.sleep(0.2)
                except Exception:
                    continue
            constituent_candles_map_cache[index_key] = c_map

        analysis = nvrm_analyze_index(
            index_name=index_key,
            index_label=INDEX_LABELS.get(index_key, index_tradable),
            index_candles=index_candles,
            vix_candles=vix_candles,
            constituent_candles_map=c_map,
            lookback_days=payload.lookback_days,
            portfolio_value=payload.portfolio_value,
        )
        if "error" not in analysis:
            results.append(analysis)

    return {
        "nvrm_regimes": results,
        "portfolio_value": payload.portfolio_value,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/api/logout")
def logout() -> dict[str, bool]:
    """Remove only the local development session file."""
    if SESSION_FILE.exists():
        SESSION_FILE.unlink()
    return {"authenticated": False}
