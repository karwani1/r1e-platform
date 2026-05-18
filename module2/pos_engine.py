"""
R1E Scanner — Module 2c: Implied PoS & Mispricing Engine

This is the alpha engine. For each ticker it:
  1. Calculates the market's implied clinical PoS from the options straddle
  2. Computes a base clinical PoS estimate from phase / historical success rates
  3. Flags the PoS gap — where market pricing diverges from fundamental estimate
  4. Calculates expected value of long equity and long call at current price
  5. Computes IV rank vs 52-week range (requires historical IV — uses IBKR when available)

The PoS formula (derived from our AVIR session):
  Implied_PoS = (Stock_Price - Failure_Floor) / (Success_EV - Failure_Floor)

Where:
  Failure_Floor = cash per share (liquidation value, from Module 1 cash_m / shares_m)
  Success_EV    = analyst/model target price on success (configurable per ticker,
                  defaults to straddle-implied upside: Stock_Price + Straddle_Mid)
"""

import logging
import math
from dataclasses import dataclass
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd
import numpy as np

log = logging.getLogger("r1e.pos_engine")


# ── Historical Phase success rates (base rates for PoS estimation) ─────────────
# Source: Biomedtracker / Citeline industry benchmarks
PHASE_SUCCESS_RATES = {
    "PHASE2":           0.28,    # Phase 2 → approval: ~28%
    "PHASE2/PHASE3":    0.45,    # Phase 2/3 combined design
    "PHASE3":           0.58,    # Phase 3 → approval: ~58%
    "PHASE3_ONCOLOGY":  0.40,    # Oncology Phase 3 (lower due to endpoint complexity)
    "PHASE3_RARE":      0.68,    # Rare disease Phase 3 (higher — smaller trials, clear endpoints)
    "PHASE3_ANTIVIRAL": 0.62,    # Antiviral (AVIR benchmark)
    "DEFAULT":          0.35,
}

# Therapeutic area PoS modifiers
TA_MODIFIERS = {
    "oncology":        -0.08,
    "cancer":          -0.08,
    "leukemia":        -0.06,
    "alzheimer":       -0.15,
    "neurodegeneration":-0.12,
    "rare disease":    +0.10,
    "genetic":         +0.08,
    "antiviral":       +0.04,
    "infectious":      +0.03,
    "autoimmune":      +0.02,
    "cardiovascular":  -0.04,
}

# M&A premium assumptions by therapeutic area (for EV calculation)
MA_PREMIUMS = {
    "oncology":    0.80,    # 80% acquisition premium to 30-day VWAP (biotech M&A avg)
    "rare disease":0.90,
    "genetic":     0.90,
    "antiviral":   0.65,
    "autoimmune":  0.70,
    "default":     0.65,
}

MA_PROB_BASE = 0.25   # base M&A probability for small-cap Phase 3 binary setup


# ── Data structures ───────────────────────────────────────────────────────────
@dataclass
class PoSResult:
    ticker:                str
    stock_price:           float
    catalyst_date:         str
    days_to_catalyst:      int

    # Floors and targets
    cash_per_share:        float = math.nan
    failure_floor:         float = math.nan    # = cash per share × safety discount
    standalone_success_ev: float = math.nan    # price target on solo success
    ma_success_ev:         float = math.nan    # price target on M&A outcome
    blended_success_ev:    float = math.nan    # probability-weighted blended EV

    # Market-implied PoS
    straddle_mid:          float = math.nan
    straddle_pct:          float = math.nan
    implied_pos_no_ma:     float = math.nan    # using standalone success EV
    implied_pos_with_ma:   float = math.nan    # using blended EV

    # R1E estimated PoS
    base_phase_pos:        float = math.nan    # from phase success rate table
    ta_modifier:           float = 0.0
    r1e_pos_estimate:      float = math.nan    # base + modifier (valuation PoS)

    # The gap — this is the alpha signal
    pos_gap:               float = math.nan    # r1e_estimate - implied_pos
    pos_gap_pct:           float = math.nan    # gap as % of implied PoS

    # Expected value
    ev_long_equity:        float = math.nan    # EV of $1 invested at current price
    ev_long_call:          float = math.nan    # EV of ATM call at mid price

    # IV context
    avg_iv:                float = math.nan
    iv_rank_52w:           float = math.nan
    iv_signal:             str   = "unknown"   # CHEAP / FAIR / EXPENSIVE

    # M&A context
    ma_probability:        float = math.nan
    ma_ev_contribution:    float = math.nan

    # Signal flag
    signal:                str   = "NEUTRAL"   # STRONG_BUY / BUY / NEUTRAL / AVOID
    signal_reason:         str   = ""


