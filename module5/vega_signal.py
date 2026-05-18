"""
R1E Scanner — Module 5a: Pre-Catalyst IV Expansion Signal Engine
Strategy: Pure Volatility Arbitrage — no directional bet required

THE EDGE
────────
Small-cap biopharma options are systematically mispriced in the 30–90 day
window before a Phase 3 binary catalyst. IV reliably expands from historically
low levels (rank <25) to elevated levels (rank 65–80) as the event approaches,
regardless of which direction the stock ultimately moves.

We buy the ATM straddle when IV is cheap and sell it before the event when
IV peaks. The trade has nothing to do with whether the drug works.

MECHANICS
─────────
Entry conditions (ALL must be true):
  1. IV rank < 25        — options at historical lows (cheap)
  2. 30 < days_to_catalyst < 90   — in the expansion window
  3. Phase 3 confirmed   — binary catalyst is real and imminent
  4. R1E composite ≥ 6.0 — name is already on our watchlist
  5. Spread quality: GOOD or WIDE (not UNTRADEABLE)
  6. Total OI ≥ 50 contracts

Exit conditions (FIRST triggered wins):
  A. IV rank crosses above 65     — vega expansion target reached
  B. Days to catalyst < 7         — exit before event, avoid gamma risk
  C. Straddle value up ≥ 40%      — take profit early if expansion is fast
  D. Straddle value down ≥ 30%    — stop loss if IV compresses further

Expected profile (calibrated on biotech IV expansion research):
  Win rate:    65%
  Avg win:    +45% on straddle premium
  Avg loss:   -35%
  EV/trade:   +17%
  Kelly f:     25% (quarter Kelly for options)
"""

import math
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from pathlib import Path
from typing import Optional

import pandas as pd
import numpy as np

log = logging.getLogger("r1e.strategy.vega")

# ── Strategy parameters ───────────────────────────────────────────────────────
class VegaStrategyParams:
    # Entry
    IV_RANK_ENTRY_MAX       = 25.0    # enter when IV rank BELOW this
    DAYS_TO_CAT_MIN         = 30      # not too close (theta burning)
    DAYS_TO_CAT_MAX         = 90      # sweet spot upper bound
    MIN_COMPOSITE_SCORE     = 6.0     # only watchlist-quality names
    MIN_TOTAL_OI            = 50      # liquidity floor
    ALLOWED_SPREAD_QUALITY  = {"GOOD", "WIDE"}

    # Exit
    IV_RANK_EXIT_TARGET     = 65.0    # sell when IV rank reaches this
    DAYS_TO_CAT_EXIT        = 7       # always exit 1 week before event
    TAKE_PROFIT_PCT         = 0.40    # +40% on straddle mid → take profit
    STOP_LOSS_PCT           = -0.30   # -30% on straddle mid → stop out

    # Sizing
    MAX_POSITION_PCT        = 0.03    # 3% of portfolio per name
    MAX_CONCURRENT          = 8       # max open vega positions
    KELLY_FRACTION          = 0.25    # conservative quarter Kelly

    # EV assumptions (for sizing)
    WIN_RATE                = 0.65
    AVG_WIN                 = 0.45
    AVG_LOSS                = 0.35


P = VegaStrategyParams()


# ── Signal data structure ─────────────────────────────────────────────────────
@dataclass
class VegaSignal:
    ticker:              str
    signal_date:         str
    signal_type:         str        # ENTRY / EXIT_TARGET / EXIT_CATALYST / EXIT_PROFIT / EXIT_STOP

    # Options snapshot at signal time
    stock_price:         float = math.nan
    atm_strike:          float = math.nan
    expiry_date:         str   = ""
    days_to_expiry:      int   = 0
    days_to_catalyst:    int   = 0
    catalyst_date:       str   = ""

    # IV state
    avg_iv:              float = math.nan
    iv_rank_52w:         float = math.nan
    iv_rank_at_entry:    float = math.nan   # recorded at entry, for P&L tracking

    # Straddle pricing
    straddle_mid:        float = math.nan
    straddle_pct:        float = math.nan
    call_mid:            float = math.nan
    put_mid:             float = math.nan
    spread_quality:      str   = ""
    total_oi:            int   = 0

    # Strategy context
    r1e_composite:       float = math.nan
    phase:               str   = ""
    conditions:          str   = ""

    # Sizing
    recommended_position_pct: float = 0.0
    contracts_per_100k:       int   = 0     # contracts to buy per $100K portfolio

    # Entry P&L tracking (populated at exit)
    entry_straddle_mid:  float = math.nan
    exit_straddle_mid:   float = math.nan
    pnl_pct:             float = math.nan

    # Signal quality
    signal_strength:     str   = ""    # STRONG / MODERATE / WEAK
    rationale:           str   = ""
    exit_reason:         str   = ""


