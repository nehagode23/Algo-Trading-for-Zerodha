"""FastAPI server for a local Zerodha Kite Connect dashboard."""

from __future__ import annotations

import json
import csv
import io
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


@app.post("/api/logout")
def logout() -> dict[str, bool]:
    """Remove only the local development session file."""
    if SESSION_FILE.exists():
        SESSION_FILE.unlink()
    return {"authenticated": False}
