"""
R¹E Scanner — Module 13c: Literature Signal Scorer
Converts PubMed literature signals into:
  1. A PoS adjustment for Module 2/3 (up or down from base rate)
  2. A literature_score (0–10) that feeds into Module 3 composite
  3. A publication_signal summary for the email digest

This is the bridge between the literature intelligence layer
and the existing scoring infrastructure.

Signal → Score mapping:
  STRONG_POSITIVE + high-impact journal + Phase 2/3 = +1.5 to 2.0 PoS adjustment
  POSITIVE                                           = +0.5 to 1.0 PoS adjustment
  NEUTRAL_POSITIVE                                   = +0.0 to 0.5 PoS adjustment
  NEUTRAL                                            = 0.0 (no change)
  NEUTRAL_NEGATIVE                                   = -0.5 to -1.0 PoS adjustment
  NEGATIVE                                           = -1.0 to -2.0 PoS adjustment

The adjustment is multiplicative on the odds ratio, not additive on probability —
so a prior of 62% + POSITIVE signal becomes 62% × 1.3 odds = ~67%, not 72%.
"""

import math
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from module13.pubmed_fetcher import PubMedPaper, fetch_all_papers
from module13.ci_extractor   import ClinicalStats, extract_best_stats, extract_clinical_stats

log = logging.getLogger("r1e.literature.scorer")

DATA_DIR         = Path("data")
PAPERS_FILE      = DATA_DIR / "pubmed_papers.csv"
LIT_SCORES_FILE  = DATA_DIR / "literature_scores.csv"


# ── Literature score record ───────────────────────────────────────────────────
@dataclass
class LiteratureScore:
    ticker:            str
    scan_date:         str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Paper metadata
    n_papers_found:    int   = 0
    n_clinical_trials: int   = 0
    n_phase2_3:        int   = 0
    best_pmid:         str   = ""
    best_journal:      str   = ""
    best_pub_year:     int   = 0
    best_study_type:   str   = ""
    is_high_impact:    bool  = False
    has_recent_paper:  bool  = False

    # Extracted statistics (best paper)
    response_rate:     Optional[float] = None
    hazard_ratio:      Optional[float] = None
    p_value:           Optional[float] = None
    n_patients:        Optional[int]   = None
    is_significant:    bool  = False

    # Threshold analysis
    indication_matched: str   = ""
    threshold_signal:   str   = ""
    threshold_margin:   float = math.nan

    # Signal
    literature_signal:  str   = ""
    signal_confidence:  float = 0.0
    signal_rationale:   str   = ""

    # Score output
    literature_score:   float = 5.0    # 0–10, feeds into Module 3 composite
    pos_odds_multiplier: float = 1.0   # multiplier on the PoS odds ratio
    pos_adjustment:     float = 0.0    # delta on PoS probability (for reporting)

    # For email
    pub_summary:        str   = ""


# ── Odds-based PoS adjustment ─────────────────────────────────────────────────
SIGNAL_ODDS_MULTIPLIERS = {
    "STRONG_POSITIVE":   2.00,   # doubles the odds of success
    "POSITIVE":          1.40,
    "NEUTRAL_POSITIVE":  1.15,
    "NEUTRAL":           1.00,
    "NEUTRAL_NEGATIVE":  0.80,
    "NEGATIVE":          0.55,
}

JOURNAL_MULTIPLIERS = {
    True:  1.20,   # high-impact journal = more credible
    False: 1.00,
}

STUDY_TYPE_MULTIPLIERS = {
    "PHASE3": 1.30,   # Phase 3 data is most predictive
    "PHASE2": 1.00,
    "META":   1.15,   # meta-analysis = aggregated evidence
    "PHASE1": 0.80,
    "REVIEW": 0.90,
    "OTHER":  0.85,
}

RECENCY_MULTIPLIERS = {
    True:  1.10,   # published within 180 days = most current
    False: 1.00,
}


