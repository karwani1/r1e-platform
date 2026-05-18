"""
R1E Scanner — Module 7d: Calibration Runner

Full pipeline:
  1. Load outcomes.csv
  2. Compute Brier score and calibration metrics
  3. Run weight recalibration
  4. Save updated weights/rates (auto-loaded by M2 + M3 on next run)
  5. Send weekly calibration report email

Schedule: runs weekly (Sunday 08:00) via Module 4 scheduler.
Also runs immediately when a new outcome is logged.

Usage:
  python run_scanner.py --module 7              # run calibration
  python run_scanner.py --module 7 --backtest   # simulate calibration on synthetic data
  python run_scanner.py --module 7 --log        # interactive outcome logging
"""

import logging
import math
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from module7.outcome_logger import (
    log_outcome, load_outcomes, get_outcome_summary,
    log_known_outcomes, OUTCOME_TYPES
)
from module7.brier_engine import compute_all_metrics, print_calibration_report
from module7.weight_recalibrator import (
    run_recalibration, print_recalibration_report,
    load_calibrated_weights, load_calibrated_pos_rates
)

log = logging.getLogger("r1e.module7")
DATA_DIR = Path("data")


def run_module7(send_email: bool = True) -> dict:
    """Full Module 7 calibration pipeline."""
    log.info("=== Module 7: PoS Calibration Loop ===")

    outcomes_df = load_outcomes()
    summary     = get_outcome_summary()

    log.info(f"Outcomes loaded: {summary.get('total', 0)} events")

    # Compute calibration metrics
    metrics = compute_all_metrics(outcomes_df)
    print_calibration_report(metrics)

    # Run recalibration if enough data
    recal_result = None
    if not outcomes_df.empty and len(outcomes_df) >= 10:
        recal_result = run_recalibration(outcomes_df)
        if recal_result:
            print_recalibration_report(recal_result)

    # Send email
    if send_email:
        try:
            _send_calibration_email(metrics, recal_result, summary)
        except Exception as e:
            log.warning(f"Calibration email failed: {e}")

    return {
        "metrics":      metrics,
        "recalibration": recal_result,
        "summary":      summary,
    }


def run_calibration_backtest(n_events: int = 100, seed: int = 42) -> None:
    """
    Simulate the calibration loop on synthetic data to show what
    the system looks like after N events.
    """
    print(f"\nSimulating calibration loop on {n_events} synthetic events...")
    rng = np.random.default_rng(seed)

    # Simulate R1E predictions and outcomes
    # R1E: slightly better calibrated than base rate
    r1e_preds  = rng.uniform(0.25, 0.85, n_events)
    # Market: noisier, anchored to base rate
    mkt_preds  = np.clip(rng.normal(0.55, 0.12, n_events), 0.1, 0.9)
    # Outcomes: mostly driven by R1E prediction (R1E has edge)
    true_probs = r1e_preds * 0.7 + 0.55 * 0.3
    outcomes   = (rng.uniform(0,1,n_events) < true_probs).astype(float)

    # Build synthetic outcomes DataFrame
    phases = rng.choice(
        ["PHASE3", "PHASE2", "PHASE3", "PHASE3"],
        n_events
    )
    clinical_scores = rng.uniform(4, 9, n_events)
    options_scores  = rng.uniform(3, 9, n_events)
    ma_scores       = rng.uniform(3, 8, n_events)
    capital_scores  = rng.uniform(5, 9, n_events)
    composites      = (
        clinical_scores * 0.35 + options_scores * 0.25 +
        ma_scores * 0.25 + capital_scores * 0.15
    )

    df = pd.DataFrame({
        "ticker":             [f"SYN{i:03d}" for i in range(n_events)],
        "outcome_date":       pd.date_range("2024-01-01", periods=n_events, freq="W").strftime("%Y-%m-%d"),
        "outcome_type":       rng.choice(["CLINICAL_SUCCESS","CLINICAL_FAILURE"], n_events,
                                          p=[0.58, 0.42]),
        "binary_outcome":     outcomes,
        "r1e_pos_estimate":   r1e_preds,
        "implied_pos_no_ma":  mkt_preds,
        "r1e_composite":      composites,
        "clinical_score":     clinical_scores,
        "options_score":      options_scores,
        "ma_score":           ma_scores,
        "capital_score":      capital_scores,
        "phase":              phases,
    })

    metrics = compute_all_metrics(df)
    print_calibration_report(metrics)

    recal = run_recalibration(df)
    if recal:
        print_recalibration_report(recal)

    # Show progression: metrics at 25, 50, 75, 100 events
    print("\nPROGRESSION — BSS as dataset grows:")
    for n in [10, 25, 50, 75, 100]:
        if n > n_events:
            break
        subset = df.iloc[:n]
        m      = compute_all_metrics(subset)
        bss    = m.bss_r1e
        bar    = "█" * max(0, int(bss * 50)) if not math.isnan(bss) else ""
        status = ("★ Institutional" if bss > 0.20 else
                  "✓ Meaningful" if bss > 0.10 else
                  "○ Building" if bss > 0 else "✗ Below base")
        print(f"  n={n:3d}: BSS {bss:+.4f}  {bar}  {status}")


