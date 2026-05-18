"""
R1E Scanner — Module 10b: Insider Signal Engine
Transforms raw Form 4 purchase transactions into conviction signals.

The core insight from our AVIR session:
  7 insiders bought with personal cash 60 days pre-catalyst.
  BML (fund) at 23% portfolio concentration.
  Zero insider selling since IPO.

That combination is the strongest possible signal. This engine
quantifies it systematically across the entire universe.

Scoring model (calibrated on Lakonishok & Lee 2001, Cohen et al. 2012,
and our own AVIR/IMUX/NGNE observations):

  Individual transaction score = role_weight × timing_weight × size_weight
  Cluster score = individual_scores × cluster_multiplier
  Final signal = cluster_score × catalyst_proximity_bonus

Signal tiers:
  CONVICTION (≥ 15.0): Multiple insiders, large purchases, 30–90d pre-catalyst
  STRONG     (≥  8.0): CEO/CMO purchase, notable size, good timing
  MODERATE   (≥  4.0): Director purchase or smaller officer purchase
  WEAK       (<  4.0): Token purchases, poor timing
"""

import math
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd
import numpy as np

log = logging.getLogger("r1e.insider.signal")

DATA_DIR = Path("data")

# ── Weighting tables ──────────────────────────────────────────────────────────
TIMING_WEIGHTS = {
    # days_before_catalyst → weight
    (30,  90):  3.0,   # sweet spot: 30–90 days before readout
    (90,  180): 2.0,   # 3–6 months before
    (180, 365): 1.2,   # 6–12 months before
    (0,   30):  1.5,   # very near — could be normal, slightly discounted
}

SIZE_WEIGHTS = {
    # purchase_pct_net_worth → weight
    (0.20, float('inf')): 4.0,   # >20% net worth: extraordinary
    (0.05, 0.20):         3.0,   # 5–20%: high conviction
    (0.01, 0.05):         2.0,   # 1–5%: meaningful
    (0.001, 0.01):        1.0,   # 0.1–1%: token
}

CLUSTER_MULTIPLIERS = {
    1: 1.0,
    2: 1.4,
    3: 1.8,
    4: 2.2,
    5: 2.5,
    6: 2.8,
    7: 3.0,  # AVIR-level: 7 insiders
}

SELL_PENALTY = 0.6   # if any insider sold recently, reduce cluster signal


# ── Signal data structure ─────────────────────────────────────────────────────
@dataclass
class InsiderSignal:
    ticker:             str
    scan_date:          str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Cluster summary
    n_purchasers:       int   = 0
    n_transactions:     int   = 0
    total_value_usd:    float = 0.0
    avg_days_before_cat: float = 0.0

    # Signal score
    raw_score:          float = 0.0
    cluster_score:      float = 0.0
    final_score:        float = 0.0
    tier:               str   = "WEAK"

    # Best individual transaction
    best_insider_name:  str   = ""
    best_insider_role:  str   = ""
    best_purchase_usd:  float = 0.0
    best_pct_net_worth: float = 0.0
    best_days_before:   int   = 0

    # All purchasers summary
    purchasers_summary: str   = ""  # "CEO $500K, CMO $200K, Director $50K"
    roles_buying:       str   = ""  # "CEO,CMO,DIRECTOR"

    # Red flags
    has_recent_sales:   bool  = False
    sale_warning:       str   = ""
    zero_sales_since_ipo: bool = False  # strongest positive flag

    # Context
    catalyst_date:      str   = ""
    days_to_catalyst:   int   = 0
    phase:              str   = ""
    r1e_composite:      float = math.nan
    m9_ma_score:        int   = 0    # from Module 9

    # Combined conviction (insider + M9)
    combined_conviction: float = 0.0
    combined_tier:       str   = "WEAK"
    recommended_action:  str   = "MONITOR"
    signal_rationale:    str   = ""


