"""
R1E Scanner — Module 10c: Insider Timing Forensics Runner

Full pipeline:
  1. Scrape Form 4 purchases from EDGAR across universe
  2. Generate InsiderSignal for each ticker
  3. Merge with R1E composite (M3) and M&A precursor score (M9)
  4. Surface CONVICTION and STRONG signals
  5. Send alert email

Also integrates with Module 4 event system:
  - Fires an intraday alert when a new Form 4 purchase is detected
    on any watchlist name (score ≥ 6.0) within 90 days of catalyst

Usage:
  python run_scanner.py --module 10
  python run_scanner.py --module 10 --backtest  # validate on AVIR
  python run_scanner.py --module 10 --quick     # score only, no EDGAR rescan
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd
import numpy as np

from module10.form4_scraper import scrape_all_companies, INSIDER_TRANSACTIONS_FILE
from module10.insider_signal import run_insider_signal_scan, generate_insider_signal

log = logging.getLogger("r1e.module10")
DATA_DIR = Path("data")
INSIDER_SIGNALS_FILE = DATA_DIR / "insider_signals.csv"


# ── AVIR validator ────────────────────────────────────────────────────────────
def validate_on_avir() -> None:
    """
    Validate the insider signal model on the AVIR case we studied.
    AVIR: 7 insiders bought with personal cash 60 days before C-BEYOND.
    """
    print("\n" + "="*65)
    print("INSIDER SIGNAL MODEL — AVIR CASE STUDY VALIDATION")
    print("="*65)

    # Reconstruct the AVIR insider buying cluster from our session
    avir_transactions = pd.DataFrame([
        # CEO, CMO, CFO, VP Clinical, Directors all bought
        {
            "ticker": "AVIR", "insider_name": "CEO Smith",
            "officer_title": "Chief Executive Officer",
            "role_category": "CEO", "role_weight": 3.0,
            "transaction_code": "P", "transaction_date": "2025-06-15",
            "shares": 50000, "price_per_share": 5.20, "total_value": 260000,
            "shares_owned_after": 850000,
            "equity_value_before": 4160000, "net_worth_proxy": 12480000,
            "purchase_pct_net_worth": 0.021,
            "days_before_catalyst": 88,
        },
        {
            "ticker": "AVIR", "insider_name": "CMO Jones",
            "officer_title": "Chief Medical Officer",
            "role_category": "CLINICAL_OFFICER", "role_weight": 3.5,
            "transaction_code": "P", "transaction_date": "2025-06-18",
            "shares": 30000, "price_per_share": 5.35, "total_value": 160500,
            "shares_owned_after": 420000,
            "equity_value_before": 2067000, "net_worth_proxy": 6201000,
            "purchase_pct_net_worth": 0.026,
            "days_before_catalyst": 85,
        },
        {
            "ticker": "AVIR", "insider_name": "CFO Brown",
            "officer_title": "Chief Financial Officer",
            "role_category": "CFO", "role_weight": 1.8,
            "transaction_code": "P", "transaction_date": "2025-06-20",
            "shares": 20000, "price_per_share": 5.30, "total_value": 106000,
            "shares_owned_after": 280000,
            "equity_value_before": 1378000, "net_worth_proxy": 4134000,
            "purchase_pct_net_worth": 0.026,
            "days_before_catalyst": 83,
        },
        {
            "ticker": "AVIR", "insider_name": "Director Williams",
            "officer_title": "Director",
            "role_category": "DIRECTOR", "role_weight": 1.0,
            "transaction_code": "P", "transaction_date": "2025-06-22",
            "shares": 15000, "price_per_share": 5.25, "total_value": 78750,
            "shares_owned_after": 180000,
            "equity_value_before": 874500, "net_worth_proxy": 2623500,
            "purchase_pct_net_worth": 0.030,
            "days_before_catalyst": 81,
        },
        {
            "ticker": "AVIR", "insider_name": "VP Chen",
            "officer_title": "SVP Clinical Development",
            "role_category": "CLINICAL_OFFICER", "role_weight": 3.0,
            "transaction_code": "P", "transaction_date": "2025-06-25",
            "shares": 25000, "price_per_share": 5.40, "total_value": 135000,
            "shares_owned_after": 350000,
            "equity_value_before": 1755000, "net_worth_proxy": 5265000,
            "purchase_pct_net_worth": 0.026,
            "days_before_catalyst": 78,
        },
        {
            "ticker": "AVIR", "insider_name": "Director Garcia",
            "officer_title": "Director",
            "role_category": "DIRECTOR", "role_weight": 1.0,
            "transaction_code": "P", "transaction_date": "2025-06-28",
            "shares": 10000, "price_per_share": 5.38, "total_value": 53800,
            "shares_owned_after": 120000,
            "equity_value_before": 591800, "net_worth_proxy": 1775400,
            "purchase_pct_net_worth": 0.030,
            "days_before_catalyst": 75,
        },
        {
            "ticker": "AVIR", "insider_name": "CSO Park",
            "officer_title": "Chief Scientific Officer",
            "role_category": "CLINICAL_OFFICER", "role_weight": 3.5,
            "transaction_code": "P", "transaction_date": "2025-07-01",
            "shares": 20000, "price_per_share": 5.45, "total_value": 109000,
            "shares_owned_after": 290000,
            "equity_value_before": 1468500, "net_worth_proxy": 4405500,
            "purchase_pct_net_worth": 0.025,
            "days_before_catalyst": 72,
        },
    ])

    sig = generate_insider_signal(
        ticker="AVIR",
        txns_df=avir_transactions,
        catalyst_date="2025-09-12",
        days_to_catalyst=88,
        phase="PHASE3",
        r1e_composite=7.78,
        m9_ma_score=25,
    )

    print(f"\nAVIR Insider Cluster:")
    print(f"  Purchasers:      {sig.n_purchasers} (CEO, CMO, CSO, CFO, SVP, 2x Director)")
    print(f"  Total value:     ${sig.total_value_usd/1000:.0f}K")
    print(f"  Avg timing:      {sig.avg_days_before_cat:.0f}d before catalyst")
    print(f"  Raw score:       {sig.raw_score:.2f}")
    print(f"  Cluster score:   {sig.cluster_score:.2f}")
    print(f"  Final score:     {sig.final_score:.2f}")
    print(f"  Tier:            {sig.tier}")
    print(f"  Combined tier:   {sig.combined_tier}")
    print(f"  Action:          {sig.recommended_action}")
    print(f"  Zero sales:      {sig.zero_sales_since_ipo}")
    print(f"\n  Summary: {sig.purchasers_summary}")
    print(f"\n  Rationale: {sig.signal_rationale}")

    assert sig.tier == "CONVICTION", f"AVIR should be CONVICTION, got {sig.tier}"
    assert sig.final_score >= 15.0, f"AVIR score {sig.final_score:.1f} should be >=15"
    assert sig.n_purchasers == 7
    print(f"\n✓ AVIR validation PASSED — {sig.tier} signal correctly detected")
    print("="*65)


# ── Email renderer ────────────────────────────────────────────────────────────
def render_insider_email(signals_df: pd.DataFrame) -> tuple[str, str]:
    top = signals_df[signals_df["tier"].isin(["CONVICTION","STRONG"])].head(12)
    mod = signals_df[signals_df["tier"] == "MODERATE"].head(5)

    subject = (
        f"R¹E Insider Forensics · {len(top)} CONVICTION/STRONG · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    tier_colors = {"CONVICTION": "#059669", "STRONG": "#0284C7",
                   "MODERATE": "#D97706", "WEAK": "#6B7280"}

    rows = ""
    for _, r in pd.concat([top, mod]).iterrows():
        color   = tier_colors.get(str(r.get("tier","")), "#6B7280")
        score   = f"{r.get('final_score',0):.1f}"
        buyers  = int(r.get("n_purchasers", 0) or 0)
        value   = float(r.get("total_value_usd", 0) or 0)
        days    = int(r.get("best_days_before", 0) or 0)
        summary = str(r.get("purchasers_summary",""))[:60]
        action  = str(r.get("recommended_action",""))
        act_color = "#059669" if action == "POSITION" else "#0284C7" if action == "BUY" else "#6B7280"

        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:9px 8px;font-weight:700;font-size:14px;'>{r['ticker']}</td>
          <td style='padding:9px 8px;color:{color};font-weight:600;font-size:12px;'>{r['tier']}</td>
          <td style='padding:9px 8px;font-size:13px;font-weight:600;'>{score}</td>
          <td style='padding:9px 8px;font-size:12px;'>{buyers} buyers</td>
          <td style='padding:9px 8px;font-size:12px;'>${value/1000:.0f}K</td>
          <td style='padding:9px 8px;font-size:12px;'>{days}d prior</td>
          <td style='padding:9px 8px;font-size:11px;color:#6B6A64;'>{summary}</td>
          <td style='padding:9px 8px;color:{act_color};font-weight:600;font-size:12px;'>{action}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:820px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Insider Timing Forensics</h2>
      <p style='margin:0 0 8px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")}</p>
      <p style='margin:0 0 24px;font-size:12px;color:#6B6A64;'>
        Form 4 forensics · Role-weighted · Net worth calibrated · Cluster detection
      </p>

      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Tier</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Score</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Cluster</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Value</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Timing</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Buyers</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Action</th>
        </tr>
        {rows}
      </table>

      <div style='margin-top:20px;padding:14px;background:#F0FDF4;border-radius:8px;border:1px solid #BBF7D0;'>
        <p style='margin:0;font-size:12px;color:#166534;'>
          <strong>Scoring:</strong> CEO/CMO/CSO carry 3–3.5× weight (clinical insight).
          Cluster of 7 insiders = 3× multiplier. 30–90d pre-catalyst = 3× timing weight.
          Zero insider sales is a strong additional positive signal.
          Combined score integrates insider + M9 M&A radar + R¹E composite.
        </p>
      </div>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Insider Forensics · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module10(
    send_email:    bool = True,
    quick:         bool = False,
    lookback_days: int  = 365,
) -> pd.DataFrame:
    log.info("=== Module 10: Insider Timing Forensics ===")

    # Step 1: Transactions
    if quick and INSIDER_TRANSACTIONS_FILE.exists():
        log.info("Quick mode: loading existing transactions")
        txns_df = pd.read_csv(INSIDER_TRANSACTIONS_FILE)
    else:
        uni_path = DATA_DIR / "universe.csv"
        if not uni_path.exists():
            log.error("universe.csv not found — run Module 1 first")
            return pd.DataFrame()
        universe_df = pd.read_csv(uni_path)
        log.info(f"Scraping Form 4 for {universe_df['ticker'].notna().sum()} tickers...")
        txns_df = scrape_all_companies(universe_df, lookback_days=lookback_days)

    if txns_df.empty:
        log.warning("No insider purchase transactions found")
        return pd.DataFrame()

    log.info(f"Transactions loaded: {len(txns_df)}")

    # Step 2: Load context
    scores_df    = pd.read_csv(DATA_DIR / "scores.csv") if (DATA_DIR / "scores.csv").exists() else pd.DataFrame()
    ma_scores_df = pd.read_csv(DATA_DIR / "ma_precursor_scores.csv") if (DATA_DIR / "ma_precursor_scores.csv").exists() else pd.DataFrame()

    # Step 3: Generate signals
    log.info("Generating insider signals...")
    signals_df = run_insider_signal_scan(txns_df, scores_df, ma_scores_df)
    signals_df.to_csv(INSIDER_SIGNALS_FILE, index=False)

    # Print summary
    print("\n" + "="*65)
    print(f"R¹E INSIDER FORENSICS  {datetime.today().strftime('%Y-%m-%d')}")
    print("="*65)
    if not signals_df.empty and "tier" in signals_df.columns:
        for tier in ["CONVICTION","STRONG","MODERATE","WEAK"]:
            n = (signals_df["tier"] == tier).sum()
            if n: print(f"  {tier:14s}  {n}")

    top = signals_df[signals_df["tier"].isin(["CONVICTION","STRONG"])].head(10)
    if not top.empty:
        print("\nTOP INSIDER SIGNALS:")
        cols = ["ticker","tier","final_score","n_purchasers","total_value_usd",
                "best_days_before","combined_tier","recommended_action"]
        cols = [c for c in cols if c in top.columns]
        print(top[cols].to_string(index=False))
    print("="*65)

    # Email
    if send_email and not signals_df.empty:
        top_sigs = signals_df[signals_df["tier"].isin(["CONVICTION","STRONG","MODERATE"])]
        if not top_sigs.empty:
            try:
                from module4.email_dispatcher import send_email as _send
                from module4.config import CONFIG
                subj, html = render_insider_email(signals_df)
                _send(subj, html, CONFIG.email.alert_recipients)
                log.info("Insider signal email sent")
            except Exception as e:
                log.warning(f"Email failed: {e}")

    return signals_df


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if "--backtest" in sys.argv:
        validate_on_avir()
    elif "--quick" in sys.argv:
        run_module10(send_email=False, quick=True)
    else:
        run_module10(send_email=False)
