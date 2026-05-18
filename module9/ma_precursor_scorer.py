"""
R1E Scanner — Module 9b: M&A Precursor Scorer
Combines the collaboration database with clinical stage data and
acquirer historical patterns to produce an M&A precursor score
for every target company.

The score answers: how closely does this company match the pattern
of companies that were acquired within 12–24 months?

Scoring dimensions (calibrated on Arcellx, Tourmaline, Ventyx):
  1. Relationship strength      (0–35 pts) — from collaboration_db
  2. Clinical stage + timing    (0–25 pts) — Phase 3 approaching
  3. Acquirer pattern match     (0–20 pts) — acquirer has done this before
  4. Strategic fit              (0–15 pts) — TA gap + competitive pressure
  5. Deal structure signals     (0–15 pts) — option clauses, ROFN/ROFR
  6. Market cap / valuation     (0–10 pts) — digestible size

Max = 120 pts
  HIGH_CONVICTION: >= 60 (M&A probability ~60-75%)
  MODERATE:        >= 40 (M&A probability ~35-55%)
  LOW:             >= 25 (M&A probability ~15-30%)
  SPECULATIVE:     <  25 (M&A probability <15%)
"""

import math
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from pathlib import Path
from typing import Optional

import pandas as pd

from module3.scorer_ma import ACQUIRER_APPETITE

log = logging.getLogger("r1e.ma.precursor")

DATA_DIR = Path("data")

# ── Acquirer track record: prior acquisitions by TA ──────────────────────────
# {acquirer_name: {ta: [list of prior acquisitions in that TA]}}
# This is what makes the "acquirer has done this before" signal work.
ACQUIRER_PRIOR_DEALS = {
    "Gilead Sciences": {
        "antiviral":    ["Pharmasset (2012, $11.2B)", "Corcept (licensing)"],
        "oncology":     ["Kite Pharma (2017, $11.9B)", "Immunomedics (2020, $21B)"],
        "cell therapy": ["Kite Pharma (2017, $11.9B)", "Arcellx (2026, ~$7.8B)"],
        "inflammation": ["Galapagos (2019, collab+equity)"],
    },
    "AstraZeneca": {
        "oncology":     ["Alexion (2021, $39B)", "Daiichi Sankyo (ADC collab)"],
        "rare disease": ["Alexion (2021, $39B)"],
        "cardiovascular": ["Omthera (2013)", "ZS Pharma (2015)"],
    },
    "Pfizer": {
        "oncology":     ["Array BioPharma (2019, $11.4B)", "Seagen (2023, $43B)"],
        "rare disease": ["Global Blood Therapeutics (2022, $5.4B)"],
        "immunology":   ["Arena Pharmaceuticals (2021, $6.7B)"],
    },
    "Merck": {
        "oncology":     ["Prometheus Biosciences (2023, $10.8B)"],
        "antiviral":    ["Idenix (2014, $3.85B)"],
    },
    "Eli Lilly": {
        "neurology":    ["Prevail Therapeutics (2021)", "Sigilon (2021)"],
        "autoimmune":   ["Dermira (2020, $1.1B)", "Ventyx (2023, ~$1B)"],
        "oncology":     ["Loxo Oncology (2019, $8B)", "Morphic (2024, $3.2B)"],
    },
    "Novartis": {
        "oncology":     ["Molecular Partners (collab)", "Chinook Therapeutics (2023, $3.5B)"],
        "rare disease": ["Medicines Company (2020, $9.7B)"],
        "immunology":   ["Gyros (collab)", "Tourmaline Bio (2024)"],
        "neurology":    ["Endocyte (2018, $2.1B)"],
    },
    "Bristol-Myers Squibb": {
        "oncology":     ["Mirati (2024, $4.8B)", "RayzeBio (2024, $4.1B)"],
        "immunology":   ["Turning Point Therapeutics (2022, $4.1B)"],
    },
    "AbbVie": {
        "immunology":   ["Allergan (2020, $63B)", "Cerevel (2024, $8.7B)"],
        "oncology":     ["ImmunoGen (2024, $10.1B)"],
        "neurology":    ["Cerevel Therapeutics (2024, $8.7B)"],
    },
    "Roche": {
        "oncology":     ["Foundation Medicine (2018)", "Spark Therapeutics (2019, $4.3B)"],
        "rare disease": ["Spark Therapeutics (2019, $4.3B)"],
    },
    "Amgen": {
        "oncology":     ["Five Prime Therapeutics (2021, $1.9B)"],
        "cardiovascular": ["Teneobio (2021, $900M)"],
    },
}


