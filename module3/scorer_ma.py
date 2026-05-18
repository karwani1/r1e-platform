"""
R1E Scanner — Module 3c: Strategic Optionality & M&A Radar Scorer
Weight: 25% of composite score

Scores the likelihood and value of an M&A exit.
This is the dimension that turns a 2× trade into a 5–10× trade.

Sub-dimensions:
  A. Acquirer landscape fit          (8 pts max)
  B. Existing collaboration flag     (6 pts max)
  C. Therapeutic area M&A activity   (5 pts max)
  D. Asset profile attractiveness    (5 pts max)
  E. Precedent transaction premium   (4 pts max)
  F. M&A timing signal               (4 pts max)

Raw score out of 32 → normalised to 0–10.

The acquirer intelligence is the hardest part to automate.
We seed the known patterns from our sessions and leave override
hooks for manual intelligence (e.g. "Gilead has a collaboration with X").
"""

import math
import logging
from dataclasses import dataclass, field

log = logging.getLogger("r1e.scorer.ma")


# ── Acquirer pattern database ─────────────────────────────────────────────────
# Known large pharma acquirer patterns: {acquirer: [therapeutic areas they target]}
ACQUIRER_APPETITE = {
    "Gilead Sciences":    ["antiviral", "HIV", "hepatitis", "oncology", "cell therapy", "inflammation"],
    "AstraZeneca":        ["oncology", "cardiovascular", "respiratory", "immunology", "rare disease"],
    "Pfizer":             ["oncology", "rare disease", "immunology", "vaccines", "neurology"],
    "Merck":              ["oncology", "antiviral", "immunology", "cardiovascular"],
    "Bristol-Myers":      ["oncology", "immunology", "cardiovascular", "fibrosis"],
    "Roche":              ["oncology", "rare disease", "neurology", "ophthalmology"],
    "Novartis":           ["oncology", "rare disease", "cardiovascular", "immunology", "neurology"],
    "Eli Lilly":          ["neurology", "oncology", "autoimmune", "endocrine", "diabetes"],
    "AbbVie":             ["immunology", "oncology", "neurology", "aesthetics"],
    "Johnson & Johnson":  ["oncology", "immunology", "cardiovascular", "neurology"],
    "Sanofi":             ["immunology", "rare disease", "oncology", "vaccines", "neurology"],
    "Amgen":              ["oncology", "cardiovascular", "inflammation", "bone health", "rare disease"],
    "GSK":                ["oncology", "infectious disease", "immunology", "respiratory", "rare disease"],
    "Takeda":             ["rare disease", "oncology", "neurology", "gastroenterology"],
    "Biogen":             ["neurology", "neurodegeneration", "alzheimer", "multiple sclerosis"],
}

# High M&A activity therapeutic areas (rolling 3-year trend)
HIGH_MA_TA = [
    "oncology", "cancer", "rare disease", "gene therapy", "cell therapy",
    "CAR-T", "autoimmune", "immunology", "neurology", "alzheimer",
    "obesity", "GLP-1", "antiviral",
]

# Modalities that attract premium M&A multiples
PREMIUM_MODALITIES = [
    "gene therapy", "cell therapy", "CAR-T", "RNA", "CRISPR",
    "bispecific antibody", "ADC", "antibody-drug conjugate",
    "monoclonal antibody", "checkpoint inhibitor",
]

# Collaboration keywords in 8-K/summary that signal strategic interest
COLLABORATION_KEYWORDS = [
    "collaboration agreement", "license agreement", "co-development",
    "option agreement", "strategic alliance", "exclusive license",
    "research collaboration", "development collaboration",
    "commercialization agreement", "royalty agreement",
]


# ── Data structure ────────────────────────────────────────────────────────────
@dataclass
class MARadarDetail:
    ticker: str

    acquirer_fit_score:     float = 0.0
    collaboration_score:    float = 0.0
    ta_activity_score:      float = 0.0
    asset_profile_score:    float = 0.0
    precedent_score:        float = 0.0
    timing_score:           float = 0.0

    raw_score:              float = 0.0
    normalised_score:       float = 0.0

    # Evidence
    matched_acquirers:      list  = field(default_factory=list)
    has_collaboration:      bool  = False
    ta_is_hot:              bool  = False
    has_premium_modality:   bool  = False
    days_to_catalyst:       int   = 0
    ma_probability:         float = math.nan

    notes: str = ""


