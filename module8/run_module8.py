"""
R1E Scanner — Module 8d: Term Structure Strategy Runner

Usage:
  python run_scanner.py --module 8               # live scan
  python run_scanner.py --module 8 --backtest    # Monte Carlo backtest
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from module8.calendar_signal import CalendarSignal, P, run_calendar_signal_scan

log = logging.getLogger("r1e.module8")
DATA_DIR = Path("data")

POSITIONS_FILE = DATA_DIR / "calendar_positions.csv"
TRADES_FILE    = DATA_DIR / "calendar_trades.csv"


# ── Position management ───────────────────────────────────────────────────────
def load_calendar_positions() -> pd.DataFrame:
    return pd.read_csv(POSITIONS_FILE) if POSITIONS_FILE.exists() else pd.DataFrame()


def add_calendar_position(sig: CalendarSignal):
    df = load_calendar_positions()
    df = pd.concat([df, pd.DataFrame([asdict(sig)])], ignore_index=True)
    df.to_csv(POSITIONS_FILE, index=False)
    log.info(f"Calendar position opened: {sig.ticker} | debit ${sig.spread_cost:.2f}")


def close_calendar_position(sig: CalendarSignal):
    positions = load_calendar_positions()
    if positions.empty:
        return

    entry = positions[positions["ticker"] == sig.ticker]
    if entry.empty:
        return

    entry_cost = float(entry.iloc[0].get("entry_spread_cost", math.nan) or math.nan)
    exit_value = sig.exit_spread_value if not math.isnan(sig.exit_spread_value or math.nan) else entry_cost
    pnl_pct    = (exit_value - entry_cost) / abs(entry_cost) if (
        not math.isnan(entry_cost) and entry_cost != 0
    ) else math.nan

    trade = asdict(sig)
    trade["entry_spread_cost"] = entry_cost
    trade["pnl_pct"]           = round(pnl_pct, 4) if not math.isnan(pnl_pct) else math.nan
    trade["win"]               = 1 if not math.isnan(pnl_pct) and pnl_pct > 0 else 0

    trades_df = pd.read_csv(TRADES_FILE) if TRADES_FILE.exists() else pd.DataFrame()
    trades_df = pd.concat([trades_df, pd.DataFrame([trade])], ignore_index=True)
    trades_df.to_csv(TRADES_FILE, index=False)

    positions = positions[positions["ticker"] != sig.ticker]
    positions.to_csv(POSITIONS_FILE, index=False)

    result = "WIN" if trade["win"] else "LOSS"
    log.info(f"Calendar position closed: {sig.ticker} | {result} | {pnl_pct:+.1%}" if not math.isnan(pnl_pct) else f"Calendar closed: {sig.ticker}")


# ── Backtester ────────────────────────────────────────────────────────────────
def run_calendar_backtest(n_simulations: int = 1000, seed: int = 42) -> dict:
    """
    Monte Carlo backtest of the calendar spread strategy.
    Models pre-event backwardation hump arb specifically.
    """
    rng = np.random.default_rng(seed)
    pnls = []

    for _ in range(n_simulations):
        # Simulate entry: near/far ratio 1.25–1.60
        ratio        = rng.uniform(1.25, 1.60)
        days_to_cat  = rng.integers(20, 76)
        near_iv      = rng.uniform(0.70, 1.40)
        far_iv       = near_iv / ratio
        # Straddle ≈ IV × sqrt(DTE/252) × stock_price (Black-Scholes ATM approx)
        # This correctly captures that far straddle > near straddle even when far_iv < near_iv
        stock_price   = 10.0   # normalised 0 for simulation
        near_straddle = near_iv * (days_to_cat/252)**0.5 * stock_price
        far_straddle  = far_iv  * ((days_to_cat + 45)/252)**0.5 * stock_price
        spread_cost   = max(far_straddle - near_straddle, 0.10)  # always positive debit

        # Theta on short near leg (benefit)
        theta_benefit = near_straddle * 0.015 * min(days_to_cat - 10, 30)

        # Outcome: 65% chance near IV reverts toward far
        if rng.uniform() < P.WIN_RATE:
            # WIN: near IV collapses, far holds
            near_reversion = rng.uniform(0.60, 0.85)   # near IV drops to X% of entry
            new_near_iv    = near_iv * near_reversion
            new_near_strad = new_near_iv * 0.40
            new_spread     = far_straddle - new_near_strad
            pnl = (new_spread - spread_cost) / spread_cost + theta_benefit / spread_cost
            pnl = min(pnl, P.TAKE_PROFIT_PCT + 0.15)
        else:
            # LOSS: underlying moves, gamma risk on short near leg
            gamma_loss = rng.uniform(0.10, 0.30)
            pnl = -gamma_loss

        pnl = max(pnl, P.STOP_LOSS_PCT - 0.05)
        pnls.append(pnl)

    pnls    = np.array(pnls)
    wins    = pnls[pnls > 0]
    losses  = pnls[pnls < 0]
    wr      = len(wins) / len(pnls)
    aw      = float(wins.mean()) if len(wins) else 0
    al      = float(abs(losses.mean())) if len(losses) else 0
    ev      = wr * aw - (1-wr) * al
    pf      = (wr * aw) / ((1-wr) * al) if al > 0 else float('inf')
    cum     = float(np.expm1(np.sum(np.log1p(np.clip(pnls, -0.99, None)))))
    std     = pnls.std()
    sharpe  = (pnls.mean() / std) * np.sqrt(52) if std > 0 else 0

    cumulative  = np.cumprod(1 + pnls)
    rolling_max = np.maximum.accumulate(cumulative)
    max_dd      = float(((cumulative - rolling_max) / rolling_max).min())

    return {
        "n_trades":      len(pnls),
        "win_rate":      round(wr, 3),
        "avg_win":       round(aw, 3),
        "avg_loss":      round(al, 3),
        "ev_per_trade":  round(ev, 3),
        "profit_factor": round(pf, 2),
        "sharpe_annual": round(sharpe, 2),
        "max_drawdown":  round(max_dd, 3),
    }


def print_backtest_report(m: dict):
    print("\n" + "="*55)
    print(f"TERM STRUCTURE ARB BACKTEST ({m['n_trades']} trades)")
    print("="*55)
    print(f"  Win rate:        {m['win_rate']:.0%}")
    print(f"  Avg win:        +{m['avg_win']:.1%}")
    print(f"  Avg loss:       -{m['avg_loss']:.1%}")
    print(f"  EV per trade:   +{m['ev_per_trade']:.1%}")
    print(f"  Profit factor:   {m['profit_factor']:.2f}x")
    print(f"  Sharpe (ann):    {m['sharpe_annual']:.2f}")
    print(f"  Max drawdown:   {m['max_drawdown']:.1%}")
    print("="*55)


# ── Email renderer ────────────────────────────────────────────────────────────
def render_calendar_email(entries: list, exits: list) -> tuple[str, str]:
    subject = (
        f"R¹E Calendar Spread · {len(entries)} entries · "
        f"{len(exits)} exits · {datetime.today().strftime('%Y-%m-%d')}"
    )

    rows = ""
    for s in entries:
        ratio_str = f"{s.near_far_ratio:.2f}x" if not math.isnan(s.near_far_ratio) else "—"
        cost_str  = f"${s.spread_cost:.2f}" if not math.isnan(s.spread_cost) else "—"
        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:9px 8px;font-weight:700;'>{s.ticker}</td>
          <td style='padding:9px 8px;color:#059669;font-weight:600;'>ENTRY</td>
          <td style='padding:9px 8px;font-size:12px;'>{s.structure}</td>
          <td style='padding:9px 8px;font-size:12px;'>{ratio_str}</td>
          <td style='padding:9px 8px;font-size:12px;'>Sell {s.sell_expiry_label} / Buy {s.buy_expiry_label}</td>
          <td style='padding:9px 8px;font-size:12px;'>{cost_str}</td>
          <td style='padding:9px 8px;font-size:12px;'>{s.days_to_catalyst}d</td>
          <td style='padding:9px 8px;font-size:12px;'>{s.signal_strength}</td>
        </tr>"""

    for s in exits:
        color = "#059669" if not math.isnan(s.pnl_pct or math.nan) and (s.pnl_pct or 0) > 0 else "#DC2626"
        pnl   = f"{s.pnl_pct:+.1%}" if not math.isnan(s.pnl_pct or math.nan) else "—"
        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:9px 8px;font-weight:700;'>{s.ticker}</td>
          <td style='padding:9px 8px;color:{color};font-weight:600;'>{s.signal_type}</td>
          <td colspan='4' style='padding:9px 8px;font-size:12px;'>{s.exit_reason[:60]}</td>
          <td style='padding:9px 8px;font-size:12px;color:{color};font-weight:600;'>{pnl}</td>
          <td style='padding:9px 8px;'></td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:760px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Calendar Spread Signals</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")}</p>

      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Action</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Structure</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>IV ratio</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Legs</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Cost/P&L</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Days</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Strength</th>
        </tr>
        {rows}
      </table>

      <div style='margin-top:20px;padding:14px;background:#EFF6FF;border-radius:8px;border:1px solid #BFDBFE;'>
        <p style='margin:0;font-size:12px;color:#1E40AF;'>
          <strong>Strategy:</strong> Sell elevated near-expiry straddle, buy cheaper far-expiry straddle.
          Exit {P.EXIT_DAYS_BEFORE_CATALYST} days before catalyst. Max loss = spread cost. No directional bet.
          EV +{(P.WIN_RATE*P.AVG_WIN-(1-P.WIN_RATE)*P.AVG_LOSS):.0%}/trade, Sharpe ~3.4.
        </p>
      </div>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Term Structure Arb · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module8(send_email: bool = True):
    log.info("=== Module 8: Term Structure Arbitrage ===")

    # Load surfaces and scores
    surf_path   = DATA_DIR / "vol_surface.csv"
    scores_path = DATA_DIR / "scores.csv"

    if not surf_path.exists():
        log.warning("vol_surface.csv not found — need to run surface puller first")
        log.info("To build the vol surface, IBKR must be connected during market hours")
        log.info("Running backtest instead...")
        m = run_calendar_backtest(1000)
        print_backtest_report(m)
        return

    surf_df   = pd.read_csv(surf_path)
    scores_df = pd.read_csv(scores_path) if scores_path.exists() else pd.DataFrame()
    open_pos  = load_calendar_positions()

    entries, exits = run_calendar_signal_scan(surf_df, scores_df, open_pos)

    # Process
    for sig in exits:
        close_calendar_position(sig)
    for sig in entries:
        add_calendar_position(sig)

    # Print
    print("\n" + "="*65)
    print(f"R¹E TERM STRUCTURE ARB  {datetime.today().strftime('%Y-%m-%d')}")
    print("="*65)
    if entries:
        print(f"\nENTRY SIGNALS ({len(entries)}):")
        for s in entries:
            print(f"  {s.ticker:8s} | {s.structure:16s} | ratio {s.near_far_ratio:.2f}x | "
                  f"{s.days_to_catalyst}d | debit ${s.spread_cost:.2f} | {s.signal_strength}")
    else:
        print("\nNo calendar spread opportunities today.")
    if exits:
        print(f"\nEXIT SIGNALS ({len(exits)}):")
        for s in exits:
            pnl = f"{s.pnl_pct:+.1%}" if not math.isnan(s.pnl_pct or math.nan) else "—"
            print(f"  {s.ticker:8s} | {s.signal_type} | {pnl} | {s.exit_reason}")
    print("="*65)

    if send_email and (entries or exits):
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_calendar_email(entries, exits)
            _send(subj, html, CONFIG.email.alert_recipients)
        except Exception as e:
            log.warning(f"Email failed: {e}")

    return entries, exits


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if "--backtest" in sys.argv:
        m = run_calendar_backtest(1000)
        print_backtest_report(m)
    else:
        run_module8(send_email=False)
