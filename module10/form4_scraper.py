"""
R1E Scanner — Module 10a: Form 4 Scraper
Fetches insider transactions (Form 4) from SEC EDGAR for all
biopharma companies in the universe.

Form 4 is filed within 2 business days of any insider transaction.
We scrape every Form 4 across the biopharma universe and extract:
  - Who bought/sold (name, title, role)
  - How much (shares, dollar value)
  - When (date, relative to catalyst)
  - How (open market vs award vs option exercise)

We only care about PURCHASES (transaction code P = open market buy).
Awards (A) and option exercises (M) are excluded — they don't signal
conviction because insiders don't spend their own cash on them.

Output: data/insider_transactions.csv
"""

import logging
import re
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional
import xml.etree.ElementTree as ET

import pandas as pd
import requests

log = logging.getLogger("r1e.insider.scraper")

DATA_DIR   = Path("data")
EDGAR_BASE = "https://data.sec.gov"
HEADERS    = {"User-Agent": "R1E Research Scanner research@r1efund.com"}

INSIDER_TRANSACTIONS_FILE = DATA_DIR / "insider_transactions.csv"

# Only these transaction codes signal real cash conviction
PURCHASE_CODES = {"P"}  # P = open market purchase

# These are routine/non-informative — exclude
EXCLUDE_CODES = {
    "A",  # Award
    "M",  # Option exercise
    "C",  # Conversion
    "E",  # Expiration
    "F",  # Tax withholding
    "G",  # Gift
    "L",  # Small acquisition
    "W",  # Inherited
    "X",  # Option exercise (in-the-money)
}

# Role hierarchy — clinical roles have highest information content in biopharma
ROLE_WEIGHTS = {
    # Highest: clinical and scientific leaders know the data
    "chief medical officer":      3.5,
    "cmo":                        3.5,
    "chief scientific officer":   3.5,
    "cso":                        3.5,
    "chief executive officer":    3.0,
    "ceo":                        3.0,
    "president":                  2.5,
    "chief operating officer":    2.0,
    "coo":                        2.0,
    # CFO knows financials but not necessarily clinical
    "chief financial officer":    1.8,
    "cfo":                        1.8,
    # Clinical/medical VP roles
    "chief development officer":  3.0,
    "chief clinical officer":     3.2,
    "head of research":           3.0,
    "head of development":        3.0,
    "evp":                        2.0,
    "svp":                        1.8,
    "vp":                         1.5,
    # Directors: lower information content
    "director":                   1.0,
    "chairman":                   1.5,
    # 10% owners: position-size motivated, not clinical signal
    "10% owner":                  1.2,
    "beneficial owner":           1.0,
}


# ── Data structure ────────────────────────────────────────────────────────────
@dataclass
class InsiderTransaction:
    # Company
    ticker:           str
    cik:              str
    company_name:     str

    # Insider
    insider_name:     str
    insider_cik:      str
    officer_title:    str
    role_category:    str   # CEO / CMO / CFO / DIRECTOR / OWNER
    # Transaction
    transaction_date: str
    transaction_code: str   # P = open market purchase
    role_weight:      float = 1.0
    shares:           float = 0.0
    price_per_share:  float = 0.0
    total_value:      float = 0.0   # shares * price
    shares_owned_after: float = 0.0
    direct_or_indirect: str = "D"

    # Derived
    days_before_catalyst: int = 0    # positive = before catalyst
    pct_of_shares_outstanding: float = 0.0

    # Net worth proxy
    equity_value_before:  float = 0.0  # shares_owned_before * price
    net_worth_proxy:      float = 0.0  # equity_value * 3 (industry estimate)
    purchase_pct_net_worth: float = 0.0  # total_value / net_worth_proxy

    # Filing metadata
    accession:        str = ""
    filing_date:      str = ""
    filing_url:       str = ""
    scan_date:        str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


