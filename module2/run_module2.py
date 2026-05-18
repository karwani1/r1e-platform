"""
R1E Scanner — Module 2 Runner
Orchestrates: options pull → IV rank → PoS engine → saves pos_results.csv

Usage:
    python run_scanner.py --module 2

Or with manual overrides for high-conviction names:
    from module2.run_module2 import run_module2
    run_module2(
        manual_pos={"AVIR": 0.67},
        manual_floor={"AVIR": 2.25},
        manual_success_ev={"AVIR": 10.50},
        manual_ma_prob={"AVIR": 0.35},
    )
"""

import logging
from pathlib import Path

import pandas as pd

log = logging.getLogger("r1e.module2")
DATA_DIR = Path(__file__).parent.parent / "data"


def run_module2(
    manual_pos: dict      = None,
    manual_floor: dict    = None,
    manual_success_ev: dict = None,
    manual_ma_prob: dict  = None,
    max_tickers: int      = None,
    skip_iv_rank: bool    = False,
):
    """
    Full Module 2 pipeline.

    Args:
        manual_pos:        {ticker: float} — override base PoS for deep-diligence names
        manual_floor:      {ticker: float} — override failure floor (cash per share)
        manual_success_ev: {ticker: float} — override standalone success price target
        manual_ma_prob:    {ticker: float} — override M&A probability
        max_tickers:       limit for testing (None = all)
        skip_iv_rank:      skip historical IV rank pull (faster, but loses IV context)
    """
    from module2.options_puller import fetch_all_straddles
    from module2.iv_rank        import enrich_options_df_with_iv_rank
    from module2.pos_engine     import run_pos_engine

    log.info("=== Module 2: Options Engine ===")

    # Load universe from Module 1
    universe_path = DATA_DIR / "universe.csv"
    if not universe_path.exists():
        raise FileNotFoundError("universe.csv not found. Run Module 1 first.")
    universe_df = pd.read_csv(universe_path)
    log.info(f"Universe: {len(universe_df)} rows | {universe_df['ticker'].notna().sum()} with tickers")

    # Step 1: Fetch options straddles
    log.info("Step 1/3: Fetching options chains from IBKR...")
    options_df = fetch_all_straddles(universe_df, max_tickers=max_tickers)

    if options_df.empty:
        log.error("No options data returned — check IBKR connection")
        return pd.DataFrame()

    options_df.to_csv(DATA_DIR / "options_data.csv", index=False)
    log.info(f"  Saved {len(options_df)} straddle snapshots")

    # Step 2: IV rank enrichment
    if not skip_iv_rank:
        log.info("Step 2/3: Computing IV rank from 52-week history...")
        options_df = enrich_options_df_with_iv_rank(options_df)
        options_df.to_csv(DATA_DIR / "options_data.csv", index=False)
        log.info("  IV rank enrichment complete")
    else:
        log.info("Step 2/3: IV rank skipped")

    # Step 3: Run PoS engine
    log.info("Step 3/3: Running implied PoS engine...")
    results_df = run_pos_engine(
        universe_df, options_df,
        manual_pos_overrides=manual_pos or {},
        manual_floor_overrides=manual_floor or {},
        manual_success_ev=manual_success_ev or {},
        ma_prob_overrides=manual_ma_prob or {},
    )

    out_path = DATA_DIR / "pos_results.csv"
    results_df.to_csv(out_path, index=False)

    # Summary print
    print("\n" + "="*72)
    print(f"R¹E SCANNER — OPTIONS & PoS SNAPSHOT  {__import__('datetime').datetime.today().strftime('%Y-%m-%d')}")
    print("="*72)
    print(f"Tickers with options data:  {len(options_df)}")
    print(f"PoS results computed:       {len(results_df)}")
    print()

    # Signal breakdown
    if "signal" in results_df.columns:
        for sig in ["STRONG_BUY", "BUY", "NEUTRAL", "AVOID", "NO_DATA"]:
            count = (results_df["signal"] == sig).sum()
            if count > 0:
                print(f"  {sig:15s}  {count}")
    print()

    # Top opportunities
    buy_df = results_df[results_df["signal"].isin(["STRONG_BUY", "BUY"])].head(15)
    if not buy_df.empty:
        print("TOP OPPORTUNITIES:")
        cols = ["ticker","stock_price","implied_pos_no_ma","r1e_pos_estimate",
                "pos_gap","ev_long_equity","avg_iv","iv_signal","signal"]
        cols = [c for c in cols if c in buy_df.columns]
        print(buy_df[cols].to_string(index=False))

    log.info(f"✓ Results saved → {out_path}")
    return results_df


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    run_module2()
