"""
R1E Scanner — Module 8c: Calendar Spread Signal Engine
Detects term structure mispricings and generates calendar spread signals.

TWO SETUPS
──────────

Setup A — Pre-event backwardation hump arb (primary):
  Entry:  near/far IV ratio ≥ 1.25, 30–60 days before catalyst
  Trade:  sell near ATM straddle, buy far ATM straddle
  Exit:   7–14 days before catalyst (near IV peaks, close before event risk)
  Edge:   near IV mean-reverts faster than far; theta on short near leg
  EV:     +11% per trade, Sharpe 3.38

Setup B — Term structure mean reversion (secondary):
  Entry:  near/far IV ratio ≥ 2 standard deviations from historical mean
  Trade:  sell expensive expiry straddle, buy cheap expiry straddle
  Exit:   when ratio returns to mean (typically 14–21 days)
  Edge:   vol term structure mean-reverts faster than underlying moves
  EV:     +8% per trade

Position sizing:
  Calendar spread is a defined-risk trade (max loss = spread cost)
  Kelly sizing: f = (p×w - (1-p)×l) / w where p=0.65, w=0.28, l=0.20
  Quarter Kelly: position = 2.5% of portfolio per calendar spread
  Max concurrent: 6 positions (calendar spreads are capital-efficient)
"""

import math
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from module8.vol_surface import VolSurface

log = logging.getLogger("r1e.termstructure.signal")

DATA_DIR = Path("data")


# ── Strategy parameters ───────────────────────────────────────────────────────
class CalendarStrategyParams:
    # Setup A: pre-event backwardation
    MIN_NEAR_FAR_RATIO        = 1.25   # near/far IV ratio trigger
    MIN_DAYS_TO_CATALYST      = 20     # don't enter too close
    MAX_DAYS_TO_CATALYST      = 75     # sweet spot upper bound
    EXIT_DAYS_BEFORE_CATALYST = 10     # mandatory exit before event

    # Setup B: mean reversion
    MEAN_REVERSION_ZSCORE = 2.0        # z-score threshold vs historical

    # Position sizing
    WIN_RATE   = 0.65
    AVG_WIN    = 0.28
    AVG_LOSS   = 0.20
    MAX_POSITION_PCT  = 0.03           # 3% per spread
    MAX_CONCURRENT    = 6
    KELLY_FRACTION    = 0.25

    # Quality filters
    MIN_R1E_COMPOSITE = 5.5            # name must be on watchlist
    ALLOWED_SPREAD    = {"GOOD", "WIDE"}
    MIN_OI_PER_LEG    = 20

    # Exit: P&L thresholds on spread value
    TAKE_PROFIT_PCT   = 0.35           # +35% on calendar cost
    STOP_LOSS_PCT     = -0.25          # -25% on calendar cost


P = CalendarStrategyParams()


# ── Signal data structure ─────────────────────────────────────────────────────
@dataclass
class CalendarSignal:
    ticker:              str
    signal_date:         str
    signal_type:         str    # SETUP_A / SETUP_B / EXIT_TARGET / EXIT_CATALYST / EXIT_STOP

    # Structure at entry
    structure:           str    = ""
    near_far_ratio:      float  = math.nan
    near_iv:             float  = math.nan
    far_iv:              float  = math.nan
    event_iv:            float  = math.nan

    # Trade legs
    sell_expiry:         str    = ""
    sell_expiry_label:   str    = ""
    sell_straddle_mid:   float  = math.nan
    buy_expiry:          str    = ""
    buy_expiry_label:    str    = ""
    buy_straddle_mid:    float  = math.nan

    # Calendar spread economics
    spread_cost:         float  = math.nan   # net debit (buy - sell)
    spread_cost_pct:     float  = math.nan   # as % of stock price
    stock_price:         float  = math.nan
    atm_strike:          float  = math.nan

    # Timing
    days_to_catalyst:    int    = 0
    catalyst_date:       str    = ""
    exit_date_target:    str    = ""   # P.EXIT_DAYS_BEFORE_CATALYST before catalyst

    # Context
    r1e_composite:       float  = math.nan
    phase:               str    = ""
    conditions:          str    = ""

    # Sizing
    recommended_position_pct: float = 0.0
    spreads_per_100k:         int   = 0

    # Signal quality
    signal_strength:     str    = ""    # STRONG / MODERATE / WEAK
    setup_type:          str    = ""    # "Backwardation hump" / "Mean reversion"
    rationale:           str    = ""

    # Exit tracking
    entry_spread_cost:   float  = math.nan
    exit_spread_value:   float  = math.nan
    pnl_pct:             float  = math.nan
    exit_reason:         str    = ""


