"""
R1E Scanner — Module 3d: Capital Structure & Downside Floor Scorer
Weight: 15% of composite score

Scores the quality of the downside floor — how much is protected
if the binary event is negative.

The insight: a name with $4/share in cash trading at $5.40 has a very
different risk profile from a name with $0.50/share in cash at $5.40.
The first limits your loss to ~17%; the second risks an 80%+ drawdown.

Sub-dimensions:
  A. Cash runway (months to next fundraise)    (8 pts max)
  B. Cash floor vs current price ratio         (8 pts max)
  C. Dilution risk                             (5 pts max — penalty zone)
  D. Capital structure quality                 (4 pts max)
  E. Post-catalyst runway                      (5 pts max)

Raw score out of 30 → normalised to 0–10.
"""

import math
import logging
from dataclasses import dataclass

log = logging.getLogger("r1e.scorer.capital")

# Burn rate benchmarks (monthly, in $M) by development stage
BURN_RATE_BENCHMARKS = {
    "PHASE3":       4.0,    # Phase 3 company: ~$4M/month average
    "PHASE2/PHASE3": 3.0,
    "PHASE2":       2.0,
    "DEFAULT":      2.5,
}


@dataclass
class CapitalScoreDetail:
    ticker: str

    runway_score:     float = 0.0
    floor_ratio_score: float = 0.0
    dilution_score:   float = 0.0   # can be negative
    structure_score:  float = 0.0
    post_catalyst_score: float = 0.0

    raw_score:        float = 0.0
    normalised_score: float = 0.0

    # Evidence
    cash_m:           float = math.nan
    shares_m:         float = math.nan
    cash_per_share:   float = math.nan
    estimated_burn_m: float = math.nan
    runway_months:    float = math.nan
    floor_ratio:      float = math.nan   # cash/share ÷ stock_price

    notes: str = ""


# ── Sub-scorers ──────────────────────────────────────────────────────────────
def score_runway(
    cash_m: float,
    phase_str: str,
    manual_burn_rate_m: float | None = None,
) -> tuple[float, float, float]:
    """
    Sub-score A: Cash runway (0–8 pts).
    Estimates monthly burn from phase benchmarks unless manual burn provided.
    Returns (score, estimated_burn_monthly, runway_months).
    """
    if math.isnan(cash_m) or cash_m <= 0:
        return 2.0, math.nan, math.nan   # unknown — neutral-ish

    # Determine burn rate
    if manual_burn_rate_m is not None and not math.isnan(manual_burn_rate_m):
        burn = manual_burn_rate_m
    else:
        phase_upper = str(phase_str).upper()
        if "PHASE3" in phase_upper and "PHASE2" not in phase_upper:
            burn = BURN_RATE_BENCHMARKS["PHASE3"]
        elif "PHASE2" in phase_upper and "PHASE3" in phase_upper:
            burn = BURN_RATE_BENCHMARKS["PHASE2/PHASE3"]
        elif "PHASE2" in phase_upper:
            burn = BURN_RATE_BENCHMARKS["PHASE2"]
        else:
            burn = BURN_RATE_BENCHMARKS["DEFAULT"]

    runway = cash_m / burn  # months

    if runway >= 36:
        score = 8.0    # 3+ years — no near-term dilution risk
    elif runway >= 24:
        score = 7.0    # 2 years
    elif runway >= 18:
        score = 6.0    # 18 months — safe through a Phase 3 readout
    elif runway >= 12:
        score = 4.5    # 1 year — borderline for catalyst window
    elif runway >= 6:
        score = 2.5    # 6 months — dilution before catalyst is real risk
    else:
        score = 0.5    # critical — may need to raise before data

    return score, burn, runway


def score_cash_floor_ratio(
    cash_per_share: float,
    stock_price: float,
) -> tuple[float, float]:
    """
    Sub-score B: Cash floor as % of stock price (0–8 pts).
    High ratio = better downside protection = higher score.

    AVIR example: $3.58 cash / $5.40 stock = 66% protected.
    That is excellent downside protection and should score ~7.5.
    """
    if math.isnan(cash_per_share) or math.isnan(stock_price) or stock_price <= 0:
        return 3.0, math.nan   # neutral default

    ratio = cash_per_share / stock_price

    if ratio >= 0.80:
        score = 8.0    # >80% of price is cash — near-net-cash
    elif ratio >= 0.65:
        score = 7.0    # 65–80% protected (AVIR territory: excellent)
    elif ratio >= 0.50:
        score = 6.0    # 50–65% protected
    elif ratio >= 0.35:
        score = 4.5    # 35–50%
    elif ratio >= 0.20:
        score = 3.0    # 20–35%
    else:
        score = 1.5    # <20% protected — high downside risk

    return score, ratio


