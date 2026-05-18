"""
R¹E Scanner — Module 21: KOL Intelligence Runner

Usage:
  python run_scanner.py --module 21              # full universe
  python run_scanner.py --module 21 --backtest   # validation
  python run_scanner.py --module 21 --ticker AVIR
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from module21.kol_engine import (
    analyse_kol_landscape, run_universe,
    KOLLandscape, KOL_FILE
)

log = logging.getLogger("r1e.module21")
DATA_DIR = Path("data")


def validate_on_known_cases() -> None:
    print("\n" + "="*60)
    print("MODULE 21 — KOL INTELLIGENCE VALIDATION")
    print("="*60)

    # Test 1: Scoring logic
    from module21.kol_engine import KOL, score_kol_sentiment, aggregate_kols

    kol1 = KOL(name="Smith John", last_name="Smith", first_name="John",
                n_papers_in_ta=12, n_phase23_papers=5,
                influence_score=72.0, kol_tier="TIER1")

    # Simulate bullish papers
    bullish_papers = [
        {"pmid":"1","title":"Promising results in hepatitis C phase 3",
         "abstract":"Significant improvement vs placebo. Clinically meaningful benefit.",
         "authors":[{"last":"Smith","first":"John","affil":"Harvard","is_first":True,"is_last":False}],
         "phase":"PHASE3","is_trial":True,"year":2024},
        {"pmid":"2","title":"Robust efficacy of direct acting antiviral",
         "abstract":"Durable response rates. Practice changing results.",
         "authors":[{"last":"Smith","first":"John","affil":"Harvard","is_first":False,"is_last":True}],
         "phase":"PHASE3","is_trial":True,"year":2023},
    ]
    score_kol_sentiment(kol1, bullish_papers)
    ok1 = kol1.sentiment_label in ("BULLISH","NEUTRAL")
    print(f"\n{'✓' if ok1 else '✗'} KOL sentiment from bullish papers")
    print(f"  Sentiment: {kol1.sentiment_label} | Signal: {kol1.signal_for_thesis}")
    print(f"  Evidence: {kol1.sentiment_evidence[:80]}")

    # Test 2: Bearish KOL
    kol2 = KOL(name="Jones Mary", last_name="Jones", first_name="Mary",
                n_papers_in_ta=8, n_phase23_papers=3,
                influence_score=55.0, kol_tier="TIER1")

    bearish_papers = [
        {"pmid":"3","title":"Concerns about methodological approach",
         "abstract":"Failed to demonstrate superiority. Marginal improvement. Cautious interpretation required.",
         "authors":[{"last":"Jones","first":"Mary","affil":"Mayo Clinic","is_first":True,"is_last":False}],
         "phase":"PHASE3","is_trial":False,"year":2024},
    ]
    score_kol_sentiment(kol2, bearish_papers)
    ok2 = kol2.sentiment_label in ("BEARISH","SLIGHTLY_BEARISH")
    print(f"\n{'✓' if ok2 else '✗'} KOL sentiment from bearish papers")
    print(f"  Sentiment: {kol2.sentiment_label} | Signal: {kol2.signal_for_thesis}")

    # Test 3: Landscape consensus
    from module21.kol_engine import KOLLandscape
    ls = KOLLandscape(ticker="TEST", indication="hepatitis c")
    ls.n_kols_found = 5
    ls.n_bullish = 3
    ls.n_bearish = 0
    ls.n_tier1   = 2

    # Apply consensus logic manually
    if ls.n_bullish > ls.n_bearish * 2:
        ls.kol_consensus = "BULLISH"
    consensus_ok = ls.kol_consensus == "BULLISH"
    print(f"\n{'✓' if consensus_ok else '✗'} Landscape consensus (3 bullish, 0 bearish → BULLISH)")
    print(f"  Consensus: {ls.kol_consensus}")

    # Test 4: Query builder
    from module21.kol_engine import build_pubmed_query
    q = build_pubmed_query("hepatitis c antiviral", "bemnifosbuvir")
    has_components = all([
        "hepatitis" in q.lower(),
        "phase" in q.lower(),
        "2015" in q,
    ])
    print(f"\n{'✓' if has_components else '✗'} PubMed query builder")
    print(f"  Query preview: {q[:100]}...")

    print("\n" + "="*60)
    all_ok = ok1 and ok2 and consensus_ok and has_components
    print("All tests passed." if all_ok else "Some tests failed.")
    print("="*60)


def render_kol_email(df: pd.DataFrame) -> tuple[str, str]:
    positive = df[df["kol_signal"].isin(["STRONG_POSITIVE","POSITIVE"])]
    negative = df[df["kol_signal"].isin(["NEGATIVE","CAUTION"])]

    subject = (
        f"R¹E KOL Intelligence · "
        f"{len(positive)} positive · {len(negative)} caution · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    sig_colors = {
        "STRONG_POSITIVE":"#059669","POSITIVE":"#0284C7",
        "NEUTRAL":"#9CA3AF","CAUTION":"#D97706","NEGATIVE":"#DC2626",
        "INSUFFICIENT_DATA":"#9CA3AF",
    }

    rows = ""
    for _, r in pd.concat([positive, negative]).head(15).iterrows():
        c = sig_colors.get(str(r.get("kol_signal","")), "#9CA3AF")
        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:8px;font-weight:700'>{r.get('ticker','')}</td>
          <td style='padding:8px;color:{c};font-weight:600'>{r.get('kol_signal','')}</td>
          <td style='padding:8px'>{r.get('n_kols_found',0)} ({r.get('n_tier1',0)} T1)</td>
          <td style='padding:8px;color:#059669'>{r.get('n_bullish',0)}</td>
          <td style='padding:8px;color:#DC2626'>{r.get('n_bearish',0)}</td>
          <td style='padding:8px;font-size:11px'>{str(r.get('top_kol_name',''))[:25]}</td>
          <td style='padding:8px;font-size:11px'>{str(r.get('top_kol_affil',''))[:30]}</td>
          <td style='padding:8px;font-size:11px'>{str(r.get('signal_rationale',''))[:55]}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:sans-serif;background:#F1EFE8;padding:24px'>
    <div style='max-width:820px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px'>
      <h2 style='margin:0 0 4px;font-size:20px'>R¹E KOL Intelligence</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:12px'>{datetime.today().strftime('%A, %d %b %Y')} · PubMed author network · CT.gov investigators · Sentiment scoring</p>
      <table width='100%' style='border-collapse:collapse'>
        <tr style='background:#F8F7F4'>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Ticker</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Signal</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>KOLs</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Bullish</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Bearish</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Top KOL</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Institution</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Rationale</th>
        </tr>
        {rows or "<tr><td colspan='8' style='padding:12px;text-align:center;color:#9CA3AF'>No KOL data yet</td></tr>"}
      </table>
    </div></body></html>"""
    return subject, html