# ── Entry signal detector ─────────────────────────────────────────────────────
def detect_entry_signal(row: pd.Series) -> Optional[VegaSignal]:
    """
    Evaluate one row from scores.csv for vega expansion entry.
    Returns a VegaSignal if all conditions met, None otherwise.
    """
    ticker   = str(row.get("ticker", ""))

    # Pull all needed values
    iv_rank     = float(row.get("iv_rank_52w",    math.nan) or math.nan)
    days_cat    = int(row.get("days_to_catalyst", 0) or 0)
    composite   = float(row.get("r1e_composite",  math.nan) or math.nan)
    spread_q    = str(row.get("spread_quality",   "unknown"))
    call_oi     = int(row.get("call_oi",          0) or 0)
    put_oi      = int(row.get("put_oi",           0) or 0)
    straddle    = float(row.get("straddle_mid",   math.nan) or math.nan)
    straddle_pct= float(row.get("straddle_pct",   math.nan) or math.nan)
    avg_iv      = float(row.get("avg_iv",         math.nan) or math.nan)
    phase       = str(row.get("phase",            ""))
    stock_price = float(row.get("stock_price",    math.nan) or math.nan)
    atm_strike  = float(row.get("atm_strike",     math.nan) or math.nan)
    call_mid    = float(row.get("call_mid",       math.nan) or math.nan)
    put_mid     = float(row.get("put_mid",        math.nan) or math.nan)

    total_oi = call_oi + put_oi

    # ── Gate checks ───────────────────────────────────────────────────────
    failures = []
    if math.isnan(iv_rank):           failures.append("no IV rank data")
    elif iv_rank >= P.IV_RANK_ENTRY_MAX: failures.append(f"IV rank {iv_rank:.0f} ≥ {P.IV_RANK_ENTRY_MAX} (not cheap)")
    if days_cat < P.DAYS_TO_CAT_MIN:  failures.append(f"{days_cat}d to catalyst < {P.DAYS_TO_CAT_MIN}d min")
    if days_cat > P.DAYS_TO_CAT_MAX:  failures.append(f"{days_cat}d to catalyst > {P.DAYS_TO_CAT_MAX}d max")
    if math.isnan(composite) or composite < P.MIN_COMPOSITE_SCORE:
        failures.append(f"composite {composite:.1f} < {P.MIN_COMPOSITE_SCORE} min")
    if spread_q not in P.ALLOWED_SPREAD_QUALITY:
        failures.append(f"spread quality {spread_q} (untradeable)")
    if total_oi < P.MIN_TOTAL_OI:     failures.append(f"OI {total_oi} < {P.MIN_TOTAL_OI} min")
    if math.isnan(straddle) or straddle <= 0:
        failures.append("no straddle price")
    if "PHASE3" not in phase.upper():  failures.append("not Phase 3")

    if failures:
        log.debug(f"{ticker}: entry rejected — {'; '.join(failures)}")
        return None

    # ── Signal strength ────────────────────────────────────────────────────
    strength_score = 0
    if iv_rank < 10:            strength_score += 3   # extremely cheap
    elif iv_rank < 20:          strength_score += 2
    else:                       strength_score += 1

    if 45 <= days_cat <= 75:    strength_score += 2   # ideal timing window
    elif 30 <= days_cat < 45:   strength_score += 1
    elif 75 < days_cat <= 90:   strength_score += 1

    if composite >= 7.5:        strength_score += 2
    elif composite >= 6.5:      strength_score += 1

    if spread_q == "GOOD":      strength_score += 1
    if total_oi >= 500:         strength_score += 1

    strength = "STRONG" if strength_score >= 7 else "MODERATE" if strength_score >= 4 else "WEAK"

    # ── Position sizing ────────────────────────────────────────────────────
    # Quarter Kelly: f = W - (1-W)/R where R = avg_win/avg_loss
    kelly_R = P.AVG_WIN / P.AVG_LOSS
    full_kelly = P.WIN_RATE - (1 - P.WIN_RATE) / kelly_R
    position_pct = min(full_kelly * P.KELLY_FRACTION, P.MAX_POSITION_PCT)
    position_pct = round(max(position_pct, 0.005), 4)

    # Contracts per $100K: (portfolio_allocation) / (straddle_cost × 100)
    allocation_per_100k = 100_000 * position_pct
    contracts = max(1, int(allocation_per_100k / (straddle * 100))) if straddle > 0 else 1

    # ── Build signal ───────────────────────────────────────────────────────
    rationale_parts = [
        f"IV rank {iv_rank:.0f} (below {P.IV_RANK_ENTRY_MAX} threshold — options historically cheap)",
        f"{days_cat}d to Phase 3 catalyst — in expansion window",
        f"R¹E composite {composite:.1f}/10",
        f"Straddle: ${straddle:.2f} ({straddle_pct:.0%} of stock price)" if not math.isnan(straddle_pct) else f"Straddle: ${straddle:.2f}",
        f"Spread: {spread_q} | OI: {total_oi}",
        f"Strategy EV: +{(P.WIN_RATE * P.AVG_WIN - (1-P.WIN_RATE) * P.AVG_LOSS):.0%} per trade",
    ]

    sig = VegaSignal(
        ticker=ticker,
        signal_date=datetime.today().strftime("%Y-%m-%d"),
        signal_type="ENTRY",
        stock_price=stock_price,
        atm_strike=atm_strike if not math.isnan(atm_strike) else stock_price,
        expiry_date=str(row.get("expiry_date", "")),
        days_to_expiry=int(row.get("days_to_expiry", 0) or 0),
        days_to_catalyst=days_cat,
        catalyst_date=str(row.get("catalyst_date", "") or row.get("primary_completion_date", "")),
        avg_iv=avg_iv,
        iv_rank_52w=iv_rank,
        iv_rank_at_entry=iv_rank,
        straddle_mid=straddle,
        straddle_pct=straddle_pct,
        call_mid=call_mid,
        put_mid=put_mid,
        spread_quality=spread_q,
        total_oi=total_oi,
        r1e_composite=composite,
        phase=phase,
        conditions=str(row.get("conditions", ""))[:80],
        recommended_position_pct=position_pct,
        contracts_per_100k=contracts,
        signal_strength=strength,
        rationale=" | ".join(rationale_parts),
    )

    log.info(
        f"VEGA ENTRY: {ticker} | IV rank {iv_rank:.0f} | {days_cat}d to catalyst | "
        f"straddle ${straddle:.2f} | {strength} | {position_pct:.1%} position"
    )

    return sig


