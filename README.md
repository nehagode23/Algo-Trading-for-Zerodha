# Kite Connect local dashboard

React + Vite frontend with a FastAPI backend for a local Zerodha Kite Connect login and profile dashboard.

## Security

- The browser sends the API key, API secret, and one-time request token only to local FastAPI.
- FastAPI uses the Kite Connect SDK to exchange the token.
- Only the API key and access token are stored in `backend/.kite_session.json` for local development; this file is gitignored.
- The API secret is not saved and the access token is never returned to the browser.

## Run the backend

```powershell
cd "C:\Users\Neha\OneDrive\Desktop\Algo-trading project\backend"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

## Run the frontend

In a second PowerShell window:

```powershell
cd "C:\Users\Neha\OneDrive\Desktop\Algo-trading project\frontend"
npm install
npm run dev
```

Open `http://localhost:5173`.

## Login flow

1. Configure the redirect URL in the Kite developer console.
2. Generate the Kite login URL with `KiteConnect(api_key="...").login_url()` and sign in.
3. Copy the fresh `request_token` from the redirect URL.
4. Enter the API key, API secret, and request token in the app.
5. The User tab loads the backend profile response.

Request tokens are one-time and short lived; Kite access tokens normally expire daily. Log in again when the saved session expires.

## Signals scanner

The Signals tab downloads the current Nifty 50 constituent CSV from Nifty Indices, maps each symbol to a Kite NSE equity instrument, and checks daily historical candles for the latest SMA crossover. Defaults are SMA 6, SMA 30, 180 calendar lookback days, and 30 displayed results. The scan is deliberately rate-limited for Kite's historical-data API.
