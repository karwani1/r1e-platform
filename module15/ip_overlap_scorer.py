"""
R¹E Scanner — Module 15b: IP Overlap Scorer
Converts patent intelligence into M&A precursor signal scores
and integrates with Module 9's existing collaboration database.

Scoring model (adds to M9's 120-point score):
  Mechanism overlap (acquirer patents on same MoA)   = +25 pts
  Citation (acquirer cites target patent)            = +30 pts
  Shared IP from collaboration                       = +20 pts
  Continuation in target TA                         = +15 pts
  Target patent in acquirer country                 = +10 pts
  Inventor overlap                                  = +20 pts

The combination of:
  M9 HIGH_CONVICTION (≥60/120) + Patent mechanism overlap
  = Arcellx/Tourmaline/Ventyx-level conviction signal

This is the signal that no competitor has automated because
it requires knowing BOTH the collaboration structure (M9)
AND the patent landscape simultaneously.
"""

import math
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from module15.patent_fetcher import PatentRecord

log = logging.getLogger("r1e.patents.scorer")

DATA_DIR          = Path("data")
IP_SCORES_FILE    = DATA_DIR / "ip_overlap_scores.csv"
PATENT_LANDSCAPE  = DATA_DIR / "patent_landscape.csv"


# ── IP overlap score record ───────────────────────────────────────────────────
@dataclass
class IPOverlapScore:
    target_ticker:        str
    primary_acquirer:     str   = ""
    scan_date:            str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Patent counts
    n_patents_found:      int   = 0
    n_mechanism_overlap:  int   = 0
    n_citation_overlap:   int   = 0
    n_recent_filings:     int   = 0   # filed in last 24 months

    # Individual signal scores
    mechanism_overlap_score: int = 0   # max 25
    citation_score:          int = 0   # max 30
    continuation_score:      int = 0   # max 15
    recency_bonus:           int = 0   # bonus for recent filing cluster

    # Total patent contribution
    patent_score_total:   int   = 0    # sum of above, max ~90

    # Best evidence
    best_patent_title:    str   = ""
    best_patent_date:     str   = ""
    best_signal_type:     str   = ""
    best_mechanism:       str   = ""

    # Combined with M9
    m9_score:             int   = 0
    combined_score:       int   = 0    # m9 + patent contribution
    combined_tier:        str   = ""

    # Signal
    ip_signal:            str   = ""   # STRONG / MODERATE / WEAK / NONE
    signal_rationale:     str   = ""


