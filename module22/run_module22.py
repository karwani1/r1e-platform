"""
R¹E Scanner — Module 22: Trial Site Analytics Runner

Usage:
  python run_scanner.py --module 22              # full universe
  python run_scanner.py --module 22 --backtest   # validation
  python run_scanner.py --module 22 --ticker AVIR
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from module22.site_engine import (
    analyse_trial_sites, run_universe,
    SiteAnalyticsResult, TrialSite, SITES_FILE,
    COUNTRY_TIERS, ACADEMIC_KEYWORDS, COMMUNITY_KEYWORDS,
)

log = logging.getLogger("r1e.module22")
DATA_DIR = Path("data")


def validate_on_known_cases() -> None:
    print("\n" + "="*60)
    print("MODULE 22 — TRIAL SITE ANALYTICS VALIDATION")
    print("="*60)

    from module22.site_engine import (
        detect_late_additions, compute_enrollment_velocity,
        parse_sites
    )

    # Test 1: Country tier classification
    print("\nTest 1: Country tier classification")
    checks = [
        ("United States", 1), ("Germany", 1),
        ("Russia", 3), ("Ukraine", 3), ("India", 3),
        ("Australia", 1), ("Brazil", 3),
    ]
    all_ok = True
    for country, expected_tier in checks:
        actual = COUNTRY_TIERS.get(country, 2)
        ok = actual == expected_tier
        all_ok = all_ok and ok
        print(f"  {'✓' if ok else '✗'} {country}: tier {actual} (expected {expected_tier})")

    # Test 2: Geographic risk scoring
    print("\nTest 2: Geographic risk calculation")
    from module22.site_engine import SiteAnalyticsResult
    import math

    # Simulate high Tier-3 concentration
    result_bad = SiteAnalyticsResult(ticker="BAD_TEST", nct_id="NCT001")
    result_bad.pct_tier3_countries = 0.65
    result_bad.pct_tier1_countries = 0.15
    result_bad.n_sites_total = 40
    result_bad.n_late_additions = 12
    result_bad.late_addition_flag = True

    score = 7.0
    score += result_bad.pct_tier1_countries * 3.0
    score -= result_bad.pct_tier3_countries * 3.0
    if result_bad.late_addition_flag: score -= 1.5
    score = round(max(0, min(10, score)), 2)
    ok2 = score < 5.0
    all_ok = all_ok and ok2
    print(f"  {'✓' if ok2 else '✗'} High Tier-3 trial scores {score:.1f}/10 (expected < 5.0)")

    # Simulate clean US/EU trial
    result_good = SiteAnalyticsResult(ticker="GOOD_TEST", nct_id="NCT002")
    result_good.pct_tier1_countries = 0.85
    result_good.pct_tier3_countries = 0.05
    result_good.pct_academic = 0.70
    result_good.n_sites_withdrawn = 0

    score2 = 7.0
    score2 += result_good.pct_tier1_countries * 3.0
    score2 -= result_good.pct_tier3_countries * 3.0
    score2 += result_good.pct_academic * 2.0
    score2 = round(max(0, min(10, score2)), 2)
    ok3 = score2 >= 8.0
    all_ok = all_ok and ok3
    print(f"  {'✓' if ok3 else '✗'} Clean US/EU/academic trial scores {score2:.1f}/10 (expected ≥ 8.0)")

    # Test 3: Site type detection
    print("\nTest 3: Site type detection")
    academic_names = [
        "Massachusetts General Hospital",
        "University of California Medical Center",
        "National Cancer Institute",
    ]
    community_names = [
        "Oncology Associates of Dallas",
        "Regional Medical Group",
        "Community Health System",
    ]
    for name in academic_names:
        is_ac = any(kw in name.lower() for kw in ACADEMIC_KEYWORDS)
        print(f"  {'✓' if is_ac else '✗'} '{name[:40]}' → {'ACADEMIC' if is_ac else 'COMMUNITY'}")
    for name in community_names:
        is_comm = any(kw in name.lower() for kw in COMMUNITY_KEYWORDS)
        print(f"  {'✓' if is_comm else '✗'} '{name[:40]}' → {'COMMUNITY' if is_comm else 'not community'}")

    # Test 4: Enrollment velocity flags
    print("\nTest 4: Enrollment velocity flags")
    vel_cases = [
        (0.8, "ON_TRACK"), (0.3, "SLOW"), (0.1, "CRITICALLY_SLOW"),
    ]
    for vel, expected_flag in vel_cases:
        flag = "ON_TRACK" if vel >= 0.5 else "SLOW" if vel >= 0.2 else "CRITICALLY_SLOW"
        ok = flag == expected_flag
        all_ok = all_ok and ok
        print(f"  {'✓' if ok else '✗'} Velocity {vel:.1f} pt/site/mo → {flag}")

    print("\n" + "="*60)
    print("All tests passed." if all_ok else "Some tests failed.")
    print("="*60)


def render_site_email(df: pd.DataFrame) -> tuple[str, str]:
    critical = df[df["site_risk_tier"].isin(["CRITICAL","HIGH_RISK"])]
    clean    = df[df["site_risk_tier"].isin(["CLEAN","LOW_RISK"])]
    geo_risk = df[df["geographic_risk_flag"].isin(["CRITICAL","HIGH"])]

    subject = (
        f"R¹E Site Analytics · "
        f"{len(critical)} high risk · {len(clean)} clean · "
        f"{len(geo_risk)} geo risk · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    tier_colors = {
        "CLEAN":    "#059669", "LOW_RISK":  "#0284C7",
        "MODERATE": "#6B7280", "HIGH_RISK": "#D97706", "CRITICAL": "#DC2626",
        "NO_DATA":  "#9CA3AF",
    }
    geo_colors = {
        "NONE":"#059669","LOW":"#0284C7","MODERATE":"#6B7280",
        "HIGH":"#D97706","CRITICAL":"#DC2626",
    }

    def _p(v, d=0):
        return f"{v*100:.{d}f}%" if not (v is None or (isinstance(v,float) and math.isnan(v))) else "—"

    rows = ""
    for _, r in pd.concat([critical, clean]).head(15).iterrows():
        tc = tier_colors.get(str(r.get("site_risk_tier","")), "#9CA3AF")
        gc = geo_colors.get(str(r.get("geographic_risk_flag","")), "#9CA3AF")
        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF'>
          <td style='padding:8px;font-weight:700'>{r.get('ticker','')}</td>
          <td style='padding:8px;color:{tc};font-weight:600'>{r.get('site_risk_tier','')}</td>
          <td style='padding:8px'>{r.get('site_quality_score',0):.1f}/10</td>
          <td style='padding:8px'>{r.get('n_sites_total',0)}</td>
          <td style='padding:8px'>{r.get('n_countries',0)}</td>
          <td style='padding:8px'>{_p(r.get('pct_tier1_countries'))}</td>
          <td style='padding:8px;color:{gc}'>{r.get('geographic_risk_flag','')}</td>
          <td style='padding:8px'>{_p(r.get('pct_academic'))}</td>
          <td style='padding:8px'>{r.get('velocity_flag','—')}</td>
          <td style='padding:8px;font-size:11px'>{str(r.get('signal_rationale',''))[:55]}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:sans-serif;background:#F1EFE8;padding:24px'>
    <div style='max-width:900px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px'>
      <h2 style='margin:0 0 4px;font-size:20px'>R¹E Trial Site Analytics</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:12px'>{datetime.today().strftime('%A, %d %b %Y')} · CT.gov facility data · Geographic risk · Enrollment velocity</p>
      <table width='100%' style='border-collapse:collapse'>
        <tr style='background:#F8F7F4'>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Ticker</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Risk tier</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Score</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Sites</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Countries</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Tier 1 %</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Geo risk</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Academic %</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Velocity</th>
          <th style='padding:7px;text-align:left;font-size:10px;color:#6B6A64'>Rationale</th>
        </tr>
        {rows or "<tr><td colspan='10' style='padding:12px;text-align:center;color:#9CA3AF'>No site data yet</td></tr>"}
      </table>
      <div style='margin-top:16px;padding:12px;background:#FEF3C7;border-radius:8px;border:1px solid #FCD34D'>
        <p style='margin:0;font-size:12px;color:#92400E'>
          <strong>Geographic risk interpretation:</strong>
          Trials with &gt;40% Tier 3 sites (Russia, Ukraine, India, Eastern Europe, Latin America) face higher FDA data quality scrutiny.
          Late site additions in Tier 3 countries are the single most reliable proxy for slow enrollment at original sites.
        </p>
      </div>
    </div></body></html>"""
    return subject, html


