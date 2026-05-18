"""
R1E Scanner — Module 3a: Clinical PoS Quality Scorer
Weight: 35% of composite score

Scores the quality and reliability of the clinical PoS estimate.
This is NOT the PoS itself — it scores HOW CONFIDENT we are in the estimate,
and how strong the clinical signal quality is.

Sub-dimensions:
  A. Phase and design quality        (10 pts max)
  B. Prior data signal strength      (10 pts max)
  C. Endpoint robustness             (5 pts max)
  D. Regulatory posture              (5 pts max)
  E. Biostatistical flags            (5 pts max — penalty zone)
  F. Manual diligence depth bonus    (5 pts max)

Raw score out of 40 pts → normalised to 0–10.

The manual_overrides dict is where your deep diligence (Bayesian posteriors,
power calculations, Cochran Q, Clopper-Pearson) feeds into the score.
When you've done the forensic work on a name, the score reflects that.
When the scanner is running on base rates alone, it scores conservatively.
"""

import math
import logging
from dataclasses import dataclass, field

log = logging.getLogger("r1e.scorer.clinical")

# ── Known high-quality endpoint types ────────────────────────────────────────
HARD_ENDPOINTS = [
    "overall survival", "os ", " os,", "progression-free survival", "pfs",
    "event-free survival", "efs", "complete response", "virologic response",
    "svr", "cure", "mortality", "death", "hospitalisation", "hospitalization",
]

SOFT_ENDPOINTS = [
    "quality of life", "qol", "patient-reported", "pro ", "biomarker",
    "surrogate", "composite endpoint", "change from baseline",
]

# FDA expedited designations that signal regulatory confidence
FDA_FAST_TRACK_KEYWORDS = [
    "fast track", "breakthrough therapy", "accelerated approval",
    "priority review", "orphan drug", "rare pediatric",
]

# Red flags that suggest data quality issues
BIOSTAT_RED_FLAGS = [
    "post-hoc", "post hoc", "unplanned analysis", "protocol amendment",
    "endpoint change", "modified intent-to-treat", "mITT",
    "high dropout", "missing data imputation", "open-label",
    "single arm", "no control", "historical control",
]


# ── Data structure ────────────────────────────────────────────────────────────
@dataclass
class ClinicalScoreDetail:
    ticker: str

    # Sub-scores (each 0–10 normalised)
    phase_design_score:      float = 0.0   # A
    prior_data_score:        float = 0.0   # B
    endpoint_score:          float = 0.0   # C
    regulatory_score:        float = 0.0   # D
    biostat_penalty:         float = 0.0   # E (negative)
    diligence_bonus:         float = 0.0   # F

    raw_score:               float = 0.0   # sum before normalisation
    normalised_score:        float = 0.0   # 0–10

    # Evidence flags
    has_hard_endpoint:       bool  = False
    has_fda_designation:     bool  = False
    biostat_flags_found:     list  = field(default_factory=list)
    phase_key:               str   = ""
    diligence_level:         str   = "BASE_RATE"  # BASE_RATE / MANUAL / FORENSIC

    notes: str = ""


# ── Scoring functions ─────────────────────────────────────────────────────────
def score_phase_and_design(
    phase_str: str,
    enrollment: int | None,
    conditions: str,
) -> tuple[float, str]:
    """
    Sub-score A: Phase and design quality (0–10 pts).

    Phase 3 randomised placebo-controlled double-blind = gold standard.
    Phase 2/3 = slightly lower (smaller n, adaptive design uncertainty).
    Phase 2 = lowest (higher failure rate, often single arm).
    Enrollment size modifies the score — larger n = more statistical power.
    """
    phase_upper = str(phase_str).upper()
    score = 0.0
    key   = ""

    # Base phase score
    if "PHASE3" in phase_upper and "PHASE2" not in phase_upper:
        score = 7.0
        key   = "Phase 3"
    elif "PHASE2" in phase_upper and "PHASE3" in phase_upper:
        score = 5.5
        key   = "Phase 2/3"
    elif "PHASE2" in phase_upper:
        score = 3.5
        key   = "Phase 2"
    else:
        score = 2.0
        key   = "Other/Unknown"

    # Enrollment modifier (±1.5 pts)
    if enrollment:
        if enrollment >= 500:
            score += 1.5    # large trial, high power
        elif enrollment >= 200:
            score += 0.75
        elif enrollment < 50:
            score -= 1.0    # underpowered risk

    return min(score, 10.0), key