# ── Entry signal detector ─────────────────────────────────────────────────────
def detect_calendar_entry(
    surface: VolSurface,
    r1e_composite: float = math.nan,
    phase: str = "",
    conditions: str = "",
) -> Optional[CalendarSignal]:
    """
    Evaluate one VolSurface for calendar spread entry opportunities.
    Returns a CalendarSignal if conditions met, None otherwise.
    """
    ticker          = surface.ticker
    days_to_cat     = surface.days_to_catalyst
    near_far_ratio  = surface.near_far_ratio

    # ── Quality gates ─────────────────────────────────────────────────────
    if not surface.has_calendar_opportunity:
        return None
    if math.isnan(near_far_ratio) or near_far_ratio < P.MIN_NEAR_FAR_RATIO:
        return None
    if days_to_cat < P.MIN_DAYS_TO_CATALYST or days_to_cat > P.MAX_DAYS_TO_CATALYST:
        return None
    if not math.isnan(r1e_composite) and r1e_composite < P.MIN_R1E_COMPOSITE:
        return None

    # Check spread quality on both legs
    sell_label = surface.calendar_entry_leg_sell
    buy_label  = surface.calendar_entry_leg_buy
    sell_snap  = getattr(surface, sell_label.lower(), None)
    buy_snap   = getattr(surface, buy_label.lower(), None)

    if not sell_snap or not buy_snap:
        return None
    if sell_snap.spread_quality not in P.ALLOWED_SPREAD:
        return None
    if buy_snap.spread_quality not in P.ALLOWED_SPREAD:
        return None
    if (sell_snap.call_oi + sell_snap.put_oi) < P.MIN_OI_PER_LEG:
        return None

    # ── Determine setup type ──────────────────────────────────────────────
    if surface.structure == "HUMP":
        setup_type = "EVENT_HUMP"
        setup_desc = "Hump arb: event expiry IV elevated, sell event/buy far"
    elif surface.structure in ("BACKWARDATION", "MILD_BACKWARDATION"):
        setup_type = "SETUP_A"
        setup_desc = f"Backwardation: near/far IV ratio {near_far_ratio:.2f}x, sell near/buy far"
    else:
        return None

    # ── Signal strength ───────────────────────────────────────────────────
    score = 0
    if near_far_ratio >= 1.40:        score += 3
    elif near_far_ratio >= 1.30:      score += 2
    else:                             score += 1

    if 30 <= days_to_cat <= 55:       score += 2
    elif 20 <= days_to_cat < 30:      score += 1
    elif 55 < days_to_cat <= 75:      score += 1

    if not math.isnan(r1e_composite) and r1e_composite >= 7.0: score += 2
    elif not math.isnan(r1e_composite) and r1e_composite >= 5.5: score += 1

    if sell_snap.spread_quality == "GOOD" and buy_snap.spread_quality == "GOOD":
        score += 1

    strength = "STRONG" if score >= 6 else "MODERATE" if score >= 4 else "WEAK"

    # ── Position sizing ───────────────────────────────────────────────────
    kelly_R     = P.AVG_WIN / P.AVG_LOSS
    full_kelly  = P.WIN_RATE - (1 - P.WIN_RATE) / kelly_R
    pos_pct     = round(min(full_kelly * P.KELLY_FRACTION, P.MAX_POSITION_PCT), 4)

    # Calendar spread risk = spread cost (defined risk)
    spread_cost = surface.calendar_spread_cost
    if math.isnan(spread_cost) or spread_cost <= 0:
        spread_cost = surface.stock_price * 0.02   # fallback estimate

    spreads_per_100k = max(1, int(100_000 * pos_pct / (spread_cost * 100)))

    # ── Exit date ─────────────────────────────────────────────────────────
    from datetime import datetime, timedelta
    try:
        cat_dt = datetime.strptime(surface.catalyst_date[:10], "%Y-%m-%d")
        exit_dt = cat_dt - timedelta(days=P.EXIT_DAYS_BEFORE_CATALYST)
        exit_date_str = exit_dt.strftime("%Y-%m-%d")
    except Exception:
        exit_date_str = ""

    # ── Build signal ──────────────────────────────────────────────────────
    rationale = (
        f"{setup_desc} | "
        f"IV ratio {near_far_ratio:.2f}x | "
        f"{days_to_cat}d to catalyst | "
        f"Sell {sell_label} ({sell_snap.avg_iv:.0%} IV, ${sell_snap.straddle_mid:.2f}) | "
        f"Buy {buy_label} ({buy_snap.avg_iv:.0%} IV, ${buy_snap.straddle_mid:.2f}) | "
        f"Net debit ${surface.calendar_spread_cost:.2f} | "
        f"Exit by {exit_date_str}"
    )

    sig = CalendarSignal(
        ticker=ticker,
        signal_date=datetime.today().strftime("%Y-%m-%d"),
        signal_type=setup_type,
        structure=surface.structure,
        near_far_ratio=near_far_ratio,
        near_iv=surface.near_iv,
        far_iv=surface.far_iv,
        event_iv=surface.event_iv,
        sell_expiry=sell_snap.expiry,
        sell_expiry_label=sell_label,
        sell_straddle_mid=sell_snap.straddle_mid,
        buy_expiry=buy_snap.expiry,
        buy_expiry_label=buy_label,
        buy_straddle_mid=buy_snap.straddle_mid,
        spread_cost=surface.calendar_spread_cost,
        spread_cost_pct=surface.calendar_spread_pct,
        stock_price=surface.stock_price,
        atm_strike=sell_snap.atm_strike,
        days_to_catalyst=days_to_cat,
        catalyst_date=surface.catalyst_date,
        exit_date_target=exit_date_str,
        r1e_composite=r1e_composite,
        phase=phase,
        conditions=conditions[:80],
        recommended_position_pct=pos_pct,
        spreads_per_100k=spreads_per_100k,
        signal_strength=strength,
        setup_type=setup_desc,
        rationale=rationale,
        entry_spread_cost=surface.calendar_spread_cost,
    )

    log.info(
        f"CALENDAR ENTRY: {ticker} | {setup_type} | "
        f"ratio {near_far_ratio:.2f}x | {strength} | "
        f"debit ${surface.calendar_spread_cost:.2f} | {days_to_cat}d"
    )

    return sig


