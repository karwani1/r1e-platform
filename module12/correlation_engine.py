"""
R1E Scanner — Module 12c: Correlation & Concentration Engine
Detects correlated positions and adjusts sizing to prevent
the portfolio from becoming accidentally concentrated.

Two types of correlation to manage:

1. STRATEGY CORRELATION
   M5 (vega) and M8 (calendar) are both vol strategies — both profit
   from IV expansion. Running both at full Kelly doubles the vol bet.
   Cap: combined M5+M8 allocation ≤ 1.5× single-strategy max.

2. NAME CORRELATION
   Two positions in the same name (e.g. M9_MA + M10_INSIDER both
   on AVIR) create concentrated single-name exposure.
   Cap: total per name across ALL strategies ≤ 8%.

3. CATALYST CLUSTER
   Multiple positions reading out in the same 7-day window creates
   portfolio-level binary risk that can't be diversified away.
   Cap: max 12% exposure to catalysts in any 7-day window.

4. TA CONCENTRATION
   Oncology names tend to move together on sector news.
   Cap: max 20% in any single TA.
"""

import math
import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

log = logging.getLogger("r1e.risk.correlation")


# ── Strategy correlation matrix ───────────────────────────────────────────────
STRATEGY_CORRELATION = {
    ("M5_VEGA",    "M8_CALENDAR"): 0.65,   # HIGH — both volatility
    ("M5_VEGA",    "M6_CRL"):      0.10,
    ("M5_VEGA",    "M9_MA"):       0.05,
    ("M5_VEGA",    "M10_INSIDER"): 0.10,
    ("M8_CALENDAR","M6_CRL"):      0.10,
    ("M8_CALENDAR","M9_MA"):       0.05,
    ("M8_CALENDAR","M10_INSIDER"): 0.10,
    ("M6_CRL",     "M9_MA"):       0.25,
    ("M6_CRL",     "M10_INSIDER"): 0.30,
    ("M9_MA",      "M10_INSIDER"): 0.45,   # HIGH — both bullish equity signals
}

TA_CORRELATION = {
    ("oncology",   "cancer"):      0.80,
    ("oncology",   "leukemia"):    0.75,
    ("oncology",   "lymphoma"):    0.75,
    ("antiviral",  "hepatitis"):   0.70,
    ("antiviral",  "HIV"):         0.65,
    ("rare disease","genetic"):    0.60,
    ("autoimmune", "immunology"):  0.55,
}

MAX_CATALYST_WEEK_PCT  = 0.12
MAX_TA_PCT             = 0.20
MAX_SINGLE_NAME_PCT    = 0.08
MAX_VOL_COMBINED_PCT   = 0.045   # M5 + M8 combined cap (1.5× each 3%)


# ── Concentration analysis ────────────────────────────────────────────────────
@dataclass
class ConcentrationReport:
    as_of: str

    # Name concentration
    name_exposures: dict = field(default_factory=dict)   # {ticker: total_pct}
    names_at_cap:   list = field(default_factory=list)   # names at/near 8% cap

    # Strategy concentration
    strategy_exposures: dict = field(default_factory=dict)
    vol_combined_pct:   float = 0.0
    vol_at_cap:         bool  = False

    # TA concentration
    ta_exposures:       dict  = field(default_factory=dict)
    ta_at_cap:          list  = field(default_factory=list)

    # Catalyst cluster
    catalyst_windows:   dict  = field(default_factory=dict)  # {week: {tickers, total_pct}}
    catalyst_clusters:  list  = field(default_factory=list)  # weeks with >12% exposure

    # Risk score
    concentration_score: float = 10.0   # 10=perfectly diversified, 0=dangerously concentrated
    alerts:              list  = field(default_factory=list)


