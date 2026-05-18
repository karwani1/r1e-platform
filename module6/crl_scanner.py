"""
R1E Scanner — Module 6b: CRL Filing Monitor
Scans SEC EDGAR daily for new CRL-related 8-K filings across
the entire biopharma universe, classifies each one, and surfaces
BUY_DIP opportunities before the market recovers.

TIMING EDGE
───────────
The biggest mispricing window is days 1–5 after the CRL announcement.
The market oversells in the first 24 hours. The most sophisticated
investors start buying around day 2–5 once they've read the actual
filing and confirmed it's CMC or labeling. We want to be in that
first wave with a classification in hand before most participants
have read the document.

Flow:
  1. Scan EDGAR for 8-K filings from biopharma companies (daily)
  2. Filter for CRL-related filings using keyword detection
  3. Fetch full filing text
  4. Run CRL classifier
  5. Score against R1E composite (from scores.csv)
  6. Generate BUY_DIP signals with entry parameters
  7. Alert via Module 4 email
"""

import logging
import time
import math
from dataclasses import dataclass, asdict, field
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd
import requests

from module6.crl_classifier import classify_crl, CRLClassification, CRL_PRICE_IMPACT

log = logging.getLogger("r1e.crl.scanner")

DATA_DIR  = Path("data")
EDGAR_BASE = "https://data.sec.gov"
HEADERS    = {"User-Agent": "R1E Research Scanner research@r1efund.com"}

# CRL detection keywords for quick 8-K pre-filter (before fetching full text)
CRL_PREFILTER_KEYWORDS = [
    "complete response letter",
    "complete response",
    "not approvable",
    "refuse to file",
    "refusal to file",
    "crl",
    "fda did not approve",
    "fda has not approved",
    "unable to approve",
    "nda",
    "bla",
    "pdufa",
]


# ── CRL opportunity data structure ────────────────────────────────────────────
@dataclass
class CRLOpportunity:
    ticker:           str
    company_name:     str
    filing_date:      str
    drug_name:        str   = ""
    indication:       str   = ""

    # Classification
    crl_type:         str   = "UNKNOWN"
    confidence:       float = 0.0
    reapproval_prob:  float = 0.0
    months_to_resub:  Optional[int] = None

    # Price action
    pre_crl_price:    float = math.nan
    post_crl_price:   float = math.nan
    selloff_pct:      float = math.nan    # how much it's already down
    entry_price:      float = math.nan    # recommended entry
    target_price:     float = math.nan    # 90-day recovery target
    stop_price:       float = math.nan    # stop loss

    # R1E context
    r1e_composite:    float = math.nan
    cash_m:           float = math.nan
    cash_per_share:   float = math.nan
    failure_floor:    float = math.nan    # cash floor = downside protection

    # Signal
    action:           str   = "AVOID"
    expected_ev:      float = math.nan
    position_size_pct: float = 0.0
    signal_strength:  str   = ""

    # Evidence
    action_rationale: str   = ""
    matched_signals:  list  = field(default_factory=list)
    filing_url:       str   = ""
    accession:        str   = ""
    scan_date:        str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


# ── EDGAR 8-K fetcher ─────────────────────────────────────────────────────────
def fetch_recent_8k_filings(
    cik: str,
    days_back: int = 7,
) -> list[dict]:
    """
    Fetch recent 8-K filings for a CIK from EDGAR submissions API.
    Returns list of {date, accession, doc, form} within the lookback window.
    """
    url = f"{EDGAR_BASE}/submissions/CIK{cik.zfill(10)}.json"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        log.debug(f"CIK {cik} submissions error: {e}")
        return []

    recent   = data.get("filings", {}).get("recent", {})
    forms    = recent.get("form", [])
    dates    = recent.get("filingDate", [])
    accnos   = recent.get("accessionNumber", [])
    docs     = recent.get("primaryDocument", [])
    names    = recent.get("primaryDocDescription", [])

    cutoff = (date.today() - timedelta(days=days_back)).strftime("%Y-%m-%d")
    results = []
    for form, dt, acc, doc, name in zip(forms, dates, accnos, docs, names):
        if form != "8-K":
            continue
        if dt < cutoff:
            break   # submissions are date-sorted descending
        results.append({
            "form": form, "date": dt,
            "accession": acc.replace("-", ""),
            "doc": doc, "description": name,
        })
    return results