# ── Core PoS calculations ─────────────────────────────────────────────────────
def compute_failure_floor(
    cash_m: float,
    shares_m: float,
    safety_discount: float = 0.80,
) -> float:
    """
    Failure floor = (cash / shares) × safety discount.
    The safety discount accounts for wind-down costs and option value of pipeline.
    Typical: 0.75–0.85 of cash per share.
    """
    if math.isnan(cash_m) or math.isnan(shares_m) or shares_m <= 0:
        return math.nan
    cash_per_share = cash_m / shares_m * 1_000_000 / 1_000_000  # both in millions
    return round(cash_per_share * safety_discount, 4)


def implied_pos_two_outcome(
    stock_price: float,
    failure_floor: float,
    success_ev: float,
) -> float:
    """
    The core formula from our AVIR session:
    P = (Stock_Price - Failure_Floor) / (Success_EV - Failure_Floor)

    Returns a probability clipped to [0, 1].
    Returns NaN if inputs are invalid.
    """
    if any(math.isnan(x) for x in [stock_price, failure_floor, success_ev]):
        return math.nan
    denom = success_ev - failure_floor
    if denom <= 0:
        return math.nan
    p = (stock_price - failure_floor) / denom
    return round(float(np.clip(p, 0.0, 1.0)), 4)


def implied_pos_from_straddle(
    stock_price: float,
    straddle_mid: float,
    failure_floor: float,
) -> float:
    """
    Alternative implied PoS using the straddle price directly.
    The straddle implies an expected move of ±straddle_mid.
    Upside breakeven = stock_price + straddle_mid
    Downside breakeven = stock_price - straddle_mid

    Using these as success_ev and failure_floor approximations:
    P = (straddle_mid - |downside|) / (upside + |downside|)

    This is the dollar-version of the formula — more accurate for
    asymmetric payoffs (non-zero failure floor).
    """
    if any(math.isnan(x) for x in [stock_price, straddle_mid, failure_floor]):
        return math.nan

    downside_dollar = abs(stock_price - failure_floor)
    upside_dollar   = straddle_mid  # straddle implies ±straddle from current price

    numerator = straddle_mid - downside_dollar
    denominator = upside_dollar + downside_dollar
    if denominator <= 0:
        return math.nan

    p = numerator / denominator
    return round(float(np.clip(p, 0.0, 1.0)), 4)


def estimate_r1e_pos(
    phase_str: str,
    conditions: str,
    prior_pos: float = None,
) -> tuple[float, float, str]:
    """
    Estimate R¹E clinical PoS from phase and therapeutic area.
    Returns (base_rate, modifier, key used).

    If prior_pos is provided (from manual override or biostatistical work),
    use it directly and set modifier = 0.
    """
    if prior_pos is not None and not math.isnan(prior_pos):
        return prior_pos, 0.0, "manual_override"

    # Determine base rate from phase
    phase_upper = str(phase_str).upper().replace(" ", "").replace("/", "/")
    conditions_lower = str(conditions).lower()

    # Phase-specific base rate
    if "PHASE3" in phase_upper and "PHASE2" in phase_upper:
        base = PHASE_SUCCESS_RATES["PHASE2/PHASE3"]
        key  = "PHASE2/PHASE3"
    elif "PHASE3" in phase_upper:
        # Check for oncology modifier
        if any(t in conditions_lower for t in ["cancer","oncology","leukemia","lymphoma","myeloma"]):
            base = PHASE_SUCCESS_RATES["PHASE3_ONCOLOGY"]
            key  = "PHASE3_ONCOLOGY"
        elif any(t in conditions_lower for t in ["rare","genetic","orphan"]):
            base = PHASE_SUCCESS_RATES["PHASE3_RARE"]
            key  = "PHASE3_RARE"
        elif any(t in conditions_lower for t in ["viral","hiv","hepatitis","infection"]):
            base = PHASE_SUCCESS_RATES["PHASE3_ANTIVIRAL"]
            key  = "PHASE3_ANTIVIRAL"
        else:
            base = PHASE_SUCCESS_RATES["PHASE3"]
            key  = "PHASE3"
    elif "PHASE2" in phase_upper:
        base = PHASE_SUCCESS_RATES["PHASE2"]
        key  = "PHASE2"
    else:
        base = PHASE_SUCCESS_RATES["DEFAULT"]
        key  = "DEFAULT"

    # Therapeutic area modifier
    modifier = 0.0
    for ta, mod in TA_MODIFIERS.items():
        if ta in conditions_lower:
            modifier += mod
            break  # take first match only

    return base, modifier, key


