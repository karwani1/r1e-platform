"""
R1E Scanner — Module 12a: Kelly Position Sizer
Computes optimal position sizes for every signal from every strategy.

Uses fractional Kelly with strategy-specific fractions calibrated to
the empirical win rates and payoff ratios we've measured/estimated.

Kelly formula: f* = (p×b - q) / b
  where p = win rate, q = 1-p, b = avg_win / avg_loss

Fraction Kelly: f = f* × kelly_fraction (0.20–0.30 per strategy)

Hard caps applied after Kelly:
  - Max per name: 8% of portfolio (single-name risk)
  - Max per strategy: strategy-specific cap
  - Max portfolio heat: 25% total in active positions

Input: any signal dict with {ticker, strategy, r1e_composite, ev, pos_gap, ...}
Output: {ticker, strategy, kelly_pct, capped_pct, dollar_amount, shares_or_contracts}
"""

import math
import logging
from dataclasses import dataclass, field
from typing import Optional

log = logging.getLogger("r1e.risk.kelly")


# ── Strategy parameters ───────────────────────────────────────────────────────
STRATEGY_PARAMS = {
    "M5_VEGA": {
        "win_rate":       0.65,
        "avg_win":        0.45,
        "avg_loss":       0.35,
        "kelly_fraction": 0.25,
        "max_position":   0.03,
        "position_type":  "straddle",
        "description":    "Pre-catalyst IV expansion straddle",
    },
    "M6_CRL": {
        "win_rate":       0.82,
        "avg_win":        0.40,
        "avg_loss":       0.25,
        "kelly_fraction": 0.30,
        "max_position":   0.05,
        "position_type":  "equity",
        "description":    "Post-CRL dislocation equity long",
    },
    "M8_CALENDAR": {
        "win_rate":       0.65,
        "avg_win":        0.28,
        "avg_loss":       0.20,
        "kelly_fraction": 0.25,
        "max_position":   0.03,
        "position_type":  "calendar_spread",
        "description":    "Pre-event term structure calendar spread",
    },
    "M9_MA": {
        "win_rate":       0.60,
        "avg_win":        0.85,
        "avg_loss":       0.40,
        "kelly_fraction": 0.20,
        "max_position":   0.06,
        "position_type":  "equity",
        "description":    "M&A precursor equity long",
    },
    "M10_INSIDER": {
        "win_rate":       0.68,
        "avg_win":        0.35,
        "avg_loss":       0.20,
        "kelly_fraction": 0.30,
        "max_position":   0.05,
        "position_type":  "equity",
        "description":    "Insider timing conviction equity long",
    },
    "M3_COMPOSITE": {
        "win_rate":       0.62,
        "avg_win":        0.55,
        "avg_loss":       0.35,
        "kelly_fraction": 0.25,
        "max_position":   0.05,
        "position_type":  "equity",
        "description":    "R1E composite score equity long",
    },
}

# Global hard caps
MAX_SINGLE_NAME_PCT     = 0.08   # 8% max in any one name across all strategies
MAX_PORTFOLIO_HEAT_PCT  = 0.25   # 25% total active risk
MAX_OPTIONS_EXPOSURE    = 0.15   # 15% in options positions total


# ── Data structure ────────────────────────────────────────────────────────────
@dataclass
class PositionSize:
    ticker:           str
    strategy:         str
    position_type:    str

    # Kelly calculation
    full_kelly_pct:   float = 0.0
    kelly_fraction:   float = 0.0
    fractional_kelly: float = 0.0
    strategy_cap:     float = 0.0
    strategy_capped:  float = 0.0

    # Final size (after all constraints)
    recommended_pct:  float = 0.0
    dollar_size:      float = 0.0    # at given portfolio value

    # Practical sizing
    shares:           int   = 0      # for equity positions
    contracts:        int   = 0      # for options positions
    stock_price:      float = math.nan
    option_premium:   float = math.nan   # straddle or spread cost

    # Adjustment flags
    was_name_capped:  bool  = False
    was_heat_capped:  bool  = False
    was_options_capped: bool = False
    cap_reason:       str   = ""

    # Signal context
    r1e_composite:    float = math.nan
    ev_multiple:      float = math.nan
    signal_strength:  str   = ""


# ── Kelly core ────────────────────────────────────────────────────────────────
def compute_full_kelly(win_rate: float, avg_win: float, avg_loss: float) -> float:
    """
    Compute full Kelly fraction.
    f* = (p×b - q) / b where b = avg_win/avg_loss
    """
    if avg_loss <= 0 or avg_win <= 0:
        return 0.0
    b = avg_win / avg_loss
    q = 1 - win_rate
    f = (win_rate * b - q) / b
    return max(0.0, f)