def compute_pos_adjustment(
    prior_pos:         float,
    literature_signal: str,
    is_high_impact:    bool,
    study_type:        str,
    is_recent:         bool,
    confidence:        float,
) -> tuple[float, float, float]:
    """
    Compute PoS adjustment from literature signal.
    Returns (posterior_pos, odds_multiplier, delta).

    Uses odds ratio approach: posterior_odds = prior_odds × LR
    This is more principled than additive probability adjustment.
    """
    if math.isnan(prior_pos) or prior_pos <= 0 or prior_pos >= 1:
        return prior_pos, 1.0, 0.0

    # Base likelihood ratio from signal
    base_lr = SIGNAL_ODDS_MULTIPLIERS.get(literature_signal, 1.0)

    # Modifiers
    journal_mod   = JOURNAL_MULTIPLIERS[is_high_impact]
    study_mod     = STUDY_TYPE_MULTIPLIERS.get(study_type, 0.90)
    recency_mod   = RECENCY_MULTIPLIERS[is_recent]

    # Blend modifiers weighted by confidence
    # At low confidence, pull toward 1.0 (no update)
    full_lr = base_lr * journal_mod * study_mod * recency_mod
    blended_lr = 1.0 + (full_lr - 1.0) * confidence

    # Apply to odds
    prior_odds     = prior_pos / (1 - prior_pos)
    posterior_odds = prior_odds * blended_lr
    posterior_pos  = posterior_odds / (1 + posterior_odds)
    posterior_pos  = round(max(0.05, min(0.95, posterior_pos)), 4)

    delta = round(posterior_pos - prior_pos, 4)
    return posterior_pos, round(blended_lr, 4), delta


# ── Literature score (0–10) ───────────────────────────────────────────────────
def compute_literature_score(lit: LiteratureScore) -> float:
    """
    Convert literature signal into a 0–10 score for Module 3 composite.
    5.0 = neutral (no literature data)
    7–10 = positive signal above threshold
    0–3  = negative signal below threshold
    """
    if not lit.literature_signal:
        return 5.0

    base = {
        "STRONG_POSITIVE":   8.5,
        "POSITIVE":          7.0,
        "NEUTRAL_POSITIVE":  6.0,
        "NEUTRAL":           5.0,
        "NEUTRAL_NEGATIVE":  4.0,
        "NEGATIVE":          2.5,
    }.get(lit.literature_signal, 5.0)

    # Bonuses
    if lit.is_high_impact:   base += 0.5
    if lit.is_recent:        base += 0.3
    if lit.is_significant:   base += 0.3
    if lit.best_study_type == "PHASE3": base += 0.5

    return round(min(10.0, max(0.0, base)), 2)