# ── Individual transaction scoring ────────────────────────────────────────────
def score_timing(days_before_catalyst: int) -> float:
    """Score timing of purchase relative to catalyst."""
    if days_before_catalyst <= 0:
        return 0.5   # purchased after catalyst — limited forward signal
    for (lo, hi), weight in TIMING_WEIGHTS.items():
        if lo <= days_before_catalyst < hi:
            return weight
    return 0.8   # >365 days — very early, some credit


def score_size(purchase_pct_net_worth: float) -> float:
    """Score purchase size relative to insider net worth proxy."""
    if purchase_pct_net_worth <= 0:
        return 0.5
    for (lo, hi), weight in SIZE_WEIGHTS.items():
        if lo <= purchase_pct_net_worth < hi:
            return weight
    return 0.5


def score_transaction(txn: pd.Series) -> float:
    """
    Score one transaction.
    Individual score = role_weight × timing_weight × size_weight
    """
    role_weight   = float(txn.get("role_weight", 1.0) or 1.0)
    days_before   = int(txn.get("days_before_catalyst", 0) or 0)
    pct_nw        = float(txn.get("purchase_pct_net_worth", 0.0) or 0.0)
    total_value   = float(txn.get("total_value", 0.0) or 0.0)

    # Fallback size signal if net worth proxy is unavailable
    if pct_nw <= 0 and total_value > 0:
        # Use absolute dollar size as proxy
        if total_value >= 500_000:  pct_nw = 0.05
        elif total_value >= 100_000: pct_nw = 0.01
        elif total_value >= 25_000:  pct_nw = 0.002
        else:                        pct_nw = 0.0005

    timing_w = score_timing(days_before)
    size_w   = score_size(pct_nw)

    return round(role_weight * timing_w * size_w, 3)


# ── Cluster detection ─────────────────────────────────────────────────────────
def detect_cluster(txns_df: pd.DataFrame, cluster_window_days: int = 30) -> pd.DataFrame:
    """
    Group transactions into clusters: multiple insiders buying within
    cluster_window_days of each other.
    Returns DataFrame with cluster_id added.
    """
    if txns_df.empty:
        return txns_df

    df = txns_df.copy()
    df["txn_date_parsed"] = pd.to_datetime(df["transaction_date"], errors="coerce")
    df = df.sort_values("txn_date_parsed")

    # Assign cluster IDs
    cluster_id   = 0
    cluster_start = None
    cluster_ids  = []

    for _, row in df.iterrows():
        txn_dt = row["txn_date_parsed"]
        if pd.isna(txn_dt):
            cluster_ids.append(-1)
            continue
        if cluster_start is None or (txn_dt - cluster_start).days > cluster_window_days:
            cluster_id   += 1
            cluster_start = txn_dt
        cluster_ids.append(cluster_id)

    df["cluster_id"] = cluster_ids
    return df