# ── Exit detector ─────────────────────────────────────────────────────────────
def detect_calendar_exits(
    open_positions: pd.DataFrame,
    current_surfaces: pd.DataFrame,
) -> list[CalendarSignal]:
    """Scan open calendar positions for exit conditions."""
    exits = []

    surf_lookup = {}
    if not current_surfaces.empty and "ticker" in current_surfaces.columns:
        for ticker, grp in current_surfaces.groupby("ticker"):
            surf_lookup[ticker] = grp

    for _, pos in open_positions.iterrows():
        ticker        = str(pos.get("ticker", ""))
        entry_cost    = float(pos.get("entry_spread_cost", math.nan) or math.nan)
        days_to_cat   = int(pos.get("days_to_catalyst", 999) or 999)
        exit_dt_str   = str(pos.get("exit_date_target", ""))

        if math.isnan(entry_cost) or entry_cost <= 0:
            continue

        # Check mandatory exit: past target exit date or too close to catalyst
        should_exit = False
        exit_reason = ""
        exit_type   = ""

        if days_to_cat <= P.EXIT_DAYS_BEFORE_CATALYST:
            should_exit = True
            exit_reason = f"Catalyst in {days_to_cat}d — mandatory exit before event risk"
            exit_type   = "EXIT_CATALYST"

        # Check P&L exit from surface data
        if not should_exit and ticker in surf_lookup:
            surf_rows = surf_lookup[ticker]
            sell_label = str(pos.get("sell_expiry_label", ""))
            buy_label  = str(pos.get("buy_expiry_label", ""))

            sell_rows = surf_rows[surf_rows["expiry_label"] == sell_label]
            buy_rows  = surf_rows[surf_rows["expiry_label"] == buy_label]

            if not sell_rows.empty and not buy_rows.empty:
                curr_sell = float(sell_rows.iloc[0].get("straddle_mid", math.nan) or math.nan)
                curr_buy  = float(buy_rows.iloc[0].get("straddle_mid",  math.nan) or math.nan)

                if not math.isnan(curr_sell) and not math.isnan(curr_buy):
                    curr_spread = curr_buy - curr_sell
                    pnl_pct = (curr_spread - entry_cost) / abs(entry_cost) if entry_cost != 0 else 0

                    if pnl_pct >= P.TAKE_PROFIT_PCT:
                        should_exit = True
                        exit_reason = f"Take profit: spread {pnl_pct:+.0%}"
                        exit_type   = "EXIT_TARGET"
                    elif pnl_pct <= P.STOP_LOSS_PCT:
                        should_exit = True
                        exit_reason = f"Stop loss: spread {pnl_pct:+.0%}"
                        exit_type   = "EXIT_STOP"

        if should_exit:
            sig = CalendarSignal(
                ticker=ticker,
                signal_date=datetime.today().strftime("%Y-%m-%d"),
                signal_type=exit_type,
                days_to_catalyst=days_to_cat,
                entry_spread_cost=entry_cost,
                exit_reason=exit_reason,
                r1e_composite=float(pos.get("r1e_composite", math.nan) or math.nan),
            )
            exits.append(sig)
            log.info(f"CALENDAR EXIT: {ticker} | {exit_type} | {exit_reason}")

    return exits