def kelly_for_strategy(
    strategy: str,
    signal_strength: str = "MODERATE",
    r1e_composite:   float = math.nan,
    ev_multiple:     float = math.nan,
) -> tuple[float, float]:
    """
    Compute Kelly position size for a strategy signal.
    Adjusts for signal strength and R1E composite score.
    Returns (fractional_kelly_pct, strategy_cap_pct).
    """
    params = STRATEGY_PARAMS.get(strategy, STRATEGY_PARAMS["M3_COMPOSITE"])

    # Base Kelly
    full_kelly = compute_full_kelly(
        params["win_rate"],
        params["avg_win"],
        params["avg_loss"],
    )
    fractional = full_kelly * params["kelly_fraction"]

    # Signal strength multiplier
    strength_mult = {
        "CONVICTION": 1.20,
        "STRONG":     1.10,
        "MODERATE":   1.00,
        "WEAK":       0.70,
    }.get(signal_strength, 1.00)

    # R1E composite multiplier (7.5+ = 1.1×, 5.0–7.5 = 1.0×, <5.0 = 0.8×)
    if not math.isnan(r1e_composite):
        if r1e_composite >= 7.5:
            composite_mult = 1.10
        elif r1e_composite >= 5.0:
            composite_mult = 1.00
        else:
            composite_mult = 0.80
    else:
        composite_mult = 1.00

    # EV multiplier (EV > 2× = 1.1×, EV < 1.2× = 0.8×)
    if not math.isnan(ev_multiple) and ev_multiple > 0:
        if ev_multiple >= 2.0:
            ev_mult = 1.10
        elif ev_multiple >= 1.5:
            ev_mult = 1.00
        elif ev_multiple >= 1.2:
            ev_mult = 0.90
        else:
            ev_mult = 0.75
    else:
        ev_mult = 1.00

    adjusted = fractional * strength_mult * composite_mult * ev_mult
    capped   = min(adjusted, params["max_position"])

    return round(adjusted, 4), round(capped, 4)


# ── Full position sizer ───────────────────────────────────────────────────────
def compute_position_size(
    ticker:          str,
    strategy:        str,
    portfolio_value: float,
    signal_strength: str   = "MODERATE",
    r1e_composite:   float = math.nan,
    ev_multiple:     float = math.nan,
    stock_price:     float = math.nan,
    option_premium:  float = math.nan,
    current_heat:    float = 0.0,
    current_name_exposure: float = 0.0,
    current_options_exposure: float = 0.0,
) -> PositionSize:
    """
    Compute the full position size with all constraints applied.
    """
    params = STRATEGY_PARAMS.get(strategy, STRATEGY_PARAMS["M3_COMPOSITE"])
    fk, capped = kelly_for_strategy(strategy, signal_strength, r1e_composite, ev_multiple)

    ps = PositionSize(
        ticker=ticker,
        strategy=strategy,
        position_type=params["position_type"],
        full_kelly_pct=round(compute_full_kelly(
            params["win_rate"], params["avg_win"], params["avg_loss"]
        ), 4),
        kelly_fraction=params["kelly_fraction"],
        fractional_kelly=fk,
        strategy_cap=params["max_position"],
        strategy_capped=capped,
        r1e_composite=r1e_composite,
        ev_multiple=ev_multiple,
        signal_strength=signal_strength,
        stock_price=stock_price,
        option_premium=option_premium,
    )

    recommended = capped

    # ── Constraint 1: Single-name exposure ────────────────────────────────
    available_name = MAX_SINGLE_NAME_PCT - current_name_exposure
    if recommended > available_name and available_name > 0:
        recommended = available_name
        ps.was_name_capped = True
        ps.cap_reason += f"Name cap ({current_name_exposure:.1%} existing); "
    elif available_name <= 0:
        recommended = 0.0
        ps.was_name_capped = True
        ps.cap_reason += f"Name at cap ({current_name_exposure:.1%}); "

    # ── Constraint 2: Portfolio heat ──────────────────────────────────────
    available_heat = MAX_PORTFOLIO_HEAT_PCT - current_heat
    if recommended > available_heat and available_heat > 0:
        recommended = available_heat
        ps.was_heat_capped = True
        ps.cap_reason += f"Portfolio heat cap ({current_heat:.1%} used); "
    elif available_heat <= 0:
        recommended = 0.0
        ps.was_heat_capped = True
        ps.cap_reason += "Portfolio at max heat; "

    # ── Constraint 3: Options exposure ────────────────────────────────────
    if params["position_type"] in ("straddle", "calendar_spread"):
        available_options = MAX_OPTIONS_EXPOSURE - current_options_exposure
        if recommended > available_options and available_options > 0:
            recommended = available_options
            ps.was_options_capped = True
            ps.cap_reason += f"Options cap ({current_options_exposure:.1%} used); "
        elif available_options <= 0:
            recommended = 0.0
            ps.was_options_capped = True
            ps.cap_reason += "Options at cap; "

    ps.recommended_pct = round(max(0.0, recommended), 4)
    ps.dollar_size = round(portfolio_value * ps.recommended_pct, 2)

    # Practical shares/contracts
    if not math.isnan(stock_price) and stock_price > 0:
        ps.shares = max(1, int(ps.dollar_size / stock_price))

    if not math.isnan(option_premium) and option_premium > 0:
        ps.contracts = max(1, int(ps.dollar_size / (option_premium * 100)))

    return ps
