"""
R1E Scanner — Module 3b: Options Mispricing Scorer
Weight: 25% of composite score

Scores the degree of mispricing in the options market relative to
the R¹E clinical PoS estimate. High score = large alpha opportunity.

Sub-dimensions:
  A. PoS gap magnitude               (10 pts max)
  B. Expected value multiple         (8 pts max)
  C. IV rank (tactical entry timing) (6 pts max)
  D. Liquidity (tradeability)        (4 pts max — penalty zone for illiquid)
  E. Smart money OI signal           (4 pts max)
  F. Options structure signal        (4 pts max — call skew vs put skew)

Raw score out of 36 → normalised to 0–10.
"""

import math
import logging
from dataclasses import dataclass

log = logging.getLogger("r1e.scorer.options")


@dataclass
class OptionsMispricingDetail:
    ticker: str

    pos_gap_score:       float = 0.0
    ev_score:            float = 0.0
    iv_rank_score:       float = 0.0
    liquidity_score:     float = 0.0
    smart_money_score:   float = 0.0
    options_struct_score: float = 0.0

    raw_score:           float = 0.0
    normalised_score:    float = 0.0

    # Evidence
    pos_gap:             float = math.nan
    ev_multiple:         float = math.nan
    iv_rank:             float = math.nan
    spread_quality:      str   = "unknown"
    call_put_ratio:      float = math.nan
    signal:              str   = ""
    notes:               str   = ""


# ── Sub-scorers ───────────────────────────────────────────────────────────────
def score_pos_gap(pos_gap: float) -> float:
    """
    Sub-score A: PoS gap (0–10 pts).
    The primary alpha signal. Larger positive gap = higher score.
    Negative gap (market overpricing) = penalty.

    Calibrated on our AVIR work: gap of 0.29 (67% R1E vs 38% implied)
    should produce a strong-buy signal, ~8–9/10 on this dimension.
    """
    if math.isnan(pos_gap):
        return 3.0   # neutral default when no data

    if pos_gap >= 0.35:
        return 10.0  # extreme mispricing — market at <30% vs our 65%+
    if pos_gap >= 0.25:
        return 8.5   # strong: AVIR territory (67% vs 38%)
    if pos_gap >= 0.18:
        return 7.0   # meaningful gap
    if pos_gap >= 0.10:
        return 5.5   # moderate gap
    if pos_gap >= 0.05:
        return 4.0   # slight underpricing
    if pos_gap >= -0.05:
        return 3.0   # fairly priced
    if pos_gap >= -0.15:
        return 1.5   # overpriced
    return 0.5       # significantly overpriced


def score_ev_multiple(ev_long_equity: float, ev_long_call: float) -> float:
    """
    Sub-score B: Expected value multiple (0–8 pts).
    EV/price > 2.0x is highly attractive.
    Uses equity EV primarily; call EV as secondary if equity data missing.
    """
    ev = ev_long_equity
    if math.isnan(ev) or ev <= 0:
        ev = ev_long_call
    if math.isnan(ev) or ev <= 0:
        return 3.0   # neutral default

    if ev >= 3.0:
        return 8.0
    if ev >= 2.5:
        return 7.0
    if ev >= 2.0:
        return 6.0
    if ev >= 1.75:
        return 5.0
    if ev >= 1.5:
        return 4.0
    if ev >= 1.25:
        return 3.0
    if ev >= 1.0:
        return 2.0
    return 0.5   # negative EV


def score_iv_rank(iv_rank_52w: float, days_to_catalyst: int) -> float:
    """
    Sub-score C: IV rank (0–6 pts).
    Low IV rank = options cheap = good time to be long options.

    The AVIR lesson: IV rank 13 with catalyst 90 days out is a perfect
    setup — options at 52-week lows, catalyst approaching, IV will expand.
    Score that scenario 6/6.
    """
    if math.isnan(iv_rank_52w):
        return 2.0   # neutral when no data

    # Base score from IV rank
    if iv_rank_52w < 15:
        base = 6.0
    elif iv_rank_52w < 30:
        base = 5.0
    elif iv_rank_52w < 50:
        base = 3.5
    elif iv_rank_52w < 70:
        base = 2.0
    else:
        base = 0.5   # IV expensive — theta drag

    # Bonus: cheap IV + near catalyst = maximum tactical opportunity
    if iv_rank_52w < 30 and days_to_catalyst <= 90:
        base = min(base + 1.0, 6.0)

    return base


def score_liquidity(spread_quality: str, call_oi: int, put_oi: int) -> float:
    """
    Sub-score D: Liquidity / tradeability (0–4 pts).
    Untradeable options = can't express the thesis efficiently.
    But wide spreads don't kill the equity thesis.
    """
    total_oi = (call_oi or 0) + (put_oi or 0)

    spread_map = {
        "GOOD":         4.0,
        "WIDE":         2.5,
        "UNTRADEABLE":  1.0,
        "NO_DATA":      1.5,
        "unknown":      1.5,
    }
    spread_score = spread_map.get(str(spread_quality), 1.5)

    # OI size modifier (±0.5)
    if total_oi >= 1000:
        spread_score = min(spread_score + 0.5, 4.0)
    elif total_oi < 50:
        spread_score = max(spread_score - 0.5, 0.0)

    return spread_score