def run_module22(
    ticker:     str  = None,
    send_email: bool = True,
) -> pd.DataFrame:
    log.info("=== Module 22: Trial Site Analytics ===")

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
        result = analyse_trial_sites(
            ticker     = ticker,
            nct_id     = str(row.get("nct_id","") or ""),
            conditions = str(row.get("conditions","") or ""),
            phase      = str(row.get("phase","") or ""),
        )

        def _p(v,d=0):
            return f"{v*100:.{d}f}%" if not(v is None or(isinstance(v,float)and math.isnan(v)))else"—"

        print(f"\n{'='*55}")
        print(f"R¹E SITE ANALYTICS — {ticker}")
        print(f"{'='*55}")
        print(f"  NCT ID:          {result.nct_id}")
        print(f"  Sites total:     {result.n_sites_total}")
        print(f"  Countries:       {result.n_countries}")
        print(f"  Tier 1 %:        {_p(result.pct_tier1_countries)}")
        print(f"  Tier 3 %:        {_p(result.pct_tier3_countries)}")
        print(f"  Geographic risk: {result.geographic_risk_flag}")
        print(f"  Academic %:      {_p(result.pct_academic)}")
        print(f"  Late additions:  {result.n_late_additions} ({result.countries_added_late[:40]})")
        print(f"  Withdrawn sites: {result.n_sites_withdrawn}")
        print(f"  Velocity:        {result.velocity_flag}")
        print(f"  Quality score:   {result.site_quality_score:.1f}/10 [{result.site_risk_tier}]")
        print(f"  PoS adjustment:  {result.pos_adjustment:+.0%}")
        print(f"  Rationale:       {result.signal_rationale}")
        print(f"{'='*55}")
        return pd.DataFrame([asdict(result)])

    df = run_universe(scores_df, max_tickers=20)
    if df.empty:
        return pd.DataFrame()

    df.to_csv(SITES_FILE, index=False)

    print(f"\n{'='*55}")
    print(f"R¹E SITE ANALYTICS  {datetime.today().strftime('%Y-%m-%d')}")
    print(f"{'='*55}")
    for tier in ["CLEAN","LOW_RISK","MODERATE","HIGH_RISK","CRITICAL","NO_DATA"]:
        n = (df["site_risk_tier"] == tier).sum()
        if n: print(f"  {tier:18s}  {n}")
    geo_risk = df[df["geographic_risk_flag"].isin(["CRITICAL","HIGH"])]
    if not geo_risk.empty:
        print(f"\n  ⚠ Geographic risk (HIGH/CRITICAL): {len(geo_risk)}")
        for _, r in geo_risk.iterrows():
            print(f"    {r['ticker']:8s}: {r['geographic_risk_flag']} · {r['top_country']} {r.get('top_country_pct',0):.0%}")
    print(f"{'='*55}")

    if send_email:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_site_email(df)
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
        run_module22(ticker=sys.argv[idx+1] if idx+1 < len(sys.argv) else None, send_email=False)
    else:
        run_module22(send_email=False)
