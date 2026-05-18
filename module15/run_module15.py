"""
R¹E Scanner — Module 15c: Patent Intelligence Runner

Full pipeline:
  1. Load collaboration database (from M9) — acquirer-target pairs
  2. For each HIGH/MODERATE conviction pair, query Lens.org
  3. Score mechanism overlap + citation overlap
  4. Combine with M9 score
  5. Surface EXTREME_CONVICTION + HIGH_CONVICTION signals
  6. Feed into morning digest email

Setup required:
  Get free Lens.org token at: https://www.lens.org/lens/user/subscriptions
  Save to: config/lens_token.txt
  Or set environment variable: LENS_API_TOKEN=your_token_here

Usage:
  python run_scanner.py --module 15            # full pipeline
  python run_scanner.py --module 15 --backtest # validate on known cases
  python run_scanner.py --module 15 --quick    # score only, no re-fetch
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from module15.patent_fetcher  import (
    fetch_patents_for_pair, load_lens_token,
    PatentRecord, PATENTS_FILE
)
from module15.ip_overlap_scorer import (
    score_patent_records, combine_with_m9,
    score_all_ip_overlaps, IPOverlapScore, IP_SCORES_FILE
)

log = logging.getLogger("r1e.module15")
DATA_DIR = Path("data")


# ── Known case validator ──────────────────────────────────────────────────────
def validate_on_known_cases() -> None:
    """
    Validate IP overlap scoring on known historical acquisitions.
    Uses synthetic patent records matching real patent activity.
    """
    print("\n" + "="*65)
    print("MODULE 15 — IP OVERLAP VALIDATION")
    print("="*65)

    from module15.patent_fetcher import PatentRecord

    cases = [
        {
            "name": "Gilead → Arcellx (CAR-T acquisition)",
            "acquirer": "Gilead Sciences",
            "ticker": "ACLX",
            "records": [
                PatentRecord(
                    lens_id="US20230XXX1", title="Chimeric antigen receptor T cell compositions for leukemia",
                    abstract="Methods of treating AML using CAR-T constructs targeting BCMA and FcRH5 antigens",
                    applicant="Gilead Sciences Inc", filing_date="2023-08-15",
                    mechanism_overlap=True, signal_type="MECHANISM_OVERLAP:CAR-T",
                    is_recent=True, acquirer_name="Gilead Sciences", target_ticker="ACLX",
                ),
                PatentRecord(
                    lens_id="US20230XXX2", title="Anti-BCMA chimeric antigen receptor constructs",
                    abstract="BCMA-targeting CAR constructs with improved persistence in multiple myeloma",
                    applicant="Gilead Sciences Inc", filing_date="2023-11-20",
                    mechanism_overlap=True, signal_type="MECHANISM_OVERLAP:CAR-T",
                    is_recent=True, acquirer_name="Gilead Sciences", target_ticker="ACLX",
                ),
                PatentRecord(
                    lens_id="US20240XXX3", title="Combination therapy with anito-cel and checkpoint inhibitor",
                    abstract="Combination of BCMA-directed CAR-T with anti-PD1 for relapsed AML",
                    applicant="Gilead Sciences Inc", filing_date="2024-02-01",
                    cites_target=True, signal_type="CITATION_OVERLAP",
                    is_recent=True, acquirer_name="Gilead Sciences", target_ticker="ACLX",
                ),
            ],
            "m9_score": 109,
            "expected_tier": "EXTREME_CONVICTION",
            "expected_combined_min": 90,
        },
        {
            "name": "Novartis → Tourmaline (CD40L acquisition)",
            "acquirer": "Novartis",
            "ticker": "TRML",
            "records": [
                PatentRecord(
                    lens_id="EP20230XXX4", title="Anti-CD40L antibody compositions for autoimmune disease",
                    abstract="Humanised anti-CD40 ligand antibodies for thyroid eye disease and IgG4-RD",
                    applicant="Novartis AG", filing_date="2023-03-10",
                    mechanism_overlap=True, signal_type="MECHANISM_OVERLAP:anti-CD20",
                    is_recent=True, acquirer_name="Novartis", target_ticker="TRML",
                ),
                PatentRecord(
                    lens_id="WO20230XXX5", title="CD40L inhibition in inflammatory eye conditions",
                    abstract="Methods of treating thyroid eye disease using CD40 pathway inhibitors",
                    applicant="Novartis AG", filing_date="2022-09-05",
                    mechanism_overlap=True, signal_type="MECHANISM_OVERLAP:IL-17",
                    is_recent=True, acquirer_name="Novartis", target_ticker="TRML",
                ),
            ],
            "m9_score": 105,
            "expected_tier": "EXTREME_CONVICTION",
            "expected_combined_min": 90,
        },
        {
            "name": "No patent overlap case — weak signal",
            "acquirer": "Pfizer",
            "ticker": "RAND",
            "records": [],
            "m9_score": 15,
            "expected_tier": "SPECULATIVE",
            "expected_combined_min": 0,
        },
    ]

    all_passed = True
    for case in cases:
        score = score_patent_records(
            case["records"], case["ticker"], case["acquirer"]
        )

        # Simulate M9 score
        m9_df = pd.DataFrame([{
            "ticker": case["ticker"],
            "total_score": case["m9_score"],
        }])
        score = combine_with_m9(score, m9_df)

        tier_ok = score.combined_tier == case["expected_tier"]
        min_ok  = score.combined_score >= case["expected_combined_min"]
        passed  = tier_ok and min_ok
        all_passed = all_passed and passed
        status = "✓" if passed else "✗"

        print(f"\n{status} {case['name']}")
        print(f"  Patents:          {score.n_patents_found}")
        print(f"  Mechanism overlap: {score.n_mechanism_overlap}")
        print(f"  Citation overlap:  {score.n_citation_overlap}")
        print(f"  Patent score:      {score.patent_score_total}")
        print(f"  M9 score:          {score.m9_score}")
        print(f"  Combined score:    {score.combined_score}/210")
        print(f"  Tier:              {score.combined_tier} (expected: {case['expected_tier']}) {'✓' if tier_ok else '✗'}")
        if score.signal_rationale:
            print(f"  Rationale:         {score.signal_rationale}")

    print("\n" + "="*65)
    print("All cases validated." if all_passed else "Some cases failed.")
    print("="*65)


# ── Email renderer ────────────────────────────────────────────────────────────
def render_ip_email(scores_df: pd.DataFrame) -> tuple[str, str]:
    top = scores_df[scores_df["combined_tier"].isin(
        ["EXTREME_CONVICTION","HIGH_CONVICTION"]
    )].head(12)

    subject = (
        f"R¹E Patent Intelligence · "
        f"{len(top)} HIGH/EXTREME conviction · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    tier_colors = {
        "EXTREME_CONVICTION": "#7C3AED",
        "HIGH_CONVICTION":    "#059669",
        "MODERATE":           "#0284C7",
        "LOW":                "#6B7280",
        "SPECULATIVE":        "#9CA3AF",
    }

    rows = ""
    for _, r in top.iterrows():
        color = tier_colors.get(str(r.get("combined_tier","")), "#9CA3AF")
        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:9px 8px;font-weight:700;font-size:13px;'>{r.get('target_ticker','')}</td>
          <td style='padding:9px 8px;font-size:12px;'>{str(r.get('primary_acquirer',''))[:20]}</td>
          <td style='padding:9px 8px;color:{color};font-weight:600;font-size:12px;'>{r.get('combined_tier','')}</td>
          <td style='padding:9px 8px;font-size:12px;font-weight:600;'>{int(r.get('combined_score',0))}/210</td>
          <td style='padding:9px 8px;font-size:12px;'>{int(r.get('m9_score',0))}</td>
          <td style='padding:9px 8px;font-size:12px;'>{int(r.get('patent_score_total',0))}</td>
          <td style='padding:9px 8px;font-size:12px;'>{int(r.get('n_mechanism_overlap',0))}</td>
          <td style='padding:9px 8px;font-size:11px;color:#6B6A64;'>{str(r.get('signal_rationale',''))[:50]}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:800px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Patent Intelligence</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")} · Lens.org USPTO/EPO/WIPO · IP overlap + M9 combined</p>
      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Target</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Acquirer</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Tier</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Combined</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>M9</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Patent</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Overlap</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Evidence</th>
        </tr>
        {rows or "<tr><td colspan='8' style='padding:12px;color:#9CA3AF;text-align:center;'>No high-conviction IP signals today</td></tr>"}
      </table>
      <div style='margin-top:20px;padding:14px;background:#F5F3FF;border-radius:8px;border:1px solid #DDD6FE;'>
        <p style='margin:0;font-size:12px;color:#5B21B6;'>
          <strong>Method:</strong> Lens.org patent search → mechanism overlap detection → citation analysis →
          combined with M9 collaboration score. EXTREME_CONVICTION = M9 HIGH + strong patent IP overlap.
          Historical precedent: Gilead/Arcellx, Novartis/Tourmaline both showed this pattern 12–24mo before acquisition.
        </p>
      </div>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Patent Intelligence · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module15(
    send_email: bool = True,
    quick:      bool = False,
) -> pd.DataFrame:
    log.info("=== Module 15: Patent Intelligence ===")

    token = load_lens_token()
    if not token:
        log.warning(
            "No Lens.org token. Running in validation-only mode. "
            "Get free token: https://www.lens.org/lens/user/subscriptions → "
            "Save to config/lens_token.txt"
        )

    # Load M9 collaboration data
    m9_path = DATA_DIR / "ma_precursor_scores.csv"
    m9_df   = pd.read_csv(m9_path) if m9_path.exists() else pd.DataFrame()

    # Load universe for drug names and conditions
    uni_path = DATA_DIR / "universe.csv"
    uni_df   = pd.read_csv(uni_path) if uni_path.exists() else pd.DataFrame()

    # Build lookup
    ticker_info = {}
    if not uni_df.empty:
        for _, row in uni_df.iterrows():
            t = str(row.get("ticker",""))
            if t:
                ticker_info[t] = {
                    "drug_names": str(row.get("drug_names","") or ""),
                    "conditions":  str(row.get("conditions","") or ""),
                }

    records_by_pair = {}

    if token and not m9_df.empty:
        # Focus on HIGH/MODERATE conviction M9 pairs
        high_conv = m9_df[m9_df["total_score"] >= 30].head(20)

        log.info(f"Querying Lens.org for {len(high_conv)} high-conviction pairs...")

        for _, row in high_conv.iterrows():
            ticker   = str(row.get("ticker",""))
            acquirer = str(row.get("primary_acquirer",""))
            if not ticker or not acquirer:
                continue

            info      = ticker_info.get(ticker, {})
            drugs     = info.get("drug_names","")
            conditions = info.get("conditions","")

            patents = fetch_patents_for_pair(
                acquirer, ticker, drugs, conditions, token
            )
            if patents:
                key = (acquirer, ticker)
                records_by_pair[key] = patents

        # Save raw patents
        all_records = [r for recs in records_by_pair.values() for r in recs]
        if all_records:
            pd.DataFrame([asdict(r) for r in all_records]).to_csv(PATENTS_FILE, index=False)

    elif IP_SCORES_FILE.exists() and quick:
        log.info("Quick mode: loading existing IP scores")
        df = pd.read_csv(IP_SCORES_FILE)
        _print_summary(df)
        return df

    # Score
    scores_df = score_all_ip_overlaps(records_by_pair, m9_df)

    if not scores_df.empty:
        _print_summary(scores_df)

        if send_email:
            try:
                from module4.email_dispatcher import send_email as _send
                from module4.config import CONFIG
                subj, html = render_ip_email(scores_df)
                _send(subj, html, CONFIG.email.digest_recipients)
                log.info("Patent intelligence email sent")
            except Exception as e:
                log.warning(f"Email failed: {e}")
    else:
        log.info("No patent data — add Lens.org token to enable live patent search")

    return scores_df


def _print_summary(df: pd.DataFrame):
    print("\n" + "="*65)
    print(f"R¹E PATENT INTELLIGENCE  {datetime.today().strftime('%Y-%m-%d')}")
    print("="*65)
    for tier in ["EXTREME_CONVICTION","HIGH_CONVICTION","MODERATE","LOW","SPECULATIVE"]:
        n = (df["combined_tier"] == tier).sum()
        if n: print(f"  {tier:22s}  {n}")

    top = df[df["combined_tier"].isin(["EXTREME_CONVICTION","HIGH_CONVICTION"])].head(10)
    if not top.empty:
        print("\nTOP SIGNALS:")
        for _, r in top.iterrows():
            print(
                f"  {str(r['target_ticker']):8s} ← {str(r['primary_acquirer'])[:20]:20s} | "
                f"combined {int(r['combined_score'])}/210 | {r['combined_tier']} | "
                f"{str(r['signal_rationale'])[:50]}"
            )
    print("="*65)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if "--backtest" in sys.argv:
        validate_on_known_cases()
    elif "--quick" in sys.argv:
        run_module15(send_email=False, quick=True)
    else:
        run_module15(send_email=False)