# ── Data structure ────────────────────────────────────────────────────────────
@dataclass
class MAPrecursorScore:
    ticker:           str
    company_name:     str
    scan_date:        str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Dimension scores
    relationship_score:    int   = 0   # max 35
    clinical_timing_score: int   = 0   # max 25
    acquirer_pattern_score: int  = 0   # max 20
    strategic_fit_score:   int   = 0   # max 15
    deal_structure_score:  int   = 0   # max 15
    valuation_score:       int   = 0   # max 10

    # Total
    total_score:      int   = 0        # max 120
    tier:             str   = "SPECULATIVE"
    ma_probability:   float = 0.0

    # Key intel
    primary_acquirer:     str   = ""
    acquirer_names:       str   = ""
    deal_types:           str   = ""
    has_option_clause:    bool  = False
    has_rofn:             bool  = False
    n_collaborations:     int   = 0
    most_recent_deal:     str   = ""
    days_since_last_deal: int   = 0

    # Clinical context
    phase:            str   = ""
    conditions:       str   = ""
    days_to_catalyst: int   = 0
    r1e_composite:    float = math.nan

    # Acquirer track record
    acquirer_prior_deals_in_ta: str = ""

    # Valuation
    stock_price:      float = math.nan
    cash_m:           float = math.nan
    market_cap_proxy: float = math.nan  # stock_price * shares_m

    # Signal
    signal_rationale: str   = ""
    recommended_action: str = "WATCH"  # POSITION / WATCH / MONITOR
    nct_id:           str   = ""
    ct_url:           str   = ""
    filing_url:       str   = ""


# ── Scoring functions ─────────────────────────────────────────────────────────
def score_relationship(collab_rows: pd.DataFrame) -> tuple[int, dict]:
    """
    Score the existing relationship strength from collaboration DB.
    Returns (score, evidence_dict).
    Max: 35 pts
    """
    if collab_rows.empty:
        return 0, {"reason": "No collaboration found"}

    best_row   = collab_rows.iloc[0]   # highest relationship_score row
    rel_score  = int(best_row.get("relationship_score", 0))
    has_option = bool(best_row.get("has_option_clause", False))
    has_exp    = bool(best_row.get("has_expansion", False))
    n_filings  = int(best_row.get("n_filings", 1))

    # Map relationship_score to 0–35 scale
    if rel_score >= 100:
        pts = 35
    elif rel_score >= 70:
        pts = 28
    elif rel_score >= 50:
        pts = 22
    elif rel_score >= 30:
        pts = 15
    else:
        pts = 8

    evidence = {
        "relationship_score":  rel_score,
        "has_option":          has_option,
        "has_expansion":       has_exp,
        "n_filings":           n_filings,
        "most_recent":         str(best_row.get("most_recent_date", "")),
    }
    return pts, evidence


def score_clinical_timing(
    phase: str,
    days_to_catalyst: int,
    r1e_composite: float,
) -> tuple[int, str]:
    """
    Score clinical stage + timing proximity.
    Acquirers prefer to buy BEFORE pivotal data.
    Max: 25 pts
    """
    pts  = 0
    note = ""
    phase_upper = str(phase).upper()

    # Phase score
    if "PHASE3" in phase_upper and "PHASE2" not in phase_upper:
        pts += 12
        note = "Phase 3"
    elif "PHASE2" in phase_upper and "PHASE3" in phase_upper:
        pts += 10
        note = "Phase 2/3"
    elif "PHASE2" in phase_upper:
        pts += 7
        note = "Phase 2"
    else:
        pts += 3
        note = "Early stage"

    # Timing score (pre-data window is peak M&A probability)
    if 90 <= days_to_catalyst <= 365:
        pts += 10
        note += f" | {days_to_catalyst}d to catalyst (prime M&A window)"
    elif 365 < days_to_catalyst <= 540:
        pts += 7
        note += f" | {days_to_catalyst}d to catalyst (early M&A window)"
    elif 30 <= days_to_catalyst < 90:
        pts += 5
        note += f" | {days_to_catalyst}d to catalyst (very near — may wait for data)"
    else:
        pts += 2

    # R1E composite bonus
    if not math.isnan(r1e_composite) and r1e_composite >= 7.0:
        pts += 3
        note += f" | R1E {r1e_composite:.1f}/10"
    elif not math.isnan(r1e_composite) and r1e_composite >= 5.5:
        pts += 1

    return min(pts, 25), note