# ── Main signal generator ─────────────────────────────────────────────────────
def generate_insider_signal(
    ticker:           str,
    txns_df:          pd.DataFrame,
    catalyst_date:    str   = "",
    days_to_catalyst: int   = 0,
    phase:            str   = "",
    r1e_composite:    float = math.nan,
    m9_ma_score:      int   = 0,
    shares_outstanding_m: float = math.nan,
) -> InsiderSignal:
    """
    Generate an InsiderSignal from all transactions for one ticker.
    Only processes purchase transactions (code P).
    """
    sig = InsiderSignal(
        ticker=ticker,
        catalyst_date=catalyst_date,
        days_to_catalyst=days_to_catalyst,
        phase=phase,
        r1e_composite=r1e_composite,
        m9_ma_score=m9_ma_score,
    )

    if txns_df.empty:
        return sig

    # Filter to purchases only
    purchases = txns_df[txns_df["transaction_code"] == "P"].copy()
    sales     = txns_df[txns_df["transaction_code"] == "S"]

    sig.has_recent_sales = not sales.empty
    if sig.has_recent_sales:
        sig.sale_warning = f"{len(sales)} insider sale(s) detected — reduces signal quality"

    if purchases.empty:
        return sig

    # Score each transaction
    purchases["txn_score"] = purchases.apply(score_transaction, axis=1)

    # Detect clusters
    purchases = detect_cluster(purchases)

    # Find best cluster (highest total score)
    cluster_scores = purchases.groupby("cluster_id")["txn_score"].sum()
    best_cluster_id = cluster_scores.idxmax()
    cluster_txns    = purchases[purchases["cluster_id"] == best_cluster_id]

    # Cluster metrics
    n_purchasers    = cluster_txns["insider_name"].nunique()
    n_transactions  = len(cluster_txns)
    total_value     = cluster_txns["total_value"].sum()
    raw_score       = cluster_txns["txn_score"].sum()

    # Cluster multiplier
    multiplier      = CLUSTER_MULTIPLIERS.get(
        min(n_purchasers, 7),
        CLUSTER_MULTIPLIERS[7]
    )
    cluster_score   = round(raw_score * multiplier, 3)

    # Sale penalty
    if sig.has_recent_sales:
        cluster_score *= SELL_PENALTY

    # Catalyst proximity bonus
    if 30 <= days_to_catalyst <= 90:
        proximity_bonus = 1.3
    elif 90 < days_to_catalyst <= 180:
        proximity_bonus = 1.1
    else:
        proximity_bonus = 1.0

    final_score = round(cluster_score * proximity_bonus, 3)

    # Best individual transaction
    best_idx  = cluster_txns["txn_score"].idxmax()
    best_txn  = cluster_txns.loc[best_idx]

    # Purchasers summary
    summaries = []
    for _, row in cluster_txns.sort_values("txn_score", ascending=False).iterrows():
        role  = str(row.get("role_category", ""))
        name  = str(row.get("insider_name", "")).split()[-1]  # last name only
        value = float(row.get("total_value", 0) or 0)
        summaries.append(f"{role} {name} ${value/1000:.0f}K")
    purchasers_summary = " | ".join(summaries[:5])

    roles = cluster_txns["role_category"].unique().tolist()

    # Check zero sales since IPO (requires full transaction history)
    all_sales = txns_df[txns_df["transaction_code"] == "S"]
    sig.zero_sales_since_ipo = all_sales.empty and len(purchases) >= 3

    # Average timing
    days_vals = cluster_txns["days_before_catalyst"].dropna()
    avg_days  = float(days_vals.mean()) if not days_vals.empty else 0.0

    # Populate signal
    sig.n_purchasers       = n_purchasers
    sig.n_transactions     = n_transactions
    sig.total_value_usd    = round(total_value, 2)
    sig.avg_days_before_cat = round(avg_days, 1)
    sig.raw_score          = raw_score
    sig.cluster_score      = cluster_score
    sig.final_score        = final_score
    sig.best_insider_name  = str(best_txn.get("insider_name", ""))
    sig.best_insider_role  = str(best_txn.get("officer_title", ""))
    sig.best_purchase_usd  = float(best_txn.get("total_value", 0) or 0)
    sig.best_pct_net_worth = float(best_txn.get("purchase_pct_net_worth", 0) or 0)
    sig.best_days_before   = int(best_txn.get("days_before_catalyst", 0) or 0)
    sig.purchasers_summary = purchasers_summary
    sig.roles_buying       = ",".join(roles)

    # Tier
    if final_score >= 15.0:
        sig.tier = "CONVICTION"
    elif final_score >= 8.0:
        sig.tier = "STRONG"
    elif final_score >= 4.0:
        sig.tier = "MODERATE"
    else:
        sig.tier = "WEAK"

    # Combined conviction with M9 M&A score
    # Normalize m9_ma_score (0–120) to 0–1
    m9_norm = min(m9_ma_score / 80.0, 1.0) if m9_ma_score > 0 else 0.0
    r1e_norm = r1e_composite / 10.0 if not math.isnan(r1e_composite) else 0.5
    insider_norm = min(final_score / 15.0, 1.0)

    sig.combined_conviction = round(
        insider_norm * 0.45 + m9_norm * 0.35 + r1e_norm * 0.20, 3
    )

    if sig.combined_conviction >= 0.75:
        sig.combined_tier = "CONVICTION"
        sig.recommended_action = "POSITION"
    elif sig.combined_conviction >= 0.55:
        sig.combined_tier = "STRONG"
        sig.recommended_action = "BUY"
    elif sig.combined_conviction >= 0.35:
        sig.combined_tier = "MODERATE"
        sig.recommended_action = "WATCH"
    else:
        sig.combined_tier = "WEAK"
        sig.recommended_action = "MONITOR"

    # Rationale
    parts = [
        f"{n_purchasers} insider(s) purchased ${total_value/1000:.0f}K total",
        f"Best: {sig.best_insider_role} ${sig.best_purchase_usd/1000:.0f}K ({sig.best_days_before}d before catalyst)",
        f"Score: {final_score:.1f} → {sig.tier}",
    ]
    if sig.zero_sales_since_ipo:
        parts.append("Zero insider sales on record (strong positive signal)")
    if sig.has_recent_sales:
        parts.append(sig.sale_warning)
    if m9_ma_score >= 40:
        parts.append(f"M9 M&A score {m9_ma_score}/120 (acquisition radar active)")
    sig.signal_rationale = " | ".join(parts)

    log.info(
        f"  {ticker:8s} | {sig.tier:12s} | score {final_score:.1f} | "
        f"{n_purchasers} buyers ${total_value/1000:.0f}K | "
        f"combined {sig.combined_tier}"
    )

    return sig


