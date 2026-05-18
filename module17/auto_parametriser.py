"""
R¹E Scanner — Module 17b: Auto-Parametriser
Automatically extracts simulation parameters from Module 11
(forensics) and Module 13 (literature) outputs.

This is the bridge between the data we already have and the
simulator. It reads the existing CSVs and constructs the
correct simulation parameters for each ticker without
requiring manual input.

Logic:
  endpoint_type  ← from M11 primary_endpoints text
  phase3_n       ← from M11 current_enrollment
  true_hr/rr     ← from M13 hazard_ratio / response_rate
  phase2_n       ← from M13 n_patients
  threshold      ← from M13 threshold_value
  hr_se          ← derived from M13 CI bounds
  prior_pos      ← from M3 r1e_pos_estimate
"""

import math
import logging
from pathlib import Path

import pandas as pd

from module17.trial_simulator import run_simulation, SimulationResult

log = logging.getLogger("r1e.simulator.params")

DATA_DIR = Path("data")

# Endpoint keyword → type mapping
ENDPOINT_TYPE_MAP = {
    "overall survival":          "SURVIVAL",
    "progression-free survival": "SURVIVAL",
    "disease-free survival":     "SURVIVAL",
    "event-free survival":       "SURVIVAL",
    "time to progression":       "SURVIVAL",
    "time to event":             "SURVIVAL",
    "response rate":             "BINARY",
    "objective response":        "BINARY",
    "complete response":         "BINARY",
    "sustained virologic":       "BINARY",
    "svr":                       "BINARY",
    "remission":                 "BINARY",
    "clinical remission":        "BINARY",
    "change from baseline":      "CONTINUOUS",
    "reduction in":              "CONTINUOUS",
    "improvement in":            "CONTINUOUS",
    "score":                     "CONTINUOUS",
}

# Default thresholds by indication (from M13's APPROVAL_THRESHOLDS)
INDICATION_THRESHOLDS = {
    "hepatitis":     ("BINARY",   0.85),
    "hiv":           ("BINARY",   0.90),
    "antiviral":     ("BINARY",   0.85),
    "leukemia":      ("BINARY",   0.30),
    "lymphoma":      ("BINARY",   0.25),
    "melanoma":      ("BINARY",   0.20),
    "oncology":      ("SURVIVAL", 0.75),
    "lung":          ("SURVIVAL", 0.78),
    "autoimmune":    ("BINARY",   0.40),
    "rare disease":  ("BINARY",   0.50),
    "rett":          ("BINARY",   0.50),
    "neurology":     ("SURVIVAL", 0.80),
    "depression":    ("BINARY",   0.50),
    "default":       ("SURVIVAL", 0.75),
}


def infer_endpoint_type(primary_endpoints: str, conditions: str) -> str:
    """Infer endpoint type from endpoint text and conditions."""
    combined = (primary_endpoints + " " + conditions).lower()
    for keyword, ep_type in ENDPOINT_TYPE_MAP.items():
        if keyword in combined:
            return ep_type
    return "SURVIVAL"   # default


def infer_threshold(conditions: str, endpoint_type: str) -> float:
    """Infer approval threshold from conditions."""
    cond_lower = conditions.lower()
    for indication, (ep_type, threshold) in INDICATION_THRESHOLDS.items():
        if indication in cond_lower:
            return threshold
    return INDICATION_THRESHOLDS["default"][1]


def hr_se_from_ci(hr: float, ci_lo: float, ci_hi: float) -> float:
    """Derive SE on log(HR) from CI bounds."""
    if math.isnan(hr) or math.isnan(ci_lo) or math.isnan(ci_hi):
        return 0.15   # default conservative SE
    try:
        return (math.log(ci_hi) - math.log(ci_lo)) / (2 * 1.96)
    except Exception:
        return 0.15


