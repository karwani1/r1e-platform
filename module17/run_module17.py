"""
R¹E Scanner — Module 17c: Trial Simulator Runner

Usage:
  python run_scanner.py --module 17                    # simulate full universe
  python run_scanner.py --module 17 --backtest         # validate on known cases
  python run_scanner.py --module 17 --ticker AVIR      # single ticker deep dive
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from module17.trial_simulator    import run_simulation, SimulationResult
from module17.auto_parametriser  import (
    run_simulations_for_universe, extract_simulation_params
)

log = logging.getLogger("r1e.module17")
DATA_DIR    = Path("data")
SIM_FILE    = DATA_DIR / "simulation_results.csv"


# ── Known case validator ──────────────────────────────────────────────────────
def validate_on_known_cases() -> None:
    """
    Validate simulation accuracy on four real trials with known outcomes.
    Tests that the simulator correctly distinguishes strong from weak signals.
    """
    print("\n" + "="*70)
    print("MODULE 17 — BAYESIAN TRIAL SIMULATOR VALIDATION")
    print("="*70)

    cases = [
        {
            "name":         "AVIR — bemnifosbuvir HCV (strong binary signal)",
            "ticker":       "AVIR",
            "endpoint_type":"BINARY",
            "phase3_n":     600,
            "observed_rr":  0.94,
            "phase2_n":     312,
            "threshold":    0.85,
            "prior_pos":    0.67,
            "expected_pos_min": 0.90,   # should be very high
            "expected_uncertainty": "LOW_UNCERTAINTY",
            "expected_signal": "STRONG_POSITIVE",
        },
        {
            "name":         "IMUX CALLIPER — vidofludimus MS (weak survival signal)",
            "ticker":       "IMUX",
            "endpoint_type":"SURVIVAL",
            "phase3_n":     600,
            "true_hr":      0.92,
            "hr_se":        0.12,
            "prior_pos":    0.55,
            "expected_pos_max": 0.40,   # should be low
            "expected_uncertainty": "HIGH_UNCERTAINTY",
            "expected_signal_group": ["NEUTRAL", "NEUTRAL_NEGATIVE", "NEGATIVE"],
        },
        {
            "name":         "NGNE — NGN-401 Rett syndrome (thin prior, moderate signal)",
            "ticker":       "NGNE",
            "endpoint_type":"BINARY",
            "phase3_n":     90,
            "observed_rr":  0.60,
            "phase2_n":     10,          # small Phase 2 — should give HIGH uncertainty
            "threshold":    0.50,
            "prior_pos":    0.58,
            "expected_uncertainty": "HIGH_UNCERTAINTY",
            "expected_signal_group": ["NEUTRAL", "NEUTRAL_POSITIVE", "POSITIVE"],
        },
        {
            "name":         "Replimune RP1 — melanoma (moderate signal, wide CI)",
            "ticker":       "REPL",
            "endpoint_type":"BINARY",
            "phase3_n":     450,
            "observed_rr":  0.33,
            "phase2_n":     140,
            "threshold":    0.20,
            "prior_pos":    0.48,
            "expected_pos_min": 0.50,   # above threshold, should be positive
            "expected_signal_group": ["POSITIVE", "STRONG_POSITIVE", "NEUTRAL_POSITIVE"],
        },
    ]

    all_passed = True
    for case in cases:
        params = {k: v for k, v in case.items()
                  if k not in ("name","expected_pos_min","expected_pos_max",
                               "expected_uncertainty","expected_signal",
                               "expected_signal_group")}
        result = run_simulation(seed=42, **params)

        checks = []
        if "expected_pos_min" in case:
            ok = result.pos_median >= case["expected_pos_min"]
            checks.append(("PoS ≥ {:.0%}".format(case["expected_pos_min"]), ok,
                           "{:.0%}".format(result.pos_median)))
        if "expected_pos_max" in case:
            ok = result.pos_median <= case["expected_pos_max"]
            checks.append(("PoS ≤ {:.0%}".format(case["expected_pos_max"]), ok,
                           "{:.0%}".format(result.pos_median)))
        if "expected_uncertainty" in case:
            ok = result.sensitivity_label == case["expected_uncertainty"]
            checks.append(("Uncertainty={}" .format(case["expected_uncertainty"]), ok,
                           result.sensitivity_label))
        if "expected_signal" in case:
            ok = result.simulation_signal == case["expected_signal"]
            checks.append(("Signal={}".format(case["expected_signal"]), ok,
                           result.simulation_signal))
        if "expected_signal_group" in case:
            ok = result.simulation_signal in case["expected_signal_group"]
            checks.append(("Signal in {}".format(case["expected_signal_group"]), ok,
                           result.simulation_signal))

        passed = all(ok for _, ok, _ in checks)
        all_passed = all_passed and passed
        status = "✓" if passed else "✗"

        print(f"\n{status} {case['name']}")
        print(f"  PoS median:    {result.pos_median:.0%} "
              f"[{result.pos_ci_lo:.0%}–{result.pos_ci_hi:.0%}]  "
              f"{result.sensitivity_label}")
        print(f"  Pessimistic:   {result.pos_pessimistic:.0%}")
        print(f"  Signal:        {result.simulation_signal}")
        print(f"  Prior update:  {result.pos_update_label} ({result.pos_update:+.0%})"
              if not math.isnan(result.pos_update) else f"  Prior update:  {result.pos_update_label}")
        if result.optimal_n_for_80pct:
            print(f"  Optimal n:     {result.optimal_n_for_80pct} (have {case.get('phase3_n',0)})")
        print(f"  Posterior:     {result.posterior_quality}")
        for check_name, ok, actual in checks:
            print(f"  {'✓' if ok else '✗'} {check_name} → got {actual}")
        print(f"  Rationale:     {result.signal_rationale[:90]}")

    print("\n" + "="*70)
    print("All cases validated." if all_passed else "Some cases failed.")
    print("="*70)


# ── Distribution visualiser (ASCII sparkline) ─────────────────────────────────
def render_pos_distribution(result: SimulationResult) -> str:
    """Render an ASCII representation of the PoS distribution."""
    pos   = result.pos_median
    lo    = result.pos_ci_lo
    hi    = result.pos_ci_hi
    pess  = result.pos_pessimistic
    opt   = result.pos_optimistic

    # Build a 20-char bar
    bar_width = 40
    bar = [" "] * bar_width
    def to_pos(v):
        return min(bar_width-1, max(0, int(v * bar_width)))

    lo_i   = to_pos(lo)
    hi_i   = to_pos(hi)
    med_i  = to_pos(pos)
    pess_i = to_pos(pess)

    for i in range(lo_i, hi_i+1):
        bar[i] = "─"
    if 0 <= med_i < bar_width:
        bar[med_i] = "█"
    if 0 <= pess_i < bar_width:
        bar[pess_i] = "▼"

    return (
        f"0%{''.join(bar)}100%\n"
        f"   Pessimistic ▼={pess:.0%}  "
        f"Median █={pos:.0%}  "
        f"90% CI [{lo:.0%}–{hi:.0%}]"
    )


# ── Email renderer ────────────────────────────────────────────────────────────
def render_simulation_email(results_df: pd.DataFrame) -> tuple[str, str]:
    strong   = results_df[results_df["simulation_signal"].isin(["STRONG_POSITIVE","POSITIVE"])]
    negative = results_df[results_df["simulation_signal"].isin(["NEGATIVE","NEUTRAL_NEGATIVE"])]

    subject = (
        f"R¹E Trial Simulator · {len(strong)} positive · "
        f"{len(negative)} bearish · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    signal_colors = {
        "STRONG_POSITIVE": "#059669", "POSITIVE": "#0284C7",
        "NEUTRAL_POSITIVE":"#6B7280", "NEUTRAL": "#9CA3AF",
        "NEUTRAL_NEGATIVE":"#D97706", "NEGATIVE": "#DC2626",
    }

    rows = ""
    for _, r in pd.concat([strong, negative]).head(15).iterrows():
        color = signal_colors.get(str(r.get("simulation_signal","")), "#9CA3AF")
        pos   = float(r.get("pos_median", math.nan) or math.nan)
        lo    = float(r.get("pos_ci_lo",  math.nan) or math.nan)
        hi    = float(r.get("pos_ci_hi",  math.nan) or math.nan)
        pess  = float(r.get("pos_pessimistic", math.nan) or math.nan)
        prior = float(r.get("prior_pos",  math.nan) or math.nan)
        update = float(r.get("pos_update", math.nan) or math.nan)
        update_str = f"{update:+.0%}" if not math.isnan(update) else "—"
        update_col = "#059669" if not math.isnan(update) and update > 0.05 else "#DC2626" if not math.isnan(update) and update < -0.05 else "#9CA3AF"
        uncertainty = str(r.get("sensitivity_label","")).replace("_UNCERTAINTY","")
        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:9px 8px;font-weight:700;font-size:13px;'>{r.get('ticker','')}</td>
          <td style='padding:9px 8px;color:{color};font-weight:600;font-size:12px;'>{r.get('simulation_signal','')}</td>
          <td style='padding:9px 8px;font-size:13px;font-weight:600;color:{color};'>{_nan_str(pos,'.0%')}</td>
          <td style='padding:9px 8px;font-size:12px;color:#6B6A64;'>[{_nan_str(lo,'.0%')}–{_nan_str(hi,'.0%')}]</td>
          <td style='padding:9px 8px;font-size:12px;'>{_nan_str(pess,'.0%')}</td>
          <td style='padding:9px 8px;font-size:12px;'>{_nan_str(prior,'.0%')}</td>
          <td style='padding:9px 8px;font-size:12px;color:{update_col};font-weight:600;'>{update_str}</td>
          <td style='padding:9px 8px;font-size:11px;color:#6B6A64;'>{uncertainty}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:820px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Bayesian Trial Simulator</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")} · Monte Carlo · 10,000 simulations per trial</p>

      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Signal</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>PoS median</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>90% CI</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Pessimistic</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Prior PoS</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Update</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Uncertainty</th>
        </tr>
        {rows or "<tr><td colspan='8' style='padding:12px;color:#9CA3AF;text-align:center;'>No simulation results yet</td></tr>"}
      </table>

      <div style='margin-top:20px;padding:14px;background:#F0FDF4;border-radius:8px;border:1px solid #BBF7D0;'>
        <p style='margin:0;font-size:12px;color:#166534;'>
          <strong>Method:</strong> Bayesian posterior on true effect size (from Phase 2 data) →
          Monte Carlo Phase 3 trial simulation (10,000 draws) →
          PoS distribution with 90% credible interval.
          The CI width measures conviction: narrow = high confidence, wide = uncertain regardless of median.
          Pessimistic = if true effect is 20% weaker than Phase 2 showed.
        </p>
      </div>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Bayesian Trial Simulator · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


def _nan_str(v, fmt=".0%", default="—"):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return default
    try: return format(v, fmt)
    except: return str(v)


# ── Single ticker deep dive ───────────────────────────────────────────────────
def simulate_single_ticker(ticker: str) -> None:
    """Full simulation output for one ticker."""
    scores_path   = DATA_DIR / "scores.csv"
    forensics_path = DATA_DIR / "trial_forensics.csv"
    lit_path      = DATA_DIR / "literature_scores.csv"

    scores_df   = pd.read_csv(scores_path) if scores_path.exists() else pd.DataFrame()
    forensics_df = pd.read_csv(forensics_path) if forensics_path.exists() else pd.DataFrame()
    lit_df      = pd.read_csv(lit_path) if lit_path.exists() else pd.DataFrame()

    scores_row   = {}
    forensics_row = {}
    lit_row      = {}

    if not scores_df.empty:
        m = scores_df[scores_df["ticker"] == ticker]
        if not m.empty: scores_row = m.iloc[0].to_dict()
    if not forensics_df.empty and "ticker" in forensics_df.columns:
        m = forensics_df[forensics_df["ticker"] == ticker]
        if not m.empty: forensics_row = m.iloc[0].to_dict()
    if not lit_df.empty and "ticker" in lit_df.columns:
        m = lit_df[lit_df["ticker"] == ticker]
        if not m.empty: lit_row = m.iloc[0].to_dict()

    params = extract_simulation_params(ticker, scores_row, forensics_row, lit_row)
    result = run_simulation(seed=42, **params)

    print(f"\n{'='*65}")
    print(f"R¹E TRIAL SIMULATOR — {ticker}")
    print(f"{'='*65}")
    print(f"  Endpoint:        {result.endpoint_type} | n={result.phase3_n}")
    print(f"  PoS median:      {result.pos_median:.0%} [{result.pos_ci_lo:.0%}–{result.pos_ci_hi:.0%}]")
    print(f"  Uncertainty:     {result.sensitivity_label}")
    print(f"  Pessimistic:     {result.pos_pessimistic:.0%}")
    print(f"  Optimistic:      {result.pos_optimistic:.0%}")
    print(f"  Signal:          {result.simulation_signal}")
    print(f"  Prior update:    {result.pos_update_label} ({result.pos_update:+.0%})"
          if not math.isnan(result.pos_update or math.nan) else f"  Prior update: {result.pos_update_label}")
    print(f"  Posterior qual.: {result.posterior_quality}")
    print(f"  Scenario tree:")
    print(f"    Clear success:  {result.p_clear_success:.0%}")
    print(f"    Borderline:     {result.p_borderline:.0%}")
    print(f"    Likely failure: {result.p_likely_failure:.0%}")
    if result.optimal_n_for_80pct:
        flag = " ⚠ UNDERPOWERED" if result.optimal_n_for_80pct > result.phase3_n else " ✓"
        print(f"  Optimal n:       {result.optimal_n_for_80pct}{flag}")
    print()
    print(render_pos_distribution(result))
    print()
    print(f"  Rationale: {result.signal_rationale}")
    print(f"{'='*65}")


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module17(
    ticker:     str  = None,
    send_email: bool = True,
    n_sim:      int  = 10_000,
) -> pd.DataFrame:
    log.info("=== Module 17: Bayesian Trial Simulator ===")

    if ticker:
        simulate_single_ticker(ticker)
        return pd.DataFrame()

    results_df = run_simulations_for_universe(n_sim=n_sim)

    if results_df.empty:
        log.warning("No simulation results — run Modules 3, 11, 13 first")
        return pd.DataFrame()

    results_df.to_csv(SIM_FILE, index=False)

    # Print summary
    print(f"\n{'='*65}")
    print(f"R¹E TRIAL SIMULATOR  {datetime.today().strftime('%Y-%m-%d')}")
    print(f"{'='*65}")
    for sig in ["STRONG_POSITIVE","POSITIVE","NEUTRAL_POSITIVE","NEUTRAL","NEUTRAL_NEGATIVE","NEGATIVE"]:
        n = (results_df["simulation_signal"] == sig).sum()
        if n: print(f"  {sig:22s}  {n}")

    top = results_df[results_df["simulation_signal"].isin(["STRONG_POSITIVE","POSITIVE"])].head(10)
    if not top.empty:
        print("\nTOP SIGNALS:")
        for _, r in top.iterrows():
            pos = float(r.get("pos_median", math.nan) or math.nan)
            lo  = float(r.get("pos_ci_lo",  math.nan) or math.nan)
            hi  = float(r.get("pos_ci_hi",  math.nan) or math.nan)
            unc = str(r.get("sensitivity_label","")).replace("_UNCERTAINTY","")
            print(f"  {str(r['ticker']):8s} | {_nan_str(pos,'.0%')} [{_nan_str(lo,'.0%')}–{_nan_str(hi,'.0%')}] | {unc:8s} | {r['simulation_signal']}")
    print(f"{'='*65}")

    if send_email:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_simulation_email(results_df)
            _send(subj, html, CONFIG.email.digest_recipients)
            log.info("Simulation email sent")
        except Exception as e:
            log.warning(f"Email failed: {e}")

    return results_df


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
                        datefmt="%H:%M:%S")
    if "--backtest" in sys.argv:
        validate_on_known_cases()
    elif "--ticker" in sys.argv:
        idx = sys.argv.index("--ticker")
        run_module17(ticker=sys.argv[idx+1] if idx+1 < len(sys.argv) else None, send_email=False)
    else:
        run_module17(send_email=False)