def _send_calibration_email(metrics, recal_result, summary):
    """Send weekly calibration report email."""
    from module4.email_dispatcher import send_email
    from module4.config import CONFIG

    bss = metrics.bss_r1e
    bss_str = f"{bss:+.4f}" if not math.isnan(bss) else "—"

    subject = (
        f"R¹E Calibration · BSS {bss_str} · "
        f"{summary.get('total',0)} events · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    weight_rows = ""
    if recal_result:
        for dim in ["clinical", "options", "ma", "capital"]:
            old = recal_result.old_weights.get(dim, 0)
            new = recal_result.new_weights.get(dim, 0)
            delta = recal_result.weight_changes.get(dim, 0)
            color = "#059669" if delta > 0.01 else "#DC2626" if delta < -0.01 else "#6B7280"
            weight_rows += f"""
            <tr>
              <td style='padding:8px;font-size:13px;font-weight:500;'>{dim.capitalize()}</td>
              <td style='padding:8px;font-size:13px;text-align:right;'>{old:.1%}</td>
              <td style='padding:8px;font-size:13px;text-align:right;'>{new:.1%}</td>
              <td style='padding:8px;font-size:13px;text-align:right;color:{color};font-weight:600;'>{delta:+.1%}</td>
            </tr>"""

    rel_rows = ""
    for b in metrics.reliability_bins[:8]:
        err = b["calibration_error"]
        color = "#DC2626" if abs(err) > 0.10 else "#059669"
        rel_rows += f"""
        <tr>
          <td style='padding:6px;font-size:12px;'>{b['predicted_range']}</td>
          <td style='padding:6px;font-size:12px;text-align:right;'>{b['n']}</td>
          <td style='padding:6px;font-size:12px;text-align:right;'>{b['mean_actual']:.0%}</td>
          <td style='padding:6px;font-size:12px;text-align:right;color:{color};'>{err:+.0%}</td>
        </tr>"""

    bss_color = "#059669" if not math.isnan(bss) and bss > 0.10 else \
                "#D97706" if not math.isnan(bss) and bss > 0 else "#DC2626"

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:640px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Calibration Report</h2>
      <p style='margin:0 0 24px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")}</p>

      <div style='background:#F8F7F4;border-radius:10px;padding:20px;margin-bottom:24px;'>
        <table width='100%'><tr>
          <td style='text-align:center;'>
            <div style='font-size:36px;font-weight:700;color:{bss_color};'>{bss_str}</div>
            <div style='font-size:12px;color:#6B6A64;margin-top:4px;'>Brier Skill Score</div>
          </td>
          <td style='text-align:center;'>
            <div style='font-size:36px;font-weight:700;color:#1A1A18;'>{summary.get("total",0)}</div>
            <div style='font-size:12px;color:#6B6A64;margin-top:4px;'>Events logged</div>
          </td>
          <td style='text-align:center;'>
            <div style='font-size:24px;font-weight:700;color:#1A1A18;'>{metrics.base_rate:.0%}</div>
            <div style='font-size:12px;color:#6B6A64;margin-top:4px;'>Actual success rate</div>
          </td>
        </tr></table>
      </div>

      <p style='margin:0 0 8px;font-size:13px;color:#1A1A18;font-weight:500;'>{metrics.status_message}</p>
      <p style='margin:0 0 24px;font-size:12px;color:#6B6A64;'>
        R¹E Brier: {metrics.brier_score_r1e:.4f if not math.isnan(metrics.brier_score_r1e) else "—"} |
        Market Brier: {metrics.brier_score_market:.4f if not math.isnan(metrics.brier_score_market) else "—"} |
        Base rate: {metrics.brier_score_base:.4f if not math.isnan(metrics.brier_score_base) else "—"}
      </p>

      {'<h3 style="font-size:13px;font-weight:600;margin:0 0 12px;">Weight recalibration</h3><table width="100%" style="border-collapse:collapse;margin-bottom:24px;"><tr style="background:#F8F7F4;"><th style="padding:8px;text-align:left;font-size:11px;color:#6B6A64;">Dimension</th><th style="padding:8px;text-align:right;font-size:11px;color:#6B6A64;">Old</th><th style="padding:8px;text-align:right;font-size:11px;color:#6B6A64;">New</th><th style="padding:8px;text-align:right;font-size:11px;color:#6B6A64;">Δ</th></tr>' + weight_rows + '</table>' if weight_rows else ''}

      {'<h3 style="font-size:13px;font-weight:600;margin:0 0 12px;">Reliability (predicted vs actual)</h3><table width="100%" style="border-collapse:collapse;margin-bottom:24px;"><tr style="background:#F8F7F4;"><th style="padding:6px;text-align:left;font-size:11px;color:#6B6A64;">Predicted</th><th style="padding:6px;text-align:right;font-size:11px;color:#6B6A64;">N</th><th style="padding:6px;text-align:right;font-size:11px;color:#6B6A64;">Actual</th><th style="padding:6px;text-align:right;font-size:11px;color:#6B6A64;">Error</th></tr>' + rel_rows + '</table>' if rel_rows else ''}

      <p style='margin:0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Calibration Report · Not investment advice.</p>
    </div></body></html>"""

    send_email(subject, html, CONFIG.email.digest_recipients)
    log.info("Calibration report email sent")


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
        run_calibration_backtest(n_events=100)

    elif "--log" in sys.argv:
        # Interactive outcome logging
        print("R¹E Outcome Logger")
        print("Available outcome types:", list(OUTCOME_TYPES.keys()))
        ticker       = input("Ticker: ").strip().upper()
        outcome_type = input("Outcome type: ").strip().upper()
        outcome_date = input("Date (YYYY-MM-DD): ").strip()
        source_url   = input("Source URL (optional): ").strip()
        notes        = input("Notes (optional): ").strip()

        record = log_outcome(ticker, outcome_type, outcome_date, source_url, notes)
        print(f"\nLogged: {record.ticker} | {record.outcome_type} | "
              f"predicted {record.r1e_pos_estimate:.0%} | "
              f"error {record.pos_error:+.3f}" if not math.isnan(record.pos_error or math.nan)
              else f"\nLogged: {record.ticker} | {record.outcome_type}")

        # Re-run calibration
        run_module7(send_email=False)

    else:
        run_module7(send_email=False)