# ── Sub-scorers ───────────────────────────────────────────────────────────────
def score_acquirer_fit(
    conditions: str,
    drug_names: str,
    sponsor: str,
    manual_acquirers: list | None = None,
) -> tuple[float, list]:
    """
    Sub-score A: How many large pharma acquirers have appetite for this TA?
    More potential acquirers = higher strategic optionality.
    Manual override for confirmed intelligence.
    """
    if manual_acquirers is not None:
        # Each known interested acquirer = +2 pts, cap at 8
        score = min(len(manual_acquirers) * 2.5, 8.0)
        return score, manual_acquirers

    text = (str(conditions) + " " + str(drug_names)).lower()
    matched = []

    for acquirer, areas in ACQUIRER_APPETITE.items():
        # Skip if the sponsor IS the acquirer (already partnered)
        if acquirer.lower() in str(sponsor).lower():
            continue
        if any(area in text for area in areas):
            matched.append(acquirer)

    # Score by number of potential acquirers
    count = len(matched)
    if count >= 6:
        score = 8.0
    elif count >= 4:
        score = 7.0
    elif count >= 3:
        score = 6.0
    elif count >= 2:
        score = 5.0
    elif count >= 1:
        score = 3.5
    else:
        score = 1.0

    return score, matched[:5]  # return top 5 matches


def score_collaboration_flag(
    recent_catalyst_8k: bool,
    summary: str,
    drug_names: str,
    manual_collaboration_flag: bool | None = None,
    manual_collaborator: str | None = None,
) -> tuple[float, bool]:
    """
    Sub-score B: Existing collaboration (0–6 pts).

    An existing collaboration with a large pharma = highest M&A predictor.
    The Gilead-Arcellx pattern: collaboration → option exercise → acquisition.
    The Novartis-Tourmaline pattern: collaboration → buyout at premium.
    Manual override when you know about a collaboration from 8-K reading.
    """
    if manual_collaboration_flag is True:
        return 6.0, True
    if manual_collaboration_flag is False:
        return 0.0, False

    text = (str(summary) + " " + str(drug_names)).lower()
    has_collab = any(kw in text for kw in COLLABORATION_KEYWORDS)

    # 8-K catalyst flag as secondary signal
    if has_collab:
        return 6.0, True
    if recent_catalyst_8k:
        return 2.0, False   # some corporate activity, not confirmed collaboration

    return 0.0, False


def score_ta_activity(conditions: str, drug_names: str) -> tuple[float, bool]:
    """
    Sub-score C: Therapeutic area M&A activity (0–5 pts).
    High activity TAs = more likely to attract strategic interest.
    """
    text = (str(conditions) + " " + str(drug_names)).lower()
    is_hot = any(ta in text for ta in HIGH_MA_TA)

    if not is_hot:
        return 1.5, False

    # Count how many hot TAs match (more overlap = more strategic value)
    hits = sum(1 for ta in HIGH_MA_TA if ta in text)
    if hits >= 3:
        return 5.0, True
    if hits >= 2:
        return 4.0, True
    return 3.0, True


def score_asset_profile(drug_names: str, conditions: str, enrollment: int | None) -> tuple[float, bool]:
    """
    Sub-score D: Asset profile attractiveness (0–5 pts).
    Premium modalities and rare disease get higher strategic value.
    """
    text = (str(drug_names) + " " + str(conditions)).lower()
    has_premium = any(mod in text for mod in PREMIUM_MODALITIES)

    score = 2.0  # base
    if has_premium:
        score += 2.5
    if any(t in text for t in ["rare disease", "orphan", "gene therapy", "CRISPR"]):
        score += 1.0   # rare/genetic commands premium multiples
    if enrollment and enrollment < 200:
        score += 0.5   # small targeted trial = precision asset = higher per-patient value

    return min(score, 5.0), has_premium


