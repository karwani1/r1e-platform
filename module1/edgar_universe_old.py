"""
R1E Scanner — Module 1b: SEC EDGAR Universe Builder
Pulls small/micro-cap biopharma companies via EDGAR, flags recent 8-K
catalyst filings (trial results, PDUFA dates, M&A), and enriches
the ClinicalTrials universe with ticker/CIK/financial context.

SIC codes covered:
  2836 — Pharmaceutical preparations
  2835 — In vitro & in vivo diagnostic substances
  2830 — Drugs (broad)
  8731 — Commercial physical & biological research
"""

import requests
import pandas as pd
import json
import time
import logging
import re
from pathlib import Path
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

log = logging.getLogger("r1e.edgar")

# ── Config ────────────────────────────────────────────────────────────────────
EDGAR_BASE     = "https://data.sec.gov"
EDGAR_SEARCH   = "https://efts.sec.gov/LATEST/search-index"
HEADERS        = {
    "User-Agent": "R1E Research Scanner research@r1efund.com",
    "Accept-Encoding": "gzip, deflate",
}

BIOPHARMA_SICS = ["2836", "2835", "2830", "8731"]

# 8-K items most relevant to binary catalyst events
CATALYST_8K_ITEMS = [
    "Item 8.01",   # Other events (trial results often filed here)
    "Item 1.01",   # Entry into material agreement (licensing, M&A)
    "Item 8.01",   # Other events
    "Item 1.02",   # Termination of material agreement
]

# Keywords that flag a catalyst 8-K
CATALYST_KEYWORDS = [
    "phase 3", "phase iii", "phase 2", "phase ii",
    "clinical trial", "topline", "top-line", "primary endpoint",
    "efficacy", "safety", "FDA approval", "PDUFA", "NDA", "BLA",
    "complete response letter", "CRL",
    "acquisition", "merger", "definitive agreement",
    "license agreement", "collaboration agreement",
]

# Market cap filter — we want sub-$2B (small/micro cap where mispricing lives)
MAX_MARKET_CAP_M = 2_000  # $2B in millions

# ── Company universe from EDGAR ───────────────────────────────────────────────
def fetch_company_tickers() -> dict:
    """
    Download SEC's master company_tickers_exchange.json — maps CIK to ticker + name.
    Returns dict keyed by CIK string.
    """
    url = f"{EDGAR_BASE}/files/company_tickers_exchange.json"
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    # Format: {0: {cik_str, ticker, title}, 1: ...}
    raw = resp.json()
    # Re-key by CIK string (zero-padded to 10 digits)
    by_cik = {}
    for entry in raw.values():
        cik = str(entry["cik_str"]).zfill(10)
        by_cik[cik] = {
            "cik":    cik,
            "ticker": entry["ticker"],
            "name":   entry["title"],
        }
    return by_cik


def fetch_biopharma_ciks() -> list[dict]:
    """
    Query EDGAR company search for all companies in biopharma SIC codes.
    Returns list of {cik, ticker, name, sic}.
    """
    companies = []
    for sic in BIOPHARMA_SICS:
        log.info(f"Fetching EDGAR companies for SIC {sic}")
        start = 0
        while True:
            url = (
                f"https://www.sec.gov/cgi-bin/browse-edgar"
                f"?action=getcompany&SIC={sic}&type=8-K"
                f"&dateb=&owner=include&count=100&start={start}&output=atom"
            )
            try:
                resp = requests.get(url, headers=HEADERS, timeout=20)
                resp.raise_for_status()
                # Parse atom XML for company entries
                entries = _parse_atom_companies(resp.text, sic)
                if not entries:
                    break
                companies.extend(entries)
                if len(entries) < 100:
                    break
                start += 100
                time.sleep(0.2)
            except Exception as e:
                log.warning(f"SIC {sic} start={start}: {e}")
                break

    # Deduplicate by CIK
    seen = set()
    unique = []
    for c in companies:
        if c["cik"] not in seen:
            unique.append(c)
            seen.add(c["cik"])
    log.info(f"Total biopharma companies from EDGAR: {len(unique)}")
    return unique


def _parse_atom_companies(xml_text: str, sic: str) -> list[dict]:
    """Extract company entries from EDGAR atom feed."""
    entries = []
    # Quick regex parse — avoids lxml dependency for simple atom feeds
    company_blocks = re.findall(
        r"<company-info>(.*?)</company-info>", xml_text, re.DOTALL
    )
    for block in company_blocks:
        cik_match    = re.search(r"<cik>(\d+)</cik>", block)
        name_match   = re.search(r"<conformed-name>(.*?)</conformed-name>", block)
        ticker_match = re.search(r"<assigned-sic-desc>(.*?)</assigned-sic-desc>", block)
        if cik_match and name_match:
            entries.append({
                "cik":    str(cik_match.group(1)).zfill(10),
                "name":   name_match.group(1).strip(),
                "ticker": "",  # will be enriched from company_tickers_exchange.json
                "sic":    sic,
            })
    return entries