def score_prior_data(
    phase_str: str,
    summary: str,
    manual_prior_data_score: float | None = None,
) -> float:
    """
    Sub-score B: Prior data signal strength (0–10 pts).

    When you have deep diligence, pass manual_prior_data_score directly.
    Without manual override, we score from summary keywords as a rough proxy.

    The key insight: a Phase 3 that follows a clean Phase 2 with p<0.01
    and a pre-specified primary endpoint is categorically different from
    a Phase 3 that follows a Phase 2 with post-hoc endpoint changes.
    """
    if manual_prior_data_score is not None and not math.isnan(manual_prior_data_score):
        return float(manual_prior_data_score)

    # Heuristic from summary text
    summary_lower = str(summary).lower()
    score = 3.0  # neutral base

    positive_signals = [
        ("statistically significant", +2.0),
        ("p < 0.0", +2.0),
        ("p<0.0", +2.0),
        ("met primary endpoint", +2.5),
        ("met its primary endpoint", +2.5),
        ("positive results", +1.5),
        ("strong efficacy", +1.5),
        ("consistent with", +0.5),
        ("supportive", +0.5),
    ]
    negative_signals = [
        ("did not meet", -3.0),
        ("failed to meet", -3.0),
        ("negative results", -2.5),
        ("no significant difference", -2.0),
        ("inconclusive", -1.5),
        ("mixed results", -1.0),
    ]

    for kw, delta in positive_signals:
        if kw in summary_lower:
            score += delta
            break   # take strongest positive match only

    for kw, delta in negative_signals:
        if kw in summary_lower:
            score += delta
            break

    return float(max(0.0, min(score, 10.0)))


def score_endpoint_robustness(summary: str, conditions: str) -> tuple[float, bool]:
    """
    Sub-score C: Endpoint robustness (0–5 pts).
    Hard endpoints (OS, PFS, cure) score higher than soft/surrogate endpoints.
    """
    text = (str(summary) + " " + str(conditions)).lower()

    has_hard = any(ep in text for ep in HARD_ENDPOINTS)
    has_soft = any(ep in text for ep in SOFT_ENDPOINTS)

    if has_hard and not has_soft:
        return 5.0, True
    if has_hard and has_soft:
        return 3.5, True
    if has_soft and not has_hard:
        return 2.0, False
    return 3.0, False   # neutral/unknown


def score_regulatory_posture(summary: str, conditions: str) -> tuple[float, bool]:
    """
    Sub-score D: Regulatory posture (0–5 pts).
    FDA expedited designations signal the agency already sees promise.
    Rare disease / orphan gets bonus — lower evidentiary bar, clearer endpoints.
    """
    text = (str(summary) + " " + str(conditions)).lower()

    has_designation = any(kw in text for kw in FDA_FAST_TRACK_KEYWORDS)
    score = 2.5  # neutral base

    if has_designation:
        score += 2.0

    # Rare disease bonus
    if any(t in text for t in ["rare disease", "orphan", "genetic disorder", "ultra-rare"]):
        score += 0.5

    # Well-characterised biology bonus (biomarker-selected patients)
    if any(t in text for t in ["biomarker-selected", "biomarker selected", "precision medicine",
                                "companion diagnostic", "mutation-positive"]):
        score += 0.5

    return min(score, 5.0), has_designation


def score_biostat_flags(summary: str, manual_flags: list | None = None) -> tuple[float, list]:
    """
    Sub-score E: Biostatistical penalties (0 to -5 pts).
    Flags data quality concerns that reduce confidence in the PoS estimate.

    When you've done the forensic work (Cochran Q, power reconstruction,
    endpoint change forensics), pass manual_flags directly.
    """
    if manual_flags is not None:
        # Each flag costs 1.5 pts, floor at -5
        penalty = min(len(manual_flags) * 1.5, 5.0)
        return -penalty, manual_flags

    text = str(summary).lower()
    found_flags = [kw for kw in BIOSTAT_RED_FLAGS if kw in text]

    penalty = min(len(found_flags) * 1.0, 5.0)
    return -penalty, found_flags