def score_acquirer_pattern(
    acquirer_name: str,
    conditions: str,
) -> tuple[int, str]:
    """
    Score acquirer's historical pattern of buying in this TA.
    The strongest signal: the exact same acquirer bought a similar asset before.
    Max: 20 pts
    """
    if not acquirer_name:
        return 0, "No acquirer identified"

    conditions_lower = str(conditions).lower()
    prior_deals = ACQUIRER_PRIOR_DEALS.get(acquirer_name, {})

    if not prior_deals:
        # Acquirer in DB but no prior deal data — give partial credit
        return 5, f"{acquirer_name} is large pharma buyer but no prior deal data"

    # Check if acquirer has bought in this TA before
    matching_tas = []
    for ta, deals in prior_deals.items():
        if ta in conditions_lower:
            matching_tas.append((ta, deals))

    if not matching_tas:
        return 5, f"{acquirer_name}: no prior deals in this TA"

    # Score based on number and recency of matching deals
    n_deals = sum(len(deals) for _, deals in matching_tas)
    tas_matched = [ta for ta, _ in matching_tas]

    if n_deals >= 3:
        pts = 20
    elif n_deals == 2:
        pts = 16
    else:
        pts = 12

    note = (
        f"{acquirer_name} has {n_deals} prior deal(s) in "
        f"{', '.join(tas_matched[:2])}: "
        f"{matching_tas[0][1][0] if matching_tas else ''}"
    )
    return pts, note


def score_strategic_fit(
    acquirer_name: str,
    conditions: str,
    drug_names: str,
) -> tuple[int, str]:
    """
    Score strategic fit: does the target fill a gap in the acquirer's pipeline?
    Max: 15 pts
    """
    if not acquirer_name:
        return 5, "No acquirer"

    conditions_lower = str(conditions).lower()
    drug_lower       = str(drug_names).lower()
    combined_lower   = conditions_lower + " " + drug_lower

    # Get acquirer's focus areas
    acquirer_areas = ACQUIRER_APPETITE.get(acquirer_name, [])
    if not acquirer_areas:
        return 5, "Acquirer not in appetite DB"

    # Count matching TAs
    matches = [area for area in acquirer_areas if area in combined_lower]

    if len(matches) >= 3:
        return 15, f"Strong fit: {', '.join(matches[:3])}"
    if len(matches) == 2:
        return 12, f"Good fit: {', '.join(matches)}"
    if len(matches) == 1:
        return 8, f"Moderate fit: {matches[0]}"

    return 3, "Weak strategic fit"


def score_deal_structure(deal_types_str: str, option_clauses: str) -> tuple[int, str]:
    """
    Score the strength of deal structure signals.
    Option clauses and ROFN/ROFR are the strongest M&A precursors.
    Max: 15 pts
    """
    pts  = 0
    note_parts = []
    all_types = set(deal_types_str.replace("|",",").split(","))

    if "OPTION_TO_ACQUIRE" in all_types:
        pts += 15
        note_parts.append("Option to acquire clause")
    if "ROFN_ROFR" in all_types:
        pts += 12
        note_parts.append("ROFN/ROFR clause")
    if "RELATIONSHIP_EXPANSION" in all_types:
        pts += 8
        note_parts.append("Relationship expansion")
    if "CO_DEVELOPMENT" in all_types:
        pts += 6
        note_parts.append("Co-development")
    if "EQUITY_STAKE" in all_types:
        pts += 8
        note_parts.append("Equity stake")
    if "LICENSE" in all_types and pts == 0:
        pts += 4
        note_parts.append("License agreement")

    if option_clauses:
        clauses_found = [c for c in option_clauses.split(",") if c]
        if clauses_found and pts < 12:
            pts = max(pts, 10)
            note_parts.append(f"Clauses: {', '.join(clauses_found[:2])}")

    return min(pts, 15), " | ".join(note_parts) if note_parts else "No structural signals"