# ── Recent filings per company ────────────────────────────────────────────────
def fetch_recent_filings(cik: str, form_type: str = "8-K", count: int = 20) -> list[dict]:
    """
    Fetch recent filings for a CIK from EDGAR submissions API.
    Returns list of {form, date, accession, description}.
    """
    url = f"{EDGAR_BASE}/submissions/CIK{cik}.json"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        log.debug(f"CIK {cik} submissions error: {e}")
        return []

    recent = data.get("filings", {}).get("recent", {})
    forms   = recent.get("form", [])
    dates   = recent.get("filingDate", [])
    accnos  = recent.get("accessionNumber", [])
    descs   = recent.get("primaryDocument", [])

    results = []
    for form, date, accno, desc in zip(forms, dates, accnos, descs):
        if form == form_type:
            results.append({
                "cik":       cik,
                "form":      form,
                "date":      date,
                "accession": accno.replace("-", ""),
                "doc":       desc,
            })
        if len(results) >= count:
            break
    return results


def fetch_filing_text_snippet(cik: str, accession: str, doc: str, max_chars: int = 3000) -> str:
    """
    Fetch the first max_chars of an 8-K filing document for keyword scanning.
    """
    # EDGAR viewer URL
    url = (
        f"https://www.sec.gov/Archives/edgar/data/"
        f"{int(cik)}/{accession}/{doc}"
    )
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        # Strip HTML tags for quick keyword scan
        text = re.sub(r"<[^>]+>", " ", resp.text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:max_chars]
    except Exception:
        return ""


def is_catalyst_filing(text: str) -> bool:
    """Return True if the 8-K text contains catalyst keywords."""
    text_lower = text.lower()
    return any(kw.lower() in text_lower for kw in CATALYST_KEYWORDS)


# ── Company financial context from EDGAR facts API ───────────────────────────
def fetch_cash_and_shares(cik: str) -> dict:
    """
    Pull cash, shares outstanding, and market cap proxy from EDGAR company facts.
    Returns dict with keys: cash_m, shares_m, last_reported.
    """
    url = f"{EDGAR_BASE}/api/xbrl/companyfacts/CIK{cik}.json"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        facts = resp.json().get("facts", {})
    except Exception:
        return {}

    us_gaap = facts.get("us-gaap", {})

    # Cash and equivalents
    cash_val = _latest_fact_value(us_gaap, [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsAndShortTermInvestments",
        "Cash",
    ])

    # Shares outstanding
    dei = facts.get("dei", {})
    shares_val = _latest_fact_value(dei, [
        "EntityCommonStockSharesOutstanding",
    ])

    result = {}
    if cash_val is not None:
        result["cash_m"] = round(cash_val / 1_000_000, 1)
    if shares_val is not None:
        result["shares_m"] = round(shares_val / 1_000_000, 1)

    return result


def _latest_fact_value(gaap_section: dict, concept_names: list) -> float | None:
    """Return the most recent value for any of the given XBRL concept names."""
    for name in concept_names:
        concept = gaap_section.get(name, {})
        units = concept.get("units", {})
        # Try USD or shares
        for unit_key in ("USD", "shares"):
            entries = units.get(unit_key, [])
            # Filter out segment/quarterly variants, keep annual/instant
            annuals = [
                e for e in entries
                if e.get("form") in ("10-K", "10-Q", "20-F")
                and e.get("val") is not None
            ]
            if annuals:
                latest = max(annuals, key=lambda e: e.get("end", ""))
                return float(latest["val"])
    return None


