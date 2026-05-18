"""
R¹E Scanner — Module 13b: Clinical Inference Extractor
Extracts quantitative clinical signals from PubMed abstract text.

This is the analytical core of Module 13. It reads the same
published Phase 2 data the FDA will use to evaluate the Phase 3
NDA, and asks: does this data cross the historical threshold for
approval in this indication?

Extracts:
  - Response rates with 95% CI bounds
  - Hazard ratios with CI bounds
  - Median survival (PFS, OS, EFS)
  - p-values and statistical significance
  - Patient counts and study duration

Then benchmarks against historical approval thresholds by TA
to produce a signal: ABOVE_THRESHOLD / AT_THRESHOLD / BELOW_THRESHOLD

This feeds a PoS adjustment into Module 3's clinical_score.
"""

import math
import re
import logging
from dataclasses import dataclass, field
from typing import Optional

log = logging.getLogger("r1e.literature.ci")


# ── Phase 3 success thresholds by indication ──────────────────────────────────
# Calibrated from FDA approval history (BioMedTracker / Citeline estimates)
# {indication_keyword: {metric, threshold, note}}
APPROVAL_THRESHOLDS = {
    # Antiviral
    "hepatitis c":     {"metric": "svr_rate",    "threshold": 0.85, "direction": "above",
                        "note": "SVR12 ≥85% needed for broad labelling"},
    "hiv":             {"metric": "vl_suppression","threshold": 0.90, "direction": "above",
                        "note": "VL suppression ≥90% standard of care comparison"},
    "antiviral":       {"metric": "response_rate","threshold": 0.85, "direction": "above",
                        "note": "Antiviral response rate benchmark"},

    # Oncology
    "leukemia":        {"metric": "orr",          "threshold": 0.30, "direction": "above",
                        "note": "ORR ≥30% in 2L+ often sufficient for accelerated approval"},
    "lymphoma":        {"metric": "orr",          "threshold": 0.25, "direction": "above",
                        "note": "ORR ≥25% with durable CR"},
    "melanoma":        {"metric": "orr",          "threshold": 0.20, "direction": "above",
                        "note": "ORR ≥20% in IO-refractory"},
    "solid tumor":     {"metric": "pfs_hr",       "threshold": 0.75, "direction": "below",
                        "note": "HR <0.75 for PFS typically needed"},
    "lung cancer":     {"metric": "os_hr",        "threshold": 0.78, "direction": "below",
                        "note": "OS HR <0.78 for 2L+ NSCLC"},
    "oncology":        {"metric": "pfs_hr",       "threshold": 0.75, "direction": "below",
                        "note": "General oncology PFS HR benchmark"},

    # Immunology / autoimmune
    "rheumatoid":      {"metric": "acr20",        "threshold": 0.50, "direction": "above",
                        "note": "ACR20 ≥50% vs placebo typically needed"},
    "psoriasis":       {"metric": "pasi75",       "threshold": 0.75, "direction": "above",
                        "note": "PASI75 ≥75% standard"},
    "inflammatory bowel": {"metric": "remission", "threshold": 0.20, "direction": "above",
                        "note": "Clinical remission ≥20% vs placebo"},
    "colitis":         {"metric": "remission",    "threshold": 0.20, "direction": "above",
                        "note": "Clinical remission delta ≥20pp"},
    "autoimmune":      {"metric": "response_rate","threshold": 0.40, "direction": "above",
                        "note": "General autoimmune response benchmark"},

    # Rare disease
    "rare disease":    {"metric": "response_rate","threshold": 0.50, "direction": "above",
                        "note": "Lower bar due to unmet need"},
    "orphan":          {"metric": "response_rate","threshold": 0.40, "direction": "above",
                        "note": "Orphan drug — regulatory flexibility"},

    # CNS
    "alzheimer":       {"metric": "cdr_sb",       "threshold": 0.30, "direction": "above",
                        "note": "CDR-SB change ≥0.30 vs placebo"},
    "parkinson":       {"metric": "updrs",        "threshold": 0.25, "direction": "above",
                        "note": "UPDRS improvement ≥25%"},
    "depression":      {"metric": "response_rate","threshold": 0.50, "direction": "above",
                        "note": "Response rate delta ≥20pp vs placebo"},

    # Neurology / MS
    "multiple sclerosis": {"metric": "pfs_hr",  "threshold": 0.80, "direction": "below",
                        "note": "CDW HR <0.80 vs placebo typically needed for MS"},
    "sclerosis":       {"metric": "pfs_hr",      "threshold": 0.80, "direction": "below",
                        "note": "MS disability progression HR benchmark"},
    # Default fallback
    "default":         {"metric": "response_rate","threshold": 0.50, "direction": "above",
                        "note": "General benchmark — verify against indication"},
}


