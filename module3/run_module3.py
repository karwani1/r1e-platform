"""
R1E Scanner — Module 3 Runner
Runs the full composite scoring pipeline and saves scores.csv.

Usage:
    python run_scanner.py --module 3

Or programmatically with overrides:
    from module3.run_module3 import run_module3
    run_module3(manual_overrides={"AVIR": {...}})
"""

import logging
from pathlib import Path
from datetime import datetime

import pandas as pd

log = logging.getLogger("r1e.module3")
DATA_DIR = Path(__file__).parent.parent / "data"


def run_module3(manual_overrides: dict = None) -> pd.DataFrame:
    from module3.composite_engine import run_composite_scoring

    log.info("=== Module 3: Composite Scoring Engine ===")

    # Load all upstream data
    def load(name):
        p = DATA_DIR / name
        if p.exists():
            df = pd.read_csv(p)
            log.info(f"  Loaded {name}: {len(df)} rows")
            return df
        log.warning(f"  {name} not found — using empty DataFrame")
        return pd.DataFrame()

    universe_df    = load("universe.csv")
    pos_results_df = load("pos_results.csv")
    options_df     = load("options_data.csv")

    if universe_df.empty:
        log.error("universe.csv is empty — run Module 1 first")
        return pd.DataFrame()

    scores_df = run_composite_scoring(
        universe_df, pos_results_df, options_df,
        manual_overrides=manual_overrides or {},
    )

    out_path = DATA_DIR / "scores.csv"
    scores_df.to_csv(out_path, index=False)

    # ── Print summary ─────────────────────────────────────────────────────
    print("\n" + "="*72)
    print(f"R¹E SCANNER — COMPOSITE SCORES  {datetime.today().strftime('%Y-%m-%d')}")
    print("="*72)

    reco_counts = scores_df["recommendation"].value_counts()
    for r in ["STRONG_BUY", "BUY", "WATCH", "NEUTRAL", "AVOID"]:
        n = reco_counts.get(r, 0)
        if n:
            print(f"  {r:15s}  {n}")

    ic_triggers = scores_df[scores_df["ic_memo_trigger"] == True]
    print(f"\nIC memo triggers: {len(ic_triggers)}")

    # Top 20
    print("\nTOP 20 BY COMPOSITE SCORE:")
    cols = ["ticker","r1e_composite","recommendation",
            "clinical_score","options_score","ma_score","capital_score",
            "pos_gap","ev_long_equity","days_to_catalyst","urgency"]
    cols = [c for c in cols if c in scores_df.columns]
    print(scores_df[cols].head(20).to_string(index=False))

    # IC memo text for top triggers
    if not ic_triggers.empty:
        print("\n" + "="*72)
        print("IC MEMO TRIGGERS — THESIS SUMMARIES")
        print("="*72)
        for _, r in ic_triggers.head(5).iterrows():
            print(f"\n{'─'*60}")
            print(f"{r['ticker']}  |  {r['r1e_composite']:.2f}/10  |  {r['recommendation']}")
            print(f"{'─'*60}")
            print(r.get("thesis_summary", ""))
            print(f"  Clinical: {r.get('clinical_notes','')}")
            print(f"  Options:  {r.get('options_notes','')}")
            print(f"  M&A:      {r.get('ma_notes','')}")
            print(f"  Capital:  {r.get('capital_notes','')}")

    log.info(f"✓ Scores saved → {out_path}")
    return scores_df


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    run_module3()