# ── Role classifier ───────────────────────────────────────────────────────────
def classify_role(officer_title: str) -> tuple[str, float]:
    """
    Classify insider role into category and assign weight.
    Returns (category, weight).
    """
    title_lower = str(officer_title).lower()

    # Check for exact/partial matches in weight table
    for role_key, weight in ROLE_WEIGHTS.items():
        if role_key in title_lower:
            # Determine category
            if any(x in title_lower for x in ["chief medical", "cmo", "chief scientific", "cso",
                                                "chief development", "chief clinical",
                                                "head of research", "head of development"]):
                return "CLINICAL_OFFICER", weight
            elif any(x in title_lower for x in ["chief executive", "ceo", "president"]):
                return "CEO", weight
            elif any(x in title_lower for x in ["chief financial", "cfo"]):
                return "CFO", weight
            elif any(x in title_lower for x in ["chief operating", "coo"]):
                return "COO", weight
            elif "director" in title_lower or "chairman" in title_lower:
                return "DIRECTOR", weight
            elif "10%" in title_lower or "beneficial" in title_lower:
                return "OWNER", weight
            else:
                return "OFFICER", weight

    return "UNKNOWN", 1.0


# ── Form 4 XML parser ─────────────────────────────────────────────────────────
def parse_form4_xml(xml_text: str, ticker: str, cik: str, company_name: str,
                    filing_date: str, accession: str) -> list[InsiderTransaction]:
    """
    Parse Form 4 XML and extract purchase transactions.
    Only returns open market purchases (code P).
    """
    transactions = []

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    # Namespace handling
    ns = {"": ""}

    def find_text(element, tag):
        el = element.find(tag)
        if el is None:
            # Try with .//{} prefix for nested
            el = element.find(f".//{tag}")
        return el.text.strip() if el is not None and el.text else ""

    # Reporting owner info
    owner_name  = find_text(root, "reportingOwner/reportingOwnerId/rptOwnerName")
    owner_cik   = find_text(root, "reportingOwner/reportingOwnerId/rptOwnerCik")
    officer_title = find_text(root, "reportingOwner/reportingOwnerRelationship/officerTitle")
    is_director = find_text(root, "reportingOwner/reportingOwnerRelationship/isDirector")
    is_officer  = find_text(root, "reportingOwner/reportingOwnerRelationship/isOfficer")
    is_ten_pct  = find_text(root, "reportingOwner/reportingOwnerRelationship/isTenPercentOwner")

    # If no officer title but is director
    if not officer_title and is_director == "1":
        officer_title = "Director"
    if not officer_title and is_ten_pct == "1":
        officer_title = "10% Owner"

    role_category, role_weight = classify_role(officer_title)

    # Non-derivative transactions (actual stock purchases)
    for trans in root.findall(".//nonDerivativeTransaction"):
        code = find_text(trans, "transactionCoding/transactionCode")

        # Only open market purchases
        if code not in PURCHASE_CODES:
            continue

        trans_date = find_text(trans, "transactionDate/value")
        shares_str = find_text(trans, "transactionAmounts/transactionShares/value")
        price_str  = find_text(trans, "transactionAmounts/transactionPricePerShare/value")
        owned_str  = find_text(trans, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")
        direct     = find_text(trans, "ownershipNature/directOrIndirectOwnership/value")

        try:
            shares = float(shares_str.replace(",","")) if shares_str else 0.0
            price  = float(price_str.replace(",",""))  if price_str  else 0.0
            owned  = float(owned_str.replace(",",""))  if owned_str  else 0.0
        except ValueError:
            continue

        if shares <= 0 or price <= 0:
            continue

        total_value = round(shares * price, 2)

        # Net worth proxy
        equity_before   = max(0, owned - shares) * price
        net_worth_proxy = equity_before * 3  # industry standard multiplier
        purchase_pct_nw = (total_value / net_worth_proxy) if net_worth_proxy > 0 else 0.0

        txn = InsiderTransaction(
            ticker=ticker,
            cik=cik,
            company_name=company_name,
            insider_name=owner_name,
            insider_cik=owner_cik,
            officer_title=officer_title,
            role_category=role_category,
            role_weight=role_weight,
            transaction_date=trans_date,
            transaction_code=code,
            shares=shares,
            price_per_share=price,
            total_value=total_value,
            shares_owned_after=owned,
            direct_or_indirect=direct or "D",
            equity_value_before=equity_before,
            net_worth_proxy=net_worth_proxy,
            purchase_pct_net_worth=round(purchase_pct_nw, 4),
            accession=accession,
            filing_date=filing_date,
            filing_url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-','')}/",
        )
        transactions.append(txn)

    return transactions


def fetch_form4_text(cik: str, accession: str) -> str:
    """Fetch Form 4 XML from EDGAR."""
    acc_clean = accession.replace("-", "")
    # EDGAR index to find the actual XML file
    index_url = (
        f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
        f"{acc_clean}/{accession}-index.htm"
    )
    try:
        resp = requests.get(index_url, headers=HEADERS, timeout=10)
        # Find the XML document link
        xml_match = re.search(r'href="([^"]+\.xml)"', resp.text, re.IGNORECASE)
        if xml_match:
            xml_url = f"https://www.sec.gov{xml_match.group(1)}"
            xml_resp = requests.get(xml_url, headers=HEADERS, timeout=10)
            xml_resp.raise_for_status()
            return xml_resp.text
    except Exception:
        pass

    # Fallback: try direct XML naming convention
    try:
        direct_url = (
            f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{acc_clean}/{acc_clean}.xml"
        )
        resp = requests.get(direct_url, headers=HEADERS, timeout=10)
        if resp.status_code == 200:
            return resp.text
    except Exception:
        pass

    return ""


# ── Main scraper ──────────────────────────────────────────────────────────────
def scrape_form4_for_company(
    cik: str,
    ticker: str,
    company_name: str,
    lookback_days: int = 365,
    catalyst_date: str = "",
) -> list[InsiderTransaction]:
    """
    Fetch all Form 4 purchase transactions for one company.
    Enriches with days_before_catalyst for timing signal.
    """
    cutoff = (date.today() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")

    # Fetch submission index
    url = f"{EDGAR_BASE}/submissions/CIK{cik.zfill(10)}.json"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        log.debug(f"CIK {cik}: submissions error: {e}")
        return []

    recent  = data.get("filings", {}).get("recent", {})
    forms   = recent.get("form",             [])
    dates   = recent.get("filingDate",       [])
    accnos  = recent.get("accessionNumber",  [])

    all_transactions = []

    for form, dt, acc in zip(forms, dates, accnos):
        if form != "4":
            continue
        if dt < cutoff:
            break

        xml_text = fetch_form4_text(cik, acc)
        if not xml_text:
            continue

        txns = parse_form4_xml(xml_text, ticker, cik, company_name, dt, acc)

        # Enrich with catalyst timing
        if catalyst_date and txns:
            try:
                cat_dt = datetime.strptime(catalyst_date[:10], "%Y-%m-%d").date()
                for txn in txns:
                    try:
                        txn_dt = datetime.strptime(txn.transaction_date[:10], "%Y-%m-%d").date()
                        txn.days_before_catalyst = (cat_dt - txn_dt).days
                    except ValueError:
                        pass
            except ValueError:
                pass

        all_transactions.extend(txns)
        time.sleep(0.2)

    return all_transactions


def scrape_all_companies(
    universe_df: pd.DataFrame,
    lookback_days: int = 365,
    max_companies: int = None,
) -> pd.DataFrame:
    """
    Scrape Form 4 purchases across all companies in universe.
    Returns flat DataFrame of InsiderTransaction records.
    """
    df = universe_df[universe_df["cik"].notna() & universe_df["ticker"].notna()].drop_duplicates("ticker")
    if max_companies:
        df = df.head(max_companies)

    all_txns = []
    for i, row in df.iterrows():
        cik     = str(row["cik"]).zfill(10)
        ticker  = str(row["ticker"])
        name    = str(row.get("sponsor", ticker))
        cat_dt  = str(row.get("primary_completion_date", "") or
                      row.get("catalyst_date", ""))

        txns = scrape_form4_for_company(cik, ticker, name, lookback_days, cat_dt)
        all_txns.extend(txns)

        if (i + 1) % 20 == 0:
            log.info(f"  Progress: {i+1}/{len(df)} | {len(all_txns)} transactions found")
        time.sleep(0.25)

    if not all_txns:
        return pd.DataFrame()

    result_df = pd.DataFrame([asdict(t) for t in all_txns])

    # Add shares outstanding percentage
    if "shares" in result_df.columns:
        shares_map = dict(zip(universe_df["ticker"],
                              universe_df.get("shares_m", pd.Series())))
        result_df["pct_of_shares_outstanding"] = result_df.apply(
            lambda r: r["shares"] / (shares_map.get(r["ticker"], 0) * 1e6)
            if shares_map.get(r["ticker"], 0) > 0 else 0.0,
            axis=1,
        )

    DATA_DIR.mkdir(exist_ok=True)
    result_df.to_csv(INSIDER_TRANSACTIONS_FILE, index=False)
    log.info(f"Saved {len(result_df)} insider purchase transactions")
    return result_df
