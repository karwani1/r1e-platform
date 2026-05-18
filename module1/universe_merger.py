"""
R1E Scanner — Module 1c: Universe Merger
Combines ClinicalTrials + EDGAR into a single ranked universe CSV.
This is the feed that Modules 2, 3, and 4 consume.

Output columns (ranked by composite priority score):
  ticker, name, cik, nct_id, phase, conditions, drug_names,
  sponsor, days_to_catalyst, urgency, primary_completion_date,
  cash_m, shares_m, recent_catalyst_8k,
  priority_score, scan_date
"""

import pandas as pd
import numpy as np
import logging
from pathlib import Path
from datetime import datetime

log = logging.getLogger("r1e.merger")

DATA_DIR = Path(__file__).parent.parent / "data"


def load_universes() -> tuple[pd.DataFrame, pd.DataFrame]:
    ct_path     = DATA_DIR / "ct_universe.csv"
    edgar_path  = DATA_DIR / "edgar_universe.csv"

    ct_df    = pd.read_csv(ct_path)    if ct_path.exists()    else pd.DataFrame()
    edgar_df = pd.read_csv(edgar_path) if edgar_path.exists() else pd.DataFrame()

    return ct_df, edgar_df


def merge_universes(ct_df: pd.DataFrame, edgar_df: pd.DataFrame) -> pd.DataFrame:
    """
    Left-join ClinicalTrials on EDGAR, keeping all CT trials.
    Trials matched to a public ticker are highest priority.
    """
    if ct_df.empty:
        log.warning("ClinicalTrials universe is empty")
        return pd.DataFrame()

    # Ensure ticker + cik columns exist from Module 1b join
    if "ticker" not in ct_df.columns:
        ct_df["ticker"] = None
    if "cik" not in ct_df.columns:
        ct_df["cik"] = None

    # If EDGAR universe available, enrich unmatched rows
    if not edgar_df.empty and "ticker" in edgar_df.columns:
        edgar_lookup = edgar_df.set_index("ticker")[["cik","cash_m","shares_m","recent_catalyst_8k"]].to_dict("index")
        for col in ["cash_m", "shares_m", "recent_catalyst_8k"]:
            if col not in ct_df.columns:
                ct_df[col] = ct_df["ticker"].map(
                    lambda t: edgar_lookup.get(t, {}).get(col) if pd.notna(t) else None
                )

    return ct_df


def compute_priority_score(row: pd.Series) -> float:
    """
    Lightweight priority score (0–10) to rank the universe before
    the full R¹E composite scoring in Module 3.

    Factors:
      - Days to catalyst (nearer = higher score)
      - Phase (Phase 3 > Phase 2/3 > Phase 2)
      - Has public ticker (tradeable)
      - Recent catalyst 8-K (active corporate activity)
      - Cash position (survival / non-dilution runway)
    """
    score = 0.0

    # 1. Urgency / catalyst proximity (max 3.5 pts)
    days = row.get("days_to_catalyst")
    if pd.notna(days):
        days = int(days)
        if days <= 90:
            score += 3.5
        elif days <= 180:
            score += 3.0
        elif days <= 270:
            score += 2.0
        elif days <= 365:
            score += 1.5
        else:
            score += 0.5

    # 2. Phase quality (max 2.5 pts)
    phase = str(row.get("phase", "")).upper()
    if "PHASE3" in phase or "PHASE 3" in phase:
        score += 2.5
    elif "PHASE2/PHASE3" in phase or "PHASE2" in phase and "PHASE3" in phase:
        score += 2.0
    elif "PHASE2" in phase or "PHASE 2" in phase:
        score += 1.5

    # 3. Publicly listed (tradeable) (max 1.5 pts)
    if pd.notna(row.get("ticker")):
        score += 1.5

    # 4. Recent 8-K catalyst activity (max 1.5 pts)
    if row.get("recent_catalyst_8k") is True:
        score += 1.5

    # 5. Cash runway signal (max 1.0 pt) — higher cash = more runway
    cash = row.get("cash_m")
    if pd.notna(cash):
        cash = float(cash)
        if 50 <= cash <= 500:      # sweet spot: not broke, not big pharma
            score += 1.0
        elif cash > 500:
            score += 0.3           # large cap — lower asymmetry
        else:
            score += 0.0           # < $50M — dilution risk

    return round(min(score, 10.0), 2)


