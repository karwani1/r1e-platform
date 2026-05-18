"""
R1E Scanner — Module 5b: Vega Position Tracker
Persists open positions, logs all trades, tracks live P&L,
and computes rolling strategy performance metrics.

Files maintained:
  data/vega_positions.csv   — open positions (entries not yet exited)
  data/vega_trades.csv      — closed trade log (full history)
  data/vega_performance.csv — rolling metrics: win rate, EV, Sharpe, Brier
"""

import math
import logging
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd
import numpy as np

from module5.vega_signal import VegaSignal, P

log = logging.getLogger("r1e.strategy.tracker")

DATA_DIR = Path("data")
POSITIONS_FILE   = DATA_DIR / "vega_positions.csv"
TRADES_FILE      = DATA_DIR / "vega_trades.csv"
PERFORMANCE_FILE = DATA_DIR / "vega_performance.csv"


# ── Position management ───────────────────────────────────────────────────────
def load_open_positions() -> pd.DataFrame:
    if POSITIONS_FILE.exists():
        return pd.read_csv(POSITIONS_FILE)
    return pd.DataFrame()


def load_trade_log() -> pd.DataFrame:
    if TRADES_FILE.exists():
        return pd.read_csv(TRADES_FILE)
    return pd.DataFrame()


def add_position(signal: VegaSignal):
    """Record a new entry signal as an open position."""
    df = load_open_positions()
    new_row = pd.DataFrame([asdict(signal)])
    df = pd.concat([df, new_row], ignore_index=True)
    df.to_csv(POSITIONS_FILE, index=False)
    log.info(f"Position opened: {signal.ticker} | straddle ${signal.straddle_mid:.2f}")


def close_position(exit_signal: VegaSignal):
    """
    Move a position from open to closed trade log.
    Matches on ticker — assumes one position per ticker at a time.
    """
    positions = load_open_positions()
    if positions.empty:
        return

    # Find the matching entry
    entry_rows = positions[positions["ticker"] == exit_signal.ticker]
    if entry_rows.empty:
        log.warning(f"close_position: no open position found for {exit_signal.ticker}")
        return

    entry = entry_rows.iloc[0]

    # Build closed trade record
    entry_straddle = float(entry.get("straddle_mid", math.nan) or math.nan)
    exit_straddle  = exit_signal.exit_straddle_mid
    pnl_pct = (exit_straddle - entry_straddle) / entry_straddle if not math.isnan(entry_straddle) and entry_straddle > 0 else math.nan

    trade = {
        "ticker":            exit_signal.ticker,
        "entry_date":        entry.get("signal_date", ""),
        "exit_date":         exit_signal.signal_date,
        "exit_type":         exit_signal.signal_type,
        "exit_reason":       exit_signal.exit_reason,
        "entry_straddle":    entry_straddle,
        "exit_straddle":     exit_straddle,
        "pnl_pct":           round(pnl_pct, 4) if not math.isnan(pnl_pct) else math.nan,
        "iv_rank_entry":     float(entry.get("iv_rank_at_entry", math.nan) or math.nan),
        "iv_rank_exit":      exit_signal.iv_rank_52w,
        "days_to_catalyst":  exit_signal.days_to_catalyst,
        "r1e_composite":     float(entry.get("r1e_composite", math.nan) or math.nan),
        "phase":             entry.get("phase", ""),
        "conditions":        entry.get("conditions", ""),
        "signal_strength":   entry.get("signal_strength", ""),
        "position_pct":      float(entry.get("recommended_position_pct", 0) or 0),
        "win":               1 if not math.isnan(pnl_pct) and pnl_pct > 0 else 0,
    }

    # Append to trade log
    trades_df = load_trade_log()
    trades_df = pd.concat([trades_df, pd.DataFrame([trade])], ignore_index=True)
    trades_df.to_csv(TRADES_FILE, index=False)

    # Remove from open positions
    positions = positions[positions["ticker"] != exit_signal.ticker]
    positions.to_csv(POSITIONS_FILE, index=False)

    result = "WIN" if trade["win"] else "LOSS"
    log.info(f"Position closed: {exit_signal.ticker} | {result} | P&L {pnl_pct:+.1%}")


