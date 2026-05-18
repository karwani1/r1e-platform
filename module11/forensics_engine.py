"""
R1E Scanner — Module 11d: Trial Forensics Engine
Combines amendment detection + biostatistical analysis into a single
comprehensive forensic report per trial.

This is what you did manually on:
  IMUX CALLIPER:     endpoint change + enrollment reduction → score 4.5/10
  IMUX ENSURE:       enrollment reduction + date slip → score 6.0/10
  Replimune RP1:     post-hoc contribution-of-components → score 5.5/10
  Arcturus ARCT-810: dose arm removal + enrollment change → score 5.0/10

Now automated across the entire universe.

Output per trial:
  - forensic_score (0–10): lower = more red flags
  - forensic_tier: CLEAN / MINOR / SIGNIFICANT / MAJOR / COMPROMISED
  - amendment_flags: list of specific changes detected
  - power_analysis: reconstructed power
  - bayesian_adjusted_pos: downward-adjusted PoS
  - forensic_summary: one-paragraph plain-English summary
"""

import logging
import math
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from module11.ct_history_fetcher import build_trial_history, ProtocolSnapshot
from module11.amendment_detector import (
    diff_full_history, compute_forensic_score,
    AmendmentFlag, SEVERITY_PENALTIES
)
from module11.biostat_forensics import (
    reconstruct_power, cochran_q_test, ni_margin_stress_test,
    bayesian_pos_adjustment, PowerAnalysis
)

log = logging.getLogger("r1e.forensics.engine")

DATA_DIR = Path("data")
FORENSICS_FILE = DATA_DIR / "trial_forensics.csv"


# ── Full forensic report ──────────────────────────────────────────────────────
@dataclass
class TrialForensicsReport:
    nct_id:           str
    ticker:           str
    scan_date:        str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Amendment analysis
    n_versions:          int   = 0
    n_amendments:        int   = 0
    n_critical_flags:    int   = 0
    n_high_flags:        int   = 0
    n_moderate_flags:    int   = 0
    amendment_summary:   str   = ""
    flags_detail:        str   = ""   # serialised flag list

    # Forensic score
    amendment_score:     float = 10.0
    amendment_tier:      str   = "CLEAN"

    # Power analysis
    reconstructed_power:       float = math.nan
    power_flag:                str   = ""
    minimum_detectable_effect: float = math.nan
    assumed_effect_size:       float = math.nan
    assumed_n:                 int   = 0

    # Bayesian PoS adjustment
    prior_pos:           float = math.nan
    adjusted_pos:        float = math.nan
    pos_adjustment_delta: float = math.nan
    pos_adjustment_note: str   = ""

    # Composite forensic score (amendment + power)
    composite_forensic_score: float = math.nan
    composite_tier:           str   = ""

    # Key context
    current_enrollment:       Optional[int]  = None
    enrollment_changes:       str   = ""   # history of enrollment values
    completion_date_history:  str   = ""   # history of dates
    phase:                    str   = ""
    conditions:               str   = ""
    primary_endpoints:        str   = ""

    # Summary
    forensic_summary:    str   = ""
    recommendation_note: str   = ""


# ── Effect size defaults by endpoint/TA ──────────────────────────────────────
ENDPOINT_DEFAULTS = {
    # (endpoint_keyword, endpoint_type, default_effect_size, description)
    "overall survival":         ("SURVIVAL", 0.75, "HR=0.75 (25% reduction in mortality risk)"),
    "progression-free survival":("SURVIVAL", 0.70, "HR=0.70 (30% reduction in progression risk)"),
    "disease-free survival":    ("SURVIVAL", 0.72, "HR=0.72"),
    "event-free survival":      ("SURVIVAL", 0.70, "HR=0.70"),
    "objective response rate":  ("BINARY",   0.60, "RR=0.60 (absolute 20pp improvement at 40% base)"),
    "complete response":        ("BINARY",   0.55, "CR rate improvement"),
    "sustained virologic":      ("BINARY",   0.90, "SVR12 — antiviral standard"),
    "svr":                      ("BINARY",   0.90, "SVR12"),
    "change from baseline":     ("CONTINUOUS",0.50, "SMD=0.50 (medium effect)"),
    "reduction in":             ("CONTINUOUS",0.40, "SMD=0.40"),
    "improvement in":           ("CONTINUOUS",0.50, "SMD=0.50"),
}


def infer_endpoint_params(primary_endpoints: list[dict]) -> tuple[str, float, str]:
    """
    Infer endpoint type and assumed effect size from endpoint measure text.
    Returns (endpoint_type, effect_size, description).
    """
    if not primary_endpoints:
        return "SURVIVAL", 0.75, "Default: HR=0.75 (no endpoint data)"

    # Take the first primary endpoint
    measure = primary_endpoints[0].get("measure", "").lower()

    for keyword, (ep_type, effect, desc) in ENDPOINT_DEFAULTS.items():
        if keyword in measure:
            return ep_type, effect, desc

    # Default fallback
    return "SURVIVAL", 0.75, f"Default HR=0.75 (endpoint: '{measure[:40]}')"


