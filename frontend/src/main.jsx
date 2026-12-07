import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";
import "./signals.css";

const API = "http://127.0.0.1:8000/api";

function App() {
  const [authenticated, setAuthenticated] = useState(null);
  const [tab, setTab] = useState("User");
  const [form, setForm] = useState({ api_key: "", api_secret: "", request_token: "" });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [profile, setProfile] = useState(null);

  useEffect(() => { fetch(`${API}/session`).then(r => r.json()).then(d => setAuthenticated(d.authenticated)).catch(() => { setError("Cannot reach the FastAPI server. Start the backend first."); setAuthenticated(false); }); }, []);
  useEffect(() => { if (!authenticated) return; fetch(`${API}/profile`).then(async r => { if (!r.ok) throw new Error((await r.json()).detail); return r.json(); }).then(setProfile).catch(err => { setError(err.message); setAuthenticated(false); }); }, [authenticated]);
  const update = event => setForm({ ...form, [event.target.name]: event.target.value });
  async function login(event) { event.preventDefault(); setError(""); setLoading(true); try { const response = await fetch(`${API}/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(form) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Login failed."); setForm({ api_key: "", api_secret: "", request_token: "" }); setAuthenticated(true); } catch (err) { setError(err.message); } finally { setLoading(false); } }
  async function logout() { await fetch(`${API}/logout`, { method: "POST" }); setProfile(null); setAuthenticated(false); }
  if (authenticated === null) return <main className="centered">Connecting to local server…</main>;
  if (!authenticated) return <main className="auth-layout"><section className="brand-panel"><p className="eyebrow">LOCAL TRADING WORKSPACE</p><h1>Kite Connect<br /><span>Dashboard</span></h1><p>Connect a Zerodha Kite session securely. Access tokens stay on your local FastAPI backend.</p></section><section className="login-panel"><div className="card"><p className="eyebrow">SIGN IN</p><h2>Connect your Kite account</h2><p className="muted">Generate a fresh request token from the Kite login flow, then exchange it here.</p><form onSubmit={login}>{[["API Key", "api_key", "text"], ["API Secret", "api_secret", "password"], ["Request Token", "request_token", "text"]].map(([label, name, type]) => <label key={name}>{label}<input name={name} type={type} value={form[name]} onChange={update} required autoComplete="off" /></label>)}{error && <p className="error">{error}</p>}<button disabled={loading}>{loading ? "Connecting…" : "Login to Kite"}</button></form><p className="note">Your API secret and access token are never rendered after submission. The token is saved locally for development only.</p></div></section></main>;
  return <main className="dashboard"><aside><div className="logo">K<span>.</span></div><p className="eyebrow">KITE CONNECT</p><h2>Trading<br />workspace</h2><nav>{["User", "Signals", "NVRM", "Session"].map(name => <button key={name} className={tab === name ? "tab active" : "tab"} onClick={() => setTab(name)}>{name}</button>)}</nav><button className="logout" onClick={logout}>End local session</button></aside><section className="content"><header><div><p className="eyebrow">DASHBOARD</p><h1>{tab}</h1></div><span className="status"><i /> Connected</span></header>{tab === "User" ? <UserProfile profile={profile} /> : tab === "Signals" ? <Signals /> : tab === "NVRM" ? <Nvrm /> : <section className="info-card"><h3>Local development session</h3><p>Your access token is stored only in <code>backend/.kite_session.json</code>, which is excluded from Git. It is never sent to the browser.</p><p>Kite access tokens expire daily. If the User tab stops loading, log in again with a fresh request token.</p></section>}</section></main>;
}

function UserProfile({ profile }) { if (!profile) return <div className="loading-card">Loading Kite profile…</div>; const fields = [["User Name", profile.user_name], ["User ID", profile.user_id], ["Products", profile.products?.join(", ")], ["Exchanges", profile.exchanges?.join(", ")]]; return <section className="profile-card"><div className="avatar">{profile.user_name?.slice(0, 1) || "U"}</div><div><p className="eyebrow">KITE ACCOUNT</p><h2>{profile.user_name}</h2><p className="muted">{profile.email}</p></div><dl>{fields.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value || "—"}</dd></div>)}</dl></section>; }

function Signals() {
  const [settings, setSettings] = useState({ index_name: "nifty_50", short_sma: 6, long_sma: 30, lookback_days: 180, max_stocks: 30 });
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const update = event => setSettings({ ...settings, [event.target.name]: event.target.name === "index_name" ? event.target.value : Number(event.target.value) });
  async function generate(event) { event.preventDefault(); setLoading(true); setError(""); try { const response = await fetch(`${API}/signals`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(settings) }); const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Could not generate signals."); setResult(data); } catch (err) { setError(err.message); } finally { setLoading(false); } }
  return <><section className="scanner-card"><div><p className="eyebrow">NIFTY INDEX · DAILY CANDLES</p><h2>SMA crossover scanner</h2><p className="muted">Find the most recent bullish and bearish daily crossovers, ranked by date.</p></div><form onSubmit={generate} className="scanner-form"><label>Index<select name="index_name" value={settings.index_name} onChange={update}><option value="nifty_50">Nifty 50</option><option value="nifty_100">Nifty 100</option></select></label>{[["Short SMA", "short_sma", 2], ["Long SMA", "long_sma", 3], ["Lookback Days", "lookback_days", 35], ["Max Stocks", "max_stocks", 1]].map(([label, name, min]) => <label key={name}>{label}<input type="number" name={name} min={min} value={settings[name]} onChange={update} required /></label>)}<button disabled={loading}>{loading ? "Scanning…" : "Generate Signals"}</button></form><p className="note">Scanning all constituents can take about a minute due to Kite historical-data rate limits.</p>{error && <p className="error">{error}</p>}</section>{result && <section className="results-card"><div className="results-heading"><div><p className="eyebrow">{result.index_label.toUpperCase()} · SCAN COMPLETE</p><h2>{result.signals.length} recent crossover{result.signals.length === 1 ? "" : "s"}</h2></div><p className="muted">{result.scanned} scanned · {result.skipped} skipped</p></div><div className="table-wrap"><table><thead><tr><th>Rank</th><th>Ticker</th><th>Company</th><th>Crossover Type</th><th>Crossover Date</th><th>Close</th><th>SMA {result.short_sma}</th><th>SMA {result.long_sma}</th></tr></thead><tbody>{result.signals.map(signal => <tr key={`${signal.symbol}-${signal.date}`}><td>{signal.rank}</td><td className="ticker">{signal.symbol}</td><td>{signal.company}</td><td><span className={signal.type === "Bullish" ? "badge bullish" : "badge bearish"}>{signal.type}</span></td><td>{signal.date}</td><td>₹{signal.close.toLocaleString("en-IN")}</td><td>{signal.short_sma}</td><td>{signal.long_sma}</td></tr>)}</tbody></table>{result.signals.length === 0 && <p className="empty">No crossovers were found in this lookback window.</p>}</div></section>}</>;
}
function inr(n) { if (n == null || isNaN(n)) return "—"; return "₹" + Number(n).toLocaleString("en-IN", { maximumFractionDigits: 0 }); }
function num(n, digits = 2) { if (n == null || isNaN(n)) return "—"; return Number(n).toFixed(digits); }
function TrendBadge({ c }) {
  let cls = "badge trend-neutral";
  if (!c) return <span className="muted">—</span>;
  if (c === "Bullish") cls = "badge trend-bull";
  else if (c === "Bullish Lean") cls = "badge trend-bull-lean";
  else if (c === "Bearish") cls = "badge trend-bear";
  else if (c === "Bearish Lean") cls = "badge trend-bear-lean";
  return <span className={cls}>{c}</span>;
}
function IvBadge({ regime }) {
  if (!regime) return <span className="muted">—</span>;
  let cls = "badge iv-med";
  if (regime.startsWith("Low")) cls = "badge iv-low";
  else if (regime.startsWith("Medium")) cls = "badge iv-med";
  else if (regime.startsWith("High")) cls = "badge iv-high";
  else if (regime.startsWith("Extreme")) cls = "badge iv-extreme";
  return <span className={cls}>{regime}</span>;
}
function VrBadge({ ratio, interpretation }) {
  if (ratio == null) return <span className="muted">—</span>;
  let cls = "badge vr-fair";
  if (ratio < 1) cls = "badge vr-cheap";
  else if (ratio < 1.3) cls = "badge vr-fair";
  else if (ratio < 1.6) cls = "badge vr-rich";
  else cls = "badge vr-vrich";
  return <span className={cls} title={interpretation || ""}>{ratio.toFixed(2)}</span>;
}
function AdxBand({ adx }) {
  if (adx == null) return <span className="muted">—</span>;
  let cls = "badge adx-mixed";
  let label = "Mixed";
  if (adx > 25) { cls = "badge adx-trend"; label = `Trending (${adx.toFixed(1)})`; }
  else if (adx < 20) { cls = "badge adx-range"; label = `Range (${adx.toFixed(1)})`; }
  else { cls = "badge adx-mixed"; label = `Transition (${adx.toFixed(1)})`; }
  return <span className={cls}>{label}</span>;
}
function YesTag({ v, reverse = false }) {
  if (v == null) return <span className="muted">—</span>;
  const pass = reverse ? !v : v;
  return <span className={"badge " + (pass ? "tag-yes" : "tag-no")}>{pass ? "Yes" : "No"}</span>;
}
function MacroTag({ flag }) {
  return <span className={"badge " + (flag ? "macro-warn" : "macro-clear")}>{flag ? "⚠ RISK" : "Clear"}</span>;
}
function EntryFilterList({ list }) {
  if (!list || !list.length) return <span className="muted">—</span>;
  return <ul className="filter-list">{list.map((c, i) => {
    const pass = c.startsWith("✓"); const fail = c.startsWith("✗"); const q = c.startsWith("?");
    let cls = "filter-item";
    if (pass) cls += " f-pass"; else if (fail) cls += " f-fail"; else if (q) cls += " f-unk";
    return <li key={i} className={cls}>{c}</li>;
  })}</ul>;
}

function NvrmRegimeCard({ r }) {
  const ps = r.position_sizing || {};
  const ca = r.capital_allocation || {};
  return <section className="nvrm-card regime-hero">
    <div className="hero-grid">
      <div className="hero-col hero-index">
        <p className="eyebrow">{r.index_label.toUpperCase()}</p>
        <h2 className="hero-price">{inr(r.close)}</h2>
        <p className="muted">As of {r.as_of_date ? String(r.as_of_date).slice(0, 10) : "—"}</p>
      </div>
      <div className="hero-col">
        <p className="kpi-label">Trend Classification</p>
        <div style={{ marginTop: ".35rem" }}><TrendBadge c={r.trend_classification} /></div>
        <p className="kpi-sub mt1">Score: {r.trend_score ?? "—"} / 3 · {r.golden_or_death_cross || ""}</p>
      </div>
      <div className="hero-col">
        <p className="kpi-label">IV Regime (IV Rank = {num(r.iv_rank_pct)}%)</p>
        <div style={{ marginTop: ".35rem" }}><IvBadge regime={r.iv_regime} /></div>
        <p className="kpi-sub mt1">VIX proxy = {num(r.vix_close_proxy)} · HV20 = {num(r.hv20_annualized)}%</p>
      </div>
      <div className="hero-col">
        <p className="kpi-label">IV / HV20 Vol Ratio</p>
        <div style={{ marginTop: ".35rem" }}><VrBadge ratio={r.volatility_ratio_iv_by_hv} interpretation={r.vol_ratio_interpretation} /></div>
        <p className="kpi-sub mt1">{r.vol_ratio_interpretation || "—"}</p>
      </div>
      <div className="hero-col hero-strategy">
        <p className="kpi-label">Recommended Strategy</p>
        <div className="strategy-box">
          <h3>{r.recommended_strategy}</h3>
          <p className="muted">{r.recommended_strategy_detail}</p>
        </div>
      </div>
      <div className="hero-col">
        <p className="kpi-label">Macro Event Window</p>
        <div style={{ marginTop: ".35rem" }}><MacroTag flag={r.macro_event_flag} /></div>
        <p className="kpi-sub mt1">{r.macro_alerts?.[0] || "No major events nearby"}</p>
      </div>
    </div>
    <div className="hero-sizing-grid">
      <div className="sizing-card">
        <p className="eyebrow">POSITION SIZING</p>
        <dl>
          <div><dt>Portfolio Value</dt><dd>{inr(ps.portfolio_value)}</dd></div>
          <div><dt>Max risk / trade</dt><dd className="strong-red">{inr(ps.max_loss_rupee_per_trade)} ({ps.max_risk_per_trade_pct}%)</dd></div>
          <div><dt>Daily stop loss</dt><dd>{inr(ps.daily_stop_rupee)} (1%)</dd></div>
          <div><dt>Monthly stop loss</dt><dd>{inr(ps.monthly_stop_rupee)} (4%)</dd></div>
        </dl>
        <p className="note">{ps.note}</p>
      </div>
      <div className="sizing-card">
        <p className="eyebrow">CAPITAL ALLOCATION</p>
        <div className="alloc-bar">
          <div className="alloc-slice alloc-long" style={{ width: `${ca.long_equity_pct || 60}%` }} title={`Long Equity ${ca.long_equity_pct || 60}%`} />
          <div className="alloc-slice alloc-premium" style={{ width: `${ca.premium_selling_pct || 15}%` }} title={`Premium Selling ${ca.premium_selling_pct || 15}%`} />
          <div className="alloc-slice alloc-calendar" style={{ width: `${ca.calendar_pct || 10}%` }} title={`Calendar ${ca.calendar_pct || 10}%`} />
          <div className="alloc-slice alloc-cash" style={{ width: `${ca.cash_pct || 10}%` }} title={`Cash ${ca.cash_pct || 10}%`} />
          <div className="alloc-slice alloc-hedge" style={{ width: `${ca.hedge_budget_pct || 5}%` }} title={`Hedge Budget ${ca.hedge_budget_pct || 5}%`} />
        </div>
        <ul className="alloc-legend">
          <li><i className="alloc-dot alloc-long" /> Long Equity {ca.long_equity_pct || 60}%</li>
          <li><i className="alloc-dot alloc-premium" /> Premium Selling {ca.premium_selling_pct || 15}%</li>
          <li><i className="alloc-dot alloc-calendar" /> Calendar {ca.calendar_pct || 10}%</li>
          <li><i className="alloc-dot alloc-cash" /> Cash {ca.cash_pct || 10}%</li>
          <li><i className="alloc-dot alloc-hedge" /> Hedge {ca.hedge_budget_pct || 5}%</li>
        </ul>
      </div>
      <div className="sizing-card next-step-card">
        <p className="eyebrow">NEXT STEP</p>
        <div className="next-step-tile">{r.next_step || "—"}</div>
      </div>
    </div>
  </section>;
}

function Nvrm() {
  const [settings, setSettings] = useState({ lookback_days: 365, portfolio_value: 10000000 });
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const update = (e) => {
    const n = e.target.name; const v = e.target.value;
    setSettings({ ...settings, [n]: Number(v) || v });
  };
  async function generate(e) {
    e.preventDefault();
    setLoading(true); setError("");
    try {
      const response = await fetch(`${API}/nvrm`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(settings) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not run NVRM regime analysis.");
      setResult(data);
    } catch (err) { setError(err.message); }
    finally { setLoading(false); }
  }
  return <>
    <section className="scanner-card">
      <div>
        <p className="eyebrow">NIFTY · VOLATILITY REGIME MODEL</p>
        <h2>NVRM — 4 Step Strategy Selector</h2>
        <p className="muted">Trend → IV Rank → IV vs HV → Regime Matrix. Outputs entry filters, strike selection, position sizing by max loss, and exact next step per index.</p>
      </div>
      <form onSubmit={generate} className="scanner-form nvrm-form">
        <label>Lookback Days<input type="number" name="lookback_days" min={250} max={1500} value={settings.lookback_days} onChange={update} required /></label>
        <label>Portfolio Value (₹)<input type="number" name="portfolio_value" min={50000} step={100000} value={settings.portfolio_value} onChange={update} required /></label>
        <button disabled={loading} style={{ gridColumn: "auto / -1" }}>{loading ? "Scanning Nifty + VIX + breadth…" : "Run NVRM Analysis"}</button>
      </form>
      <p className="note">This endpoint fetches daily history for Nifty 50, Nifty 100, India VIX, and up to 60 constituents for breadth. Takes about 60-90 seconds due to Kite rate limits.</p>
      {error ? <p className="error">{error}</p> : null}
    </section>

    {result ? (
      result.nvrm_regimes?.length ? <>
        {result.nvrm_regimes.map(r => <NvrmRegimeCard key={r.index_name} r={r} />)}

        <section className="nvrm-card results-card">
          <div className="results-heading">
            <div>
              <p className="eyebrow">NVRM · FULL REGIME TABLE</p>
              <h2>All Indicators + Conditions + Next Step per Row</h2>
            </div>
            <p className="muted">Portfolio: {inr(result.portfolio_value)} · Generated {result.generated_at ? String(result.generated_at).slice(0, 19) : ""}</p>
          </div>

          <div className="table-wrap wide-table nvrm-table-wrap">
            <table className="nvrm-table">
              <thead>
                <tr>
                  <th colSpan={8} className="step-head step-head-1">STEP 1 — TREND (Scoring + ADX)</th>
                  <th colSpan={7} className="step-head step-head-2">STEP 2-3 — VOLATILITY (IV Rank + IV/HV)</th>
                  <th colSpan={3} className="step-head step-head-bb">BOLLINGER + BREADTH</th>
                  <th colSpan={1} className="step-head step-head-4">STEP 4 — STRATEGY</th>
                  <th colSpan={1} />
                  <th colSpan={1} />
                </tr>
                <tr>
                  <th>Index</th>
                  <th>Close</th>
                  <th>vs 200 DMA</th>
                  <th>vs 50 DMA</th>
                  <th>20 EMA Slope</th>
                  <th>Trend Score / 3</th>
                  <th>ADX(14) → Trending?</th>
                  <th>Trend Class</th>
                  <th>VIX (proxy)</th>
                  <th>IV Rank %</th>
                  <th>IV Regime</th>
                  <th>HV20 Ann.%</th>
                  <th>HV Rising?</th>
                  <th>IV / HV20 Ratio</th>
                  <th>Premium Available (VIX-HV)</th>
                  <th>BB Upper / Mid / Lower</th>
                  <th>Inside BB?</th>
                  <th>{'% Stocks > 50 DMA'}</th>
                  <th>Macro Event?</th>
                  <th>Strategy</th>
                  <th>All Conditions Triggered</th>
                  <th>Next Step (final)</th>
                </tr>
              </thead>
              <tbody>
                {result.nvrm_regimes.map(r => (
                  <tr key={r.index_name}>
                    <td className="ticker">{r.index_label}</td>
                    <td>{inr(r.close)}</td>
                    <td><span className={"badge " + (r.price_vs_200dma === "ABOVE" ? "tag-yes" : "tag-no")}>{r.price_vs_200dma || "—"}</span></td>
                    <td><span className={"badge " + (r.price_vs_50dma === "ABOVE" ? "tag-yes" : "tag-no")}>{r.price_vs_50dma || "—"}</span></td>
                    <td className={r.ema20_slope > 0 ? "bull-count" : r.ema20_slope < 0 ? "bear-count" : ""}>{num(r.ema20_slope, 4)}</td>
                    <td><strong>{r.trend_score ?? "—"}</strong>/3</td>
                    <td><AdxBand adx={r.adx_14} /></td>
                    <td><TrendBadge c={r.trend_classification} /></td>
                    <td>{num(r.vix_close_proxy)}</td>
                    <td>{num(r.iv_rank_pct)}%</td>
                    <td><IvBadge regime={r.iv_regime} /></td>
                    <td>{num(r.hv20_annualized)}%</td>
                    <td><YesTag v={r.hv20_rising} /></td>
                    <td><VrBadge ratio={r.volatility_ratio_iv_by_hv} interpretation={r.vol_ratio_interpretation} /></td>
                    <td className={r.premium_available_pct > 0 ? "bull-count" : "bear-count"}>{r.premium_available_pct != null ? num(r.premium_available_pct) + "%" : "—"}</td>
                    <td className="mono">U {num(r.bb_upper_20_2s)}<br />M {num(r.bb_middle_20)}<br />L {num(r.bb_lower_20_2s)}</td>
                    <td><YesTag v={r.price_inside_bollinger} /></td>
                    <td>{r.breadth_pct_above_50dma != null ? `${r.breadth_pct_above_50dma}%` : "—"}</td>
                    <td><MacroTag flag={r.macro_event_flag} /></td>
                    <td className="strategy-cell"><div className="strategy-mini">{r.recommended_strategy}</div><p className="muted small">{r.recommended_strategy_detail}</p></td>
                    <td className="conditions-cell"><ul className="conditions-list">{(r.all_conditions_list || []).map((c, i) => <li key={i}>{c}</li>)}</ul></td>
                    <td className="next-step-cell"><div className="next-step-tile">{r.next_step}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="nvrm-card results-card">
          <div className="results-heading"><div><p className="eyebrow">ENTRY FILTERS · STRIKES · RISK</p><h2>Gate Checks, Strike Selection, Exit, Rolling &amp; Hedge Rules</h2></div></div>
          {result.nvrm_regimes.map(r => {
            const ef = r.entry_filters || {};
            const exits = r.exit_rules || {};
            const rolls = r.rolling_rules || {};
            const hedges = r.hedge_rules || {};
            const targets = r.performance_targets || {};
            const limits = r.risk_limits || {};
            return <div key={r.index_name} className="filter-grid">
              <div className={"filter-card " + (ef.calendar?.passed ? "f-pass-card" : "f-fail-card")}>
                <div className="fc-head"><h3>Calendar Spread</h3><span className={"badge " + (ef.calendar?.passed ? "tag-yes" : "tag-no")}>{ef.calendar?.passed ? "PASS" : "FAIL"}</span></div>
                <EntryFilterList list={ef.calendar?.conditions} />
                <p className="kpi-label mt1">Strikes</p><p className="muted small">{ef.calendar?.strikes}</p>
                <p className="kpi-label mt1">Exit Rule</p><p className="muted small">{exits.calendar}</p>
              </div>
              <div className={"filter-card " + (ef.hedged_short_strangle?.passed ? "f-pass-card" : "f-fail-card")}>
                <div className="fc-head"><h3>Hedged Short Strangle</h3><span className={"badge " + (ef.hedged_short_strangle?.passed ? "tag-yes" : "tag-no")}>{ef.hedged_short_strangle?.passed ? "PASS" : "FAIL"}</span></div>
                <EntryFilterList list={ef.hedged_short_strangle?.conditions} />
                <p className="kpi-label mt1">Strikes</p><p className="muted small">{ef.hedged_short_strangle?.strikes}</p>
                <p className="kpi-label mt1">Exit Rule</p><p className="muted small">{exits.strangle}</p>
              </div>
              <div className={"filter-card " + (ef.iron_condor?.passed ? "f-pass-card" : "f-fail-card")}>
                <div className="fc-head"><h3>Iron Condor</h3><span className={"badge " + (ef.iron_condor?.passed ? "tag-yes" : "tag-no")}>{ef.iron_condor?.passed ? "PASS" : "FAIL"}</span></div>
                <EntryFilterList list={ef.iron_condor?.conditions} />
                <p className="kpi-label mt1">Strikes</p><p className="muted small">{ef.iron_condor?.strikes}</p>
                <p className="kpi-label mt1">Exit Rule</p><p className="muted small">{exits.iron_condor}</p>
              </div>
              <div className="filter-card">
                <div className="fc-head"><h3>Avoid Trading Flags</h3></div>
                <EntryFilterList list={(ef.avoid_trading_reasons || []).map(x => "✗ " + x)} />
                <p className="kpi-label mt1">Rolling Rules</p>
                <ul className="rules-list">
                  <li><strong>Δ Delta 0.35:</strong> {rolls.delta_threshold}</li>
                  <li><strong>Γ Gamma:</strong> {rolls.gamma_threshold}</li>
                  <li><strong>IV collapse:</strong> {rolls.iv_collapse}</li>
                </ul>
                <p className="kpi-label mt1">Hedge Rules</p>
                <ul className="rules-list">
                  <li>{hedges.mandatory}</li>
                  <li className="text-warn">{hedges.forbidden}</li>
                  <li>{hedges.example}</li>
                </ul>
              </div>
              <div className="filter-card wide-card">
                <div className="fc-head"><h3>Risk Limits · Performance Targets · {r.index_label}</h3></div>
                <div className="two-col">
                  <div>
                    <p className="kpi-label">Risk / Drawdown Limits</p>
                    <ul className="rules-list">
                      <li><strong>Daily:</strong> {limits.daily}</li>
                      <li><strong>Weekly:</strong> {limits.weekly}</li>
                      <li><strong>Monthly:</strong> {limits.monthly}</li>
                    </ul>
                  </div>
                  <div>
                    <p className="kpi-label">Performance KPIs (Target)</p>
                    <dl className="kpi-dl">
                      <div><dt>Win Rate</dt><dd>{targets.win_rate}</dd></div>
                      <div><dt>Avg Win : Lose</dt><dd>{targets.avg_winner_vs_loser}</dd></div>
                      <div><dt>Monthly Return</dt><dd>{targets.monthly_return}</dd></div>
                      <div><dt>Max Drawdown</dt><dd>{targets.max_drawdown}</dd></div>
                      <div><dt>Sharpe</dt><dd>{targets.sharpe_ratio}</dd></div>
                      <div><dt>Sortino</dt><dd>{targets.sortino_ratio}</dd></div>
                      <div><dt>RoM (annual)</dt><dd>{targets.return_on_margin_annual}</dd></div>
                    </dl>
                  </div>
                </div>
              </div>
            </div>;
          })}
        </section>
      </> : <section className="info-card"><h3>No regime data yet</h3><p className="muted">Click Run NVRM Analysis first.</p></section>
    ) : null}
  </>;
}

createRoot(document.getElementById("root")).render(<App />);
