"""
R1E Scanner — Module 12d: Risk Dashboard Runner
Ties all risk components together and generates:
  1. Daily portfolio risk report (emailed at 06:30 with the digest)
  2. Sized recommendations for every new signal
  3. Drawdown alerts when thresholds are crossed
  4. Catalyst cluster warnings for upcoming event weeks

Usage:
  python run_scanner.py --module 12            # generate risk report
  python run_scanner.py --module 12 --backtest # simulate 100-trade portfolio
"""

import logging
import math
from dataclasses import dataclass, asdict, field
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from module12.kelly_sizer import (
    compute_position_size, STRATEGY_PARAMS,
    MAX_PORTFOLIO_HEAT_PCT, MAX_OPTIONS_EXPOSURE
)
from module12.portfolio_state import (
    load_positions, load_state, compute_portfolio_state,
    save_state, save_daily_snapshot,
    get_drawdown_regime, PortfolioState, Position
)
from module12.correlation_engine import (
    analyse_concentration, correlation_adjust_size,
    ConcentrationReport
)

log = logging.getLogger("r1e.module12")
DATA_DIR = Path("data")


# ── Signal sizing API ─────────────────────────────────────────────────────────
def size_signal(
    ticker:          str,
    strategy:        str,
    portfolio_value: float = 1_000_000.0,
    signal_strength: str   = "MODERATE",
    r1e_composite:   float = math.nan,
    ev_multiple:     float = math.nan,
    stock_price:     float = math.nan,
    option_premium:  float = math.nan,
) -> dict:
    """
    Primary public API: given a new signal, return the recommended position size
    after applying all Kelly, correlation, and portfolio constraints.

    Returns a dict with: recommended_pct, dollar_size, shares, contracts,
    drawdown_adjusted_pct, alerts.
    """
    positions = load_positions()
    state     = load_state()

    # Drawdown regime adjustment
    _, size_mult = get_drawdown_regime(state.current_drawdown)
    if size_mult == 0.0:
        return {
            "recommended_pct": 0.0,
            "dollar_size": 0.0,
            "shares": 0,
            "contracts": 0,
            "reason": f"DEFENSIVE regime — portfolio down {state.current_drawdown:.1%}, no new positions",
            "drawdown_regime": state.drawdown_regime,
        }

    # Current exposures
    current_name_exp    = sum(p.size_pct for p in positions if p.ticker == ticker)
    current_heat        = state.total_heat_pct
    current_options_exp = state.options_heat_pct

    # Base Kelly size
    ps = compute_position_size(
        ticker=ticker,
        strategy=strategy,
        portfolio_value=portfolio_value,
        signal_strength=signal_strength,
        r1e_composite=r1e_composite,
        ev_multiple=ev_multiple,
        stock_price=stock_price,
        option_premium=option_premium,
        current_heat=current_heat,
        current_name_exposure=current_name_exp,
        current_options_exposure=current_options_exp,
    )

    # Correlation adjustment
    corr_adjusted, corr_reason = correlation_adjust_size(
        ticker, strategy, ps.recommended_pct, positions
    )

    # Drawdown regime reduction
    final_pct = corr_adjusted * size_mult
    final_usd = portfolio_value * final_pct

    practical_shares    = max(1, int(final_usd / stock_price))    if not math.isnan(stock_price)    and stock_price > 0    else 0
    practical_contracts = max(1, int(final_usd / (option_premium*100))) if not math.isnan(option_premium) and option_premium > 0 else 0

    alerts = []
    if size_mult < 1.0:
        alerts.append(f"Drawdown regime {state.drawdown_regime}: size reduced {(1-size_mult):.0%}")
    if ps.was_name_capped:
        alerts.append(ps.cap_reason)
    if corr_reason != "no adjustments":
        alerts.append(f"Correlation: {corr_reason}")

    return {
        "ticker":               ticker,
        "strategy":             strategy,
        "base_kelly_pct":       ps.fractional_kelly,
        "strategy_capped_pct":  ps.strategy_capped,
        "correlation_adjusted": corr_adjusted,
        "drawdown_adjusted_pct": round(final_pct, 4),
        "dollar_size":          round(final_usd, 2),
        "shares":               practical_shares,
        "contracts":            practical_contracts,
        "drawdown_regime":      state.drawdown_regime,
        "portfolio_heat":       current_heat,
        "alerts":               alerts,
        "r1e_composite":        r1e_composite,
        "signal_strength":      signal_strength,
    }


# ── Portfolio risk report ─────────────────────────────────────────────────────
def generate_risk_report(portfolio_value: float = 1_000_000.0) -> dict:
    """Generate the full portfolio risk report."""
    positions = load_positions()
    state     = load_state()
    new_state = compute_portfolio_state(
        positions, portfolio_value, state.peak_nav, state.initial_nav
    )
    save_state(new_state)
    save_daily_snapshot(new_state)

    concentration = analyse_concentration(positions)

    return {
        "state":         new_state,
        "positions":     positions,
        "concentration": concentration,
    }