# ── Main forensics engine ─────────────────────────────────────────────────────
def run_forensics_for_trial(
    nct_id:         str,
    ticker:         str,
    prior_pos:      float = math.nan,
    phase:          str   = "",
    conditions:     str   = "",
) -> TrialForensicsReport:
    """
    Run the complete forensics analysis for one trial.
    Fetches history, detects amendments, runs biostat analysis,
    adjusts PoS, generates summary.
    """
    report = TrialForensicsReport(
        nct_id=nct_id,
        ticker=ticker,
        prior_pos=prior_pos,
        phase=phase,
        conditions=conditions,
    )

    log.info(f"Running forensics: {nct_id} ({ticker})")

    # ── Step 1: Fetch protocol history ────────────────────────────────────
    snapshots = build_trial_history(nct_id)
    report.n_versions = len(snapshots)

    if not snapshots:
        log.warning(f"{nct_id}: no protocol data available")
        report.forensic_summary = "Protocol data unavailable — cannot run forensics."
        return report

    # Extract current snapshot fields
    current = snapshots[-1]
    report.current_enrollment  = current.enrollment_target
    report.phase               = phase or "/".join(current.phase)
    report.primary_endpoints   = " | ".join(
        e.get("measure","") for e in current.primary_endpoints[:3]
    )

    # Track history of enrollment and dates
    enrollment_history = [
        f"v{s.version_number}: {s.enrollment_target}"
        for s in snapshots if s.enrollment_target
    ]
    report.enrollment_changes = " → ".join(enrollment_history)

    date_history = [
        f"v{s.version_number}: {s.primary_completion_date}"
        for s in snapshots if s.primary_completion_date
    ]
    report.completion_date_history = " → ".join(date_history)

    # ── Step 2: Amendment detection ───────────────────────────────────────
    flags = diff_full_history(snapshots)
    report.n_amendments   = len(flags)
    report.n_critical_flags = sum(1 for f in flags if f.severity == "CRITICAL")
    report.n_high_flags     = sum(1 for f in flags if f.severity == "HIGH")
    report.n_moderate_flags = sum(1 for f in flags if f.severity == "MODERATE")

    amendment_score, amendment_tier = compute_forensic_score(flags)
    report.amendment_score = amendment_score
    report.amendment_tier  = amendment_tier

    # Amendment summary text
    if flags:
        flag_descs = [f.description for f in flags if f.severity in ("CRITICAL","HIGH")]
        report.amendment_summary = " | ".join(flag_descs[:4])
        report.flags_detail = str([
            {"type": f.amendment_type, "severity": f.severity,
             "desc": f.description[:80], "signal": f.signal_direction}
            for f in flags
        ])
    else:
        if len(snapshots) > 1:
            report.amendment_summary = f"No significant amendments detected across {len(snapshots)} versions"
        else:
            report.amendment_summary = "Single protocol version available (no amendment history)"

    # ── Step 3: Power reconstruction ──────────────────────────────────────
    n = current.enrollment_target or 300
    ep_type, effect_size, effect_desc = infer_endpoint_params(current.primary_endpoints)

    report.assumed_n           = n
    report.assumed_effect_size = effect_size

    pa = reconstruct_power(n, effect_size, ep_type)
    report.reconstructed_power        = pa.reconstructed_power
    report.power_flag                  = pa.power_flag
    report.minimum_detectable_effect   = pa.minimum_detectable_effect

    # Power penalty on amendment score
    power_penalty = 0.0
    if pa.is_critically_underpowered:
        power_penalty = -2.0
    elif not pa.is_adequately_powered:
        power_penalty = -1.0

    # ── Step 4: Composite forensic score ──────────────────────────────────
    raw_composite = amendment_score + power_penalty
    report.composite_forensic_score = round(max(0.0, min(10.0, raw_composite)), 2)

    if report.composite_forensic_score >= 9.0:
        report.composite_tier = "CLEAN"
    elif report.composite_forensic_score >= 7.0:
        report.composite_tier = "MINOR_CONCERNS"
    elif report.composite_forensic_score >= 5.0:
        report.composite_tier = "SIGNIFICANT_CONCERNS"
    elif report.composite_forensic_score >= 3.0:
        report.composite_tier = "MAJOR_CONCERNS"
    else:
        report.composite_tier = "SEVERELY_COMPROMISED"

    # ── Step 5: Bayesian PoS adjustment ───────────────────────────────────
    if not math.isnan(prior_pos):
        adjusted_pos, pos_note = bayesian_pos_adjustment(
            prior_pos,
            report.composite_forensic_score,
            n_critical_flags=report.n_critical_flags,
            n_high_flags=report.n_high_flags,
        )
        report.adjusted_pos          = adjusted_pos
        report.pos_adjustment_delta  = round(adjusted_pos - prior_pos, 3)
        report.pos_adjustment_note   = pos_note
    else:
        report.adjusted_pos = prior_pos

    # ── Step 6: Generate summary ───────────────────────────────────────────
    report.forensic_summary  = _build_summary(report, flags, pa)
    report.recommendation_note = _build_recommendation(report)

    log.info(
        f"  {nct_id} ({ticker}): composite={report.composite_forensic_score:.1f}/10 "
        f"[{report.composite_tier}] | power={report.reconstructed_power:.0%} "
        f"[{report.power_flag}] | PoS {prior_pos:.0%}→{report.adjusted_pos:.0%}"
        if not math.isnan(prior_pos) and not math.isnan(report.adjusted_pos)
        else f"  {nct_id} ({ticker}): composite={report.composite_forensic_score:.1f}/10"
    )

    return report


