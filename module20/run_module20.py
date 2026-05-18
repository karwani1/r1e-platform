"""
R¹E Scanner — Module 20: Regulatory Language Model Runner

Usage:
  python run_scanner.py --module 20            # full pipeline
  python run_scanner.py --module 20 --backtest # validate on known cases
  python run_scanner.py --module 20 --ticker AVIR
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from module20.regulatory_language import (
    analyse_regulatory_text, batch_analyse,
    RegulatoryLanguageScore, REG_LM_FILE,
    LANGUAGE_SIGNALS, CRL_TYPE_PROBABILITIES,
)

log = logging.getLogger("r1e.module20")
DATA_DIR = Path("data")


# ── Known case validator ──────────────────────────────────────────────────────
def validate_on_known_cases() -> None:
    """
    Validate on synthetic FDA language matching real document patterns.
    """
    print("\n" + "="*65)
    print("MODULE 20 — FDA REGULATORY LANGUAGE MODEL VALIDATION")
    print("="*65)

    cases = [
        {
            "name":    "Strong approval — SVR12 antiviral approval letter",
            "ticker":  "AVIR",
            "drug":    "bemnifosbuvir",
            "type":    "APPROVAL_LETTER",
            "text": """
                We have completed our review of this application. Based on our review,
                we have determined that there is substantial evidence of effectiveness
                for this application. The benefit-risk profile is favorable and the
                benefits outweigh the risks for the proposed indication.
                The study was adequate and well-controlled. The data demonstrate
                clinically meaningful benefit for patients with chronic hepatitis C.
                This application is approved.
            """,
            "prior_pos": 0.67,
            "expected_signal": "STRONG_APPROVAL",
            "expected_prob_min": 0.90,
        },
        {
            "name":    "Efficacy CRL — primary endpoint not met",
            "ticker":  "IMUX",
            "drug":    "vidofludimus",
            "type":    "CRL",
            "text": """
                We have reviewed your application and have identified deficiencies.
                The primary endpoint was not met in the CALLIPER trial.
                The results do not demonstrate adequate evidence of effectiveness.
                Based on our review, we cannot approve this application in its
                current form. Additional clinical trials are necessary to establish
                the effectiveness of this product.
            """,
            "prior_pos": 0.44,
            "expected_signal": "STRONG_CRL",
            "expected_prob_max": 0.20,
            "expected_crl_type": "EFFICACY",
        },
        {
            "name":    "CMC CRL — manufacturing issue only",
            "ticker":  "CMC_TEST",
            "drug":    "test_drug",
            "type":    "CRL",
            "text": """
                We have reviewed your application and have identified deficiencies
                related to chemistry, manufacturing, and controls for your drug
                substance manufacturing facility. The manufacturing deficiencies
                must be resolved prior to approval. A complete response letter is
                being issued to address these CMC deficiencies.
            """,
            "prior_pos": 0.72,
            "expected_crl_type": "CMC_ONLY",
            "expected_prob_min": 0.60,  # CMC CRL still likely to be re-approved
        },
        {
            "name":    "Positive AdComm briefing — stat review endorses",
            "ticker":  "NGNE",
            "drug":    "NGN-401",
            "type":    "BRIEFING_DOC",
            "text": """
                The primary analysis is credible and the effect size is clinically
                meaningful for patients with Rett syndrome. The study was adequately
                powered to detect the primary endpoint. Sensitivity analyses support
                the primary analysis and results are consistent across subgroups.
                The statistical analysis is appropriate and well-conducted.
                The benefit-risk profile appears favorable.
            """,
            "prior_pos": 0.58,
            "expected_signal": "APPROVAL_LIKELY",
            "expected_prob_min": 0.75,
        },
        {
            "name":    "Negative AdComm briefing — stat concerns",
            "ticker":  "STAT_CONCERN",
            "drug":    "test_drug",
            "type":    "BRIEFING_DOC",
            "text": """
                The primary endpoint was not met in the registrational trial.
                There are concerns about the primary analysis. Multiplicity
                concerns have not been adequately addressed. Missing data may
                have biased the results. Post-hoc analyses should be interpreted
                cautiously. The results should be interpreted cautiously and
                the confidence interval includes no clinical benefit.
            """,
            "expected_signal": "STRONG_CRL",
            "expected_prob_max": 0.25,
        },
    ]

    all_passed = True
    for case in cases:
        result = analyse_regulatory_text(
            text          = case["text"],
            ticker        = case["ticker"],
            drug_name     = case["drug"],
            document_type = case["type"],
            prior_pos     = case.get("prior_pos", math.nan),
        )

        checks = []
        if "expected_signal" in case:
            ok = result.regulatory_lm_signal == case["expected_signal"]
            checks.append((f"signal={case['expected_signal']}", ok, result.regulatory_lm_signal))
        if "expected_prob_min" in case:
            ok = result.approval_probability >= case["expected_prob_min"]
            checks.append((f"prob≥{case['expected_prob_min']:.0%}", ok, f"{result.approval_probability:.0%}"))
        if "expected_prob_max" in case:
            ok = result.approval_probability <= case["expected_prob_max"]
            checks.append((f"prob≤{case['expected_prob_max']:.0%}", ok, f"{result.approval_probability:.0%}"))
        if "expected_crl_type" in case:
            ok = result.crl_type == case["expected_crl_type"]
            checks.append((f"crl_type={case['expected_crl_type']}", ok, result.crl_type))

        passed = all(ok for _, ok, _ in checks)
        all_passed = all_passed and passed
        status = "✓" if passed else "✗"

        print(f"\n{status} {case['name']}")
        print(f"  Approval prob:  {result.approval_probability:.0%}  [{result.regulatory_lm_signal}]")
        if result.crl_type:
            print(f"  CRL type:       {result.crl_type}  (re-approval: {result.crl_reapproval_prob:.0%})")
        if not math.isnan(result.pos_update or math.nan):
            print(f"  PoS update:     {result.pos_update:+.0%}")
        print(f"  Signals:        {result.n_positive_signals}+ / {result.n_negative_signals}- | {result.signals_detected[:60]}")
        for chk, ok, actual in checks:
            print(f"  {'✓' if ok else '✗'} {chk} → got {actual}")
        print(f"  Rationale:      {result.signal_rationale[:90]}")

    print("\n" + "="*65)
    print("All cases validated." if all_passed else "Some cases failed.")
    print("="*65)


# ── Email renderer ────────────────────────────────────────────────────────────
def render_regulatory_lm_email(df: pd.DataFrame) -> tuple[str, str]:
    strong_approval = df[df["regulatory_lm_signal"].isin(["STRONG_APPROVAL","APPROVAL_LIKELY"])]
    crl_risk        = df[df["regulatory_lm_signal"].isin(["STRONG_CRL","CRL_RISK"])]

    subject = (
        f"R¹E Regulatory Language · "
        f"{len(strong_approval)} approval signals · {len(crl_risk)} CRL risk · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    signal_colors = {
        "STRONG_APPROVAL":    "#059669",
        "APPROVAL_LIKELY":    "#0284C7",
        "UNCERTAIN_POSITIVE": "#6B7280",
        "UNCERTAIN":          "#9CA3AF",
        "CRL_RISK":           "#D97706",
        "STRONG_CRL":         "#DC2626",
        "INSUFFICIENT_DATA":  "#9CA3AF",
    }

    rows = ""
    for _, r in pd.concat([strong_approval, crl_risk]).head(15).iterrows():
        color = signal_colors.get(str(r.get("regulatory_lm_signal","")), "#9CA3AF")
        prob  = float(r.get("approval_probability", math.nan) or math.nan)
        update = float(r.get("pos_update", math.nan) or math.nan)
        upd_str = f"{update:+.0%}" if not math.isnan(update) else "—"
        upd_col = "#059669" if not math.isnan(update) and update > 0.02 else "#DC2626" if not math.isnan(update) and update < -0.02 else "#9CA3AF"
        crl_info = f"{r.get('crl_type','')} ({float(r.get('crl_reapproval_prob',0) or 0):.0%})" if r.get("crl_type") else "—"
        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:9px 8px;font-weight:700;font-size:13px;'>{r.get('ticker','')}</td>
          <td style='padding:9px 8px;font-size:12px;'>{str(r.get('document_type',''))[:15]}</td>
          <td style='padding:9px 8px;color:{color};font-weight:600;font-size:12px;'>{r.get('regulatory_lm_signal','')}</td>
          <td style='padding:9px 8px;font-size:13px;font-weight:600;color:{color};'>{_nan_str(prob,'.0%')}</td>
          <td style='padding:9px 8px;font-size:12px;color:{upd_col};font-weight:600;'>{upd_str}</td>
          <td style='padding:9px 8px;font-size:12px;'>{crl_info}</td>
          <td style='padding:9px 8px;font-size:11px;color:#6B6A64;'>{str(r.get('signals_detected',''))[:50]}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:820px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E FDA Regulatory Language Model</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")} · Calibrated language patterns · CRL type classification · PoS update</p>
      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Doc type</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Signal</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Approval prob</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>PoS Δ</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>CRL type</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Key signals</th>
        </tr>
        {rows or "<tr><td colspan='7' style='padding:12px;color:#9CA3AF;text-align:center;'>No regulatory language data yet</td></tr>"}
      </table>
      <div style='margin-top:20px;padding:14px;background:#F0FDF4;border-radius:8px;border:1px solid #BBF7D0;'>
        <p style='margin:0;font-size:12px;color:#166534;'>
          <strong>Calibration:</strong> "Substantial evidence of effectiveness" → 97% historical approval rate.
          "Primary endpoint was not met" → 12%. CMC-only CRL → 88% re-approval.
          Approval probability is calibrated from 20 years of FDA letter language.
        </p>
      </div>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Regulatory Language Model · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


def _nan_str(v, fmt=".0%", default="—"):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return default
    try: return format(v, fmt)
    except: return str(v)


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module20(
    ticker:     str  = None,
    send_email: bool = True,
) -> pd.DataFrame:
    log.info("=== Module 20: FDA Regulatory Language Model ===")

    universe_path = DATA_DIR / "universe.csv"
    scores_path   = DATA_DIR / "scores.csv"
    adcomm_path   = DATA_DIR / "adcomm_calendar.csv"

    if not universe_path.exists():
        log.error("universe.csv not found — run Module 1 first")
        return pd.DataFrame()

    universe_df = pd.read_csv(universe_path)
    scores_df   = pd.read_csv(scores_path) if scores_path.exists() else pd.DataFrame()
    adcomm_df   = pd.read_csv(adcomm_path) if adcomm_path.exists() else pd.DataFrame()

    if ticker:
        # Single ticker: analyse any available regulatory text
        row_df = scores_df[scores_df["ticker"] == ticker] if not scores_df.empty else pd.DataFrame()
        drug = str(row_df.iloc[0].get("drug_names","")) if not row_df.empty else ""
        prior = float(row_df.iloc[0].get("r1e_pos_estimate", math.nan)) if not row_df.empty else math.nan

        print(f"\nFetching FDA data for {ticker} ({drug[:30]})...")
        scores = []

        label = __import__("module20.regulatory_language", fromlist=["fetch_openfda_label"]).fetch_openfda_label(drug.split(";")[0][:20], ticker)
        if label:
            scores.append(asdict(label))
            print(f"  Label: {label.regulatory_lm_signal} ({label.approval_probability:.0%})")

        prs = __import__("module20.regulatory_language", fromlist=["fetch_fda_press_releases"]).fetch_fda_press_releases(ticker, drug[:20])
        for pr in prs:
            scores.append(asdict(pr))
            print(f"  Press release: {pr.regulatory_lm_signal} ({pr.approval_probability:.0%})")

        if not scores:
            print("  No FDA documents found for this ticker")
            return pd.DataFrame()

        df = pd.DataFrame(scores)
        print(f"\n{'='*55}")
        print(f"R¹E REGULATORY LANGUAGE — {ticker}")
        print(f"{'='*55}")
        for _, r in df.iterrows():
            print(f"  {r['document_type']:15s}: {r['regulatory_lm_signal']:20s} | p={_nan_str(r['approval_probability'],'.0%')} | {str(r['signals_detected'])[:50]}")
        print(f"{'='*55}")
        return df

    # Full universe
    df = batch_analyse(universe_df, scores_df, adcomm_df)

    if df.empty:
        log.info("No regulatory language data found")
        return pd.DataFrame()

    df.to_csv(REG_LM_FILE, index=False)

    print(f"\n{'='*55}")
    print(f"R¹E REGULATORY LANGUAGE  {datetime.today().strftime('%Y-%m-%d')}")
    print(f"{'='*55}")
    for sig in ["STRONG_APPROVAL","APPROVAL_LIKELY","UNCERTAIN_POSITIVE","UNCERTAIN","CRL_RISK","STRONG_CRL"]:
        n = (df["regulatory_lm_signal"] == sig).sum()
        if n: print(f"  {sig:22s}  {n}")
    print(f"{'='*55}")

    if send_email:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_regulatory_lm_email(df)
            _send(subj, html, CONFIG.email.digest_recipients)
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
        run_module20(ticker=t, send_email=False)
    else:
        run_module20(send_email=False)