def build_final_universe() -> pd.DataFrame:
    ct_df, edgar_df = load_universes()

    log.info(f"CT universe: {len(ct_df)} trials")
    log.info(f"EDGAR universe: {len(edgar_df)} companies")

    df = merge_universes(ct_df, edgar_df)
    if df.empty:
        return df

    # Compute priority score
    df["priority_score"] = df.apply(compute_priority_score, axis=1)
    df["scan_date"]      = datetime.today().strftime("%Y-%m-%d")

    # Sort: listed companies first, then by priority score desc
    df["has_ticker"] = df["ticker"].notna().astype(int)
    df = df.sort_values(
        ["has_ticker", "priority_score"], ascending=[False, False]
    ).reset_index(drop=True)
    df = df.drop(columns=["has_ticker"])

    # Select and order final columns
    output_cols = [
        "priority_score", "ticker", "sponsor", "nct_id",
        "phase", "urgency", "days_to_catalyst", "primary_completion_date",
        "conditions", "drug_names",
        "cash_m", "shares_m", "recent_catalyst_8k",
        "cik", "ct_url", "scan_date",
    ]
    # Only include columns that exist
    output_cols = [c for c in output_cols if c in df.columns]
    df = df[output_cols]

    log.info(f"Final universe: {len(df)} trials | listed: {df['ticker'].notna().sum()}")
    return df


def run_module1():
    """Full Module 1 pipeline: CT → EDGAR → merge → save."""
    import sys
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    from module1.clinical_trials import build_ct_universe
    from module1.edgar_universe   import build_edgar_universe

    log.info("=== Module 1: Universe Builder ===")

    # Step 1: ClinicalTrials
    log.info("Step 1/3: ClinicalTrials.gov scrape")
    ct_df = build_ct_universe()
    if not ct_df.empty:
        ct_df.to_csv(DATA_DIR / "ct_universe.csv", index=False)

    # Step 2: EDGAR (with CT join)
    log.info("Step 2/3: SEC EDGAR scrape + financial enrichment")
    edgar_df = build_edgar_universe(ct_df=ct_df, scan_recent_8k=True)
    if not edgar_df.empty:
        edgar_df.to_csv(DATA_DIR / "edgar_universe.csv", index=False)

    # Step 3: Merge + rank
    log.info("Step 3/3: Merge + priority scoring")
    final_df = build_final_universe()
    if not final_df.empty:
        out = DATA_DIR / "universe.csv"
        final_df.to_csv(out, index=False)
        log.info(f"✓ Final universe saved → {out}")

        # Print summary
        print("\n" + "="*70)
        print(f"R¹E SCANNER — UNIVERSE SNAPSHOT  {datetime.today().strftime('%Y-%m-%d')}")
        print("="*70)
        print(f"Total trials in window:  {len(final_df)}")
        print(f"Publicly listed:         {final_df['ticker'].notna().sum()}")
        if "urgency" in final_df.columns:
            urg = final_df["urgency"].value_counts()
            for tier in ["HOT","NEAR","WATCH","PIPELINE"]:
                print(f"  {tier:12s}          {urg.get(tier,0)}")
        print()
        display_cols = ["priority_score","ticker","phase","urgency","days_to_catalyst","drug_names"]
        display_cols = [c for c in display_cols if c in final_df.columns]
        print(final_df[display_cols].head(30).to_string(index=False))
    else:
        log.warning("Final universe is empty — check CT and EDGAR outputs.")

    return final_df


if __name__ == "__main__":
    run_module1()