# ── Main scorer ───────────────────────────────────────────────────────────────
def score_literature_for_ticker(
    ticker:     str,
    papers:     list[PubMedPaper],
    conditions: str  = "",
    prior_pos:  float = math.nan,
) -> LiteratureScore:
    """
    Score all PubMed literature for one ticker.
    """
    lit = LiteratureScore(ticker=ticker)

    if not papers:
        lit.literature_signal = "NEUTRAL"
        lit.literature_score  = 5.0
        lit.pub_summary       = "No publications found"
        return lit

    # Count paper types
    lit.n_papers_found    = len(papers)
    lit.n_clinical_trials = sum(1 for p in papers if p.is_clinical_trial)
    lit.n_phase2_3        = sum(1 for p in papers if p.study_type in ("PHASE2","PHASE3"))
    lit.has_recent_paper  = any(p.is_recent for p in papers)

    # Find best paper for signal extraction
    phase_papers = [p for p in papers if p.study_type in ("PHASE2","PHASE3","META")]
    if not phase_papers:
        phase_papers = [p for p in papers if p.is_clinical_trial]
    if not phase_papers:
        phase_papers = papers

    # Pick best paper: prefer high-impact, recent, Phase 2/3
    def paper_score(p):
        s = 0
        if p.study_type == "PHASE3": s += 10
        elif p.study_type == "PHASE2": s += 7
        elif p.study_type == "META":   s += 5
        if p.is_high_impact: s += 5
        if p.is_recent:      s += 3
        if p.is_rct:         s += 2
        return s

    best_paper = max(phase_papers, key=paper_score)

    lit.best_pmid       = best_paper.pmid
    lit.best_journal    = best_paper.journal
    lit.best_pub_year   = best_paper.pub_year
    lit.best_study_type = best_paper.study_type
    lit.is_high_impact  = best_paper.is_high_impact

    # Extract stats from best paper
    if best_paper.abstract:
        stats = extract_clinical_stats(
            pmid=best_paper.pmid,
            ticker=ticker,
            abstract=best_paper.abstract,
            conditions=conditions,
        )
        lit.response_rate      = stats.response_rate
        lit.hazard_ratio       = stats.hazard_ratio
        lit.p_value            = stats.p_value
        lit.n_patients         = stats.n_patients
        lit.is_significant     = stats.is_significant
        lit.indication_matched = stats.indication_matched
        lit.threshold_signal   = stats.threshold_signal
        lit.threshold_margin   = stats.threshold_margin
        lit.literature_signal  = stats.literature_signal
        lit.signal_confidence  = stats.confidence
        lit.signal_rationale   = stats.signal_rationale
    else:
        lit.literature_signal = "NEUTRAL"
        lit.signal_confidence = 0.3
        lit.signal_rationale  = "Abstract unavailable"

    # Compute PoS adjustment
    if not math.isnan(prior_pos):
        posterior, multiplier, delta = compute_pos_adjustment(
            prior_pos         = prior_pos,
            literature_signal = lit.literature_signal,
            is_high_impact    = lit.is_high_impact,
            study_type        = lit.best_study_type,
            is_recent         = lit.has_recent_paper,
            confidence        = lit.signal_confidence,
        )
        lit.pos_odds_multiplier = multiplier
        lit.pos_adjustment      = delta

    # Literature score
    lit.literature_score = compute_literature_score(lit)

    # Publication summary for email
    rr_str = f"RR {lit.response_rate:.0%}" if lit.response_rate else ""
    hr_str = f"HR {lit.hazard_ratio:.2f}" if lit.hazard_ratio else ""
    sig_str = "p<0.05" if lit.is_significant else ""
    parts = [x for x in [rr_str, hr_str, sig_str] if x]
    data_str = ", ".join(parts) if parts else "data extracted"

    lit.pub_summary = (
        f"{lit.n_papers_found} papers ({lit.n_phase2_3} Phase 2/3) | "
        f"{lit.best_study_type} in {lit.best_journal[:30]} ({lit.best_pub_year}) | "
        f"{data_str} | {lit.literature_signal}"
    )

    log.info(
        f"  {ticker}: {lit.literature_signal} | "
        f"score {lit.literature_score:.1f}/10 | "
        f"PoS adj {lit.pos_adjustment:+.0%} | "
        f"{lit.n_phase2_3} Phase 2/3 papers"
    )
    return lit


def score_all_literature(
    papers_by_ticker: dict[str, list[PubMedPaper]],
    scores_df:        pd.DataFrame = None,
) -> pd.DataFrame:
    """
    Score literature for all tickers.
    Returns DataFrame of LiteratureScore records.
    """
    # Build prior PoS lookup
    pos_lookup = {}
    if scores_df is not None and not scores_df.empty:
        for _, row in scores_df.iterrows():
            t = str(row.get("ticker",""))
            p = float(row.get("r1e_pos_estimate", math.nan) or math.nan)
            if t and not math.isnan(p):
                pos_lookup[t] = p

    # Conditions lookup
    cond_lookup = {}
    if scores_df is not None and not scores_df.empty:
        for _, row in scores_df.iterrows():
            t = str(row.get("ticker",""))
            c = str(row.get("conditions","") or "")
            if t:
                cond_lookup[t] = c

    results = []
    for ticker, papers in papers_by_ticker.items():
        lit = score_literature_for_ticker(
            ticker=ticker,
            papers=papers,
            conditions=cond_lookup.get(ticker, ""),
            prior_pos=pos_lookup.get(ticker, math.nan),
        )
        results.append(asdict(lit))

    df = pd.DataFrame(results)
    df = df.sort_values("literature_score", ascending=False).reset_index(drop=True)

    DATA_DIR.mkdir(exist_ok=True)
    df.to_csv(LIT_SCORES_FILE, index=False)
    return df