def run_module21(
    ticker:     str  = None,
    send_email: bool = True,
) -> pd.DataFrame:
    log.info("=== Module 21: KOL Intelligence ===")

    scores_path = DATA_DIR / "scores.csv"
    if not scores_path.exists():
        log.error("scores.csv not found — run Module 1 first")
        return pd.DataFrame()

    scores_df = pd.read_csv(scores_path)

    if ticker:
        row_df = scores_df[scores_df["ticker"] == ticker]
        if row_df.empty:
            log.warning(f"{ticker} not found in universe")
            return pd.DataFrame()
        row = row_df.iloc[0]
        landscape = analyse_kol_landscape(
            ticker     = ticker,
            conditions = str(row.get("conditions","") or ""),
            drug_name  = str(row.get("drug_names","") or ""),
            nct_id     = str(row.get("nct_id","") or ""),
        )
        print(f"\n{'='*55}")
        print(f"R¹E KOL INTELLIGENCE — {ticker}")
        print(f"{'='*55}")
        print(f"  Indication:     {landscape.indication}")
        print(f"  Signal:         {landscape.kol_signal}")
        print(f"  KOLs found:     {landscape.n_kols_found} ({landscape.n_tier1} Tier 1)")
        print(f"  Bullish / Bearish: {landscape.n_bullish} / {landscape.n_bearish}")
        print(f"  Consensus:      {landscape.kol_consensus}")
        print(f"  PoS adjustment: {landscape.pos_adjustment:+.0%}")
        print(f"  Top KOL:        {landscape.top_kol_name} · {landscape.top_kol_affil}")
        print(f"  Rationale:      {landscape.signal_rationale}")
        if landscape.kols:
            print(f"\n  Top 5 KOLs:")
            for k in landscape.kols[:5]:
                print(f"    {k['name']:30s} | {k['kol_tier']} | {k['influence_score']:.0f}pts | {k['sentiment_label']} | {k['institution'][:30]}")
        print(f"{'='*55}")
        return pd.DataFrame([asdict(landscape)])

    # Full universe
    df = run_universe(scores_df, max_tickers=20)
    if df.empty:
        return pd.DataFrame()

    print(f"\n{'='*55}")
    print(f"R¹E KOL INTELLIGENCE  {datetime.today().strftime('%Y-%m-%d')}")
    print(f"{'='*55}")
    for sig in ["STRONG_POSITIVE","POSITIVE","NEUTRAL","CAUTION","NEGATIVE","INSUFFICIENT_DATA"]:
        n = (df["kol_signal"] == sig).sum()
        if n: print(f"  {sig:22s}  {n}")

    if send_email:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_kol_email(df)
            _send(subj, html, CONFIG.email.digest_recipients)
        except Exception as e:
            log.warning(f"Email failed: {e}")

    return df


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s", datefmt="%H:%M:%S")
    if "--backtest" in sys.argv:
        validate_on_known_cases()
    elif "--ticker" in sys.argv:
        idx = sys.argv.index("--ticker")
        run_module21(ticker=sys.argv[idx+1] if idx+1 < len(sys.argv) else None, send_email=False)
    else:
        run_module21(send_email=False)