def analyse_concentration(positions: list) -> ConcentrationReport:
    """
    Analyse all open positions for concentration risks.
    """
    from datetime import date, datetime, timedelta
    report = ConcentrationReport(as_of=date.today().strftime("%Y-%m-%d"))
    penalties = 0.0

    if not positions:
        return report

    # Name exposure
    for p in positions:
        ticker = p.ticker
        report.name_exposures[ticker] = report.name_exposures.get(ticker, 0) + p.size_pct

    for ticker, pct in report.name_exposures.items():
        if pct >= MAX_SINGLE_NAME_PCT * 0.90:
            report.names_at_cap.append(f"{ticker} {pct:.1%}")
            if pct > MAX_SINGLE_NAME_PCT:
                penalties += (pct - MAX_SINGLE_NAME_PCT) * 20
                report.alerts.append(f"NAME OVER CAP: {ticker} at {pct:.1%} (max {MAX_SINGLE_NAME_PCT:.0%})")

    # Strategy exposure
    for p in positions:
        s = p.strategy
        report.strategy_exposures[s] = report.strategy_exposures.get(s, 0) + p.size_pct

    # Vol combined check
    vol_pct = (report.strategy_exposures.get("M5_VEGA", 0) +
               report.strategy_exposures.get("M8_CALENDAR", 0))
    report.vol_combined_pct = round(vol_pct, 4)
    if vol_pct > MAX_VOL_COMBINED_PCT:
        report.vol_at_cap = True
        penalties += (vol_pct - MAX_VOL_COMBINED_PCT) * 10
        report.alerts.append(
            f"VOL COMBINED: M5+M8 at {vol_pct:.1%} (max {MAX_VOL_COMBINED_PCT:.1%})"
        )

    # TA exposure
    for p in positions:
        ta = (p.ta or "unknown").lower()
        report.ta_exposures[ta] = report.ta_exposures.get(ta, 0) + p.size_pct

    # Check for correlated TAs
    for (ta1, ta2), corr in TA_CORRELATION.items():
        combined = report.ta_exposures.get(ta1, 0) + report.ta_exposures.get(ta2, 0)
        if combined > MAX_TA_PCT:
            effective_pct = combined * (1 + corr) / 2  # correlation-adjusted
            if effective_pct > MAX_TA_PCT:
                report.ta_at_cap.append(f"{ta1}/{ta2}")
                penalties += (effective_pct - MAX_TA_PCT) * 5
                report.alerts.append(
                    f"TA CONCENTRATION: {ta1}+{ta2} combined {combined:.1%} "
                    f"(corr {corr:.2f}, effective {effective_pct:.1%})"
                )

    for ta, pct in report.ta_exposures.items():
        if pct > MAX_TA_PCT:
            report.ta_at_cap.append(ta)
            penalties += (pct - MAX_TA_PCT) * 5
            report.alerts.append(f"TA CAP: {ta} at {pct:.1%} (max {MAX_TA_PCT:.0%})")

    # Catalyst cluster analysis
    today = date.today()
    for p in positions:
        if not p.catalyst_date:
            continue
        try:
            cat_dt = datetime.strptime(p.catalyst_date[:10], "%Y-%m-%d").date()
            # Round to week
            week_start = cat_dt - timedelta(days=cat_dt.weekday())
            week_key   = week_start.strftime("%Y-%m-%d")

            if week_key not in report.catalyst_windows:
                report.catalyst_windows[week_key] = {"tickers": [], "total_pct": 0}
            report.catalyst_windows[week_key]["tickers"].append(p.ticker)
            report.catalyst_windows[week_key]["total_pct"] += p.size_pct
        except ValueError:
            pass

    for week, data in report.catalyst_windows.items():
        if data["total_pct"] > MAX_CATALYST_WEEK_PCT:
            report.catalyst_clusters.append(week)
            penalties += (data["total_pct"] - MAX_CATALYST_WEEK_PCT) * 8
            tickers = ", ".join(set(data["tickers"]))
            report.alerts.append(
                f"CATALYST CLUSTER: week of {week} — {data['total_pct']:.0%} "
                f"exposure ({tickers})"
            )

    report.concentration_score = round(max(0.0, 10.0 - penalties), 2)
    return report


# ── Correlation-adjusted sizing ───────────────────────────────────────────────
def correlation_adjust_size(
    ticker:          str,
    new_strategy:    str,
    proposed_pct:    float,
    open_positions:  list,
) -> tuple[float, str]:
    """
    Adjust a proposed position size downward if it would create
    correlated concentration.

    Returns (adjusted_pct, reason).
    """
    reason_parts = []
    adjusted = proposed_pct

    # Check name exposure across all open positions
    current_name_pct = sum(
        p.size_pct for p in open_positions
        if p.ticker == ticker
    )
    if current_name_pct + adjusted > MAX_SINGLE_NAME_PCT:
        available = max(0, MAX_SINGLE_NAME_PCT - current_name_pct)
        if adjusted > available:
            adjusted = available
            reason_parts.append(f"name cap ({current_name_pct:.1%} existing)")

    # Check strategy correlation with existing positions
    existing_strategies = {p.strategy for p in open_positions}
    for existing_strat in existing_strategies:
        pair = tuple(sorted([new_strategy, existing_strat]))
        corr = STRATEGY_CORRELATION.get(pair, 0.0)
        if corr >= 0.50:
            # High correlation — reduce by correlation factor
            existing_pct = sum(
                p.size_pct for p in open_positions
                if p.strategy == existing_strat
            )
            # Correlation-adjusted reduction: multiply by (1 - correlation)
            reduction_factor = 1 - (corr - 0.50) * 0.5
            adjusted *= reduction_factor
            reason_parts.append(
                f"corr with {existing_strat} ({corr:.2f}) reduces size by {(1-reduction_factor):.0%}"
            )

    # Check vol combined cap
    if new_strategy in ("M5_VEGA", "M8_CALENDAR"):
        current_vol = sum(
            p.size_pct for p in open_positions
            if p.strategy in ("M5_VEGA", "M8_CALENDAR")
        )
        if current_vol + adjusted > MAX_VOL_COMBINED_PCT:
            available_vol = max(0, MAX_VOL_COMBINED_PCT - current_vol)
            if adjusted > available_vol:
                adjusted = available_vol
                reason_parts.append(f"vol combined cap ({current_vol:.1%} existing M5+M8)")

    adjusted = round(max(0.0, adjusted), 4)
    reason   = " | ".join(reason_parts) if reason_parts else "no adjustments"
    return adjusted, reason