# ── Scoring engine ────────────────────────────────────────────────────────────
def score_patent_records(
    records:      list[PatentRecord],
    target_ticker: str,
    acquirer_name: str,
) -> IPOverlapScore:
    """
    Score a list of patent records for one acquirer-target pair.
    """
    score = IPOverlapScore(
        target_ticker=target_ticker,
        primary_acquirer=acquirer_name,
        n_patents_found=len(records),
    )

    if not records:
        score.ip_signal = "NONE"
        return score

    # Count signal types
    mechanism_records  = [r for r in records if r.mechanism_overlap]
    citation_records   = [r for r in records if r.cites_target]
    recent_records     = [r for r in records if r.is_recent]
    continuation_recs  = [r for r in records if r.is_continuation]

    score.n_mechanism_overlap = len(mechanism_records)
    score.n_citation_overlap  = len(citation_records)
    score.n_recent_filings    = len(recent_records)

    # Score mechanism overlap (max 25)
    if score.n_mechanism_overlap >= 3:
        score.mechanism_overlap_score = 25
    elif score.n_mechanism_overlap == 2:
        score.mechanism_overlap_score = 18
    elif score.n_mechanism_overlap == 1:
        score.mechanism_overlap_score = 12
    else:
        score.mechanism_overlap_score = 0

    # Score citations (max 30 — strongest signal)
    if score.n_citation_overlap >= 2:
        score.citation_score = 30
    elif score.n_citation_overlap == 1:
        score.citation_score = 22
    else:
        score.citation_score = 0

    # Continuation score (max 15)
    if continuation_recs:
        score.continuation_score = 15 if len(continuation_recs) >= 2 else 10

    # Recency bonus — recent filing cluster is bullish
    if score.n_recent_filings >= 3:
        score.recency_bonus = 10
    elif score.n_recent_filings >= 1:
        score.recency_bonus = 5

    score.patent_score_total = (
        score.mechanism_overlap_score +
        score.citation_score +
        score.continuation_score +
        score.recency_bonus
    )

    # Best evidence
    priority_records = citation_records or mechanism_records or recent_records or records
    if priority_records:
        best = priority_records[0]
        score.best_patent_title = best.title[:80]
        score.best_patent_date  = best.filing_date
        score.best_signal_type  = best.signal_type

        # Extract mechanism from signal type
        if ":" in best.signal_type:
            score.best_mechanism = best.signal_type.split(":")[1]

    # IP signal tier
    total = score.patent_score_total
    if total >= 45:
        score.ip_signal = "STRONG"
    elif total >= 25:
        score.ip_signal = "MODERATE"
    elif total >= 10:
        score.ip_signal = "WEAK"
    else:
        score.ip_signal = "NONE"

    # Signal rationale
    parts = []
    if score.n_mechanism_overlap:
        parts.append(f"{score.n_mechanism_overlap} mechanism overlap patent(s)")
    if score.n_citation_overlap:
        parts.append(f"{score.n_citation_overlap} citation overlap(s)")
    if score.n_recent_filings:
        parts.append(f"{score.n_recent_filings} recent filing(s) in last 24mo")
    if score.best_mechanism:
        parts.append(f"mechanism: {score.best_mechanism}")
    score.signal_rationale = " | ".join(parts) if parts else "General TA overlap"

    log.info(
        f"  IP score {target_ticker} ← {acquirer_name}: "
        f"total={total} [{score.ip_signal}] | "
        f"mechanism={score.n_mechanism_overlap} citation={score.n_citation_overlap}"
    )
    return score


def combine_with_m9(
    ip_score:   IPOverlapScore,
    m9_df:      pd.DataFrame = None,
) -> IPOverlapScore:
    """
    Combine IP overlap score with Module 9 M&A precursor score.
    The patent signal acts as a multiplier on M9 conviction.
    """
    m9_score = 0
    if m9_df is not None and not m9_df.empty:
        match = m9_df[m9_df["ticker"] == ip_score.target_ticker]
        if not match.empty:
            m9_score = int(match.iloc[0].get("total_score", 0) or 0)

    ip_score.m9_score      = m9_score
    ip_score.combined_score = m9_score + ip_score.patent_score_total

    # Combined tier
    combined = ip_score.combined_score
    if combined >= 90:
        ip_score.combined_tier = "EXTREME_CONVICTION"
    elif combined >= 70:
        ip_score.combined_tier = "HIGH_CONVICTION"
    elif combined >= 50:
        ip_score.combined_tier = "MODERATE"
    elif combined >= 30:
        ip_score.combined_tier = "LOW"
    else:
        ip_score.combined_tier = "SPECULATIVE"

    return ip_score


def score_all_ip_overlaps(
    records_by_pair: dict,   # {(acquirer, ticker): [PatentRecord]}
    m9_df:           pd.DataFrame = None,
) -> pd.DataFrame:
    """
    Score all acquirer-target patent pairs.
    Returns ranked DataFrame.
    """
    results = []

    for (acquirer, ticker), records in records_by_pair.items():
        score = score_patent_records(records, ticker, acquirer)
        score = combine_with_m9(score, m9_df)
        results.append(asdict(score))

    if not results:
        return pd.DataFrame()

    df = pd.DataFrame(results)
    df = df.sort_values("combined_score", ascending=False).reset_index(drop=True)

    DATA_DIR.mkdir(exist_ok=True)
    df.to_csv(IP_SCORES_FILE, index=False)
    return df
