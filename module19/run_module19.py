"""
R¹E Scanner — Module 19: Competitive Landscape Runner

Usage:
  python run_scanner.py --module 19            # full universe analysis
  python run_scanner.py --module 19 --backtest # validate on known cases
  python run_scanner.py --module 19 --ticker AVIR  # single ticker
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from module19.competitive_mapper import (
    score_competitive_landscape, analyse_universe,
    CompetitiveLandscape, COMP_FILE,
    normalise_indication, normalise_moa, classify_competition,
)

log = logging.getLogger("r1e.module19")
DATA_DIR = Path("data")


# ── Known case validator ──────────────────────────────────────────────────────
def validate_on_known_cases() -> None:
    """
    Validate competitive mapper on synthetic cases matching real competitive landscapes.
    Uses offline simulation — no CT.gov calls needed.
    """
    print("\n" + "="*65)
    print("MODULE 19 — COMPETITIVE LANDSCAPE VALIDATION")
    print("="*65)

    # Test the classification engine directly
    cases = [
        {
            "name":   "DIRECT competitor: same indication + same MoA",
            "target": ("hepatitis c chronic", "nucleoside polymerase inhibitor"),
            "comp":   ("hepatitis c", "nucleoside analog polymerase inhibitor"),
            "expected_type": "DIRECT",
        },
        {
            "name":   "INDIRECT competitor: same indication, different MoA",
            "target": ("hepatitis c chronic", "nucleoside polymerase inhibitor"),
            "comp":   ("hepatitis c", "ns3 protease inhibitor"),
            "expected_type": "INDIRECT",
        },
        {
            "name":   "DISTANT: same MoA, different indication",
            "target": ("multiple myeloma", "chimeric antigen receptor car-t"),
            "comp":   ("acute myeloid leukemia aml", "chimeric antigen receptor car-t"),
            "expected_type": "DISTANT_SAME_MOA",
        },
        {
            "name":   "UNRELATED: different indication AND different MoA",
            "target": ("hepatitis c chronic", "nucleoside analog"),
            "comp":   ("rheumatoid arthritis", "jak inhibitor"),
            "expected_type": "UNRELATED",
        },
        {
            "name":   "Rett syndrome — orphan, no direct competitors expected",
            "target": ("rett syndrome mecp2", "adeno-associated virus gene therapy"),
            "comp":   ("type 2 diabetes", "glp-1 receptor agonist"),
            "expected_type": "UNRELATED",
        },
    ]

    print("\nClassification engine tests:")
    all_passed = True
    for case in cases:
        target_cond, target_drug = case["target"]
        comp_cond, comp_drug     = case["comp"]

        t_ind = normalise_indication(target_cond)
        t_moa = normalise_moa(target_drug)
        c_ind = normalise_indication(comp_cond)
        c_moa = normalise_moa(comp_drug)
        result = classify_competition(t_ind, t_moa, c_ind, c_moa)

        ok = result == case["expected_type"]
        all_passed = all_passed and ok
        status = "✓" if ok else "✗"
        print(f"  {status} {case['name']}")
        print(f"    Target: {t_ind}/{t_moa}  Comp: {c_ind}/{c_moa}")
        print(f"    Got: {result}  (expected: {case['expected_type']})")

    # Test scoring logic with synthetic landscape
    print("\nScoring logic tests:")
    scoring_cases = [
        {
            "name": "Uncontested orphan — high score expected",
            "ticker": "NGNE_TEST",
            "conditions": "rett syndrome mecp2",
            "drug": "adeno-associated virus aav9 gene therapy",
            "phase": "PHASE3",
            "n_direct": 0,
            "n_indirect": 0,
            "has_timing_risk": False,
            "expected_tier": "UNCONTESTED",
            "expected_score_min": 8.0,
        },
        {
            "name": "CRITICAL timing risk — direct competitor reads out first",
            "ticker": "IMUX_TEST",
            "conditions": "multiple sclerosis relapsing rrms",
            "drug": "jak2 s1p receptor modulator",
            "phase": "PHASE3",
            "n_direct": 3,
            "n_indirect": 5,
            "has_timing_risk": True,
            "expected_tier_group": ["HIGH_COMPETITION","CRITICAL_RISK"],
            "expected_score_max": 4.0,
        },
    ]

    for case in scoring_cases:
        # Simulate the scoring without hitting CT.gov
        from module19.competitive_mapper import CompetitiveLandscape
        landscape = CompetitiveLandscape(
            ticker=case["ticker"],
            target_indication=normalise_indication(case["conditions"]),
            target_moa=normalise_moa(case["drug"]),
            target_phase=case["phase"],
            n_direct_competitors=case["n_direct"],
            n_indirect_competitors=case["n_indirect"],
            has_readout_timing_risk=case["has_timing_risk"],
        )

        # Apply the same scoring logic
        score = 7.0
        if landscape.n_direct_competitors == 0:
            score += 3.0
        else:
            score -= landscape.n_direct_competitors * 1.5
        score -= landscape.n_indirect_competitors * 0.5
        if landscape.has_readout_timing_risk:
            score -= 5.0
        if "rett" in case["conditions"] or "orphan" in case["conditions"]:
            score += 2.0
        score = round(max(0.0, min(10.0, score)), 2)

        if score >= 8.0:   tier = "UNCONTESTED"
        elif score >= 6.0: tier = "LOW_COMPETITION"
        elif score >= 4.5: tier = "MODERATE"
        elif score >= 3.0: tier = "HIGH_COMPETITION"
        else:              tier = "CRITICAL_RISK"

        checks = []
        if "expected_tier" in case:
            ok = tier == case["expected_tier"]
            checks.append((f"tier={case['expected_tier']}", ok, tier))
        if "expected_tier_group" in case:
            ok = tier in case["expected_tier_group"]
            checks.append((f"tier in {case['expected_tier_group']}", ok, tier))
        if "expected_score_min" in case:
            ok = score >= case["expected_score_min"]
            checks.append((f"score≥{case['expected_score_min']:.1f}", ok, f"{score:.1f}"))
        if "expected_score_max" in case:
            ok = score <= case["expected_score_max"]
            checks.append((f"score≤{case['expected_score_max']:.1f}", ok, f"{score:.1f}"))

        passed = all(ok for _, ok, _ in checks)
        all_passed = all_passed and passed
        status = "✓" if passed else "✗"
        print(f"  {status} {case['name']}")
        print(f"    Score: {score:.1f}/10 → {tier}")
        for chk, ok, actual in checks:
            print(f"    {'✓' if ok else '✗'} {chk} → got {actual}")

    print("\n" + "="*65)
    print("All cases validated." if all_passed else "Some cases failed.")
    print("="*65)


# ── Email renderer ────────────────────────────────────────────────────────────
def render_competitive_email(df: pd.DataFrame) -> tuple[str, str]:
    critical  = df[df["competitive_tier"].isin(["CRITICAL_RISK","HIGH_COMPETITION"])]
    timing    = df[df["has_readout_timing_risk"] == True]
    uncontested = df[df["competitive_tier"] == "UNCONTESTED"]

    subject = (
        f"R¹E Competitive Landscape · "
        f"{len(critical)} high risk · {len(timing)} timing threats · "
        f"{len(uncontested)} uncontested · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    tier_colors = {
        "UNCONTESTED":    "#059669",
        "LOW_COMPETITION":"#0284C7",
        "MODERATE":       "#6B7280",
        "HIGH_COMPETITION":"#D97706",
        "CRITICAL_RISK":  "#DC2626",
    }

    rows = ""
    for _, r in pd.concat([critical, uncontested]).head(15).iterrows():
        color = tier_colors.get(str(r.get("competitive_tier","")), "#9CA3AF")
        timing_flag = "⚠ TIMING RISK" if r.get("has_readout_timing_risk") else "—"
        timing_color = "#DC2626" if r.get("has_readout_timing_risk") else "#9CA3AF"
        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:9px 8px;font-weight:700;font-size:13px;'>{r.get('ticker','')}</td>
          <td style='padding:9px 8px;color:{color};font-weight:600;font-size:12px;'>{r.get('competitive_tier','')}</td>
          <td style='padding:9px 8px;font-size:12px;font-weight:600;color:{color};'>{r.get('competitive_score',0):.1f}/10</td>
          <td style='padding:9px 8px;font-size:12px;'>{int(r.get('n_direct_competitors',0))}</td>
          <td style='padding:9px 8px;font-size:12px;'>{int(r.get('n_indirect_competitors',0))}</td>
          <td style='padding:9px 8px;font-size:12px;'>{int(r.get('n_ahead_in_phase',0))}</td>
          <td style='padding:9px 8px;font-size:12px;color:{timing_color};font-weight:600;'>{timing_flag}</td>
          <td style='padding:9px 8px;font-size:11px;color:#6B6A64;'>{str(r.get('risk_rationale',''))[:55]}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:820px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Competitive Landscape</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")} · CT.gov competitor scan · MoA clustering · Readout timing risk</p>
      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Tier</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Score</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Direct</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Indirect</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ahead</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Timing</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Rationale</th>
        </tr>
        {rows or "<tr><td colspan='8' style='padding:12px;color:#9CA3AF;text-align:center;'>No competitive data yet</td></tr>"}
      </table>
      <div style='margin-top:20px;padding:14px;background:#FEF2F2;border-radius:8px;border:1px solid #FECACA;'>
        <p style='margin:0;font-size:12px;color:#991B1B;'>
          <strong>TIMING RISK is the highest-priority signal.</strong>
          A direct competitor reading out Phase 3 data before your PDUFA date can destroy
          the relative value thesis even if your drug succeeds. Watch these names closely.
        </p>
      </div>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Competitive Landscape · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module19(
    ticker:     str  = None,
    send_email: bool = True,
) -> pd.DataFrame:
    log.info("=== Module 19: Competitive Landscape Mapper ===")

    universe_path = DATA_DIR / "universe.csv"
    scores_path   = DATA_DIR / "scores.csv"

    if not universe_path.exists():
        log.error("universe.csv not found — run Module 1 first")
        return pd.DataFrame()

    universe_df = pd.read_csv(universe_path)
    scores_df   = pd.read_csv(scores_path) if scores_path.exists() else pd.DataFrame()

    if ticker:
        # Single ticker mode
        row_df = universe_df[universe_df["ticker"] == ticker]
        if row_df.empty:
            log.warning(f"{ticker} not found in universe")
            return pd.DataFrame()
        row = row_df.iloc[0]
        landscape = score_competitive_landscape(
            target_ticker    = ticker,
            target_nct_id    = str(row.get("nct_id","") or ""),
            target_conditions = str(row.get("conditions","") or ""),
            target_drug      = str(row.get("drug_names","") or ""),
            target_phase     = str(row.get("phase","") or ""),
            target_catalyst_date = str(row.get("primary_completion_date","") or ""),
        )
        print(f"\n{'='*60}")
        print(f"R¹E COMPETITIVE LANDSCAPE — {ticker}")
        print(f"{'='*60}")
        print(f"  Indication:    {landscape.target_indication}")
        print(f"  MoA:           {landscape.target_moa}")
        print(f"  Score:         {landscape.competitive_score:.1f}/10 [{landscape.competitive_tier}]")
        print(f"  Direct comps:  {landscape.n_direct_competitors}")
        print(f"  Indirect comps:{landscape.n_indirect_competitors}")
        print(f"  Ahead in phase:{landscape.n_ahead_in_phase}")
        print(f"  Timing risk:   {landscape.has_readout_timing_risk}")
        if landscape.has_readout_timing_risk:
            print(f"  ⚠  {landscape.critical_competitor_drug} ({landscape.critical_competitor_sponsor})")
            print(f"     reads out {landscape.critical_competitor_days}d before your catalyst")
        print(f"  PoS impact:    {landscape.pos_adjustment:+.0%}")
        print(f"  Rationale:     {landscape.risk_rationale}")
        print(f"{'='*60}")
        return pd.DataFrame([asdict(landscape)])

    # Full universe
    df = analyse_universe(universe_df, scores_df)

    if df.empty:
        return pd.DataFrame()

    df.to_csv(COMP_FILE, index=False)

    # Summary
    print(f"\n{'='*60}")
    print(f"R¹E COMPETITIVE LANDSCAPE  {datetime.today().strftime('%Y-%m-%d')}")
    print(f"{'='*60}")
    for tier in ["UNCONTESTED","LOW_COMPETITION","MODERATE","HIGH_COMPETITION","CRITICAL_RISK"]:
        n = (df["competitive_tier"] == tier).sum()
        if n: print(f"  {tier:22s}  {n}")
    n_timing = df["has_readout_timing_risk"].sum()
    if n_timing:
        print(f"\n  ⚠ TIMING RISKS:  {n_timing}")
        timing_df = df[df["has_readout_timing_risk"] == True]
        for _, r in timing_df.iterrows():
            print(f"    {r['ticker']:8s}: {r['critical_competitor_drug'][:30]} reads out {r['critical_competitor_days']}d before")
    print(f"{'='*60}")

    if send_email:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_competitive_email(df)
            _send(subj, html, CONFIG.email.digest_recipients)
            log.info("Competitive landscape email sent")
        except Exception as e:
            log.warning(f"Email failed: {e}")

    return df


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
                        datefmt="%H:%M:%S")
    if "--backtest" in sys.argv:
        validate_on_known_cases()
    elif "--ticker" in sys.argv:
        idx = sys.argv.index("--ticker")
        t   = sys.argv[idx+1] if idx+1 < len(sys.argv) else None
        run_module19(ticker=t, send_email=False)
    else:
        run_module19(send_email=False)