# ── Performance metrics ───────────────────────────────────────────────────────
def compute_performance_metrics(trades_df: pd.DataFrame = None) -> dict:
    """
    Compute rolling strategy performance metrics from closed trades.
    Returns dict of metrics — also saves to vega_performance.csv.
    """
    if trades_df is None:
        trades_df = load_trade_log()

    if trades_df.empty or len(trades_df) < 3:
        return {"status": "insufficient_data", "trades": len(trades_df) if trades_df is not None else 0}

    pnls = trades_df["pnl_pct"].dropna().values

    # Core metrics
    n_trades    = len(pnls)
    win_rate    = (pnls > 0).mean()
    avg_win     = pnls[pnls > 0].mean() if (pnls > 0).any() else 0
    avg_loss    = abs(pnls[pnls < 0].mean()) if (pnls < 0).any() else 0
    ev_per_trade = win_rate * avg_win - (1 - win_rate) * avg_loss
    profit_factor = (win_rate * avg_win) / ((1 - win_rate) * avg_loss) if avg_loss > 0 else float('inf')

    # Cumulative returns
    cum_return  = (1 + pd.Series(pnls)).prod() - 1
    avg_return  = pnls.mean()

    # Risk metrics
    std_dev     = pnls.std()
    sharpe      = avg_return / std_dev * np.sqrt(52) if std_dev > 0 else 0  # annualised weekly
    max_dd      = _max_drawdown(pnls)

    # By signal strength
    strength_perf = {}
    if "signal_strength" in trades_df.columns:
        for s in ["STRONG", "MODERATE", "WEAK"]:
            subset = trades_df[trades_df["signal_strength"] == s]["pnl_pct"].dropna()
            if len(subset) > 0:
                strength_perf[s] = {
                    "n": len(subset),
                    "win_rate": (subset > 0).mean(),
                    "avg_return": subset.mean(),
                }

    # By IV rank at entry (validates the core thesis)
    iv_buckets = {}
    if "iv_rank_entry" in trades_df.columns:
        for label, lo, hi in [("<10", 0, 10), ("10-20", 10, 20), ("20-25", 20, 25)]:
            subset = trades_df[
                (trades_df["iv_rank_entry"] >= lo) &
                (trades_df["iv_rank_entry"] < hi)
            ]["pnl_pct"].dropna()
            if len(subset) > 0:
                iv_buckets[label] = {"n": len(subset), "avg_return": subset.mean(), "win_rate": (subset > 0).mean()}

    # Exit type breakdown
    exit_perf = {}
    if "exit_type" in trades_df.columns:
        for et in trades_df["exit_type"].unique():
            subset = trades_df[trades_df["exit_type"] == et]["pnl_pct"].dropna()
            exit_perf[et] = {"n": len(subset), "avg_return": subset.mean()}

    metrics = {
        "as_of":           datetime.today().strftime("%Y-%m-%d"),
        "n_trades":        n_trades,
        "win_rate":        round(win_rate, 4),
        "avg_win":         round(avg_win, 4),
        "avg_loss":        round(avg_loss, 4),
        "ev_per_trade":    round(ev_per_trade, 4),
        "profit_factor":   round(profit_factor, 2),
        "cum_return":      round(cum_return, 4),
        "avg_return":      round(avg_return, 4),
        "std_dev":         round(std_dev, 4),
        "sharpe_annualised": round(sharpe, 2),
        "max_drawdown":    round(max_dd, 4),
        "by_strength":     strength_perf,
        "by_iv_rank":      iv_buckets,
        "by_exit_type":    exit_perf,
        # vs theoretical
        "ev_vs_theoretical": round(ev_per_trade - 0.17, 4),
        "win_rate_vs_theoretical": round(win_rate - P.WIN_RATE, 4),
    }

    # Save flat version
    flat = {k: v for k, v in metrics.items() if not isinstance(v, dict)}
    pd.DataFrame([flat]).to_csv(PERFORMANCE_FILE, index=False)

    return metrics


def _max_drawdown(returns: np.ndarray) -> float:
    """Compute max drawdown from a series of trade returns."""
    cumulative = np.cumprod(1 + returns)
    rolling_max = np.maximum.accumulate(cumulative)
    drawdowns = (cumulative - rolling_max) / rolling_max
    return float(drawdowns.min()) if len(drawdowns) > 0 else 0.0


def print_performance_report(metrics: dict):
    """Pretty-print the performance report."""
    print("\n" + "="*60)
    print(f"R¹E VEGA EXPANSION STRATEGY — PERFORMANCE REPORT")
    print(f"As of: {metrics.get('as_of', '')}  |  Trades: {metrics.get('n_trades', 0)}")
    print("="*60)

    if metrics.get("status") == "insufficient_data":
        print("Insufficient trade history — need at least 3 closed trades.")
        return

    print(f"\nCore Metrics:")
    print(f"  Win rate:         {metrics['win_rate']:.0%}  (theoretical: {P.WIN_RATE:.0%})")
    print(f"  Avg win:         +{metrics['avg_win']:.1%}  (theoretical: +{P.AVG_WIN:.0%})")
    print(f"  Avg loss:        -{metrics['avg_loss']:.1%}  (theoretical: -{P.AVG_LOSS:.0%})")
    print(f"  EV per trade:    +{metrics['ev_per_trade']:.1%}  (theoretical: +17%)")
    print(f"  Profit factor:    {metrics['profit_factor']:.2f}x")
    print(f"  Sharpe (ann):     {metrics['sharpe_annualised']:.2f}")
    print(f"  Max drawdown:    {metrics['max_drawdown']:.1%}")
    print(f"  Cum return:      {metrics['cum_return']:+.1%}")

    if metrics.get("by_strength"):
        print(f"\nBy Signal Strength:")
        for s, d in metrics["by_strength"].items():
            print(f"  {s:10s}: n={d['n']}  win={d['win_rate']:.0%}  avg={d['avg_return']:+.1%}")

    if metrics.get("by_iv_rank"):
        print(f"\nBy IV Rank at Entry (validates core thesis):")
        for bucket, d in metrics["by_iv_rank"].items():
            print(f"  IV rank {bucket:6s}: n={d['n']}  win={d['win_rate']:.0%}  avg={d['avg_return']:+.1%}")

    if metrics.get("by_exit_type"):
        print(f"\nBy Exit Type:")
        for et, d in metrics["by_exit_type"].items():
            print(f"  {et:20s}: n={d['n']}  avg={d['avg_return']:+.1%}")

    print("="*60)