def compute_ev_long_equity(
    stock_price: float,
    r1e_pos: float,
    failure_floor: float,
    success_ev: float,
    ma_pos: float = 0.0,
    ma_ev: float = 0.0,
) -> float:
    """
    Expected value of $1 invested at current price.
    EV = (PoS × success_ev + (1-PoS) × failure_floor) / stock_price
    With M&A: success outcome splits between standalone and M&A.
    """
    if any(math.isnan(x) for x in [stock_price, r1e_pos, failure_floor, success_ev]):
        return math.nan
    if stock_price <= 0:
        return math.nan

    fail_pos = 1 - r1e_pos

    if ma_pos > 0 and not math.isnan(ma_ev):
        # Decompose success scenarios
        standalone_pos = r1e_pos * (1 - ma_pos)
        ma_success_pos = r1e_pos * ma_pos
        ev = (standalone_pos * success_ev + ma_success_pos * ma_ev + fail_pos * failure_floor)
    else:
        ev = r1e_pos * success_ev + fail_pos * failure_floor

    return round(ev / stock_price, 3)


def compute_ev_long_call(
    call_mid: float,
    stock_price: float,
    strike: float,
    r1e_pos: float,
    success_ev: float,
    ma_pos: float = 0.0,
    ma_ev: float = 0.0,
) -> float:
    """
    Expected value of $1 spent on ATM calls.
    On success: call is worth max(0, success_ev - strike)
    On failure: call expires worthless
    EV = (PoS × call_intrinsic_at_success) / call_premium
    """
    if any(math.isnan(x) for x in [call_mid, stock_price, strike, r1e_pos, success_ev]):
        return math.nan
    if call_mid <= 0:
        return math.nan

    standalone_call_value = max(0, success_ev - strike)
    ma_call_value         = max(0, ma_ev - strike) if (ma_pos > 0 and not math.isnan(ma_ev)) else 0

    fail_pos = 1 - r1e_pos
    if ma_pos > 0:
        standalone_pos = r1e_pos * (1 - ma_pos)
        ma_success_pos = r1e_pos * ma_pos
        ev = standalone_pos * standalone_call_value + ma_success_pos * ma_call_value
    else:
        ev = r1e_pos * standalone_call_value

    return round(ev / call_mid, 3)


def classify_iv_signal(avg_iv: float, iv_rank_52w: float) -> str:
    """
    Classify whether options are cheap or expensive relative to history.
    IV rank < 25: options are historically cheap — CHEAP (good to buy)
    IV rank 25-60: FAIR
    IV rank > 60: EXPENSIVE (theta decay drag)
    """
    if math.isnan(avg_iv) or math.isnan(iv_rank_52w):
        return "UNKNOWN"
    if iv_rank_52w < 25:
        return "CHEAP"
    if iv_rank_52w < 60:
        return "FAIR"
    return "EXPENSIVE"


def generate_signal(
    pos_gap: float,
    ev_equity: float,
    iv_signal: str,
    straddle_pct: float,
    days_to_catalyst: int,
) -> tuple[str, str]:
    """
    Generate the final actionable signal and reason string.
    """
    if math.isnan(pos_gap) or math.isnan(ev_equity):
        return "NEUTRAL", "Insufficient data for signal"

    reasons = []
    score = 0

    # PoS gap is the primary signal
    if pos_gap >= 0.25:
        score += 3
        reasons.append(f"PoS gap +{pos_gap:.0%} (market severely underpricing)")
    elif pos_gap >= 0.15:
        score += 2
        reasons.append(f"PoS gap +{pos_gap:.0%} (market underpricing)")
    elif pos_gap >= 0.08:
        score += 1
        reasons.append(f"PoS gap +{pos_gap:.0%} (mild underpricing)")
    elif pos_gap < -0.10:
        score -= 2
        reasons.append(f"PoS gap {pos_gap:.0%} (market overpricing)")

    # EV multiple
    if ev_equity >= 2.0:
        score += 2
        reasons.append(f"EV/price {ev_equity:.1f}x")
    elif ev_equity >= 1.5:
        score += 1
        reasons.append(f"EV/price {ev_equity:.1f}x")
    elif ev_equity < 0.9:
        score -= 1
        reasons.append(f"EV/price {ev_equity:.1f}x (negative EV)")

    # IV cheapness (tactical)
    if iv_signal == "CHEAP":
        score += 1
        reasons.append("IV at historical lows — options cheap")
    elif iv_signal == "EXPENSIVE":
        score -= 1
        reasons.append("IV elevated — options expensive")

    # Catalyst timing
    if 45 <= days_to_catalyst <= 180:
        score += 1
        reasons.append(f"{days_to_catalyst}d to catalyst — ideal window")

    # Map score to signal
    if score >= 5:
        signal = "STRONG_BUY"
    elif score >= 3:
        signal = "BUY"
    elif score <= -2:
        signal = "AVOID"
    else:
        signal = "NEUTRAL"

    return signal, " | ".join(reasons)


