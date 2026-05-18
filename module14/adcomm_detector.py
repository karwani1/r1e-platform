"""
R¹E Scanner — Module 14b: AdComm Detector
Monitors the FDA Advisory Committee calendar for:
  1. New meetings scheduled for universe names
  2. Meeting cancellations (significant signal — can be positive or negative)
  3. Briefing document availability (48h before meeting)

AdComm vote statistics:
  Positive vote → 87% approval rate
  Negative vote → 16% approval rate (FDA can override)
  No AdComm called → often means straightforward approval or clear CRL

Cancellation signal (nuanced):
  Cancelled AND no PDUFA extension → likely approving without meeting (positive)
  Cancelled AND PDUFA extended     → FDA needs more time (negative)
  Cancelled AND CRL filed          → terminal failure

The briefing document (released 48h before meeting) is the most
information-dense regulatory document in biopharma. We run the
same forensics framework from Module 11 on it to extract FDA's
own assessment of the clinical data.

Output: data/adcomm_calendar.csv
        data/adcomm_briefings.csv (when briefing docs available)
"""

import logging
import math
import re
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import requests
import pandas as pd

log = logging.getLogger("r1e.regulatory.adcomm")

DATA_DIR        = Path("data")
ADCOMM_FILE     = DATA_DIR / "adcomm_calendar.csv"
BRIEFING_FILE   = DATA_DIR / "adcomm_briefings.csv"
HEADERS         = {"User-Agent": "R1E Research Scanner research@r1efund.com"}

# FDA Advisory Committee calendar
FDA_ADCOMM_URL = "https://www.fda.gov/advisory-committees/advisory-committee-calendar"

# Committee names relevant to biopharma
RELEVANT_COMMITTEES = [
    "oncologic drugs advisory committee",
    "odac",
    "antiviral drugs advisory committee",
    "cardiovascular and renal drugs advisory committee",
    "endocrinologic and metabolic drugs advisory committee",
    "gastrointestinal drugs advisory committee",
    "neurology drugs advisory committee",
    "peripheral and central nervous system drugs advisory committee",
    "pulmonary-allergy drugs advisory committee",
    "rheumatology drugs advisory committee",
    "bone, reproductive and urologic drugs advisory committee",
    "dermatologic and ophthalmic drugs advisory committee",
    "anesthetic and analgesic drug products advisory committee",
    "blood products advisory committee",
    "cellular, tissue and gene therapies advisory committee",
    "pharmaceutical science and clinical pharmacology advisory committee",
]


# ── AdComm record ─────────────────────────────────────────────────────────────
@dataclass
class AdCommEntry:
    drug_name:        str
    applicant:        str   = ""
    committee:        str   = ""

    # Meeting
    meeting_date:     str   = ""
    days_to_meeting:  int   = 0
    is_upcoming:      bool  = False
    is_imminent:      bool  = False   # within 14 days
    meeting_location: str   = ""
    meeting_url:      str   = ""

    # Briefing documents
    has_briefing_doc: bool  = False
    briefing_doc_url: str   = ""
    briefing_released: str  = ""   # date briefing was released

    # Outcome (filled after meeting)
    vote_yes:         int   = 0
    vote_no:          int   = 0
    vote_abstain:     int   = 0
    vote_result:      str   = ""   # POSITIVE / NEGATIVE / SPLIT / PENDING / NA
    adcomm_outcome:   str   = ""   # text summary

    # Cancellation
    was_cancelled:    bool  = False
    cancellation_date: str  = ""
    cancellation_reason: str = ""
    post_cancellation_signal: str = ""  # APPROVAL_LIKELY / DELAY_LIKELY / UNCLEAR

    # Ticker match
    ticker:           str   = ""
    nda_number:       str   = ""

    # Briefing forensics score (from briefing doc analysis)
    briefing_score:   float = math.nan   # 0–10, same scale as Module 11
    briefing_flags:   str   = ""
    briefing_signal:  str   = ""

    scan_date: str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