# ── Monte Carlo backtest ──────────────────────────────────────────────────────
def run_portfolio_backtest(
    n_trades:        int   = 100,
    portfolio_value: float = 1_000_000.0,
    seed:            int   = 42,
) -> dict:
    """
    Simulate a portfolio of trades across all 5 strategies
    using the Kelly sizer and correlation engine.
    Tracks portfolio value, drawdown, and Sharpe.
    """
    rng = np.random.default_rng(seed)
    strategies = list(STRATEGY_PARAMS.keys())[:5]

    nav_history   = [portfolio_value]
    pnl_series    = []
    current_nav   = portfolio_value
    peak_nav      = portfolio_value
    max_drawdown  = 0.0

    for i in range(n_trades):
        # Random strategy and signal
        strategy = rng.choice(strategies)
        params   = STRATEGY_PARAMS[strategy]

        # Kelly size
        p  = params["win_rate"]
        w  = params["avg_win"]
        l  = params["avg_loss"]
        b  = w / l
        q  = 1 - p
        fk = max(0, (p*b - q)/b) * params["kelly_fraction"]
        size_pct = min(fk, params["max_position"])

        # Drawdown regime
        drawdown = (current_nav - peak_nav) / peak_nav if peak_nav > 0 else 0
        _, mult  = get_drawdown_regime(drawdown)
        size_pct *= mult

        if size_pct <= 0:
            pnl_series.append(0.0)
            nav_history.append(current_nav)
            continue

        # Simulate trade outcome
        if rng.uniform() < p:
            trade_return = rng.uniform(w * 0.6, w * 1.4)
        else:
            trade_return = -rng.uniform(l * 0.6, l * 1.4)

        # P&L
        trade_pnl  = current_nav * size_pct * trade_return
        current_nav = max(current_nav + trade_pnl, current_nav * 0.05)
        peak_nav    = max(peak_nav, current_nav)
        dd          = (current_nav - peak_nav) / peak_nav
        max_drawdown = min(max_drawdown, dd)

        pnl_series.append(trade_pnl / (current_nav * size_pct) if size_pct > 0 else 0)
        nav_history.append(current_nav)

    pnls   = np.array(pnl_series)
    total_ret = (current_nav - portfolio_value) / portfolio_value
    std    = pnls.std() if len(pnls) > 1 else 0
    sharpe = (pnls.mean() / std) * np.sqrt(52) if std > 0 else 0

    return {
        "n_trades":       n_trades,
        "final_nav":      round(current_nav, 2),
        "total_return":   round(total_ret, 4),
        "max_drawdown":   round(max_drawdown, 4),
        "sharpe_annual":  round(sharpe, 2),
        "win_rate":       round((pnls > 0).mean(), 3),
        "avg_return":     round(pnls.mean(), 4),
        "nav_history":    nav_history,
    }