def extract_simulation_params(
    ticker:     str,
    scores_row: dict,
    forensics_row: dict,
    lit_row:    dict,
) -> dict:
    """
    Extract simulation parameters for one ticker from all module outputs.
    Returns a dict of kwargs for run_simulation().
    """
    def _f(d, k): return float(d.get(k, math.nan) or math.nan)
    def _s(d, k): return str(d.get(k, "") or "")
    def _i(d, k, default=0):
        try: return int(float(d.get(k, default) or default))
        except: return default

    # Base params
    nct_id     = _s(scores_row, "nct_id")
    conditions = _s(scores_row, "conditions")
    prior_pos  = _f(scores_row, "r1e_pos_estimate")

    # From forensics (M11)
    phase3_n          = _i(forensics_row, "current_enrollment", 300)
    primary_endpoints = _s(forensics_row, "primary_endpoints")
    forensic_adj_pos  = _f(forensics_row, "adjusted_pos")

    # Use forensic-adjusted PoS as prior if available
    if not math.isnan(forensic_adj_pos):
        prior_pos = forensic_adj_pos

    # From literature (M13)
    response_rate  = _f(lit_row, "response_rate")
    hazard_ratio   = _f(lit_row, "hazard_ratio")
    hr_ci_lo       = _f(lit_row, "hr_ci_lo") if "hr_ci_lo" in lit_row else math.nan
    hr_ci_hi       = _f(lit_row, "hr_ci_hi") if "hr_ci_hi" in lit_row else math.nan
    rr_ci_lo       = _f(lit_row, "response_rate_ci_lo") if "response_rate_ci_lo" in lit_row else math.nan
    rr_ci_hi       = _f(lit_row, "response_rate_ci_hi") if "response_rate_ci_hi" in lit_row else math.nan
    phase2_n       = _i(lit_row, "n_patients", 50)
    threshold_val  = _f(lit_row, "threshold_value") if "threshold_value" in lit_row else math.nan

    # Infer endpoint type
    endpoint_type = infer_endpoint_type(primary_endpoints, conditions)

    # Override endpoint type if we have clear signal from M13
    if not math.isnan(hazard_ratio) and math.isnan(response_rate):
        endpoint_type = "SURVIVAL"
    elif not math.isnan(response_rate) and math.isnan(hazard_ratio):
        endpoint_type = "BINARY"

    # Infer threshold if not available
    if math.isnan(threshold_val):
        threshold_val = infer_threshold(conditions, endpoint_type)

    # Build params dict
    params = {
        "ticker":       ticker,
        "nct_id":       nct_id,
        "endpoint_type": endpoint_type,
        "phase3_n":     max(20, phase3_n),
        "prior_pos":    prior_pos,
        "alpha":        0.05,
        "n_sim":        10_000,
    }

    if endpoint_type == "SURVIVAL":
        hr = hazard_ratio if not math.isnan(hazard_ratio) else 0.75
        se = hr_se_from_ci(hr, hr_ci_lo, hr_ci_hi) if not (math.isnan(hr_ci_lo) or math.isnan(hr_ci_hi)) else 0.15
        params.update({
            "true_hr":  hr,
            "hr_se":    se,
        })
    elif endpoint_type == "BINARY":
        rr = response_rate if not math.isnan(response_rate) else 0.55
        params.update({
            "observed_rr": rr,
            "phase2_n":    max(5, phase2_n),
            "threshold":   threshold_val,
        })
    else:  # CONTINUOUS
        params.update({
            "observed_smd": 0.50,
            "phase2_n":     max(5, phase2_n),
        })

    return params


def run_simulations_for_universe(
    max_tickers: int = None,
    n_sim:       int = 10_000,
) -> pd.DataFrame:
    """
    Run simulations for all tickers in universe.
    Loads data from M3, M11, M13 CSVs automatically.
    """
    from dataclasses import asdict

    scores_path   = DATA_DIR / "scores.csv"
    forensics_path = DATA_DIR / "trial_forensics.csv"
    lit_path      = DATA_DIR / "literature_scores.csv"

    if not scores_path.exists():
        log.error("scores.csv not found — run Module 3 first")
        return pd.DataFrame()

    scores_df   = pd.read_csv(scores_path)
    forensics_df = pd.read_csv(forensics_path) if forensics_path.exists() else pd.DataFrame()
    lit_df      = pd.read_csv(lit_path) if lit_path.exists() else pd.DataFrame()

    # Build lookups
    forensics_lookup = {}
    if not forensics_df.empty and "ticker" in forensics_df.columns:
        for _, row in forensics_df.iterrows():
            forensics_lookup[row["ticker"]] = row.to_dict()

    lit_lookup = {}
    if not lit_df.empty and "ticker" in lit_df.columns:
        for _, row in lit_df.iterrows():
            lit_lookup[row["ticker"]] = row.to_dict()

    results = []
    df = scores_df[scores_df["ticker"].notna()].drop_duplicates("ticker")
    if max_tickers:
        df = df.head(max_tickers)

    log.info(f"Running simulations for {len(df)} tickers...")

    for _, row in df.iterrows():
        ticker = str(row["ticker"])
        try:
            params = extract_simulation_params(
                ticker       = ticker,
                scores_row   = row.to_dict(),
                forensics_row = forensics_lookup.get(ticker, {}),
                lit_row      = lit_lookup.get(ticker, {}),
            )
            params["n_sim"] = n_sim
            result = run_simulation(**params)
            results.append(asdict(result))
        except Exception as e:
            log.error(f"{ticker}: simulation failed: {e}")

    if not results:
        return pd.DataFrame()

    df_out = pd.DataFrame(results)
    df_out = df_out.sort_values("pos_median", ascending=False).reset_index(drop=True)
    return df_out
