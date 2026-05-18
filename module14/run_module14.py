"""
R¹E Scanner — Module 14c: Regulatory Intelligence Runner
Combines PDUFA calendar and AdComm detector into a unified
regulatory intelligence layer.

Daily output:
  - Ranked PDUFA calendar (upcoming action dates)
  - AdComm meetings with briefing doc forensics
  - Cancellation alerts
  - Regulatory signal per ticker (fed into Module 3)

Weekly full run: re-fetch both calendars, re-analyse briefings.
Daily delta run: check for new cancellations and briefing releases.

Usage:
  python run_scanner.py --module 14            # full pipeline
  python run_scanner.py --module 14 --backtest # validate signal logic
  python run_scanner.py --module 14 --quick    # delta scan only
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from module14.pdufa_calendar import fetch_pdufa_calendar, PDUFAEntry, PDUFA_FILE
from module14.adcomm_detector import fetch_adcomm_full, AdCommEntry, ADCOMM_FILE

log = logging.getLogger("r1e.module14")
DATA_DIR = Path("data")
REG_SCORES_FILE = DATA_DIR / "regulatory_scores.csv"


# ── Signal validator ──────────────────────────────────────────────────────────
def validate_regulatory_signals() -> None:
    """
    Validate regulatory signal logic on known historical cases.
    """
    print("\n" + "="*65)
    print("MODULE 14 — REGULATORY SIGNAL VALIDATION")
    print("="*65)

    from module14.pdufa_calendar import PDUFAEntry, assign_regulatory_signal

    cases = [
        {
            "name": "Lecanemab (Leqembi) — Breakthrough + positive AdComm",
            "entry": PDUFAEntry(
                drug_name="lecanemab", applicant="Eisai",
                pdufa_date="2023-01-06", days_to_pdufa=5,
                is_breakthrough=True, is_priority=True,
                adcomm_vote="POSITIVE",
                r1e_pos_estimate=0.82, market_implied_pos=0.65,
                pos_gap=0.17,
            ),
            "expected": "STRONG_POSITIVE",
        },
        {
            "name": "Aducanumab — Negative AdComm, controversial approval",
            "entry": PDUFAEntry(
                drug_name="aducanumab", applicant="Biogen",
                pdufa_date="2021-06-07", days_to_pdufa=3,
                is_breakthrough=True,
                adcomm_vote="NEGATIVE",
                r1e_pos_estimate=0.25, market_implied_pos=0.55,
                pos_gap=-0.30,
            ),
            "expected": "NEGATIVE",
        },
        {
            "name": "Standard NDA — no AdComm, no designations",
            "entry": PDUFAEntry(
                drug_name="generic_drug", applicant="Small Pharma",
                pdufa_date="2025-09-15", days_to_pdufa=120,
                r1e_pos_estimate=0.62, market_implied_pos=0.60,
                pos_gap=0.02,
            ),
            "expected": "NEUTRAL",
        },
        {
            "name": "Priority review + large R1E edge",
            "entry": PDUFAEntry(
                drug_name="strong_drug", applicant="Strong Pharma",
                pdufa_date="2025-07-01", days_to_pdufa=45,
                is_priority=True,
                r1e_pos_estimate=0.78, market_implied_pos=0.55,
                pos_gap=0.23,
            ),
            "expected": "POSITIVE",
        },
    ]

    all_passed = True
    for case in cases:
        entry = assign_regulatory_signal(case["entry"])
        passed = entry.regulatory_signal == case["expected"]
        all_passed = all_passed and passed
        status = "✓" if passed else "✗"
        print(f"\n{status} {case['name']}")
        print(f"  Signal:   {entry.regulatory_signal}  (expected: {case['expected']})")
        print(f"  Rationale: {entry.signal_rationale}")

    print("\n" + "="*65)
    print("All cases validated." if all_passed else "Some cases failed.")
    print("="*65)


# ── Email renderer ────────────────────────────────────────────────────────────
def render_regulatory_email(
    pdufa_entries: list[PDUFAEntry],
    adcomm_entries: list[AdCommEntry],
) -> tuple[str, str]:
    upcoming_pdufa   = [e for e in pdufa_entries if e.is_upcoming]
    imminent_adcomm  = [e for e in adcomm_entries if e.is_imminent]
    upcoming_adcomm  = [e for e in adcomm_entries if e.is_upcoming and not e.is_imminent]

    subject = (
        f"R¹E Regulatory Calendar · "
        f"{len(upcoming_pdufa)} PDUFA · {len(adcomm_entries)} AdComm · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    signal_colors = {
        "STRONG_POSITIVE": "#059669", "POSITIVE": "#0284C7",
        "NEUTRAL_POSITIVE": "#6B7280", "NEUTRAL": "#9CA3AF",
        "WATCH": "#D97706", "NEGATIVE": "#DC2626",
    }

    pdufa_rows = ""
    for e in sorted(upcoming_pdufa, key=lambda x: x.days_to_pdufa)[:15]:
        color   = signal_colors.get(e.regulatory_signal, "#9CA3AF")
        matched = f"<strong>{e.ticker}</strong>" if e.ticker else "—"
        gap_str = f"{e.pos_gap:+.0%}" if not math.isnan(e.pos_gap or math.nan) else "—"
        gap_col = "#059669" if not math.isnan(e.pos_gap or math.nan) and (e.pos_gap or 0) > 0.10 else "#9CA3AF"
        desig   = " ".join(filter(None, [
            "BT" if e.is_breakthrough else "",
            "PR" if e.is_priority else "",
            "FT" if e.is_fast_track else "",
        ]))
        pdufa_rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:8px;font-size:13px;font-weight:600;'>{e.drug_name[:25]}</td>
          <td style='padding:8px;font-size:12px;'>{e.applicant[:20]}</td>
          <td style='padding:8px;font-size:12px;'>{e.pdufa_date}</td>
          <td style='padding:8px;font-size:12px;'>{e.days_to_pdufa}d</td>
          <td style='padding:8px;font-size:12px;'>{matched}</td>
          <td style='padding:8px;font-size:12px;color:{gap_col};font-weight:600;'>{gap_str}</td>
          <td style='padding:8px;font-size:12px;color:{color};font-weight:600;'>{e.regulatory_signal}</td>
          <td style='padding:8px;font-size:11px;color:#6B6A64;'>{desig}</td>
        </tr>"""

    adcomm_rows = ""
    for e in (imminent_adcomm + upcoming_adcomm)[:10]:
        brief_str = f"Score {e.briefing_score:.1f} ({e.briefing_signal})" if not math.isnan(e.briefing_score or math.nan) else "No briefing"
        adcomm_rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:8px;font-size:13px;font-weight:600;'>{e.drug_name[:25]}</td>
          <td style='padding:8px;font-size:12px;'>{e.committee[:30]}</td>
          <td style='padding:8px;font-size:12px;'>{e.meeting_date}</td>
          <td style='padding:8px;font-size:12px;'>{"⚠ " if e.is_imminent else ""}{e.days_to_meeting}d</td>
          <td style='padding:8px;font-size:12px;'>{e.ticker or "—"}</td>
          <td style='padding:8px;font-size:12px;'>{brief_str}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:780px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Regulatory Calendar</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")} · PDUFA dates · AdComm meetings · Briefing forensics</p>

      <h3 style='font-size:13px;font-weight:600;margin:0 0 10px;'>PDUFA Calendar ({len(upcoming_pdufa)} upcoming)</h3>
      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;margin-bottom:24px;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Drug</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Applicant</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>PDUFA date</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Days</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>PoS gap</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Signal</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Desig.</th>
        </tr>
        {pdufa_rows or "<tr><td colspan='8' style='padding:12px;color:#9CA3AF;text-align:center;'>No upcoming PDUFA dates found</td></tr>"}
      </table>

      <h3 style='font-size:13px;font-weight:600;margin:0 0 10px;'>Advisory Committee Meetings ({len(adcomm_entries)} upcoming)</h3>
      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;margin-bottom:20px;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Drug</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Committee</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Meeting date</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Days</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Briefing</th>
        </tr>
        {adcomm_rows or "<tr><td colspan='6' style='padding:12px;color:#9CA3AF;text-align:center;'>No AdComm meetings in window</td></tr>"}
      </table>

      <div style='padding:14px;background:#FEF3C7;border-radius:8px;border:1px solid #FCD34D;'>
        <p style='margin:0;font-size:12px;color:#92400E;'>
          <strong>AdComm statistics:</strong> Positive vote → 87% approval rate.
          Negative vote → 16% approval rate (FDA can override).
          Briefing score uses Module 11 forensics framework on FDA's own statistical review.
          BT=Breakthrough, PR=Priority Review, FT=Fast Track.
        </p>
      </div>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Regulatory Intelligence · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module14(
    send_email: bool = True,
    quick:      bool = False,
) -> dict:
    log.info("=== Module 14: Regulatory Intelligence ===")

    universe_df = pd.read_csv(DATA_DIR / "universe.csv") \
        if (DATA_DIR / "universe.csv").exists() else pd.DataFrame()
    scores_df   = pd.read_csv(DATA_DIR / "scores.csv") \
        if (DATA_DIR / "scores.csv").exists() else pd.DataFrame()

    if quick and PDUFA_FILE.exists():
        log.info("Quick mode: loading existing calendars")
        pdufa_df  = pd.read_csv(PDUFA_FILE)
        adcomm_df = pd.read_csv(ADCOMM_FILE) if ADCOMM_FILE.exists() else pd.DataFrame()
        pdufa_entries  = []
        adcomm_entries = []
    else:
        pdufa_entries  = fetch_pdufa_calendar(universe_df, scores_df)
        adcomm_entries = fetch_adcomm_full(universe_df, analyse_briefings=True)

    # Print summary
    print("\n" + "="*65)
    print(f"R¹E REGULATORY CALENDAR  {datetime.today().strftime('%Y-%m-%d')}")
    print("="*65)

    upcoming_pdufa = [e for e in pdufa_entries if e.is_upcoming]
    imminent_pdufa = [e for e in pdufa_entries if e.is_imminent]
    print(f"  PDUFA entries:     {len(pdufa_entries)} total | {len(upcoming_pdufa)} upcoming | {len(imminent_pdufa)} imminent")
    print(f"  AdComm meetings:   {len(adcomm_entries)} upcoming")
    print(f"  With ticker match: {sum(1 for e in pdufa_entries if e.ticker)}")
    print(f"  Briefing docs:     {sum(1 for e in adcomm_entries if e.has_briefing_doc)}")

    # Top upcoming by days
    if upcoming_pdufa:
        print("\nNEXT 10 PDUFA DATES:")
        for e in sorted(upcoming_pdufa, key=lambda x: x.days_to_pdufa)[:10]:
            ticker_str = f"[{e.ticker}]" if e.ticker else ""
            gap_str    = f"gap {e.pos_gap:+.0%}" if not math.isnan(e.pos_gap or math.nan) else ""
            print(f"  {e.pdufa_date}  {e.days_to_pdufa:3d}d  {e.drug_name[:25]:25s} {ticker_str:8s} {e.regulatory_signal:20s} {gap_str}")

    if adcomm_entries:
        print(f"\nADCOMM MEETINGS:")
        for e in sorted(adcomm_entries, key=lambda x: x.days_to_meeting)[:5]:
            brief_str = f"briefing {e.briefing_score:.1f}/10" if not math.isnan(e.briefing_score or math.nan) else ""
            print(f"  {e.meeting_date}  {e.days_to_meeting:3d}d  {e.drug_name[:30]:30s} {e.ticker or '':8s} {brief_str}")
    print("="*65)

    # Email
    if send_email:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_regulatory_email(pdufa_entries, adcomm_entries)
            _send(subj, html, CONFIG.email.digest_recipients)
            log.info("Regulatory calendar email sent")
        except Exception as e:
            log.warning(f"Email failed: {e}")

    return {"pdufa": pdufa_entries, "adcomm": adcomm_entries}


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    if "--backtest" in sys.argv:
        validate_regulatory_signals()
    elif "--quick" in sys.argv:
        run_module14(send_email=False, quick=True)
    else:
        run_module14(send_email=False)