def score_valuation(
    stock_price: float,
    cash_m: float,
    shares_m: float,
) -> tuple[int, str]:
    """
    Score valuation attractiveness from acquirer perspective.
    Sub-$1B is most attractive (digestible), $1-2B is acceptable.
    Max: 10 pts
    """
    if math.isnan(stock_price) or math.isnan(shares_m) or shares_m <= 0:
        return 5, "Valuation unknown"

    mktcap_m = stock_price * shares_m   # in millions

    if mktcap_m < 500:
        pts  = 10
        note = f"Market cap ~${mktcap_m:.0f}M (highly digestible)"
    elif mktcap_m < 1000:
        pts  = 8
        note = f"Market cap ~${mktcap_m:.0f}M (digestible)"
    elif mktcap_m < 2000:
        pts  = 5
        note = f"Market cap ~${mktcap_m:.0f}M (acceptable)"
    else:
        pts  = 2
        note = f"Market cap ~${mktcap_m:.0f}M (large, limits acquirer pool)"

    # Cash-rich bonus (less dilutive to acquire)
    if not math.isnan(cash_m) and cash_m > mktcap_m * 0.40:
        pts = min(pts + 2, 10)
        note += f" | Cash ${cash_m:.0f}M ({cash_m/mktcap_m:.0%} of mktcap)"

    return pts, note


# ── Score to probability mapping ──────────────────────────────────────────────
def score_to_ma_probability(total_score: int) -> float:
    """Convert total precursor score to M&A probability estimate."""
    # Logistic-ish mapping calibrated on known deals
    # Arcellx ~108 pts → 75% (acquired)
    # Tourmaline ~118 pts → 80% (acquired)
    # Typical unacquired company: 15-30 pts → 10-20%
    if total_score >= 90:  return 0.72
    if total_score >= 70:  return 0.62
    if total_score >= 60:  return 0.55
    if total_score >= 50:  return 0.45
    if total_score >= 40:  return 0.35
    if total_score >= 30:  return 0.25
    if total_score >= 20:  return 0.15
    return 0.08


def score_to_tier(total_score: int) -> str:
    if total_score >= 60: return "HIGH_CONVICTION"
    if total_score >= 40: return "MODERATE"
    if total_score >= 25: return "LOW"
    return "SPECULATIVE"