# ── Full pipeline ─────────────────────────────────────────────────────────────
def build_edgar_universe(
    ct_df: pd.DataFrame = None,
    scan_recent_8k: bool = True,
    max_workers: int = 8,
) -> pd.DataFrame:
    """
    Build the SEC EDGAR biopharma universe.

    If ct_df is provided (from Module 1a), match sponsors to tickers and
    enrich with financial context. Also scans recent 8-Ks for catalyst events.

    Returns DataFrame with columns:
      cik, ticker, name, sic, cash_m, shares_m,
      recent_catalyst_8k (bool), catalyst_8k_date, catalyst_8k_summary
    """
    # Step 1: Get all biopharma companies from EDGAR
    companies = fetch_biopharma_ciks()
    ticker_map = fetch_company_tickers()

    # Enrich with tickers
    for c in companies:
        if c["cik"] in ticker_map:
            c["ticker"] = ticker_map[c["cik"]]["ticker"]

    df = pd.DataFrame(companies)
    df = df[df["ticker"] != ""].copy()  # keep listed companies only
    log.info(f"Listed biopharma companies: {len(df)}")

    # Step 2: Fetch financial context (cash, shares) in parallel
    if scan_recent_8k or ct_df is not None:
        log.info("Fetching financial context and recent 8-Ks...")
        results = {}

        def enrich_company(row):
            cik = row["cik"]
            fin = fetch_cash_and_shares(cik)
            catalyst_info = {
                "recent_catalyst_8k": False,
                "catalyst_8k_date": None,
                "catalyst_8k_summary": "",
            }
            if scan_recent_8k:
                filings = fetch_recent_filings(cik, "8-K", count=10)
                # Only scan filings from last 18 months
                cutoff = (datetime.today() - timedelta(days=540)).strftime("%Y-%m-%d")
                for f in filings:
                    if f["date"] < cutoff:
                        continue
                    snippet = fetch_filing_text_snippet(cik, f["accession"], f["doc"])
                    if is_catalyst_filing(snippet):
                        catalyst_info["recent_catalyst_8k"] = True
                        catalyst_info["catalyst_8k_date"] = f["date"]
                        catalyst_info["catalyst_8k_summary"] = snippet[:200]
                        break
            return cik, {**fin, **catalyst_info}

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = {
                pool.submit(enrich_company, row): row["cik"]
                for _, row in df.iterrows()
            }
            for i, future in enumerate(as_completed(futures)):
                try:
                    cik, data = future.result()
                    results[cik] = data
                except Exception as e:
                    log.debug(f"Enrichment error: {e}")
                if i % 50 == 0:
                    log.info(f"  Enriched {i}/{len(futures)} companies")

        for col in ["cash_m", "shares_m", "recent_catalyst_8k", "catalyst_8k_date", "catalyst_8k_summary"]:
            df[col] = df["cik"].map(lambda c: results.get(c, {}).get(col))

    # Step 3: If ClinicalTrials universe provided, join on sponsor name
    if ct_df is not None and not ct_df.empty:
        log.info("Joining ClinicalTrials universe with EDGAR companies...")
        df = _fuzzy_join_sponsors(ct_df, df)

    # Step 4: Flag small/micro cap (cash < $500M as a proxy — refined in Module 2 with price)
    if "cash_m" in df.columns:
        df["small_cap_flag"] = df["cash_m"].apply(
            lambda x: True if (x is not None and x < 500) else None
        )

    df = df.sort_values("ticker").reset_index(drop=True)
    return df


def _fuzzy_join_sponsors(ct_df: pd.DataFrame, edgar_df: pd.DataFrame) -> pd.DataFrame:
    """
    Join ClinicalTrials sponsors to EDGAR company names.
    Uses simple normalised string matching — good enough for sponsor lookup.
    """
    def normalise(s: str) -> str:
        s = s.lower()
        for remove in [", inc.", " inc.", " inc", ", llc", " llc",
                       ", ltd.", " ltd.", ", corp.", " corp.",
                       " biosciences", " therapeutics", " pharmaceuticals",
                       " pharma", " biopharma", " oncology"]:
            s = s.replace(remove, "")
        return s.strip()

    edgar_df["name_norm"] = edgar_df["name"].apply(normalise)
    ct_df["sponsor_norm"]  = ct_df["sponsor"].apply(normalise)

    name_to_ticker = dict(zip(edgar_df["name_norm"], edgar_df["ticker"]))
    name_to_cik    = dict(zip(edgar_df["name_norm"], edgar_df["cik"]))

    ct_df["ticker"] = ct_df["sponsor_norm"].map(name_to_ticker)
    ct_df["cik"]    = ct_df["sponsor_norm"].map(name_to_cik)

    matched = ct_df["ticker"].notna().sum()
    log.info(f"Sponsor → ticker match: {matched}/{len(ct_df)} trials")
    return ct_df


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    out_path = Path(__file__).parent.parent / "data" / "edgar_universe.csv"

    # Load ClinicalTrials universe if it exists
    ct_path = Path(__file__).parent.parent / "data" / "ct_universe.csv"
    ct_df = pd.read_csv(ct_path) if ct_path.exists() else None

    df = build_edgar_universe(ct_df=ct_df, scan_recent_8k=True)
    if not df.empty:
        df.to_csv(out_path, index=False)
        print(f"\n✓ Saved {len(df)} companies → {out_path}")
        print(df[["ticker","name","sic","cash_m","recent_catalyst_8k"]].head(20).to_string())