# ── Email renderer ────────────────────────────────────────────────────────────
def render_risk_email(report: dict) -> tuple[str, str]:
    state: PortfolioState = report["state"]
    conc:  ConcentrationReport = report["concentration"]
    positions: list = report["positions"]

    subject = (
        f"R¹E Portfolio Risk · Heat {state.total_heat_pct:.0%} · "
        f"DD {state.current_drawdown:.1%} · {state.drawdown_regime} · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    regime_color = {
        "NORMAL":    "#059669",
        "CAUTION":   "#D97706",
        "REDUCED":   "#DC2626",
        "DEFENSIVE": "#7F1D1D",
    }.get(state.drawdown_regime, "#6B7280")

    alert_html = ""
    for a in (state.active_alerts + conc.alerts)[:8]:
        color = "#DC2626" if any(w in a for w in ["OVER","CLUSTER","STOP"]) else "#D97706"
        alert_html += f"<li style='color:{color};font-size:12px;margin:4px 0;'>{a}</li>"

    pos_rows = ""
    for p in sorted(positions, key=lambda x: -x.size_pct)[:10]:
        pnl_str   = f"{p.current_pnl_pct:+.1%}" if not math.isnan(p.current_pnl_pct or math.nan) else "—"
        pnl_color = "#059669" if not math.isnan(p.current_pnl_pct or math.nan) and (p.current_pnl_pct or 0) > 0 else "#DC2626"
        pos_rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:8px;font-weight:600;'>{p.ticker}</td>
          <td style='padding:8px;font-size:12px;'>{p.strategy}</td>
          <td style='padding:8px;font-size:12px;'>{p.size_pct:.1%}</td>
          <td style='padding:8px;font-size:12px;color:{pnl_color};font-weight:600;'>{pnl_str}</td>
          <td style='padding:8px;font-size:12px;'>{p.catalyst_date[:10] if p.catalyst_date else "—"}</td>
          <td style='padding:8px;font-size:12px;'>{p.ta[:20] if p.ta else "—"}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:720px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Portfolio Risk Dashboard</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")}</p>

      <!-- NAV + heat cards -->
      <table width='100%' style='background:#F8F7F4;border-radius:10px;margin-bottom:20px;' cellpadding='14' cellspacing='0'>
      <tr>
        <td style='text-align:center;border-right:1px solid #E8E6DF;'>
          <div style='font-size:22px;font-weight:700;'>${state.current_nav/1e6:.3f}M</div>
          <div style='font-size:11px;color:#6B6A64;'>Portfolio NAV</div>
        </td>
        <td style='text-align:center;border-right:1px solid #E8E6DF;'>
          <div style='font-size:22px;font-weight:700;color:{"#059669" if state.total_pnl_pct>0 else "#DC2626"};'>{state.total_pnl_pct:+.1%}</div>
          <div style='font-size:11px;color:#6B6A64;'>Total P&L</div>
        </td>
        <td style='text-align:center;border-right:1px solid #E8E6DF;'>
          <div style='font-size:22px;font-weight:700;'>{state.total_heat_pct:.0%}</div>
          <div style='font-size:11px;color:#6B6A64;'>Portfolio heat</div>
        </td>
        <td style='text-align:center;border-right:1px solid #E8E6DF;'>
          <div style='font-size:22px;font-weight:700;color:{"#DC2626" if state.current_drawdown<-0.05 else "#1A1A18"};'>{state.current_drawdown:.1%}</div>
          <div style='font-size:11px;color:#6B6A64;'>Drawdown</div>
        </td>
        <td style='text-align:center;'>
          <div style='font-size:16px;font-weight:700;color:{regime_color};'>{state.drawdown_regime}</div>
          <div style='font-size:11px;color:#6B6A64;'>Regime</div>
        </td>
      </tr></table>

      <!-- Alerts -->
      {'<div style="background:#FEF3C7;border-radius:8px;border:1px solid #FCD34D;padding:12px;margin-bottom:20px;"><ul style="margin:0;padding-left:18px;">' + alert_html + '</ul></div>' if alert_html else ''}

      <!-- Open positions -->
      <h3 style='font-size:13px;font-weight:600;margin:0 0 10px;'>Open Positions ({state.n_open_positions})</h3>
      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;margin-bottom:20px;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Strategy</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Size</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>P&L</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Catalyst</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>TA</th>
        </tr>
        {pos_rows if pos_rows else "<tr><td colspan='6' style='padding:12px;color:#9CA3AF;text-align:center;'>No open positions</td></tr>"}
      </table>

      <!-- Concentration -->
      <div style='background:#F8F7F4;border-radius:8px;padding:14px;font-size:12px;'>
        <strong>Concentration score:</strong> {conc.concentration_score:.1f}/10 &nbsp;|&nbsp;
        <strong>Vol combined:</strong> {conc.vol_combined_pct:.1%} &nbsp;|&nbsp;
        <strong>Max name:</strong> {state.largest_name} {state.max_single_name_pct:.1%} &nbsp;|&nbsp;
        <strong>Max TA:</strong> {state.largest_ta} {state.max_ta_pct:.1%}
      </div>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Portfolio Risk · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module12(
    portfolio_value: float = 1_000_000.0,
    send_email:      bool  = True,
    backtest:        bool  = False,
) -> dict:
    log.info("=== Module 12: Portfolio Risk Engine ===")

    if backtest:
        print("\nRunning portfolio simulation (100 trades)...")
        results = run_portfolio_backtest(100, portfolio_value)
        print(f"\n{'='*55}")
        print(f"PORTFOLIO BACKTEST — {results['n_trades']} trades")
        print(f"{'='*55}")
        print(f"  Final NAV:       ${results['final_nav']:,.0f}  ({results['total_return']:+.1%})")
        print(f"  Win rate:         {results['win_rate']:.0%}")
        print(f"  Avg return/trade: {results['avg_return']:+.1%}")
        print(f"  Sharpe (ann):     {results['sharpe_annual']:.2f}")
        print(f"  Max drawdown:    {results['max_drawdown']:.1%}")
        print(f"{'='*55}")
        return results

    report = generate_risk_report(portfolio_value)
    state  = report["state"]
    conc   = report["concentration"]

    print(f"\n{'='*60}")
    print(f"R¹E PORTFOLIO RISK  {datetime.today().strftime('%Y-%m-%d')}")
    print(f"{'='*60}")
    print(f"  NAV:              ${state.current_nav:,.0f}")
    print(f"  Total return:     {state.total_pnl_pct:+.1%}")
    print(f"  Portfolio heat:   {state.total_heat_pct:.0%}")
    print(f"  Drawdown:         {state.current_drawdown:.1%}")
    print(f"  Regime:           {state.drawdown_regime}")
    print(f"  Open positions:   {state.n_open_positions}")
    print(f"  Concentration:    {conc.concentration_score:.1f}/10")
    if state.active_alerts or conc.alerts:
        print(f"\n  ALERTS:")
        for a in (state.active_alerts + conc.alerts)[:5]:
            print(f"    ⚠  {a}")
    print(f"{'='*60}")

    if send_email:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_risk_email(report)
            _send(subj, html, CONFIG.email.digest_recipients)
            log.info("Risk report email sent")
        except Exception as e:
            log.warning(f"Email failed: {e}")

    return report


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if "--backtest" in sys.argv:
        run_module12(backtest=True)
    else:
        run_module12(send_email=False)
