"""
R1E Scanner — Module 11e: Forensics Runner

Runs the full clinical trial amendment forensics pipeline:
  1. Fetch CT.gov protocol history for all universe trials
  2. Detect amendments and classify severity
  3. Reconstruct statistical power
  4. Adjust PoS estimates via Bayesian update
  5. Feed adjusted scores back into Module 3 composite
  6. Surface trials with major red flags as AVOID signals

Usage:
  python run_scanner.py --module 11            # full pipeline
  python run_scanner.py --module 11 --backtest # validate on IMUX/Replimune
  python run_scanner.py --module 11 --quick    # re-score without re-fetching
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd
import numpy as np

from module11.ct_history_fetcher import ProtocolSnapshot, parse_protocol_snapshot
from module11.amendment_detector import diff_protocol_versions, compute_forensic_score, AmendmentFlag
from module11.biostat_forensics  import reconstruct_power, cochran_q_test, bayesian_pos_adjustment
from module11.forensics_engine   import (
    run_forensics_for_trial, run_forensics_for_universe,
    TrialForensicsReport, FORENSICS_FILE
)

log = logging.getLogger("r1e.module11")
DATA_DIR = Path("data")


# ── Known case validation ─────────────────────────────────────────────────────
def validate_on_known_cases() -> None:
    """
    Validate on the four real cases we worked on manually.
    Uses synthetic amendment data matching the real protocol changes.
    """
    print("\n" + "="*70)
    print("MODULE 11 FORENSICS — KNOWN CASE VALIDATION")
    print("="*70)

    cases = [
        {
            "name":   "IMUX CALLIPER (progressive MS)",
            "nct_id": "NCT04121546",
            "ticker": "IMUX",
            "prior_pos": 0.55,
            "amendments": [
                # OS demoted, PFS promoted as primary
                {
                    "type": "ENDPOINT_DEMOTION", "severity": "CRITICAL",
                    "description": "Primary endpoint OS demoted to secondary; progression-free survival promoted",
                    "penalty": -4.0,
                },
                # Enrollment reduced from 800 → 600
                {
                    "type": "ENROLLMENT_REDUCTION", "severity": "HIGH",
                    "description": "Enrollment target reduced: 800 → 600 (-25%)",
                    "penalty": -2.0,
                },
                # Date slip of 9 months
                {
                    "type": "COMPLETION_DATE_SLIP", "severity": "MODERATE",
                    "description": "Primary completion pushed: 2023-06 → 2024-03 (+270d)",
                    "penalty": -1.0,
                },
            ],
            "enrollment": 600,
            "endpoint_type": "SURVIVAL",
            "effect_size": 0.75,
            "expected_tier": "SEVERELY_COMPROMISED",
            "expected_score_range": (0, 4),
        },
        {
            "name":   "IMUX ENSURE (relapsing MS)",
            "nct_id": "NCT04035434",
            "ticker": "IMUX",
            "prior_pos": 0.62,
            "amendments": [
                # Enrollment reduced from 800 → 600
                {
                    "type": "ENROLLMENT_REDUCTION", "severity": "HIGH",
                    "description": "Enrollment target reduced: 800 → 600 (-25%)",
                    "penalty": -2.0,
                },
                # Date slip
                {
                    "type": "COMPLETION_DATE_SLIP", "severity": "MODERATE",
                    "description": "Primary completion pushed: 2023-09 → 2024-06 (+270d)",
                    "penalty": -1.0,
                },
            ],
            "enrollment": 600,
            "endpoint_type": "BINARY",
            "effect_size": 0.40,
            "expected_tier": "MINOR_CONCERNS",
            "expected_score_range": (5, 8),
        },
        {
            "name":   "Replimune RP1 IGNYTE (melanoma)",
            "nct_id": "NCT03767348",
            "ticker": "REPL",
            "prior_pos": 0.48,
            "amendments": [
                # Contribution of components analysis added post-hoc
                {
                    "type": "NEW_PRIMARY_ENDPOINT", "severity": "HIGH",
                    "description": "Post-hoc 'contribution of components' analysis added (FDA CRL concern)",
                    "penalty": -2.0,
                },
                # Date slip
                {
                    "type": "COMPLETION_DATE_SLIP", "severity": "MODERATE",
                    "description": "Study completion date pushed: 2022-12 → 2023-09 (+270d)",
                    "penalty": -1.0,
                },
            ],
            "enrollment": 450,
            "endpoint_type": "BINARY",
            "effect_size": 0.35,
            "expected_tier": "MINOR_CONCERNS",
            "expected_score_range": (5, 8),
        },
        {
            "name":   "Arcturus ARCT-810 (OTC deficiency)",
            "nct_id": "NCT04442347",
            "ticker": "ARCT",
            "prior_pos": 0.58,
            "amendments": [
                # High-dose arm removed
                {
                    "type": "ARM_REMOVAL", "severity": "HIGH",
                    "description": "High-dose treatment arm removed mid-trial (safety signal)",
                    "penalty": -2.0,
                },
                # Enrollment reduced
                {
                    "type": "ENROLLMENT_REDUCTION", "severity": "MODERATE",
                    "description": "Enrollment target reduced: 120 → 90 (-25%)",
                    "penalty": -1.0,
                },
            ],
            "enrollment": 90,
            "endpoint_type": "BINARY",
            "effect_size": 0.40,
            "expected_tier": "SIGNIFICANT_CONCERNS",
            "expected_score_range": (4, 7),
        },
    ]

    all_passed = True

    for case in cases:
        # Build synthetic flags
        flags = [
            AmendmentFlag(
                amendment_type=a["type"],
                severity=a["severity"],
                penalty=a["penalty"],
                version_from=1,
                version_to=2,
                date_from="2022-01-01",
                date_to="2023-06-01",
                description=a["description"],
            )
            for a in case["amendments"]
        ]

        amendment_score, amendment_tier = compute_forensic_score(flags)

        # Power reconstruction
        pa = reconstruct_power(
            case["enrollment"],
            case["effect_size"],
            case["endpoint_type"],
        )

        # Power penalty
        power_penalty = -2.0 if pa.is_critically_underpowered else (-1.0 if not pa.is_adequately_powered else 0.0)
        composite = max(0.0, amendment_score + power_penalty)

        if composite >= 9.0:
            tier = "CLEAN"
        elif composite >= 7.0:
            tier = "MINOR_CONCERNS"
        elif composite >= 5.0:
            tier = "SIGNIFICANT_CONCERNS"
        elif composite >= 3.0:
            tier = "MAJOR_CONCERNS"
        else:
            tier = "SEVERELY_COMPROMISED"

        # Bayesian PoS adjustment
        n_crit = sum(1 for a in case["amendments"] if a["severity"] == "CRITICAL")
        n_high = sum(1 for a in case["amendments"] if a["severity"] == "HIGH")
        adj_pos, pos_note = bayesian_pos_adjustment(case["prior_pos"], composite, n_crit, n_high)

        # Check assertions
        lo, hi = case["expected_score_range"]
        score_ok = lo <= composite <= hi
        tier_ok  = tier == case["expected_tier"]
        passed   = score_ok and tier_ok
        all_passed = all_passed and passed

        status = "✓" if passed else "✗"
        print(f"\n{status} {case['name']}")
        print(f"  Amendments: {len(flags)} ({n_crit} critical, {n_high} high)")
        print(f"  Amendment score:   {amendment_score:.1f}/10")
        print(f"  Power at n={case['enrollment']}: {pa.reconstructed_power:.0%} [{pa.power_flag}]")
        print(f"  Composite score:   {composite:.1f}/10 → {tier}")
        print(f"  PoS adjustment:    {case['prior_pos']:.0%} → {adj_pos:.0%} ({adj_pos-case['prior_pos']:+.0%})")
        print(f"  Expected: score {lo}–{hi}, tier {case['expected_tier']}")
        if not passed:
            print(f"  FAIL: score_ok={score_ok}, tier_ok={tier_ok}")

    print("\n" + "="*70)
    if all_passed:
        print("All 4 known cases validated correctly.")
    else:
        print("Some cases did not match expected output — review above.")
    print("="*70)


# ── Email renderer ────────────────────────────────────────────────────────────
def render_forensics_email(reports_df: pd.DataFrame) -> tuple[str, str]:
    flagged = reports_df[
        reports_df["composite_tier"].isin(["MAJOR_CONCERNS","SIGNIFICANTLY_COMPROMISED","SEVERELY_COMPROMISED"])
    ].head(10)
    clean = reports_df[reports_df["composite_tier"] == "CLEAN"].head(5)

    subject = (
        f"R¹E Trial Forensics · {len(flagged)} red flags · "
        f"{len(clean)} clean · {datetime.today().strftime('%Y-%m-%d')}"
    )

    tier_colors = {
        "CLEAN":                  "#059669",
        "MINOR_CONCERNS":         "#0284C7",
        "SIGNIFICANT_CONCERNS":   "#D97706",
        "MAJOR_CONCERNS":         "#DC2626",
        "SEVERELY_COMPROMISED":   "#7F1D1D",
    }

    rows = ""
    for _, r in pd.concat([flagged, clean]).iterrows():
        color  = tier_colors.get(str(r.get("composite_tier","")), "#6B7280")
        score  = f"{r.get('composite_forensic_score',0):.1f}"
        power  = f"{r.get('reconstructed_power',0):.0%}" if not math.isnan(r.get("reconstructed_power",math.nan) or math.nan) else "—"
        prior  = f"{r.get('prior_pos',0):.0%}" if not math.isnan(r.get("prior_pos",math.nan) or math.nan) else "—"
        adj    = f"{r.get('adjusted_pos',0):.0%}" if not math.isnan(r.get("adjusted_pos",math.nan) or math.nan) else "—"
        delta_val = r.get("pos_adjustment_delta", math.nan)
        delta  = f"{delta_val:+.0%}" if not math.isnan(delta_val or math.nan) else "—"
        amend  = int(r.get("n_amendments", 0) or 0)
        crit   = int(r.get("n_critical_flags", 0) or 0)

        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:9px 8px;font-weight:700;font-size:13px;'>{r.get('ticker','')}<br>
            <span style='font-size:10px;color:#9CA3AF;'>{str(r.get('nct_id',''))}</span></td>
          <td style='padding:9px 8px;color:{color};font-weight:600;font-size:11px;'>{r.get('composite_tier','')}</td>
          <td style='padding:9px 8px;font-size:13px;font-weight:600;color:{color};'>{score}/10</td>
          <td style='padding:9px 8px;font-size:12px;'>{amend} ({crit} crit)</td>
          <td style='padding:9px 8px;font-size:12px;'>{power}</td>
          <td style='padding:9px 8px;font-size:12px;'>{prior} → {adj}</td>
          <td style='padding:9px 8px;font-size:12px;color:{"#DC2626" if "-" in str(delta) else "#059669"};'>{delta}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:760px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Clinical Trial Forensics</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")} · Amendment detection · Power reconstruction · Bayesian PoS adjustment</p>

      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Trial</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Tier</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Score</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Amendments</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Power</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>PoS adj</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Δ PoS</th>
        </tr>
        {rows}
      </table>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Trial Forensics · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module11(
    send_email: bool = True,
    quick:      bool = False,
    max_trials: int  = None,
) -> pd.DataFrame:
    log.info("=== Module 11: Clinical Trial Forensics ===")

    scores_path  = DATA_DIR / "scores.csv"
    universe_path = DATA_DIR / "universe.csv"

    if not universe_path.exists():
        log.error("universe.csv not found — run Module 1 first")
        return pd.DataFrame()

    universe_df = pd.read_csv(universe_path)
    scores_df   = pd.read_csv(scores_path) if scores_path.exists() else pd.DataFrame()

    if quick and FORENSICS_FILE.exists():
        log.info("Quick mode: loading existing forensics results")
        reports_df = pd.read_csv(FORENSICS_FILE)
    else:
        reports_df = run_forensics_for_universe(
            universe_df, scores_df, max_trials=max_trials
        )
        if not reports_df.empty:
            reports_df.to_csv(FORENSICS_FILE, index=False)

    if reports_df.empty:
        log.warning("No forensics reports generated")
        return pd.DataFrame()

    # Print summary
    print("\n" + "="*65)
    print(f"R¹E TRIAL FORENSICS  {datetime.today().strftime('%Y-%m-%d')}")
    print("="*65)
    tier_counts = reports_df["composite_tier"].value_counts()
    for tier in ["CLEAN","MINOR_CONCERNS","SIGNIFICANT_CONCERNS","MAJOR_CONCERNS","SEVERELY_COMPROMISED"]:
        n = tier_counts.get(tier, 0)
        if n: print(f"  {tier:30s}  {n}")

    # Red flags
    flagged = reports_df[reports_df["composite_tier"].isin(
        ["MAJOR_CONCERNS","SEVERELY_COMPROMISED"]
    )].head(10)
    if not flagged.empty:
        print("\nRED FLAGS — MAJOR CONCERNS:")
        cols = ["ticker","nct_id","composite_forensic_score","composite_tier",
                "n_critical_flags","reconstructed_power","prior_pos","adjusted_pos"]
        cols = [c for c in cols if c in flagged.columns]
        print(flagged[cols].to_string(index=False))

    print("="*65)

    if send_email and not reports_df.empty:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_forensics_email(reports_df)
            _send(subj, html, CONFIG.email.digest_recipients)
            log.info("Forensics email sent")
        except Exception as e:
            log.warning(f"Email failed: {e}")

    return reports_df


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if "--backtest" in sys.argv:
        validate_on_known_cases()
    elif "--quick" in sys.argv:
        run_module11(send_email=False, quick=True)
    else:
        run_module11(send_email=False)