# ── Exit signal detector ──────────────────────────────────────────────────────
def detect_exit_signals(
    open_positions: pd.DataFrame,
    current_scores: pd.DataFrame,
) -> list[VegaSignal]:
    """
    Scan open vega positions for exit conditions.
    open_positions: rows from vega_positions.csv (entry signals)
    current_scores: today's scores.csv (current market state)
    Returns list of exit VegaSignals.
    """
    exits = []
    scores_lookup = {r["ticker"]: r for _, r in current_scores.iterrows()
                     if "ticker" in current_scores.columns}

    for _, pos in open_positions.iterrows():
        ticker         = str(pos.get("ticker",""))
        entry_straddle = float(pos.get("straddle_mid", math.nan) or math.nan)
        iv_at_entry    = float(pos.get("iv_rank_at_entry", math.nan) or math.nan)

        current = scores_lookup.get(ticker)
        if current is None:
            continue

        curr_iv_rank   = float(current.get("iv_rank_52w",    math.nan) or math.nan)
        curr_straddle  = float(current.get("straddle_mid",   math.nan) or math.nan)
        days_to_cat    = int(current.get("days_to_catalyst", 999) or 999)

        if math.isnan(curr_straddle) or math.isnan(entry_straddle):
            continue

        pnl_pct = (curr_straddle - entry_straddle) / entry_straddle

        exit_reason = None
        exit_type   = None

        # Check exit conditions in priority order
        if days_to_cat <= P.DAYS_TO_CAT_EXIT:
            exit_reason = f"Catalyst in {days_to_cat}d — mandatory exit before event"
            exit_type   = "EXIT_CATALYST"

        elif not math.isnan(curr_iv_rank) and curr_iv_rank >= P.IV_RANK_EXIT_TARGET:
            exit_reason = f"IV rank {curr_iv_rank:.0f} reached target {P.IV_RANK_EXIT_TARGET:.0f} — vega expansion complete"
            exit_type   = "EXIT_TARGET"

        elif pnl_pct >= P.TAKE_PROFIT_PCT:
            exit_reason = f"Take profit: straddle +{pnl_pct:.0%} from entry"
            exit_type   = "EXIT_PROFIT"

        elif pnl_pct <= P.STOP_LOSS_PCT:
            exit_reason = f"Stop loss: straddle {pnl_pct:.0%} from entry"
            exit_type   = "EXIT_STOP"

        if exit_type:
            sig = VegaSignal(
                ticker=ticker,
                signal_date=datetime.today().strftime("%Y-%m-%d"),
                signal_type=exit_type,
                stock_price=float(current.get("stock_price", math.nan) or math.nan),
                days_to_catalyst=days_to_cat,
                avg_iv=float(current.get("avg_iv", math.nan) or math.nan),
                iv_rank_52w=curr_iv_rank,
                iv_rank_at_entry=iv_at_entry,
                straddle_mid=curr_straddle,
                entry_straddle_mid=entry_straddle,
                exit_straddle_mid=curr_straddle,
                pnl_pct=round(pnl_pct, 4),
                r1e_composite=float(current.get("r1e_composite", math.nan) or math.nan),
                exit_reason=exit_reason,
            )
            exits.append(sig)
            log.info(f"VEGA EXIT: {ticker} | {exit_type} | P&L {pnl_pct:+.0%} | {exit_reason}")

    return exits