# ── Extracted statistics ──────────────────────────────────────────────────────
@dataclass
class ClinicalStats:
    """Statistics extracted from one abstract."""
    pmid:           str
    ticker:         str

    # Response rate
    response_rate:       Optional[float] = None
    response_rate_ci_lo: Optional[float] = None
    response_rate_ci_hi: Optional[float] = None

    # Hazard ratio
    hazard_ratio:        Optional[float] = None
    hr_ci_lo:            Optional[float] = None
    hr_ci_hi:            Optional[float] = None

    # Survival
    median_pfs_months:   Optional[float] = None
    median_os_months:    Optional[float] = None

    # Significance
    p_value:             Optional[float] = None
    is_significant:      bool  = False   # p < 0.05
    is_highly_sig:       bool  = False   # p < 0.001

    # Patient count
    n_patients:          Optional[int] = None

    # Threshold comparison
    indication_matched:  str   = ""
    threshold_metric:    str   = ""
    threshold_value:     float = math.nan
    observed_value:      float = math.nan
    threshold_signal:    str   = ""   # ABOVE / AT / BELOW / UNKNOWN
    threshold_margin:    float = math.nan  # how far above/below threshold

    # Overall signal
    literature_signal:   str   = ""   # STRONG_POSITIVE / POSITIVE / NEUTRAL / NEGATIVE
    signal_rationale:    str   = ""
    confidence:          float = 0.0   # 0–1 confidence in the extraction


# ── Regex extraction ──────────────────────────────────────────────────────────
def _extract_response_rates(text: str) -> list[tuple[float, Optional[float], Optional[float]]]:
    """
    Extract (rate, ci_lo, ci_hi) tuples from text.
    Returns list of matches sorted by relevance.
    """
    results = []

    # Pattern 1: XX% (95% CI: YY-ZZ%) or XX% (95% CI YY-ZZ)
    p1 = re.findall(
        r"(\d{1,3}(?:\.\d+)?)\s*%\s*\(?95\s*%\s*CI[:\s]+(\d{1,3}(?:\.\d+)?)\s*[-–]\s*(\d{1,3}(?:\.\d+)?)",
        text, re.IGNORECASE
    )
    for rate, lo, hi in p1:
        r, l, h = float(rate)/100, float(lo)/100, float(hi)/100
        if 0 <= r <= 1 and l <= r <= h:
            results.append((r, l, h))

    # Pattern 2: XX% without CI
    # Remove CI phrases and HR context to avoid false positives
    text_clean = re.sub(r"\d+\s*%\s*CI[^)]*", "", text, flags=re.IGNORECASE)
    text_clean = re.sub(r"HR\s*[=:]?\s*[\d.]+", "", text_clean, flags=re.IGNORECASE)
    p2 = re.findall(r"(\d{1,3}(?:\.\d+)?)\s*%", text_clean)
    for rate in p2:
        r = float(rate)/100
        if 0.05 <= r <= 0.99:
            results.append((r, None, None))

    return results[:5]   # return top 5 matches