# ── Main engine ───────────────────────────────────────────────────────────────
def run_pos_engine(
    universe_df: pd.DataFrame,
    options_df: pd.DataFrame,
    manual_pos_overrides: dict = None,   # {ticker: pos_float} for your high-conviction names
    manual_floor_overrides: dict = None,  # {ticker: floor_price} override cash floor
    manual_success_ev: dict = None,       # {ticker: price} standalone success price target
    ma_prob_overrides: dict = None,       # {ticker: float} M&A probability override
) -> pd.DataFrame:
    """
    Merge universe + options data and run the full implied PoS engine.
    Returns a DataFrame with one row per ticker, fully annotated.
    """
    if manual_pos_overrides is None:
        manual_pos_overrides = {}
    if manual_floor_overrides is None:
        manual_floor_overrides = {}
    if manual_success_ev is None:
        manual_success_ev = {}
    if ma_prob_overrides is None:
        ma_prob_overrides = {}

    # Merge on ticker
    uni = universe_df.copy()
    opt = options_df.copy()

    # Deduplicate universe by ticker
    uni = uni.drop_duplicates(subset="ticker").set_index("ticker")
    opt = opt.set_index("ticker")
    merged = uni.join(opt, how="inner", rsuffix="_opt")

    results = []

    for ticker, row in merged.iterrows():
        r = PoSResult(
            ticker=ticker,
            stock_price=row.get("stock_price", math.nan),
            catalyst_date=str(row.get("primary_completion_date", "")),
            days_to_catalyst=int(row.get("days_to_catalyst", 0) or 0),
        )

        sp = r.stock_price
        if math.isnan(sp) or sp <= 0:
            r.signal = "NO_DATA"
            results.append(r)
            continue

        # ── Failure floor ──────────────────────────────────────────────────
        if ticker in manual_floor_overrides:
            r.failure_floor = manual_floor_overrides[ticker]
            r.cash_per_share = r.failure_floor
        else:
            cash_m   = float(row.get("cash_m", math.nan) or math.nan)
            shares_m = float(row.get("shares_m", math.nan) or math.nan)
            r.cash_per_share = cash_m / shares_m if (not math.isnan(cash_m) and not math.isnan(shares_m) and shares_m > 0) else math.nan
            r.failure_floor  = compute_failure_floor(cash_m, shares_m)

        # Fallback: if no financial data, use 30% of stock price as floor
        if math.isnan(r.failure_floor):
            r.failure_floor = round(sp * 0.30, 4)
            log.debug(f"{ticker}: no cash data — using 30% floor = {r.failure_floor:.2f}")

        # ── Success EV ────────────────────────────────────────────────────
        straddle_mid = float(row.get("straddle_mid", math.nan) or math.nan)
        r.straddle_mid = straddle_mid
        r.straddle_pct = float(row.get("straddle_pct", math.nan) or math.nan)

        if ticker in manual_success_ev:
            r.standalone_success_ev = manual_success_ev[ticker]
        else:
            # Estimate: stock + straddle upside (straddle-implied move)
            if not math.isnan(straddle_mid):
                r.standalone_success_ev = round(sp + straddle_mid, 4)
            else:
                r.standalone_success_ev = round(sp * 2.0, 4)  # fallback: 2× current

        # ── M&A EV ────────────────────────────────────────────────────────
        conditions = str(row.get("conditions", "")).lower()
        ma_prob = ma_prob_overrides.get(ticker, MA_PROB_BASE)
        r.ma_probability = ma_prob

        # Determine M&A premium based on therapeutic area
        premium = MA_PREMIUMS["default"]
        for ta, p in MA_PREMIUMS.items():
            if ta in conditions:
                premium = p
                break
        r.ma_success_ev = round(sp * (1 + premium), 4)

        # Blended success EV = weighted average of standalone and M&A outcomes
        r.blended_success_ev = round(
            (1 - ma_prob) * r.standalone_success_ev + ma_prob * r.ma_success_ev, 4
        )
        r.ma_ev_contribution = round(ma_prob * r.ma_success_ev, 4)

        # ── Implied PoS ───────────────────────────────────────────────────
        r.implied_pos_no_ma = implied_pos_two_outcome(sp, r.failure_floor, r.standalone_success_ev)
        r.implied_pos_with_ma = implied_pos_two_outcome(sp, r.failure_floor, r.blended_success_ev)

        # ── R1E PoS estimate ──────────────────────────────────────────────
        phase      = str(row.get("phase", ""))
        prior_pos  = manual_pos_overrides.get(ticker)

        base, modifier, key = estimate_r1e_pos(phase, conditions, prior_pos)
        r.base_phase_pos  = base
        r.ta_modifier     = modifier
        r.r1e_pos_estimate = round(float(np.clip(base + modifier, 0.05, 0.95)), 4)

        # ── PoS gap ───────────────────────────────────────────────────────
        implied = r.implied_pos_no_ma  # compare against no-M&A baseline (conservative)
        if not math.isnan(implied):
            r.pos_gap     = round(r.r1e_pos_estimate - implied, 4)
            r.pos_gap_pct = round(r.pos_gap / implied, 4) if implied > 0 else math.nan

        # ── Expected value ────────────────────────────────────────────────
        r.ev_long_equity = compute_ev_long_equity(
            sp, r.r1e_pos_estimate, r.failure_floor,
            r.standalone_success_ev, ma_pos=ma_prob, ma_ev=r.ma_success_ev
        )

        call_mid = float(row.get("call_mid", math.nan) or math.nan)
        atm_strike = float(row.get("atm_strike", sp) or sp)
        r.ev_long_call = compute_ev_long_call(
            call_mid, sp, atm_strike, r.r1e_pos_estimate,
            r.standalone_success_ev, ma_pos=ma_prob, ma_ev=r.ma_success_ev
        )

        # ── IV context ────────────────────────────────────────────────────
        r.avg_iv       = float(row.get("avg_iv", math.nan) or math.nan)
        r.iv_rank_52w  = float(row.get("iv_rank_52w", math.nan) or math.nan)
        r.iv_signal    = classify_iv_signal(r.avg_iv, r.iv_rank_52w)

        # ── Signal ────────────────────────────────────────────────────────
        r.signal, r.signal_reason = generate_signal(
            r.pos_gap, r.ev_long_equity, r.iv_signal,
            r.straddle_pct or math.nan, r.days_to_catalyst
        )

        results.append(r)
        log.info(
            f"  {ticker:8s} | implied PoS {r.implied_pos_no_ma:.0%} → "
            f"R1E {r.r1e_pos_estimate:.0%} | gap {r.pos_gap:+.0%} | "
            f"EV {r.ev_long_equity:.2f}x | {r.signal}"
        )

    df = pd.DataFrame([vars(r) for r in results])
    df = df.sort_values("pos_gap", ascending=False).reset_index(drop=True)
    return df


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    DATA_DIR = Path(__file__).parent.parent / "data"

    universe_df = pd.read_csv(DATA_DIR / "universe.csv")
    options_df  = pd.read_csv(DATA_DIR / "options_data.csv")

    # Example: override PoS for names you've done deep diligence on
    manual_pos = {
        "AVIR": 0.67,   # our Atea biostatistical work
    }
    manual_floor = {
        "AVIR": 2.25,   # our AVIR bear case floor
    }
    manual_success = {
        "AVIR": 10.50,  # standalone re-rate target
    }
    manual_ma_prob = {
        "AVIR": 0.35,   # our M&A probability estimate
    }

    results_df = run_pos_engine(
        universe_df, options_df,
        manual_pos_overrides=manual_pos,
        manual_floor_overrides=manual_floor,
        manual_success_ev=manual_success,
        ma_prob_overrides=manual_ma_prob,
    )

    out = DATA_DIR / "pos_results.csv"
    results_df.to_csv(out, index=False)
    print(f"\n✓ Saved {len(results_df)} PoS results → {out}")

    display = results_df[[
        "ticker","stock_price","implied_pos_no_ma","r1e_pos_estimate",
        "pos_gap","ev_long_equity","avg_iv","iv_signal","signal"
    ]].head(30)
    print(display.to_string(index=False))