# ── Full signal scan ──────────────────────────────────────────────────────────
def run_vega_signal_scan(
    scores_df: pd.DataFrame,
    open_positions_df: pd.DataFrame = None,
) -> tuple[list[VegaSignal], list[VegaSignal]]:
    """
    Scan scores_df for entry signals and check open positions for exits.
    Returns (entry_signals, exit_signals).
    """
    # Entry scan
    entries = []
    for _, row in scores_df.iterrows():
        sig = detect_entry_signal(row)
        if sig:
            entries.append(sig)

    # Sort by signal strength and IV rank (lowest IV rank = cheapest options = best entry)
    strength_order = {"STRONG": 0, "MODERATE": 1, "WEAK": 2}
    entries.sort(key=lambda s: (
        strength_order.get(s.signal_strength, 9),
        s.iv_rank_52w if not math.isnan(s.iv_rank_52w) else 99
    ))

    # Respect max concurrent positions
    if open_positions_df is not None and not open_positions_df.empty:
        current_open = len(open_positions_df)
        slots_available = max(0, P.MAX_CONCURRENT - current_open)
        entries = entries[:slots_available]

    # Exit scan
    exits = []
    if open_positions_df is not None and not open_positions_df.empty:
        exits = detect_exit_signals(open_positions_df, scores_df)

    log.info(f"Vega scan: {len(entries)} entries, {len(exits)} exits")
    return entries, exits