def _extract_hazard_ratio(text: str) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Extract (hr, ci_lo, ci_hi) from text."""
    # Pattern: HR 0.72 (95% CI 0.61-0.85) or HR=0.68 (95%CI: 0.56-0.82)
    patterns = [
        r"HR\s*[=:]?\s*([\d.]+)[,\s]*\(?95\s*%\s*CI[:\s]*([\d.]+)\s*[-–]\s*([\d.]+)",
        r"hazard ratio[^)]*?([\d.]+)[,\s]*\(?95\s*%\s*CI[:\s]*([\d.]+)\s*[-–]\s*([\d.]+)",
    ]
    for p in patterns:
        m = re.search(p, text, re.IGNORECASE)
        if m:
            hr, lo, hi = float(m.group(1)), float(m.group(2)), float(m.group(3))
            if 0.1 <= hr <= 2.0 and lo <= hr <= hi:
                return hr, lo, hi
    return None, None, None


def _extract_p_value(text: str) -> Optional[float]:
    """Extract the most significant p-value from text."""
    patterns = [
        r"p\s*[=<]\s*([\d.]+(?:e[-−]?\d+)?)",
        r"P\s*[=<]\s*([\d.]+(?:[×x]10[-−]?\d+)?)",
        r"p-value\s*[=<]\s*([\d.]+)",
    ]
    p_values = []
    for pat in patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            try:
                val_str = m.group(1).replace("×10", "e").replace("x10", "e")
                val_str = val_str.replace("−", "-")
                p_values.append(float(val_str))
            except ValueError:
                continue
    return min(p_values) if p_values else None  # return most significant


def _extract_survival(text: str) -> tuple[Optional[float], Optional[float]]:
    """Extract median PFS and OS in months."""
    pfs_match = re.search(
        r"(?:progression.free|pfs).*?(\d+(?:\.\d+)?)\s*months?",
        text, re.IGNORECASE
    )
    os_match  = re.search(
        r"(?:overall survival|os|median survival).*?(\d+(?:\.\d+)?)\s*months?",
        text, re.IGNORECASE
    )
    pfs = float(pfs_match.group(1)) if pfs_match else None
    os  = float(os_match.group(1))  if os_match  else None
    return pfs, os


def _extract_n_patients(text: str) -> Optional[int]:
    """Extract patient count."""
    patterns = [
        r"(\d+)\s*patients?",
        r"n\s*=\s*(\d+)",
        r"enrolled\s*(\d+)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            n = int(m.group(1))
            if 5 <= n <= 50000:
                return n
    return None


# ── Threshold comparison ──────────────────────────────────────────────────────
def compare_to_threshold(
    stats:      ClinicalStats,
    conditions: str,
) -> ClinicalStats:
    """
    Compare extracted statistics against historical approval thresholds.
    Modifies stats in place and returns it.
    """
    conditions_lower = conditions.lower()

    # Match indication
    threshold = None
    for indication, thresh_data in APPROVAL_THRESHOLDS.items():
        if indication in conditions_lower:
            threshold = thresh_data
            stats.indication_matched = indication
            break

    if not threshold:
        threshold = APPROVAL_THRESHOLDS["default"]
        stats.indication_matched = "default"

    stats.threshold_metric = threshold["metric"]
    stats.threshold_value  = threshold["threshold"]

    # Select the observed value based on metric type
    metric = threshold["metric"]
    direction = threshold["direction"]

    if metric in ("response_rate", "orr", "svr_rate", "remission",
                  "acr20", "pasi75", "vl_suppression"):
        observed = stats.response_rate
    elif metric in ("pfs_hr", "os_hr"):
        observed = stats.hazard_ratio
    else:
        observed = stats.response_rate

    if observed is None:
        stats.threshold_signal  = "UNKNOWN"
        stats.signal_rationale  = f"Could not extract {metric} from abstract"
        return stats

    stats.observed_value = observed

    # Compare
    if direction == "above":
        margin = observed - threshold["threshold"]
        if observed >= threshold["threshold"] * 1.10:
            stats.threshold_signal = "ABOVE"
        elif observed >= threshold["threshold"]:
            stats.threshold_signal = "AT"
        else:
            stats.threshold_signal = "BELOW"
    else:  # below (for HR)
        margin = threshold["threshold"] - observed
        if observed <= threshold["threshold"] * 0.90:
            stats.threshold_signal = "ABOVE"   # well below threshold = good
        elif observed <= threshold["threshold"]:
            stats.threshold_signal = "AT"
        else:
            stats.threshold_signal = "BELOW"

    stats.threshold_margin = round(margin, 4)
    return stats


# ── Overall signal ────────────────────────────────────────────────────────────
def assign_literature_signal(stats: ClinicalStats) -> ClinicalStats:
    """
    Assign an overall literature signal based on all extracted statistics.
    """
    score = 0

    # Threshold signal
    if stats.threshold_signal == "ABOVE":
        score += 3
    elif stats.threshold_signal == "AT":
        score += 1
    elif stats.threshold_signal == "BELOW":
        score -= 2

    # Statistical significance
    if stats.is_highly_sig:
        score += 2
    elif stats.is_significant:
        score += 1
    elif stats.p_value is not None and stats.p_value > 0.05:
        score -= 1

    # CI quality (narrow CI = more reliable)
    if stats.response_rate_ci_lo and stats.response_rate_ci_hi:
        ci_width = stats.response_rate_ci_hi - stats.response_rate_ci_lo
        if ci_width <= 0.10:
            score += 1  # tight CI
        elif ci_width >= 0.30:
            score -= 1  # wide CI = uncertain

    # Sample size (rare disease gets exemption from small n penalty)
    is_rare = stats.indication_matched in ("rare disease", "orphan", "default")
    if stats.n_patients and stats.n_patients >= 200:
        score += 1
    elif stats.n_patients and stats.n_patients < 30 and not is_rare:
        score -= 1

    # Assign signal
    if score >= 5:
        stats.literature_signal = "STRONG_POSITIVE"
        conf = 0.85
    elif score >= 3:
        stats.literature_signal = "POSITIVE"
        conf = 0.70
    elif score >= 1:
        stats.literature_signal = "NEUTRAL_POSITIVE"
        conf = 0.55
    elif score >= -1:
        stats.literature_signal = "NEUTRAL"
        conf = 0.40
    elif score >= -2:
        stats.literature_signal = "NEUTRAL_NEGATIVE"
        conf = 0.55
    else:
        stats.literature_signal = "NEGATIVE"
        conf = 0.70

    stats.confidence = round(conf, 2)

    # Build rationale
    parts = []
    if stats.response_rate is not None:
        rr_str = f"Response rate {stats.response_rate:.0%}"
        if stats.response_rate_ci_lo:
            rr_str += f" (95% CI: {stats.response_rate_ci_lo:.0%}–{stats.response_rate_ci_hi:.0%})"
        parts.append(rr_str)
    if stats.hazard_ratio is not None:
        hr_str = f"HR {stats.hazard_ratio:.2f}"
        if stats.hr_ci_lo:
            hr_str += f" (95% CI: {stats.hr_ci_lo:.2f}–{stats.hr_ci_hi:.2f})"
        parts.append(hr_str)
    if stats.p_value is not None:
        parts.append(f"p={'<0.001' if stats.p_value < 0.001 else f'{stats.p_value:.3f}'}")
    if stats.threshold_signal and stats.threshold_signal != "UNKNOWN":
        parts.append(
            f"{stats.threshold_signal} threshold "
            f"({stats.threshold_metric} {stats.threshold_value:.0%}, "
            f"observed {stats.observed_value:.0%}, "
            f"margin {stats.threshold_margin:+.0%})"
            if not math.isnan(stats.observed_value)
            else f"{stats.threshold_signal} threshold"
        )

    stats.signal_rationale = " | ".join(parts) if parts else "Insufficient data in abstract"
    return stats


# ── Main extractor ────────────────────────────────────────────────────────────
def extract_clinical_stats(
    pmid:       str,
    ticker:     str,
    abstract:   str,
    conditions: str = "",
) -> ClinicalStats:
    """
    Extract all clinical statistics from one abstract.
    Returns ClinicalStats with threshold comparison and signal.
    """
    stats = ClinicalStats(pmid=pmid, ticker=ticker)

    if not abstract or len(abstract) < 50:
        stats.literature_signal = "NEUTRAL"
        stats.signal_rationale  = "Abstract too short or unavailable"
        return stats

    text = abstract

    # Extract response rates
    rr_matches = _extract_response_rates(text)
    if rr_matches:
        # Take the first match with CI if available, else first match
        best = next((r for r in rr_matches if r[1] is not None), rr_matches[0])
        stats.response_rate       = best[0]
        stats.response_rate_ci_lo = best[1]
        stats.response_rate_ci_hi = best[2]

    # Extract hazard ratio
    hr, hr_lo, hr_hi = _extract_hazard_ratio(text)
    stats.hazard_ratio = hr
    stats.hr_ci_lo     = hr_lo
    stats.hr_ci_hi     = hr_hi

    # Extract survival
    pfs, os = _extract_survival(text)
    stats.median_pfs_months = pfs
    stats.median_os_months  = os

    # Extract p-value
    p = _extract_p_value(text)
    stats.p_value        = p
    stats.is_significant = (p is not None and p < 0.05)
    stats.is_highly_sig  = (p is not None and p < 0.001)

    # Extract patient count
    stats.n_patients = _extract_n_patients(text)

    # Compare to threshold
    stats = compare_to_threshold(stats, conditions)

    # Assign overall signal
    stats = assign_literature_signal(stats)

    return stats


def extract_best_stats(
    papers:     list,
    ticker:     str,
    conditions: str = "",
) -> Optional[ClinicalStats]:
    """
    Extract stats from all papers for a ticker and return the
    most informative result (highest confidence Phase 2/3 paper).
    """
    all_stats = []

    for paper in papers:
        # Prioritise Phase 2/3 papers
        if paper.study_type not in ("PHASE2", "PHASE3"):
            continue
        if not paper.abstract:
            continue

        stats = extract_clinical_stats(
            pmid=paper.pmid,
            ticker=ticker,
            abstract=paper.abstract,
            conditions=conditions,
        )
        all_stats.append((stats, paper))

    if not all_stats:
        return None

    # Sort by confidence and signal strength
    signal_rank = {
        "STRONG_POSITIVE": 6, "POSITIVE": 5, "NEUTRAL_POSITIVE": 4,
        "NEUTRAL": 3, "NEUTRAL_NEGATIVE": 2, "NEGATIVE": 1, "": 0,
    }
    all_stats.sort(
        key=lambda x: (x[0].confidence, signal_rank.get(x[0].literature_signal, 0)),
        reverse=True
    )
    return all_stats[0][0]
