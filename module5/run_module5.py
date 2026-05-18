"""
R1E Scanner — Module 5d: Vega Strategy Runner
Integrates with Module 4 email system to deliver signals.

Daily flow:
  1. Run signal scan on latest scores.csv
  2. Detect entries + exits
  3. Update position tracker
  4. Send signal email via Module 4
  5. Log to performance tracker

Usage:
  python run_scanner.py --module 5
  python run_scanner.py --module 5 --backtest
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from module5.vega_signal import run_vega_signal_scan, VegaSignal, P
from module5.position_tracker import (
    load_open_positions, add_position, close_position,
    compute_performance_metrics, print_performance_report
)

log = logging.getLogger("r1e.module5")
DATA_DIR = Path("data")


def run_module5(send_email: bool = True):
    """Full Module 5 pipeline."""
    log.info("=== Module 5: Vega Expansion Strategy ===")

    # Load scores from Module 3
    scores_path = DATA_DIR / "scores.csv"
    if not scores_path.exists():
        log.error("scores.csv not found — run Module 3 first")
        return

    scores_df    = pd.read_csv(scores_path)
    open_pos_df  = load_open_positions()

    log.info(f"Scores loaded: {len(scores_df)} names | Open positions: {len(open_pos_df)}")

    # Run signal scan
    entries, exits = run_vega_signal_scan(scores_df, open_pos_df)

    # Process exits first
    for exit_sig in exits:
        close_position(exit_sig)

    # Process entries
    for entry_sig in entries:
        # Don't re-enter a ticker already in open positions
        open_tickers = set(open_pos_df["ticker"].tolist()) if not open_pos_df.empty else set()
        if entry_sig.ticker in open_tickers:
            continue
        add_position(entry_sig)

    # Compute performance metrics
    metrics = compute_performance_metrics()

    # Print summary
    _print_signal_summary(entries, exits, open_pos_df)
    if metrics.get("n_trades", 0) >= 3:
        print_performance_report(metrics)

    # Send email if signals exist
    if send_email and (entries or exits):
        _send_vega_email(entries, exits, metrics)

    return entries, exits, metrics


def _print_signal_summary(entries, exits, open_positions):
    print("\n" + "="*65)
    print(f"R¹E VEGA EXPANSION SIGNALS  {datetime.today().strftime('%Y-%m-%d')}")
    print("="*65)

    if entries:
        print(f"\nENTRY SIGNALS ({len(entries)}):")
        for s in entries:
            print(f"  {s.ticker:8s} | IV rank {s.iv_rank_52w:.0f} | {s.days_to_catalyst}d to catalyst | "
                  f"straddle ${s.straddle_mid:.2f} | {s.signal_strength} | "
                  f"{s.recommended_position_pct:.1%} position | "
                  f"{s.contracts_per_100k} contracts/$100K")
    else:
        print("\nNo entry signals today.")

    if exits:
        print(f"\nEXIT SIGNALS ({len(exits)}):")
        for s in exits:
            pnl_str = f"{s.pnl_pct:+.1%}" if not math.isnan(s.pnl_pct) else "—"
            print(f"  {s.ticker:8s} | {s.signal_type} | P&L {pnl_str} | {s.exit_reason}")

    if not open_positions.empty:
        print(f"\nOPEN POSITIONS ({len(open_positions)}):")
        for _, row in open_positions.iterrows():
            print(f"  {row.get('ticker',''):8s} | entered {row.get('signal_date','')} | "
                  f"straddle ${float(row.get('straddle_mid',0) or 0):.2f} | "
                  f"{int(row.get('days_to_catalyst',0) or 0)}d to catalyst")
    print("="*65)


def _send_vega_email(entries, exits, metrics):
    """Send vega signal email via Module 4 dispatcher."""
    try:
        from module4.email_dispatcher import send_email
        from module4.config import CONFIG
        subject, html = _render_vega_email(entries, exits, metrics)
        send_email(subject, html, CONFIG.email.alert_recipients)
        log.info("Vega signal email sent")
    except Exception as e:
        log.warning(f"Vega email failed: {e}")


def _render_vega_email(entries, exits, metrics) -> tuple[str, str]:
    """Simple HTML email for vega signals."""
    entry_rows = ""
    for s in entries:
        entry_rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:10px 8px;font-weight:700;font-size:14px;'>{s.ticker}</td>
          <td style='padding:10px 8px;color:#059669;font-weight:600;'>ENTRY</td>
          <td style='padding:10px 8px;'>IV rank {s.iv_rank_52w:.0f}</td>
          <td style='padding:10px 8px;'>{s.days_to_catalyst}d</td>
          <td style='padding:10px 8px;'>${s.straddle_mid:.2f}</td>
          <td style='padding:10px 8px;'>{s.recommended_position_pct:.1%}</td>
          <td style='padding:10px 8px;'>{s.signal_strength}</td>
        </tr>"""

    for s in exits:
        color = "#059669" if not math.isnan(s.pnl_pct) and s.pnl_pct > 0 else "#DC2626"
        pnl_str = f"{s.pnl_pct:+.1%}" if not math.isnan(s.pnl_pct) else "—"
        entry_rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:10px 8px;font-weight:700;font-size:14px;'>{s.ticker}</td>
          <td style='padding:10px 8px;color:{color};font-weight:600;'>{s.signal_type}</td>
          <td style='padding:10px 8px;'>IV rank {s.iv_rank_52w:.0f if not math.isnan(s.iv_rank_52w) else "—"}</td>
          <td style='padding:10px 8px;'>{s.days_to_catalyst}d</td>
          <td style='padding:10px 8px;color:{color};font-weight:600;'>{pnl_str}</td>
          <td style='padding:10px 8px;'>—</td>
          <td style='padding:10px 8px;'>{s.exit_reason[:40]}</td>
        </tr>"""

    ev_str = f"+{metrics['ev_per_trade']:.1%}" if metrics.get('ev_per_trade') else "—"
    wr_str = f"{metrics['win_rate']:.0%}" if metrics.get('win_rate') else "—"

    subject = f"R¹E Vega · {len(entries)} entries · {len(exits)} exits · {datetime.today().strftime('%Y-%m-%d')}"
    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:640px;margin:0 auto;background:#fff;border-radius:12px;
                border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Vega Expansion</h2>
      <p style='margin:0 0 24px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")}</p>

      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;margin-bottom:24px;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Signal</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>IV rank</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Days</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Straddle/P&L</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Size</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Strength</th>
        </tr>
        {entry_rows}
      </table>

      <div style='background:#F8F7F4;border-radius:8px;padding:14px;font-size:12px;color:#6B6A64;'>
        <strong style='color:#1A1A18;'>Strategy stats</strong> —
        Trades: {metrics.get('n_trades','—')} |
        Win rate: {wr_str} |
        EV/trade: {ev_str} |
        Sharpe: {metrics.get('sharpe_annualised', metrics.get('sharpe','—'))}
      </div>

      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>
        R¹E Scanner · Vega Expansion Strategy · Not investment advice.
      </p>
    </div></body></html>"""

    return subject, html


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    if "--backtest" in sys.argv:
        from module5.backtester import run_synthetic_backtest, run_parameter_sensitivity, print_backtest_report
        print("Running backtest...")
        result = run_synthetic_backtest(2000)
        print_backtest_report(result)
        print("\nParameter sensitivity:")
        sens = run_parameter_sensitivity()
        print(sens.head(8).to_string(index=False))
    else:
        run_module5(send_email=False)