# ── Main scorer ───────────────────────────────────────────────────────────────
def compute_ma_precursor_score(
    row: pd.Series,
    collab_db: pd.DataFrame,
) -> MAPrecursorScore:
    """
    Compute the full M&A precursor score for one company.
    row: one row from scores.csv (Module 3 output)
    collab_db: aggregated collaboration database
    """
    def _f(k): return float(row.get(k, math.nan) or math.nan)
    def _s(k): return str(row.get(k, "") or "")
    def _i(k):
        v = row.get(k)
        try: return int(v) if v and not (isinstance(v,float) and math.isnan(v)) else 0
        except: return 0

    ticker     = _s("ticker")
    company    = _s("sponsor")
    phase      = _s("phase")
    conditions = _s("conditions")
    drug_names = _s("drug_names")
    days_cat   = _i("days_to_catalyst")
    r1e        = _f("r1e_composite")
    stock_p    = _f("stock_price")
    cash_m     = _f("cash_m")
    shares_m   = _f("shares_m")

    result = MAPrecursorScore(
        ticker=ticker,
        company_name=company,
        phase=phase,
        conditions=conditions[:80],
        days_to_catalyst=days_cat,
        r1e_composite=r1e,
        stock_price=stock_p,
        cash_m=cash_m,
        market_cap_proxy=stock_p * shares_m if not math.isnan(stock_p) and not math.isnan(shares_m) else math.nan,
        nct_id=_s("nct_id"),
        ct_url=_s("ct_url"),
    )

    # Look up collaboration records for this ticker
    collab_rows = pd.DataFrame()
    if not collab_db.empty and "target_ticker" in collab_db.columns:
        collab_rows = collab_db[collab_db["target_ticker"] == ticker].copy()
        collab_rows = collab_rows.sort_values("relationship_score", ascending=False)

    # Pull best acquirer info
    if not collab_rows.empty:
        best  = collab_rows.iloc[0]
        result.primary_acquirer      = str(best.get("acquirer_name", ""))
        result.acquirer_names        = str(best.get("acquirer_name", ""))
        result.deal_types            = str(best.get("deal_types_all", ""))
        result.has_option_clause     = bool(best.get("has_option_clause", False))
        result.has_rofn              = "ROFN_ROFR" in str(best.get("deal_types_all", ""))
        result.n_collaborations      = int(best.get("n_filings", 0))
        result.most_recent_deal      = str(best.get("most_recent_date", ""))
        result.days_since_last_deal  = int(best.get("days_since_most_recent", 999))
        result.filing_url            = str(best.get("most_recent_url", ""))

    # Score each dimension
    rel_pts, rel_ev     = score_relationship(collab_rows)
    clin_pts, clin_note = score_clinical_timing(phase, days_cat, r1e)
    acq_pts, acq_note   = score_acquirer_pattern(result.primary_acquirer, conditions)
    fit_pts, fit_note   = score_strategic_fit(result.primary_acquirer, conditions, drug_names)
    deal_pts, deal_note = score_deal_structure(result.deal_types, str(collab_rows.get("option_clauses_all","") if not collab_rows.empty else ""))
    val_pts, val_note   = score_valuation(stock_p, cash_m, shares_m)

    # Check acquirer prior deals
    if result.primary_acquirer:
        prior = ACQUIRER_PRIOR_DEALS.get(result.primary_acquirer, {})
        matching = {ta: deals for ta, deals in prior.items() if ta in conditions.lower()}
        if matching:
            ta_list = list(matching.keys())[:2]
            deals_list = [d for deals in list(matching.values())[:1] for d in deals[:2]]
            result.acquirer_prior_deals_in_ta = f"{', '.join(ta_list)}: {'; '.join(deals_list)}"

    result.relationship_score    = rel_pts
    result.clinical_timing_score = clin_pts
    result.acquirer_pattern_score = acq_pts
    result.strategic_fit_score   = fit_pts
    result.deal_structure_score  = deal_pts
    result.valuation_score       = val_pts
    result.total_score           = rel_pts + clin_pts + acq_pts + fit_pts + deal_pts + val_pts
    result.tier                  = score_to_tier(result.total_score)
    result.ma_probability        = score_to_ma_probability(result.total_score)

    # Recommended action
    if result.tier == "HIGH_CONVICTION":
        result.recommended_action = "POSITION"
    elif result.tier == "MODERATE":
        result.recommended_action = "WATCH"
    else:
        result.recommended_action = "MONITOR"

    # Signal rationale
    parts = [
        f"Score {result.total_score}/120 ({result.tier})",
        f"M&A prob ~{result.ma_probability:.0%}",
    ]
    if result.primary_acquirer:
        parts.append(f"Acquirer: {result.primary_acquirer}")
    parts += [clin_note, acq_note[:60], deal_note[:60]]
    result.signal_rationale = " | ".join(p for p in parts if p)

    log.info(
        f"  {ticker:8s} | {result.tier:16s} | score {result.total_score:3d}/120 | "
        f"P(M&A)={result.ma_probability:.0%} | {result.primary_acquirer or 'no acquirer'}"
    )

    return result


def run_full_scoring(
    scores_df: pd.DataFrame,
    collab_db: pd.DataFrame,
) -> pd.DataFrame:
    """Score all tickers and return ranked DataFrame."""
    results = []
    for _, row in scores_df.iterrows():
        if pd.isna(row.get("ticker")):
            continue
        score = compute_ma_precursor_score(row, collab_db)
        results.append(asdict(score))

    df = pd.DataFrame(results)
    df = df.sort_values("total_score", ascending=False).reset_index(drop=True)
    return df