def score_diligence_depth(
    manual_pos_provided: bool,
    manual_prior_data_provided: bool,
    manual_flags_provided: bool,
    has_bayesian_posterior: bool = False,
) -> tuple[float, str]:
    """
    Sub-score F: Diligence depth bonus (0–5 pts).
    Rewards work done. The more forensic the analysis, the more reliable
    the score is — and the more it deserves to surface in the watchlist.
    """
    score = 0.0
    inputs = sum([
        manual_pos_provided,
        manual_prior_data_provided,
        manual_flags_provided,
        has_bayesian_posterior,
    ])

    if inputs == 0:
        level = "BASE_RATE"
        score = 0.0
    elif inputs == 1:
        level = "MANUAL"
        score = 1.5
    elif inputs == 2:
        level = "MANUAL"
        score = 2.5
    elif inputs == 3:
        level = "DEEP"
        score = 3.5
    else:
        level = "FORENSIC"
        score = 5.0

    return score, level


# ── Main scorer ───────────────────────────────────────────────────────────────
def compute_clinical_score(
    ticker: str,
    phase_str: str,
    conditions: str,
    summary: str,
    enrollment: int | None = None,
    # Manual overrides — plug in from your diligence work
    manual_prior_data_score: float | None = None,
    manual_biostat_flags:    list  | None = None,
    manual_pos_provided:     bool         = False,
    has_bayesian_posterior:  bool         = False,
) -> ClinicalScoreDetail:
    """
    Compute the clinical PoS quality score for one ticker.
    Returns a ClinicalScoreDetail with raw score, normalised score, and evidence flags.
    """
    detail = ClinicalScoreDetail(ticker=ticker)

    # A: Phase and design
    a_score, phase_key = score_phase_and_design(phase_str, enrollment, conditions)
    detail.phase_design_score = round(a_score, 2)
    detail.phase_key          = phase_key

    # B: Prior data
    b_score = score_prior_data(phase_str, summary, manual_prior_data_score)
    detail.prior_data_score   = round(b_score, 2)

    # C: Endpoint robustness
    c_score, has_hard = score_endpoint_robustness(summary, conditions)
    detail.endpoint_score     = round(c_score, 2)
    detail.has_hard_endpoint  = has_hard

    # D: Regulatory posture
    d_score, has_desig = score_regulatory_posture(summary, conditions)
    detail.regulatory_score   = round(d_score, 2)
    detail.has_fda_designation = has_desig

    # E: Biostat penalties
    e_penalty, flags = score_biostat_flags(summary, manual_biostat_flags)
    detail.biostat_penalty    = round(e_penalty, 2)
    detail.biostat_flags_found = flags

    # F: Diligence depth bonus
    f_bonus, level = score_diligence_depth(
        manual_pos_provided,
        manual_prior_data_score is not None,
        manual_biostat_flags is not None,
        has_bayesian_posterior,
    )
    detail.diligence_bonus = round(f_bonus, 2)
    detail.diligence_level = level

    # Raw score: sum all sub-scores
    # Max possible = 10 + 10 + 5 + 5 + 0 + 5 = 35
    # Min possible (with penalties) = 0 + 0 + 0 + 0 - 5 + 0 = -5
    raw = a_score + b_score + c_score + d_score + e_penalty + f_bonus
    detail.raw_score = round(raw, 3)

    # Normalise to 0–10: map [-5, 35] → [0, 10]
    detail.normalised_score = round(max(0.0, min((raw + 5) / 40 * 10, 10.0)), 2)

    # Notes
    notes_parts = [f"Phase: {phase_key}"]
    if has_hard:
        notes_parts.append("Hard endpoint")
    if has_desig:
        notes_parts.append("FDA designation")
    if flags:
        notes_parts.append(f"Flags: {', '.join(flags[:2])}")
    if level == "FORENSIC":
        notes_parts.append("Forensic diligence")
    elif level == "DEEP":
        notes_parts.append("Deep diligence")
    detail.notes = " | ".join(notes_parts)

    return detail
