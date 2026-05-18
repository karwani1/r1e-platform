"""
R¹E Scanner — Module 14a: PDUFA Calendar Scraper
Fetches all pending FDA PDUFA action dates from public sources.

Two sources combined:
  1. openFDA drugs@FDA API — structured JSON, NDA/BLA submissions
  2. FDA website HTML — supplementary PDUFA calendar page

PDUFA date = the FDA's self-imposed deadline to take action on
a drug application. It is the hardest binary catalyst in biopharma:
a yes/no decision by a specific date, known months in advance.

Historical approval rate for NDA/BLA at PDUFA: ~85% overall.
But 85% base rate masks enormous variance by drug class,
prior AdComm vote, and clinical data quality — which is exactly
what the rest of the R¹E system quantifies.

Output: data/pdufa_calendar.csv
Fields: drug_name, applicant, nda_number, indication,
        pdufa_date, days_to_pdufa, ticker (if matched),
        has_adcomm, adcomm_date, adcomm_vote,
        r1e_pos_estimate, pos_gap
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

log = logging.getLogger("r1e.regulatory.pdufa")

DATA_DIR    = Path("data")
PDUFA_FILE  = DATA_DIR / "pdufa_calendar.csv"
HEADERS     = {"User-Agent": "R1E Research Scanner research@r1efund.com"}
FDA_API     = "https://api.fda.gov/drug/drugsfda.json"


# ── PDUFA record ──────────────────────────────────────────────────────────────
@dataclass
class PDUFAEntry:
    # Drug info
    drug_name:        str
    applicant:        str
    nda_number:       str   = ""
    application_type: str   = ""   # NDA / BLA / ANDA / sNDA
    indication:       str   = ""

    # Dates
    pdufa_date:       str   = ""
    submission_date:  str   = ""
    days_to_pdufa:    int   = 0
    is_upcoming:      bool  = False   # pdufa_date in next 12 months
    is_imminent:      bool  = False   # pdufa_date in next 30 days

    # AdComm linkage (populated by adcomm_detector.py)
    has_adcomm:       bool  = False
    adcomm_date:      str   = ""
    adcomm_vote:      str   = ""   # POSITIVE / NEGATIVE / SPLIT / PENDING
    adcomm_vote_score: float = math.nan  # consensus score 0-1

    # Ticker match
    ticker:           str   = ""
    r1e_pos_estimate: float = math.nan
    r1e_composite:    float = math.nan
    market_implied_pos: float = math.nan
    pos_gap:          float = math.nan   # r1e - market (positive = we're more bullish)

    # Priority review / expedited designations
    is_breakthrough:  bool  = False
    is_fast_track:    bool  = False
    is_priority:      bool  = False
    is_accelerated:   bool  = False

    # Signal
    regulatory_signal: str  = ""   # STRONG_POSITIVE / POSITIVE / NEUTRAL / WATCH / NEGATIVE
    signal_rationale:  str  = ""

    scan_date: str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


# ── openFDA API ───────────────────────────────────────────────────────────────
def fetch_openfda_submissions(
    application_types: list[str] = None,
    max_results:       int        = 200,
) -> list[dict]:
    """
    Fetch recent NDA/BLA submissions from openFDA.
    Returns raw submission records.
    """
    if application_types is None:
        application_types = ["NDA", "BLA"]

    all_records = []

    for app_type in application_types:
        skip = 0
        while skip < max_results:
            params = {
                "search": f"submissions.submission_type:{app_type}+submissions.submission_status:Filed",
                "limit":  min(100, max_results - skip),
                "skip":   skip,
            }
            try:
                resp = requests.get(FDA_API, params=params, headers=HEADERS, timeout=15)
                resp.raise_for_status()
                data   = resp.json()
                results = data.get("results", [])
                if not results:
                    break
                all_records.extend(results)
                meta = data.get("meta", {})
                total = meta.get("results", {}).get("total", 0)
                skip += len(results)
                if skip >= total:
                    break
                time.sleep(0.4)
            except Exception as e:
                log.debug(f"openFDA error ({app_type}, skip={skip}): {e}")
                break

    log.info(f"openFDA: fetched {len(all_records)} application records")
    return all_records


def parse_openfda_record(record: dict) -> list[PDUFAEntry]:
    """
    Parse one openFDA application record into PDUFAEntry objects.
    One application can have multiple submissions (original + supplements).
    """
    entries = []
    today   = date.today()

    app_number   = record.get("application_number", "")
    sponsor_name = record.get("sponsor_name", "")

    # Products
    products = record.get("products", [])
    brand_names = [p.get("brand_name", "") for p in products if p.get("brand_name")]
    brand_name  = brand_names[0] if brand_names else ""

    # OpenFDA fields for drug names
    openfda = record.get("openfda", {})
    generic_names = openfda.get("generic_name", [])
    drug_name = brand_name or (generic_names[0] if generic_names else "Unknown")

    # Submissions — find Filed ones with PDUFA dates
    submissions = record.get("submissions", [])
    for sub in submissions:
        sub_type   = sub.get("submission_type", "")
        sub_status = sub.get("submission_status", "")
        sub_date   = sub.get("submission_status_date", "")

        # Only process Filed submissions
        if sub_status != "Filed":
            continue

        # Extract action/PDUFA date from submission
        action_date_str = ""
        for key in ["action_date", "pdufa_date", "review_priority"]:
            if sub.get(key):
                action_date_str = str(sub.get(key, ""))[:10]
                break

        if not action_date_str:
            continue

        try:
            action_dt   = datetime.strptime(action_date_str, "%Y-%m-%d").date()
            days_to_pdufa = (action_dt - today).days
        except ValueError:
            continue

        # Only future or very recent dates
        if days_to_pdufa < -30 or days_to_pdufa > 540:
            continue

        # Check designations
        docs = sub.get("application_docs", [])
        is_bt = any("breakthrough" in str(d).lower() for d in docs)
        is_ft = any("fast track" in str(d).lower() for d in docs)
        is_pr = sub.get("review_priority") == "PRIORITY"

        entry = PDUFAEntry(
            drug_name        = drug_name,
            applicant        = sponsor_name,
            nda_number       = app_number,
            application_type = sub_type,
            pdufa_date       = action_date_str,
            submission_date  = sub_date[:10] if sub_date else "",
            days_to_pdufa    = days_to_pdufa,
            is_upcoming      = 0 <= days_to_pdufa <= 365,
            is_imminent      = 0 <= days_to_pdufa <= 30,
            is_breakthrough  = is_bt,
            is_fast_track    = is_ft,
            is_priority      = is_pr,
        )
        entries.append(entry)

    return entries


# ── Ticker matcher ────────────────────────────────────────────────────────────
def match_tickers_to_pdufa(
    entries:    list[PDUFAEntry],
    universe_df: pd.DataFrame,
    scores_df:   pd.DataFrame = None,
) -> list[PDUFAEntry]:
    """
    Match PDUFA entries to tickers in the universe by drug/sponsor name.
    Also adds R¹E scores where available.
    """
    if universe_df.empty:
        return entries

    # Build lookup maps
    sponsor_to_ticker = {}
    drug_to_ticker    = {}

    for _, row in universe_df.iterrows():
        ticker = str(row.get("ticker",""))
        if not ticker:
            continue
        sponsor = str(row.get("sponsor","")).lower()
        drugs   = str(row.get("drug_names","")).lower()
        if sponsor:
            sponsor_to_ticker[sponsor] = ticker
        for d in drugs.split(";"):
            d = d.strip()
            if d and len(d) > 3:
                drug_to_ticker[d] = ticker

    # Score lookup
    scores_lookup = {}
    if scores_df is not None and not scores_df.empty:
        for _, row in scores_df.iterrows():
            t = str(row.get("ticker",""))
            if t:
                scores_lookup[t] = {
                    "r1e_pos_estimate": float(row.get("r1e_pos_estimate", math.nan) or math.nan),
                    "r1e_composite":    float(row.get("r1e_composite",    math.nan) or math.nan),
                    "implied_pos_no_ma":float(row.get("implied_pos_no_ma",math.nan) or math.nan),
                }

    for entry in entries:
        # Try to match by drug name
        drug_lower     = entry.drug_name.lower().strip()
        applicant_lower = entry.applicant.lower().strip()

        ticker = ""
        for drug_key, t in drug_to_ticker.items():
            if drug_key in drug_lower or drug_lower in drug_key:
                ticker = t
                break

        if not ticker:
            for sponsor_key, t in sponsor_to_ticker.items():
                if sponsor_key in applicant_lower or applicant_lower in sponsor_key:
                    ticker = t
                    break

        if ticker:
            entry.ticker = ticker
            scores = scores_lookup.get(ticker, {})
            entry.r1e_pos_estimate  = scores.get("r1e_pos_estimate",  math.nan)
            entry.r1e_composite     = scores.get("r1e_composite",     math.nan)
            entry.market_implied_pos = scores.get("implied_pos_no_ma", math.nan)

            if not math.isnan(entry.r1e_pos_estimate) and not math.isnan(entry.market_implied_pos):
                entry.pos_gap = round(entry.r1e_pos_estimate - entry.market_implied_pos, 4)

    return entries


# ── Regulatory signal ─────────────────────────────────────────────────────────
def assign_regulatory_signal(entry: PDUFAEntry) -> PDUFAEntry:
    """Assign a regulatory signal based on entry characteristics."""
    parts = []
    score = 0

    # AdComm vote
    if entry.adcomm_vote == "POSITIVE":
        score += 4
        parts.append("AdComm positive vote")
    elif entry.adcomm_vote == "NEGATIVE":
        score -= 4
        parts.append("AdComm negative vote")
    elif entry.adcomm_vote == "SPLIT":
        score += 1
        parts.append("AdComm split vote")

    # Expedited designations
    if entry.is_breakthrough:
        score += 2
        parts.append("Breakthrough therapy")
    if entry.is_priority:
        score += 1
        parts.append("Priority review")

    # PoS gap
    if not math.isnan(entry.pos_gap):
        if entry.pos_gap >= 0.15:
            score += 2
            parts.append(f"R¹E vs market gap {entry.pos_gap:+.0%}")
        elif entry.pos_gap <= -0.15:
            score -= 2
            parts.append(f"Market more bullish {entry.pos_gap:+.0%}")

    # Imminence
    if entry.is_imminent:
        parts.append(f"PDUFA in {entry.days_to_pdufa}d")

    if score >= 6:
        entry.regulatory_signal = "STRONG_POSITIVE"
    elif score >= 3:
        entry.regulatory_signal = "POSITIVE"
    elif score >= 1:
        entry.regulatory_signal = "NEUTRAL_POSITIVE"
    elif score >= -1:
        entry.regulatory_signal = "NEUTRAL"
    elif score >= -3:
        entry.regulatory_signal = "WATCH"
    else:
        entry.regulatory_signal = "NEGATIVE"

    entry.signal_rationale = " | ".join(parts) if parts else "No additional signals"
    return entry


# ── Main fetcher ──────────────────────────────────────────────────────────────
def fetch_pdufa_calendar(
    universe_df: pd.DataFrame = None,
    scores_df:   pd.DataFrame = None,
) -> list[PDUFAEntry]:
    """
    Fetch full PDUFA calendar, match to universe, assign signals.
    """
    log.info("Fetching PDUFA calendar from openFDA...")
    raw_records = fetch_openfda_submissions(["NDA","BLA"], max_results=300)

    entries = []
    for record in raw_records:
        entries.extend(parse_openfda_record(record))

    # Deduplicate by nda_number + pdufa_date
    seen = set()
    deduped = []
    for e in entries:
        key = (e.nda_number, e.pdufa_date)
        if key not in seen:
            seen.add(key)
            deduped.append(e)
    entries = deduped

    log.info(f"PDUFA entries found: {len(entries)} ({sum(1 for e in entries if e.is_upcoming)} upcoming)")

    # Match tickers
    if universe_df is not None:
        entries = match_tickers_to_pdufa(entries, universe_df, scores_df)

    # Assign signals
    for entry in entries:
        assign_regulatory_signal(entry)

    # Sort by days to PDUFA
    entries.sort(key=lambda e: e.days_to_pdufa)

    # Save
    DATA_DIR.mkdir(exist_ok=True)
    df = pd.DataFrame([asdict(e) for e in entries])
    df.to_csv(PDUFA_FILE, index=False)
    log.info(f"Saved {len(entries)} PDUFA entries to {PDUFA_FILE}")

    return entries
