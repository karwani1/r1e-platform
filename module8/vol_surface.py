"""
R1E Scanner — Module 8a: Volatility Surface Puller
Extends Module 2's single-expiry snapshot to a full term structure.

For each ticker, fetches ATM straddle prices at:
  - Near expiry  (first monthly after 14 days)
  - Mid expiry   (first monthly after 45 days)
  - Far expiry   (first monthly after 90 days)
  - Event expiry (first monthly bracketing catalyst date, from Module 2)

This gives us the shape of the IV term structure — whether it is:
  BACKWARDATION : near IV > far IV (hump around event → calendar spread opportunity)
  CONTANGO      : near IV < far IV (normal, no edge)
  FLAT          : near ≈ far IV (no term structure signal)

Output: data/vol_surface.csv — one row per ticker per expiry
"""

import math
import logging
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd

log = logging.getLogger("r1e.termstructure.surface")


# ── Vol surface snapshot ──────────────────────────────────────────────────────
@dataclass
class ExpirySnapshot:
    """IV and straddle data for one expiry date."""
    ticker:          str
    expiry:          str        # YYYYMMDD
    expiry_date:     str        # YYYY-MM-DD
    expiry_label:    str        # NEAR / MID / FAR / EVENT
    days_to_expiry:  int
    days_to_catalyst: int
    atm_strike:      float

    call_mid:        float = math.nan
    put_mid:         float = math.nan
    straddle_mid:    float = math.nan
    straddle_pct:    float = math.nan
    avg_iv:          float = math.nan
    call_oi:         int   = 0
    put_oi:          int   = 0
    spread_quality:  str   = "unknown"
    scan_date:       str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


@dataclass
class VolSurface:
    """Full term structure for one ticker."""
    ticker:           str
    stock_price:      float
    catalyst_date:    str
    days_to_catalyst: int
    scan_date:        str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Per-expiry snapshots
    near:  Optional[ExpirySnapshot] = None
    mid:   Optional[ExpirySnapshot] = None
    far:   Optional[ExpirySnapshot] = None
    event: Optional[ExpirySnapshot] = None

    # Term structure metrics
    near_iv:          float = math.nan
    mid_iv:           float = math.nan
    far_iv:           float = math.nan
    event_iv:         float = math.nan

    # Slope metrics
    near_far_ratio:   float = math.nan  # near_iv / far_iv. >1 = backwardation
    near_mid_ratio:   float = math.nan
    slope_per_day:    float = math.nan  # (far_iv - near_iv) / (far_dte - near_dte)

    # Structure classification
    structure:        str   = "UNKNOWN"  # BACKWARDATION / CONTANGO / FLAT / HUMP
    hump_expiry:      str   = ""         # which expiry has the peak IV

    # Calendar spread opportunity
    has_calendar_opportunity: bool  = False
    calendar_entry_leg_sell:  str   = ""  # which expiry to sell
    calendar_entry_leg_buy:   str   = ""  # which expiry to buy
    calendar_spread_cost:     float = math.nan
    calendar_spread_pct:      float = math.nan


# ── Expiry selection for term structure ───────────────────────────────────────
def select_term_structure_expiries(
    available_expiries: list[str],
    catalyst_date_str:  str,
    today:              date = None,
) -> dict[str, str]:
    """
    Select four expiries that capture the full term structure shape.
    Returns {label: expiry_YYYYMMDD}.

    Labels:
      NEAR  = first monthly ≥ 14 days out
      MID   = first monthly ≥ 45 days out
      FAR   = first monthly ≥ 90 days out
      EVENT = first monthly that brackets the catalyst (from Module 2 logic)
    """
    if today is None:
        today = date.today()

    result = {}
    sorted_exp = sorted(available_expiries)

    # NEAR: first expiry ≥ 14 days
    for e in sorted_exp:
        try:
            exp_dt = datetime.strptime(e, "%Y%m%d").date()
            if (exp_dt - today).days >= 14:
                result["NEAR"] = e
                break
        except ValueError:
            continue

    # MID: first expiry ≥ 45 days
    for e in sorted_exp:
        try:
            exp_dt = datetime.strptime(e, "%Y%m%d").date()
            if (exp_dt - today).days >= 45:
                result["MID"] = e
                break
        except ValueError:
            continue

    # FAR: first expiry ≥ 90 days
    for e in sorted_exp:
        try:
            exp_dt = datetime.strptime(e, "%Y%m%d").date()
            if (exp_dt - today).days >= 90:
                result["FAR"] = e
                break
        except ValueError:
            continue

    # EVENT: first expiry ≥ 14 days after catalyst
    if catalyst_date_str and not pd.isna(catalyst_date_str):
        try:
            cat_dt = datetime.strptime(str(catalyst_date_str)[:10], "%Y-%m-%d").date()
            for e in sorted_exp:
                try:
                    exp_dt = datetime.strptime(e, "%Y%m%d").date()
                    days_after_cat = (exp_dt - cat_dt).days
                    if 7 <= days_after_cat <= 60:
                        result["EVENT"] = e
                        break
                except ValueError:
                    continue
        except ValueError:
            pass

    # De-duplicate: if two labels map to same expiry, drop the lower-priority one
    seen = {}
    for label in ["EVENT", "FAR", "MID", "NEAR"]:
        if label in result:
            e = result[label]
            if e not in seen.values():
                seen[label] = e
    return seen