def score_smart_money_oi(
    call_put_oi_ratio: float,
    call_oi: int,
    put_oi: int,
    days_to_catalyst: int,
) -> float:
    """
    Sub-score E: Smart money OI signal (0–4 pts).

    High call/put OI ratio pre-catalyst = informed participants positioning long.
    AVIR lesson: P/C of 0.07 (14:1 calls to puts) = strong bullish signal.
    Large put block at specific strike > stock price = hedging by equity longs
    (bullish signal, not bearish).

    We score the call/put OI ratio directionally.
    """
    if math.isnan(call_put_oi_ratio):
        return 2.0   # neutral

    # call_put_oi_ratio = call_oi / total_oi (from options_puller)
    # High ratio = more calls = bullish smart money positioning
    if call_put_oi_ratio >= 0.80:
        return 4.0   # strong call skew (80%+ of OI is calls)
    if call_put_oi_ratio >= 0.65:
        return 3.5
    if call_put_oi_ratio >= 0.50:
        return 3.0   # balanced
    if call_put_oi_ratio >= 0.35:
        return 2.0   # slight put skew
    return 1.0        # heavy put skew — potential informed bearish positioning


def score_options_structure(
    straddle_pct: float,
    days_to_catalyst: int,
    phase_str: str,
) -> float:
    """
    Sub-score F: Options structure signal (0–4 pts).

    The straddle % relative to the catalyst proximity tells us whether
    the market is pricing the binary appropriately.

    Phase 3 binary with <90 days to go: straddle should be ≥40%.
    If straddle is <30%, the market is NOT pricing the binary — massive edge.
    If straddle is >100%, it may be pricing a near-zero failure floor.
    """
    if math.isnan(straddle_pct) or straddle_pct <= 0:
        return 2.0   # neutral

    phase_upper = str(phase_str).upper()
    is_phase3 = "PHASE3" in phase_upper

    # For Phase 3 with catalyst < 120 days: straddle should be ≥40%
    if is_phase3 and days_to_catalyst <= 120:
        if straddle_pct < 0.30:
            return 4.0   # market drastically underpricing the binary
        if straddle_pct < 0.40:
            return 3.5
        if straddle_pct < 0.60:
            return 3.0   # appropriately priced
        if straddle_pct < 0.80:
            return 2.0   # slightly expensive
        return 1.0        # very expensive straddle

    # General case
    if straddle_pct < 0.20:
        return 4.0
    if straddle_pct < 0.35:
        return 3.0
    if straddle_pct < 0.60:
        return 2.5
    return 1.5


# ── Main scorer ───────────────────────────────────────────────────────────────
def compute_options_score(
    ticker: str,
    pos_gap: float,
    ev_long_equity: float,
    ev_long_call: float,
    iv_rank_52w: float,
    spread_quality: str,
    call_oi: int,
    put_oi: int,
    call_put_oi_ratio: float,
    straddle_pct: float,
    days_to_catalyst: int,
    phase_str: str,
) -> OptionsMispricingDetail:

    detail = OptionsMispricingDetail(
        ticker=ticker,
        pos_gap=pos_gap,
        ev_multiple=ev_long_equity,
        iv_rank=iv_rank_52w,
        spread_quality=spread_quality,
        call_put_ratio=call_put_oi_ratio,
    )

    detail.pos_gap_score        = round(score_pos_gap(pos_gap), 2)
    detail.ev_score             = round(score_ev_multiple(ev_long_equity, ev_long_call), 2)
    detail.iv_rank_score        = round(score_iv_rank(iv_rank_52w, days_to_catalyst), 2)
    detail.liquidity_score      = round(score_liquidity(spread_quality, call_oi, put_oi), 2)
    detail.smart_money_score    = round(score_smart_money_oi(call_put_oi_ratio, call_oi, put_oi, days_to_catalyst), 2)
    detail.options_struct_score = round(score_options_structure(straddle_pct, days_to_catalyst, phase_str), 2)

    # Raw: max = 10 + 8 + 6 + 4 + 4 + 4 = 36
    raw = (detail.pos_gap_score + detail.ev_score + detail.iv_rank_score +
           detail.liquidity_score + detail.smart_money_score + detail.options_struct_score)
    detail.raw_score        = round(raw, 3)
    detail.normalised_score = round(raw / 36 * 10, 2)

    notes = []
    if not math.isnan(pos_gap):
        notes.append(f"PoS gap {pos_gap:+.0%}")
    if not math.isnan(ev_long_equity):
        notes.append(f"EV {ev_long_equity:.2f}x")
    if not math.isnan(iv_rank_52w):
        notes.append(f"IV rank {iv_rank_52w:.0f}")
    notes.append(f"Spread: {spread_quality}")
    detail.notes = " | ".join(notes)

    return detail