def fetch_8k_text(cik: str, accession: str, doc: str, max_chars: int = 6000) -> str:
    """Fetch 8-K filing text for CRL classification."""
    url = (
        f"https://www.sec.gov/Archives/edgar/data/"
        f"{int(cik)}/{accession}/{doc}"
    )
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        import re
        text = re.sub(r"<[^>]+>", " ", resp.text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:max_chars]
    except Exception:
        return ""


def is_crl_filing(text: str) -> bool:
    """Quick pre-filter: does this 8-K mention CRL-related content?"""
    text_lower = text.lower()
    return any(kw in text_lower for kw in CRL_PREFILTER_KEYWORDS)


# ── Entry parameter calculator ────────────────────────────────────────────────
def calculate_entry_params(
    crl: CRLClassification,
    current_price: float,
    cash_per_share: float,
    r1e_composite: float,
) -> tuple[float, float, float, float, str]:
    """
    Calculate entry, target, stop, and position size for a CRL opportunity.
    Returns (entry_price, target_price, stop_price, position_pct, strength).

    Entry: buy at current price (already includes selloff)
    Target: pre-CRL price × (1 + expected_day90_move)
    Stop: max(cash_per_share × 0.8, current_price × 0.6)
    """
    if math.isnan(current_price) or current_price <= 0:
        return math.nan, math.nan, math.nan, 0.0, "WEAK"

    impact = CRL_PRICE_IMPACT.get(crl.crl_type, CRL_PRICE_IMPACT["UNKNOWN"])

    # Entry: current price (market has already sold off)
    entry = current_price

    # Target: estimate pre-CRL price, apply 90-day recovery
    # If we know the selloff, we can estimate pre-CRL price
    if not math.isnan(crl.expected_day1_move) and crl.expected_day1_move < 0:
        implied_pre_crl = current_price / (1 + crl.expected_day1_move)
        target = implied_pre_crl * (1 + impact["day90"])
    else:
        target = current_price * (1 + abs(impact["day90"] - impact["day1"]))

    # Stop: cash floor or 40% below entry
    cash_floor = cash_per_share * 0.8 if not math.isnan(cash_per_share) else math.nan
    technical_stop = entry * 0.60
    stop = max(cash_floor, technical_stop) if not math.isnan(cash_floor) else technical_stop

    # Position size (Kelly-based, conservative)
    p = crl.reapproval_probability
    if target > entry and entry > stop:
        win_pct  = (target - entry) / entry
        loss_pct = (entry - stop) / entry
        if loss_pct > 0:
            kelly = (p * win_pct - (1-p) * loss_pct) / win_pct
            position_pct = min(max(kelly * 0.25, 0), 0.05)  # max 5%, quarter Kelly
        else:
            position_pct = 0.02
    else:
        position_pct = 0.01

    # Signal strength
    score = 0
    if crl.crl_type in ("CMC", "LABELING"): score += 3
    if crl.confidence >= 0.70:              score += 2
    elif crl.confidence >= 0.50:            score += 1
    if r1e_composite >= 7.0:               score += 2
    elif r1e_composite >= 5.5:             score += 1
    if crl.company_resolution_confidence:  score += 1
    if not math.isnan(cash_per_share) and cash_per_share > entry * 0.4: score += 1

    strength = "STRONG" if score >= 7 else "MODERATE" if score >= 4 else "WEAK"

    return round(entry,2), round(target,2), round(stop,2), round(position_pct,4), strength