# ── Full universe scan ────────────────────────────────────────────────────────
def run_insider_signal_scan(
    transactions_df: pd.DataFrame,
    scores_df:       pd.DataFrame,
    ma_scores_df:    pd.DataFrame = None,
) -> pd.DataFrame:
    """
    Generate InsiderSignal for every ticker in the transactions DataFrame.
    Merges with R1E scores and M9 M&A scores.
    Returns ranked DataFrame of InsiderSignal records.
    """
    if transactions_df.empty:
        return pd.DataFrame()

    # Build lookups
    scores_lookup = {}
    if not scores_df.empty and "ticker" in scores_df.columns:
        scores_lookup = {r["ticker"]: r for _, r in scores_df.iterrows()}

    ma_lookup = {}
    if ma_scores_df is not None and not ma_scores_df.empty and "ticker" in ma_scores_df.columns:
        ma_lookup = {r["ticker"]: int(r.get("total_score", 0) or 0)
                     for _, r in ma_scores_df.iterrows()}

    results = []
    for ticker, grp in transactions_df.groupby("ticker"):
        score_row     = scores_lookup.get(ticker, {})
        r1e_composite = float(score_row.get("r1e_composite", math.nan) or math.nan)
        phase         = str(score_row.get("phase", ""))
        days_cat      = int(score_row.get("days_to_catalyst", 0) or 0)
        cat_date      = str(score_row.get("primary_completion_date", "") or
                            score_row.get("catalyst_date", ""))
        shares_m      = float(score_row.get("shares_m", math.nan) or math.nan)
        m9_score      = ma_lookup.get(ticker, 0)

        sig = generate_insider_signal(
            ticker=ticker,
            txns_df=grp,
            catalyst_date=cat_date,
            days_to_catalyst=days_cat,
            phase=phase,
            r1e_composite=r1e_composite,
            m9_ma_score=m9_score,
            shares_outstanding_m=shares_m,
        )
        results.append(asdict(sig))

    df = pd.DataFrame(results)
    df = df.sort_values("final_score", ascending=False).reset_index(drop=True)
    return df