def score_precedent_premium(conditions: str, ma_probability: float) -> float:
    """
    Sub-score E: Precedent transaction premium (0–4 pts).
    Based on known M&A premium ranges by therapeutic area.
    Higher historical premiums → higher strategic optionality score.
    """
    text = str(conditions).lower()

    # Observed M&A premium ranges (30-day VWAP) by TA
    if any(t in text for t in ["rare disease", "gene therapy", "genetic"]):
        return 4.0   # rare: 80–120% premiums (Sarepta, BioMarin precedents)
    if any(t in text for t in ["oncology", "cancer", "leukemia"]):
        return 3.5   # onco: 60–100% (Karuna, Turning Point)
    if any(t in text for t in ["antiviral", "HIV", "hepatitis"]):
        return 3.0   # antiviral: 50–80% (Pharmasset, AVIR precedent)
    if any(t in text for t in ["autoimmune", "immunology", "inflammation"]):
        return 3.0   # immunology: 50–75%
    if any(t in text for t in ["neurology", "alzheimer", "parkinson"]):
        return 2.5   # neuro: 40–80% (wide range, high risk)
    return 2.0       # general pharma M&A premium


def score_ma_timing(days_to_catalyst: int, phase_str: str) -> float:
    """
    Sub-score F: M&A timing signal (0–4 pts).
    Acquirers prefer to buy BEFORE pivotal data to avoid post-data premium.
    60–180 days pre-data = peak M&A probability window.
    Phase 3 catalyst approaching = highest urgency for strategic buyers.
    """
    phase_upper = str(phase_str).upper()
    is_phase3 = "PHASE3" in phase_upper

    if not is_phase3:
        return 1.5   # lower urgency for earlier stage

    if 45 <= days_to_catalyst <= 180:
        return 4.0   # ideal acquisition window
    if 180 < days_to_catalyst <= 365:
        return 3.0   # still strategic window
    if days_to_catalyst < 45:
        return 2.0   # very near data — acquirer may wait for results
    return 1.0       # too far out


# ── Main scorer ───────────────────────────────────────────────────────────────
def compute_ma_score(
    ticker: str,
    conditions: str,
    drug_names: str,
    sponsor: str,
    summary: str,
    phase_str: str,
    days_to_catalyst: int,
    recent_catalyst_8k: bool,
    enrollment: int | None,
    ma_probability: float = math.nan,
    # Manual intelligence overrides
    manual_acquirers: list | None = None,
    manual_collaboration_flag: bool | None = None,
    manual_collaborator: str | None = None,
) -> MARadarDetail:

    detail = MARadarDetail(
        ticker=ticker,
        days_to_catalyst=days_to_catalyst,
        ma_probability=ma_probability,
    )

    # A: Acquirer fit
    a_score, acquirers = score_acquirer_fit(conditions, drug_names, sponsor, manual_acquirers)
    detail.acquirer_fit_score  = round(a_score, 2)
    detail.matched_acquirers   = acquirers

    # B: Collaboration
    b_score, has_collab = score_collaboration_flag(
        recent_catalyst_8k, summary, drug_names,
        manual_collaboration_flag, manual_collaborator
    )
    detail.collaboration_score = round(b_score, 2)
    detail.has_collaboration   = has_collab

    # C: TA activity
    c_score, ta_hot = score_ta_activity(conditions, drug_names)
    detail.ta_activity_score   = round(c_score, 2)
    detail.ta_is_hot           = ta_hot

    # D: Asset profile
    d_score, has_premium = score_asset_profile(drug_names, conditions, enrollment)
    detail.asset_profile_score = round(d_score, 2)
    detail.has_premium_modality = has_premium

    # E: Precedent premium
    e_score = score_precedent_premium(conditions, ma_probability)
    detail.precedent_score     = round(e_score, 2)

    # F: Timing
    f_score = score_ma_timing(days_to_catalyst, phase_str)
    detail.timing_score        = round(f_score, 2)

    # Raw: max = 8 + 6 + 5 + 5 + 4 + 4 = 32
    raw = a_score + b_score + c_score + d_score + e_score + f_score
    detail.raw_score        = round(raw, 3)
    detail.normalised_score = round(raw / 32 * 10, 2)

    # Notes
    notes = []
    if acquirers:
        notes.append(f"Acquirers: {', '.join(acquirers[:3])}")
    if has_collab:
        notes.append("Collaboration exists")
    if ta_hot:
        notes.append("Hot TA")
    if has_premium:
        notes.append("Premium modality")
    detail.notes = " | ".join(notes)

    return detail