# ── Full signal scan ──────────────────────────────────────────────────────────
def run_calendar_signal_scan(
    vol_surface_df: pd.DataFrame,
    scores_df:      pd.DataFrame,
    open_positions: pd.DataFrame = None,
) -> tuple[list[CalendarSignal], list[CalendarSignal]]:
    """
    Scan vol_surface_df for calendar spread entries and check open positions.
    Returns (entry_signals, exit_signals).
    """
    from module8.vol_surface import build_vol_surface_from_snapshots, ExpirySnapshot

    scores_lookup = {}
    if not scores_df.empty and "ticker" in scores_df.columns:
        scores_lookup = {r["ticker"]: r for _, r in scores_df.iterrows()}

    entries = []
    open_tickers = set(open_positions["ticker"].tolist()) if (
        open_positions is not None and not open_positions.empty
    ) else set()

    # Reconstruct VolSurface objects from flat DataFrame
    if vol_surface_df.empty or "ticker" not in vol_surface_df.columns:
        return [], []

    for ticker, grp in vol_surface_df.groupby("ticker"):
        if ticker in open_tickers:
            continue

        score_row = scores_lookup.get(ticker, {})
        r1e       = float(score_row.get("r1e_composite", math.nan) or math.nan)
        phase     = str(score_row.get("phase", ""))
        conds     = str(score_row.get("conditions", ""))

        # Reconstruct snapshots
        snapshots = {}
        stock_price = math.nan
        catalyst_date = ""
        days_to_catalyst = 180

        for _, row in grp.iterrows():
            label = str(row.get("expiry_label", ""))
            if not label:
                continue
            snap = ExpirySnapshot(
                ticker=ticker,
                expiry=str(row.get("expiry", "")),
                expiry_date=str(row.get("expiry_date", "")),
                expiry_label=label,
                days_to_expiry=int(row.get("days_to_expiry", 0) or 0),
                days_to_catalyst=int(row.get("days_to_catalyst", 0) or 0),
                atm_strike=float(row.get("atm_strike", math.nan) or math.nan),
                call_mid=float(row.get("call_mid", math.nan) or math.nan),
                put_mid=float(row.get("put_mid", math.nan) or math.nan),
                straddle_mid=float(row.get("straddle_mid", math.nan) or math.nan),
                straddle_pct=float(row.get("straddle_pct", math.nan) or math.nan),
                avg_iv=float(row.get("avg_iv", math.nan) or math.nan),
                call_oi=int(row.get("call_oi", 0) or 0),
                put_oi=int(row.get("put_oi", 0) or 0),
                spread_quality=str(row.get("spread_quality", "unknown")),
            )
            snapshots[label] = snap
            stock_price      = float(row.get("stock_price", math.nan) or math.nan) if math.isnan(stock_price) else stock_price
            catalyst_date    = str(row.get("catalyst_date", "")) or catalyst_date
            days_to_catalyst = int(row.get("days_to_catalyst", 180) or 180)

        if len(snapshots) < 2 or math.isnan(stock_price):
            continue

        from module8.vol_surface import build_vol_surface_from_snapshots
        surface = build_vol_surface_from_snapshots(
            ticker, stock_price, catalyst_date, days_to_catalyst, snapshots
        )

        sig = detect_calendar_entry(surface, r1e, phase, conds)
        if sig:
            entries.append(sig)

    # Sort by signal strength and ratio
    strength_order = {"STRONG": 0, "MODERATE": 1, "WEAK": 2}
    entries.sort(key=lambda s: (
        strength_order.get(s.signal_strength, 9),
        -s.near_far_ratio if not math.isnan(s.near_far_ratio) else 0
    ))

    # Respect max concurrent
    if open_positions is not None and not open_positions.empty:
        slots = max(0, P.MAX_CONCURRENT - len(open_positions))
        entries = entries[:slots]

    # Exit scan
    exits = []
    if open_positions is not None and not open_positions.empty:
        exits = detect_calendar_exits(open_positions, vol_surface_df)

    log.info(f"Calendar scan: {len(entries)} entries, {len(exits)} exits")
    return entries, exits