# ── Term structure analysis ───────────────────────────────────────────────────
def classify_term_structure(surface: VolSurface) -> VolSurface:
    """
    Classify the shape of the IV term structure and identify calendar
    spread opportunities.
    """
    ivs = {
        "NEAR":  surface.near_iv,
        "MID":   surface.mid_iv,
        "FAR":   surface.far_iv,
        "EVENT": surface.event_iv,
    }

    # Filter to valid IVs
    valid_ivs = {k: v for k, v in ivs.items() if not math.isnan(v)}
    if len(valid_ivs) < 2:
        surface.structure = "INSUFFICIENT_DATA"
        return surface

    max_iv_label = max(valid_ivs, key=valid_ivs.get)
    min_iv_label = min(valid_ivs, key=valid_ivs.get)
    max_iv       = valid_ivs[max_iv_label]
    min_iv       = valid_ivs[min_iv_label]

    # Near/far ratio
    if not math.isnan(surface.near_iv) and not math.isnan(surface.far_iv):
        surface.near_far_ratio = round(surface.near_iv / surface.far_iv, 3)
    if not math.isnan(surface.near_iv) and not math.isnan(surface.mid_iv):
        surface.near_mid_ratio = round(surface.near_iv / surface.mid_iv, 3)

    # Slope per day (annualised vol per day)
    near_snap = surface.near
    far_snap  = surface.far
    if (near_snap and far_snap and
            not math.isnan(surface.near_iv) and not math.isnan(surface.far_iv)):
        dte_diff = far_snap.days_to_expiry - near_snap.days_to_expiry
        if dte_diff > 0:
            surface.slope_per_day = round(
                (surface.far_iv - surface.near_iv) / dte_diff, 6
            )

    # Classify structure
    ratio = surface.near_far_ratio

    if math.isnan(ratio):
        surface.structure = "UNKNOWN"
    elif ratio >= 1.25:
        # Strong backwardation — classic pre-event hump
        surface.structure  = "BACKWARDATION"
        surface.hump_expiry = max_iv_label
    elif ratio >= 1.10:
        # Mild backwardation
        surface.structure = "MILD_BACKWARDATION"
        surface.hump_expiry = max_iv_label
    elif ratio <= 0.85:
        surface.structure = "CONTANGO"
    elif 0.90 <= ratio <= 1.10:
        surface.structure = "FLAT"
    else:
        surface.structure = "MILD_CONTANGO"

    # Identify EVENT expiry as hump if it's the peak
    if ("EVENT" in valid_ivs and
            surface.event_iv == max(valid_ivs.values()) and
            surface.event_iv > surface.near_iv * 1.05):
        surface.structure   = "HUMP"
        surface.hump_expiry = "EVENT"

    # Calendar spread opportunity
    # Condition: backwardation or hump AND ratio ≥ 1.20
    if surface.structure in ("BACKWARDATION", "HUMP") and not math.isnan(ratio) and ratio >= 1.20:
        surface.has_calendar_opportunity = True

        # Sell the expensive leg, buy the cheap leg
        if surface.structure == "HUMP" and surface.event_iv > surface.near_iv:
            surface.calendar_entry_leg_sell = "EVENT"
            surface.calendar_entry_leg_buy  = "FAR"
        else:
            surface.calendar_entry_leg_sell = "NEAR"
            surface.calendar_entry_leg_buy  = "FAR"

        # Calendar spread cost
        sell_snap = getattr(surface, surface.calendar_entry_leg_sell.lower(), None)
        buy_snap  = getattr(surface, surface.calendar_entry_leg_buy.lower(),  None)

        if sell_snap and buy_snap:
            sell_straddle = sell_snap.straddle_mid
            buy_straddle  = buy_snap.straddle_mid

            if not math.isnan(sell_straddle) and not math.isnan(buy_straddle):
                # Calendar spread = buy far - sell near (net debit)
                surface.calendar_spread_cost = round(buy_straddle - sell_straddle, 4)
                if surface.stock_price > 0:
                    surface.calendar_spread_pct = round(
                        surface.calendar_spread_cost / surface.stock_price, 4
                    )

    return surface


def build_vol_surface_from_snapshots(
    ticker: str,
    stock_price: float,
    catalyst_date: str,
    days_to_catalyst: int,
    snapshots: dict[str, ExpirySnapshot],  # {label: ExpirySnapshot}
) -> VolSurface:
    """
    Build a VolSurface from a dict of ExpirySnapshots.
    Populates all IV metrics and classifies term structure.
    """
    surface = VolSurface(
        ticker=ticker,
        stock_price=stock_price,
        catalyst_date=catalyst_date,
        days_to_catalyst=days_to_catalyst,
    )

    for label, snap in snapshots.items():
        label_lower = label.lower()
        if hasattr(surface, label_lower):
            setattr(surface, label_lower, snap)
        iv_attr = f"{label_lower}_iv"
        if hasattr(surface, iv_attr):
            setattr(surface, iv_attr, snap.avg_iv)

    return classify_term_structure(surface)


def vol_surface_to_rows(surface: VolSurface) -> list[dict]:
    """Convert VolSurface to flat rows for CSV storage."""
    rows = []
    for label in ["NEAR", "MID", "FAR", "EVENT"]:
        snap = getattr(surface, label.lower(), None)
        if snap is None:
            continue
        row = asdict(snap)
        row.update({
            "near_far_ratio":            surface.near_far_ratio,
            "structure":                 surface.structure,
            "has_calendar_opportunity":  surface.has_calendar_opportunity,
            "calendar_entry_leg_sell":   surface.calendar_entry_leg_sell,
            "calendar_entry_leg_buy":    surface.calendar_entry_leg_buy,
            "calendar_spread_cost":      surface.calendar_spread_cost,
            "calendar_spread_pct":       surface.calendar_spread_pct,
        })
        rows.append(row)
    return rows