def _build_summary(
    report: TrialForensicsReport,
    flags: list[AmendmentFlag],
    pa: PowerAnalysis,
) -> str:
    parts = []

    # Protocol history
    if report.n_versions > 1:
        parts.append(
            f"Protocol has {report.n_versions} versions on record. "
            f"Detected {report.n_amendments} amendment(s): "
            f"{report.n_critical_flags} critical, "
            f"{report.n_high_flags} high, "
            f"{report.n_moderate_flags} moderate."
        )
    else:
        parts.append("Single protocol version available (limited amendment history).")

    # Critical flags
    critical_flags = [f for f in flags if f.severity == "CRITICAL"]
    if critical_flags:
        parts.append("CRITICAL: " + "; ".join(f.description for f in critical_flags[:2]))

    high_flags = [f for f in flags if f.severity == "HIGH"]
    if high_flags:
        parts.append("HIGH: " + "; ".join(f.description for f in high_flags[:2]))

    # Power
    if not math.isnan(report.reconstructed_power):
        parts.append(
            f"Power reconstruction: {report.reconstructed_power:.0%} "
            f"at n={report.assumed_n} (assumed effect size {report.assumed_effect_size}). "
            f"{report.power_flag.replace('_',' ')}."
        )

    # PoS adjustment
    if not math.isnan(report.pos_adjustment_delta) and abs(report.pos_adjustment_delta) > 0.01:
        parts.append(report.pos_adjustment_note)

    return " ".join(parts)


def _build_recommendation(report: TrialForensicsReport) -> str:
    tier = report.composite_tier
    if tier == "CLEAN":
        return "Protocol integrity high. No forensic concerns. Full PoS estimate applies."
    if tier == "MINOR_CONCERNS":
        return "Minor protocol changes detected. Apply small PoS discount. Monitor."
    if tier == "SIGNIFICANT_CONCERNS":
        return "Significant amendments found. Apply material PoS discount. Deep diligence required before position."
    if tier == "MAJOR_CONCERNS":
        return "Major protocol compromises. Critical red flags. Significantly reduced PoS. Small position or avoid."
    return "Severely compromised protocol. Multiple critical amendments. AVOID or small speculative only."


# ── Batch runner ──────────────────────────────────────────────────────────────
def run_forensics_for_universe(
    universe_df:   pd.DataFrame,
    scores_df:     pd.DataFrame = None,
    max_trials:    int = None,
) -> pd.DataFrame:
    """
    Run forensics analysis for all trials in universe.
    Returns DataFrame of TrialForensicsReport records.
    """
    # Build lookup for prior PoS from Module 2/3
    pos_lookup = {}
    if scores_df is not None and not scores_df.empty:
        for _, row in scores_df.iterrows():
            ticker = str(row.get("ticker",""))
            pos    = float(row.get("r1e_pos_estimate", math.nan) or math.nan)
            if ticker and not math.isnan(pos):
                pos_lookup[ticker] = pos

    df = universe_df.copy()
    if "nct_id" not in df.columns:
        log.error("universe_df must have nct_id column")
        return pd.DataFrame()

    df = df[df["nct_id"].notna()].drop_duplicates("nct_id")
    if max_trials:
        df = df.head(max_trials)

    log.info(f"Running forensics on {len(df)} trials...")
    reports = []

    for i, row in df.iterrows():
        nct_id     = str(row["nct_id"])
        ticker     = str(row.get("ticker",""))
        phase      = str(row.get("phase",""))
        conditions = str(row.get("conditions",""))
        prior_pos  = pos_lookup.get(ticker, math.nan)

        try:
            report = run_forensics_for_trial(
                nct_id, ticker, prior_pos, phase, conditions
            )
            reports.append(asdict(report))
        except Exception as e:
            log.error(f"{nct_id}: forensics failed: {e}")

        if (i+1) % 10 == 0:
            log.info(f"  Progress: {i+1}/{len(df)}")

    if not reports:
        return pd.DataFrame()

    result_df = pd.DataFrame(reports)
    result_df = result_df.sort_values("composite_forensic_score").reset_index(drop=True)
    return result_df