# ── Main scanner ──────────────────────────────────────────────────────────────
def scan_for_crl_opportunities(
    lookback_days: int = 7,
    scores_df: pd.DataFrame = None,
) -> list[CRLOpportunity]:
    """
    Scan EDGAR for CRL filings across the biopharma universe.
    Returns list of CRLOpportunity objects ranked by action and EV.
    """
    opportunities = []

    # Load universe for CIK → ticker mapping
    uni_path = DATA_DIR / "universe.csv"
    if not uni_path.exists():
        log.error("universe.csv not found — run Module 1 first")
        return []

    universe_df = pd.read_csv(uni_path)
    cik_to_ticker = {}
    cik_to_name   = {}
    if "cik" in universe_df.columns and "ticker" in universe_df.columns:
        for _, row in universe_df.iterrows():
            if pd.notna(row.get("cik")) and pd.notna(row.get("ticker")):
                cik_to_ticker[str(row["cik"]).zfill(10)] = row["ticker"]
                cik_to_name[str(row["cik"]).zfill(10)]   = str(row.get("sponsor",""))

    # Load scores for R1E composite context
    scores_lookup = {}
    if scores_df is not None and not scores_df.empty and "ticker" in scores_df.columns:
        scores_lookup = {r["ticker"]: r for _, r in scores_df.iterrows()}
    elif (DATA_DIR / "scores.csv").exists():
        sd = pd.read_csv(DATA_DIR / "scores.csv")
        if "ticker" in sd.columns:
            scores_lookup = {r["ticker"]: r for _, r in sd.iterrows()}

    log.info(f"Scanning {len(cik_to_ticker)} companies for CRL filings (last {lookback_days}d)...")
    scanned = 0

    for cik, ticker in cik_to_ticker.items():
        filings = fetch_recent_8k_filings(cik, lookback_days)
        if not filings:
            continue

        for filing in filings:
            # Fetch text and pre-filter
            text = fetch_8k_text(cik, filing["accession"], filing["doc"])
            if not text or not is_crl_filing(text):
                continue

            log.info(f"  CRL candidate: {ticker} | {filing['date']}")

            # Classify
            crl = classify_crl(
                ticker=ticker,
                filing_date=filing["date"],
                accession_number=filing["accession"],
                filing_text=text,
            )

            if not crl.is_confirmed_crl:
                continue

            # Get R1E context
            score_row = scores_lookup.get(ticker, {})
            r1e_composite  = float(score_row.get("r1e_composite", math.nan) or math.nan)
            cash_m         = float(score_row.get("cash_m", math.nan) or math.nan)
            shares_m       = float(score_row.get("shares_m", math.nan) or math.nan)
            cash_per_share = (cash_m / shares_m) if (not math.isnan(cash_m) and
                              not math.isnan(shares_m) and shares_m > 0) else math.nan
            stock_price    = float(score_row.get("stock_price", math.nan) or math.nan)

            # Calculate entry params
            entry, target, stop, pos_pct, strength = calculate_entry_params(
                crl, stock_price, cash_per_share, r1e_composite
            )

            # Build opportunity
            opp = CRLOpportunity(
                ticker=ticker,
                company_name=cik_to_name.get(cik, ""),
                filing_date=filing["date"],
                crl_type=crl.crl_type,
                confidence=crl.confidence,
                reapproval_prob=crl.reapproval_probability,
                months_to_resub=crl.months_to_resubmission,
                pre_crl_price=math.nan,    # would need historical data
                post_crl_price=stock_price,
                entry_price=entry,
                target_price=target,
                stop_price=stop,
                r1e_composite=r1e_composite,
                cash_m=cash_m,
                cash_per_share=cash_per_share,
                failure_floor=cash_per_share * 0.8 if not math.isnan(cash_per_share) else math.nan,
                action=crl.action,
                expected_ev=crl.expected_ev,
                position_size_pct=pos_pct,
                signal_strength=strength,
                action_rationale=crl.action_rationale,
                matched_signals=crl.matched_signals[:10],
                filing_url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{filing['accession']}/{filing['doc']}",
                accession=filing["accession"],
            )
            opportunities.append(opp)
            time.sleep(0.3)   # rate limit

        scanned += 1
        if scanned % 20 == 0:
            log.info(f"  Scanned {scanned}/{len(cik_to_ticker)} companies")
        time.sleep(0.2)

    # Sort: BUY_DIP first, then WATCH, then by EV descending
    action_order = {"BUY_DIP": 0, "WATCH": 1, "AVOID": 2}
    opportunities.sort(key=lambda o: (
        action_order.get(o.action, 9),
        -o.expected_ev if not math.isnan(o.expected_ev) else 0
    ))

    log.info(f"CRL scan complete: {len(opportunities)} CRL filings found | "
             f"{sum(1 for o in opportunities if o.action=='BUY_DIP')} BUY_DIP | "
             f"{sum(1 for o in opportunities if o.action=='WATCH')} WATCH")

    return opportunities


def save_crl_opportunities(opportunities: list[CRLOpportunity]) -> Path:
    """Save CRL opportunities to data/crl_opportunities.csv."""
    if not opportunities:
        return None
    df = pd.DataFrame([asdict(o) for o in opportunities])
    out = DATA_DIR / "crl_opportunities.csv"
    DATA_DIR.mkdir(exist_ok=True)

    # Append to existing (keep rolling history)
    if out.exists():
        existing = pd.read_csv(out)
        df = pd.concat([existing, df]).drop_duplicates(
            subset=["ticker", "filing_date"], keep="last"
        )
    df.to_csv(out, index=False)
    return out