def score_dilution_risk(
    runway_months: float,
    shares_m: float,
    cash_m: float,
    days_to_catalyst: int,
) -> float:
    """
    Sub-score C: Dilution risk (0 to -5 pts).
    If the company may need to raise capital before or after the catalyst,
    existing shareholders face dilution — which compresses the upside.

    This is a penalty-only dimension.
    """
    if math.isnan(runway_months):
        return 0.0   # can't assess

    # Risk: runway < catalyst window + 6 months
    catalyst_months = max(days_to_catalyst / 30, 0) if days_to_catalyst else 0
    buffer_needed   = catalyst_months + 6   # need runway through catalyst + 6 months

    if runway_months >= buffer_needed + 12:
        return 0.0    # no dilution risk

    shortfall = buffer_needed - runway_months
    if shortfall > 12:
        return -5.0   # severe: likely to raise before catalyst
    if shortfall > 6:
        return -3.0
    if shortfall > 0:
        return -1.5
    return 0.0


def score_capital_structure(
    cash_m: float,
    shares_m: float,
    has_debt: bool = False,
    manual_structure_score: float | None = None,
) -> float:
    """
    Sub-score D: Capital structure quality (0–4 pts).
    No-debt biotech with clean share structure scores highest.
    """
    if manual_structure_score is not None:
        return float(manual_structure_score)

    if math.isnan(cash_m) or math.isnan(shares_m):
        return 2.0   # neutral

    score = 4.0
    if has_debt:
        score -= 1.5   # debt = cash leakage + covenant risk
    # Share count sanity: >500M shares = heavy dilution history
    if shares_m > 500:
        score -= 1.0
    elif shares_m > 200:
        score -= 0.5

    return max(score, 0.0)


def score_post_catalyst_runway(runway_months: float, days_to_catalyst: int) -> float:
    """
    Sub-score E: Runway after catalyst (0–5 pts).
    Even on a positive result, the company needs cash to commercialise
    or survive a partnership negotiation.
    """
    if math.isnan(runway_months):
        return 2.0

    catalyst_months = max(days_to_catalyst / 30, 0) if days_to_catalyst else 0
    post_catalyst   = runway_months - catalyst_months

    if post_catalyst >= 24:
        return 5.0
    if post_catalyst >= 18:
        return 4.0
    if post_catalyst >= 12:
        return 3.0
    if post_catalyst >= 6:
        return 2.0
    return 0.5   # dangerously thin post-catalyst runway


# ── Main scorer ───────────────────────────────────────────────────────────────
def compute_capital_score(
    ticker: str,
    cash_m: float,
    shares_m: float,
    stock_price: float,
    phase_str: str,
    days_to_catalyst: int,
    has_debt: bool = False,
    manual_burn_rate_m: float | None = None,
    manual_structure_score: float | None = None,
) -> CapitalScoreDetail:

    detail = CapitalScoreDetail(
        ticker=ticker,
        cash_m=cash_m,
        shares_m=shares_m,
    )

    # Cash per share
    if not math.isnan(cash_m) and not math.isnan(shares_m) and shares_m > 0:
        detail.cash_per_share = round(cash_m / shares_m, 4)
    else:
        detail.cash_per_share = math.nan

    # A: Runway
    a_score, burn, runway = score_runway(cash_m, phase_str, manual_burn_rate_m)
    detail.runway_score     = round(a_score, 2)
    detail.estimated_burn_m = burn
    detail.runway_months    = round(runway, 1) if not math.isnan(runway) else math.nan

    # B: Floor ratio
    b_score, floor_ratio = score_cash_floor_ratio(detail.cash_per_share, stock_price)
    detail.floor_ratio_score = round(b_score, 2)
    detail.floor_ratio       = round(floor_ratio, 3) if not math.isnan(floor_ratio) else math.nan

    # C: Dilution risk
    c_penalty = score_dilution_risk(runway, shares_m, cash_m, days_to_catalyst)
    detail.dilution_score = round(c_penalty, 2)

    # D: Capital structure
    d_score = score_capital_structure(cash_m, shares_m, has_debt, manual_structure_score)
    detail.structure_score = round(d_score, 2)

    # E: Post-catalyst runway
    e_score = score_post_catalyst_runway(runway, days_to_catalyst)
    detail.post_catalyst_score = round(e_score, 2)

    # Raw: max = 8 + 8 + 0 + 4 + 5 = 25 (penalty can reduce to ~15)
    raw = a_score + b_score + c_penalty + d_score + e_score
    detail.raw_score        = round(raw, 3)
    detail.normalised_score = round(max(0.0, min(raw / 25 * 10, 10.0)), 2)

    # Notes
    notes = []
    if not math.isnan(cash_m):
        notes.append(f"Cash ${cash_m:.0f}M")
    if not math.isnan(runway):
        notes.append(f"{runway:.0f}mo runway")
    if not math.isnan(floor_ratio):
        notes.append(f"Floor {floor_ratio:.0%} of price")
    if c_penalty < -1:
        notes.append(f"Dilution risk {c_penalty:.1f}pt penalty")
    detail.notes = " | ".join(notes)

    return detail