# ── AdComm calendar scraper ───────────────────────────────────────────────────
def fetch_adcomm_calendar() -> list[AdCommEntry]:
    """
    Scrape FDA's advisory committee calendar page.
    Returns list of AdCommEntry objects for relevant committees.
    """
    entries = []
    today   = date.today()

    try:
        resp = requests.get(FDA_ADCOMM_URL, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        html = resp.text
    except Exception as e:
        log.warning(f"AdComm calendar fetch failed: {e}")
        return []

    # Extract table rows from FDA calendar HTML
    # The FDA calendar uses a structured table format
    rows = re.findall(
        r"<tr[^>]*>(.*?)</tr>",
        html, re.DOTALL | re.IGNORECASE
    )

    for row in rows:
        # Strip HTML tags
        cells_raw = re.findall(r"<td[^>]*>(.*?)</td>", row, re.DOTALL | re.IGNORECASE)
        cells     = [re.sub(r"<[^>]+>", " ", c).strip() for c in cells_raw]
        cells     = [re.sub(r"\s+", " ", c).strip() for c in cells]

        if len(cells) < 3:
            continue

        # Try to parse date, committee, topic from cells
        date_str  = cells[0] if cells else ""
        committee = cells[1] if len(cells) > 1 else ""
        topic     = cells[2] if len(cells) > 2 else ""

        # Skip if committee not relevant to biopharma
        committee_lower = committee.lower()
        if not any(rc in committee_lower for rc in RELEVANT_COMMITTEES):
            # Also allow any "drug" advisory committee
            if "drug" not in committee_lower and "biologic" not in committee_lower:
                continue

        # Parse date
        meeting_dt = None
        for fmt in ["%B %d, %Y", "%b %d, %Y", "%m/%d/%Y", "%Y-%m-%d"]:
            try:
                meeting_dt = datetime.strptime(date_str.strip()[:20], fmt).date()
                break
            except ValueError:
                continue

        if not meeting_dt:
            continue

        days_to = (meeting_dt - today).days
        if days_to < -30 or days_to > 540:
            continue

        # Extract drug name from topic
        drug_name = _extract_drug_from_topic(topic)

        # Extract briefing doc URL if present
        briefing_url = ""
        briefing_match = re.search(r'href="([^"]*briefing[^"]*)"', row, re.IGNORECASE)
        if briefing_match:
            url = briefing_match.group(1)
            briefing_url = url if url.startswith("http") else f"https://www.fda.gov{url}"

        entry = AdCommEntry(
            drug_name      = drug_name or topic[:60],
            committee      = committee[:80],
            meeting_date   = meeting_dt.strftime("%Y-%m-%d"),
            days_to_meeting = days_to,
            is_upcoming    = 0 <= days_to <= 365,
            is_imminent    = 0 <= days_to <= 14,
            has_briefing_doc = bool(briefing_url),
            briefing_doc_url = briefing_url,
            meeting_url    = FDA_ADCOMM_URL,
        )
        entries.append(entry)
        log.info(f"  AdComm: {entry.drug_name[:40]} | {entry.committee[:40]} | {entry.meeting_date}")

    log.info(f"AdComm calendar: {len(entries)} relevant meetings found")
    return entries


def _extract_drug_from_topic(topic: str) -> str:
    """Extract drug/compound name from AdComm topic text."""
    topic_clean = re.sub(r"<[^>]+>", " ", topic).strip()

    # Common patterns: "Approval of [Drug] for [indication]"
    patterns = [
        r"(?:approval of|application for|nda for|bla for)\s+([A-Z][a-zA-Z-]+(?:\s+[A-Z][a-zA-Z-]+)?)",
        r"([A-Z][a-zA-Z-]+)\s+(?:for|to treat|in)",
        r"(?:regarding|review of)\s+([A-Z][a-zA-Z-]+)",
    ]
    for p in patterns:
        m = re.search(p, topic_clean, re.IGNORECASE)
        if m:
            return m.group(1).strip()

    return topic_clean[:40]


# ── Cancellation detector ─────────────────────────────────────────────────────
def detect_cancellations(
    current_entries: list[AdCommEntry],
    previous_entries: list[AdCommEntry],
) -> list[AdCommEntry]:
    """
    Compare current and previous AdComm calendars to detect cancellations.
    A meeting in the previous calendar that is absent from current = cancelled.
    """
    current_keys = {
        (e.drug_name.lower()[:20], e.meeting_date)
        for e in current_entries
    }

    cancelled = []
    for prev in previous_entries:
        key = (prev.drug_name.lower()[:20], prev.meeting_date)
        if key not in current_keys and not prev.was_cancelled:
            prev.was_cancelled    = True
            prev.cancellation_date = date.today().strftime("%Y-%m-%d")

            # Determine signal
            days_since_meeting = (
                date.today() - datetime.strptime(prev.meeting_date, "%Y-%m-%d").date()
            ).days
            if days_since_meeting < 0:
                # Meeting was in the future and got cancelled
                prev.post_cancellation_signal = "UNCLEAR"
                prev.cancellation_reason = (
                    "Meeting removed from calendar before scheduled date. "
                    "Could indicate early approval or unexpected delay."
                )
            else:
                prev.post_cancellation_signal = "MEETING_OCCURRED"

            cancelled.append(prev)
            log.info(
                f"ADCOMM CANCELLATION DETECTED: {prev.drug_name} "
                f"({prev.meeting_date}) removed from calendar"
            )

    return cancelled


# ── Briefing document forensics ───────────────────────────────────────────────
# Forensics framework applied to FDA's own analysis of trial data
BRIEFING_FLAGS = {
    "STAT_CONCERN_CRITICAL": {
        "keywords": ["did not meet", "failed to demonstrate", "not statistically significant",
                     "multiplicity", "data integrity", "protocol deviation", "cannot conclude",
                     "inadequate evidence", "primary endpoint was not met", "reanalysis"],
        "penalty": -3.0,
    },
    "STAT_CONCERN_HIGH": {
        "keywords": ["sensitivity analysis", "missing data", "heterogeneity",
                     "borderline", "nominal p-value", "multiplicity concerns",
                     "subgroup inconsistency", "post-hoc", "unplanned analysis"],
        "penalty": -1.5,
    },
    "SAFETY_CRITICAL": {
        "keywords": ["serious adverse events", "mortality imbalance", "hepatotoxicity",
                     "cardiovascular risk", "malignancy", "boxed warning required",
                     "rems", "clinical hold", "deaths", "life-threatening"],
        "penalty": -3.0,
    },
    "SAFETY_MODERATE": {
        "keywords": ["adverse events", "tolerability", "discontinuation",
                     "dose modification", "monitoring"],
        "penalty": -1.0,
    },
    "CLINICAL_CONCERN": {
        "keywords": ["clinical meaningfulness", "effect size", "minimal clinically",
                     "patient-reported outcome", "surrogate endpoint",
                     "not validated", "not established"],
        "penalty": -1.5,
    },
    "POSITIVE_SIGNAL": {
        "keywords": ["substantial evidence", "clinically meaningful", "favorable benefit-risk",
                     "unmet medical need", "breakthrough", "accelerated approval",
                     "clear benefit", "consistent across subgroups", "robust data",
                     "well-controlled", "adequately powered"],
        "bonus": 2.0,
    },
}


def analyse_briefing_document(
    briefing_url: str,
    ticker:       str = "",
) -> tuple[float, str, str]:
    """
    Fetch and analyse a briefing document.
    Returns (score, flags_summary, signal).

    Uses the same forensics framework as Module 11 but applied to
    FDA's own statistical review of the trial data.
    """
    try:
        resp = requests.get(briefing_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        text = resp.text[:15000]   # first 15k chars usually contains key sections
    except Exception as e:
        log.debug(f"Briefing doc fetch failed: {e}")
        return math.nan, "", "UNAVAILABLE"

    # Strip HTML if needed
    if "<html" in text.lower():
        text = re.sub(r"<[^>]+>", " ", text)
        text = re.sub(r"\s+", " ", text).strip()

    text_lower = text.lower()
    base_score = 7.0   # start neutral-positive (FDA filed = already a hurdle cleared)
    flags_found = []

    for flag_type, config in BRIEFING_FLAGS.items():
        for keyword in config["keywords"]:
            if keyword in text_lower:
                penalty = config.get("penalty", 0)
                bonus   = config.get("bonus", 0)
                base_score += penalty + bonus
                flags_found.append(f"{flag_type}:{keyword[:30]}")
                break   # one flag per category

    final_score = round(max(0.0, min(10.0, base_score)), 2)
    flags_str   = " | ".join(flags_found[:6])

    if final_score >= 8.0:
        signal = "POSITIVE"
    elif final_score >= 6.0:
        signal = "NEUTRAL"
    elif final_score >= 4.0:
        signal = "CONCERNS"
    else:
        signal = "NEGATIVE"

    log.info(
        f"Briefing doc analysis: {ticker} | score {final_score:.1f}/10 | {signal} | "
        f"{len(flags_found)} flags"
    )
    return final_score, flags_str, signal


# ── Full AdComm runner ────────────────────────────────────────────────────────
def fetch_adcomm_full(
    universe_df: pd.DataFrame = None,
    analyse_briefings: bool   = True,
) -> list[AdCommEntry]:
    """
    Fetch AdComm calendar, match tickers, analyse briefing docs.
    """
    entries = fetch_adcomm_calendar()

    if not entries:
        log.info("No AdComm entries found from scraper")
        return []

    # Match tickers
    if universe_df is not None and not universe_df.empty:
        drug_to_ticker = {}
        for _, row in universe_df.iterrows():
            ticker = str(row.get("ticker",""))
            drugs  = str(row.get("drug_names","")).lower()
            sponsor = str(row.get("sponsor","")).lower()
            for d in drugs.split(";"):
                d = d.strip()
                if d and len(d) > 3:
                    drug_to_ticker[d] = ticker
            if sponsor and len(sponsor) > 3:
                drug_to_ticker[sponsor[:20]] = ticker

        for entry in entries:
            drug_lower = entry.drug_name.lower()
            for key, ticker in drug_to_ticker.items():
                if key in drug_lower or drug_lower[:15] in key:
                    entry.ticker = ticker
                    break

    # Analyse briefing documents for imminent meetings
    if analyse_briefings:
        for entry in entries:
            if (entry.has_briefing_doc and
                    entry.briefing_doc_url and
                    entry.days_to_meeting <= 14):
                score, flags, signal = analyse_briefing_document(
                    entry.briefing_doc_url, entry.ticker
                )
                entry.briefing_score  = score
                entry.briefing_flags  = flags
                entry.briefing_signal = signal
                time.sleep(0.5)

    # Save
    DATA_DIR.mkdir(exist_ok=True)
    df = pd.DataFrame([asdict(e) for e in entries])
    df.to_csv(ADCOMM_FILE, index=False)

    # Briefings subset
    briefings = [e for e in entries if e.has_briefing_doc]
    if briefings:
        pd.DataFrame([asdict(e) for e in briefings]).to_csv(BRIEFING_FILE, index=False)

    log.info(f"AdComm: {len(entries)} meetings | {sum(1 for e in entries if e.is_imminent)} imminent | {len(briefings)} with briefing docs")
    return entries
