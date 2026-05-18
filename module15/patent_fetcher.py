"""
R¹E Scanner — Module 15a: Patent Intelligence Fetcher
Queries Lens.org for biopharma patents to detect IP overlap
between large pharma acquirers and small biotech targets.

The core insight: M&A in biopharma almost always involves IP.
When a large pharma company files patents covering the same
mechanism of action as a small biotech's lead asset, that is
a strategic enclosure signal — they are either planning to
acquire or preparing to compete. The pattern discriminates
between the two when combined with the collaboration data
from Module 9.

Two search strategies:
  1. Acquirer search — what has Gilead/Novartis/Lilly been
     filing in the last 36 months by TA?
  2. Citation search — does any acquirer patent cite
     the target company's patents?

Lens.org API:
  Base: https://api.lens.org/patent/search
  Auth: Bearer token (free registration at lens.org/user/signup)
  Rate: 10 req/min on free tier

Output: data/patent_landscape.csv
"""

import json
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

log = logging.getLogger("r1e.patents.fetcher")

DATA_DIR    = Path("data")
PATENTS_FILE = DATA_DIR / "patent_landscape.csv"
HEADERS     = {"User-Agent": "R1E Research Scanner research@r1efund.com"}
LENS_API    = "https://api.lens.org/patent/search"

# Rate limit: 10 requests/minute
REQUEST_DELAY = 6.5   # 60/10 + buffer

# Large pharma applicant name variants for Lens.org search
ACQUIRER_NAMES = {
    "Gilead Sciences": [
        "Gilead Sciences", "Gilead Sciences Inc", "GILEAD SCIENCES"
    ],
    "AstraZeneca": [
        "AstraZeneca", "AstraZeneca AB", "AstraZeneca PLC", "ASTRAZENECA"
    ],
    "Pfizer": [
        "Pfizer", "Pfizer Inc", "PFIZER INC", "Pfizer Ireland"
    ],
    "Merck": [
        "Merck Sharp", "Merck & Co", "MSD", "MERCK SHARP AND DOHME"
    ],
    "Eli Lilly": [
        "Eli Lilly", "Lilly", "ELI LILLY AND COMPANY"
    ],
    "Novartis": [
        "Novartis", "Novartis AG", "NOVARTIS AG"
    ],
    "Bristol-Myers Squibb": [
        "Bristol-Myers Squibb", "BMS", "BRISTOL-MYERS SQUIBB COMPANY"
    ],
    "AbbVie": [
        "AbbVie", "ABBVIE INC", "AbbVie Inc"
    ],
    "Roche": [
        "Roche", "F. Hoffmann-La Roche", "HOFFMANN-LA ROCHE",
        "Genentech", "GENENTECH INC"
    ],
    "Amgen": [
        "Amgen", "AMGEN INC", "Amgen Inc"
    ],
}

# TA → CPC code mapping
TA_CPC_MAP = {
    "oncology":      ["A61P35", "A61K31/7088", "A61K39/395"],
    "antiviral":     ["A61P31", "A61K31/427", "A61K31/7042"],
    "autoimmune":    ["A61P37", "A61K39/395", "A61P29"],
    "rare disease":  ["A61P43", "A61K48", "C12N15"],
    "gene therapy":  ["A61K48", "C12N15/86", "A61K35/76"],
    "cell therapy":  ["A61K35/17", "C12N5/0783", "A61K39/395"],
    "neurology":     ["A61P25", "A61K31/4402"],
    "cardiovascular":["A61P9", "A61K31/366"],
    "immunology":    ["A61P37", "C07K16", "A61K39/395"],
}


# ── Patent record ─────────────────────────────────────────────────────────────
@dataclass
class PatentRecord:
    lens_id:          str
    title:            str
    abstract:         str   = ""
    applicant:        str   = ""   # filing company
    inventors:        str   = ""
    filing_date:      str   = ""
    publication_date: str   = ""
    legal_status:     str   = ""   # LIVE / DEAD / PENDING
    jurisdiction:     str   = ""   # US / EP / WO etc
    cpc_codes:        str   = ""

    # Signal context
    target_ticker:    str   = ""   # which target company this is relevant to
    acquirer_name:    str   = ""   # which large pharma filed this
    signal_type:      str   = ""   # MECHANISM_OVERLAP / CITATION / CONTINUATION / INVENTOR
    mechanism_overlap: bool = False
    cites_target:     bool  = False
    is_continuation:  bool  = False

    # Dates
    days_since_filing: int  = 0
    is_recent:        bool  = False   # filed in last 24 months

    scan_date: str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


# ── Lens.org API ──────────────────────────────────────────────────────────────
def _lens_search(
    query:      dict,
    token:      str,
    max_results: int = 50,
) -> list[dict]:
    """
    Execute a Lens.org patent search.
    query: Elasticsearch-style query dict
    token: Lens.org API bearer token
    """
    if not token:
        log.debug("No Lens.org token — skipping API search")
        return []

    headers = {
        **HEADERS,
        "Authorization": f"Bearer {token}",
        "Content-Type":  "application/json",
    }

    body = {
        "query":   query,
        "size":    min(max_results, 100),
        "sort":    [{"filing_date": "desc"}],
        "include": [
            "lens_id", "title", "abstract",
            "applicant", "inventor",
            "filing_date", "publication_date",
            "legal_status", "jurisdiction",
            "classifications.cpc.symbol",
        ],
    }

    try:
        resp = requests.post(
            LENS_API,
            headers=headers,
            data=json.dumps(body),
            timeout=20,
        )
        resp.raise_for_status()
        data = resp.json()
        time.sleep(REQUEST_DELAY)
        return data.get("data", [])
    except Exception as e:
        log.debug(f"Lens.org search error: {e}")
        time.sleep(REQUEST_DELAY)
        return []


def _parse_patent(raw: dict, acquirer: str, target_ticker: str) -> PatentRecord:
    """Parse a raw Lens.org patent dict into a PatentRecord."""
    today = date.today()

    # Filing date
    filing_str = raw.get("filing_date", "")
    days_since = 9999
    is_recent  = False
    if filing_str:
        try:
            filing_dt  = datetime.strptime(filing_str[:10], "%Y-%m-%d").date()
            days_since = (today - filing_dt).days
            is_recent  = days_since <= 730   # 2 years
        except ValueError:
            pass

    # Applicants
    applicants = raw.get("applicant", [])
    if isinstance(applicants, list):
        applicant_str = "; ".join(
            a.get("name", "") for a in applicants[:3]
            if isinstance(a, dict)
        )
    else:
        applicant_str = str(applicants)

    # Inventors
    inventors = raw.get("inventor", [])
    if isinstance(inventors, list):
        inventor_str = "; ".join(
            i.get("name", "") for i in inventors[:3]
            if isinstance(i, dict)
        )
    else:
        inventor_str = str(inventors)

    # CPC codes
    classifications = raw.get("classifications", {})
    cpc_list = classifications.get("cpc", [])
    if isinstance(cpc_list, list):
        cpc_str = "; ".join(c.get("symbol", "") for c in cpc_list[:5])
    else:
        cpc_str = ""

    return PatentRecord(
        lens_id          = raw.get("lens_id", ""),
        title            = raw.get("title", "")[:200],
        abstract         = raw.get("abstract", "")[:500],
        applicant        = applicant_str,
        inventors        = inventor_str,
        filing_date      = filing_str[:10] if filing_str else "",
        publication_date = raw.get("publication_date", "")[:10],
        legal_status     = raw.get("legal_status", ""),
        jurisdiction     = raw.get("jurisdiction", ""),
        cpc_codes        = cpc_str,
        target_ticker    = target_ticker,
        acquirer_name    = acquirer,
        days_since_filing = days_since,
        is_recent        = is_recent,
    )


# ── Search strategies ─────────────────────────────────────────────────────────
def search_acquirer_in_ta(
    acquirer:    str,
    ta:          str,
    token:       str,
    months_back: int = 36,
) -> list[dict]:
    """
    Search for patents filed by an acquirer in a therapeutic area.
    """
    # Get CPC codes for this TA
    cpc_codes = TA_CPC_MAP.get(ta.lower(), [])
    acquirer_variants = ACQUIRER_NAMES.get(acquirer, [acquirer])

    if not cpc_codes:
        return []

    # Build query: acquirer filed in this CPC + within date range
    cutoff_date = (date.today() - timedelta(days=months_back * 30)).strftime("%Y-%m-%d")

    query = {
        "bool": {
            "must": [
                {
                    "bool": {
                        "should": [
                            {"match": {"applicant.name": name}}
                            for name in acquirer_variants[:2]
                        ],
                        "minimum_should_match": 1,
                    }
                },
                {
                    "bool": {
                        "should": [
                            {"prefix": {"classifications.cpc.symbol": code}}
                            for code in cpc_codes[:3]
                        ],
                        "minimum_should_match": 1,
                    }
                },
                {"range": {"filing_date": {"gte": cutoff_date}}},
            ]
        }
    }

    return _lens_search(query, token, max_results=30)


def search_citation_overlap(
    acquirer:     str,
    target_terms: list[str],
    token:        str,
) -> list[dict]:
    """
    Search for acquirer patents that cite or mention target company's drug/mechanism.
    Uses text search on title and abstract.
    """
    acquirer_variants = ACQUIRER_NAMES.get(acquirer, [acquirer])

    query = {
        "bool": {
            "must": [
                {
                    "bool": {
                        "should": [
                            {"match": {"applicant.name": name}}
                            for name in acquirer_variants[:2]
                        ],
                        "minimum_should_match": 1,
                    }
                },
                {
                    "bool": {
                        "should": [
                            {"match": {"title": term}}
                            for term in target_terms[:3]
                        ] + [
                            {"match": {"abstract": term}}
                            for term in target_terms[:3]
                        ],
                        "minimum_should_match": 1,
                    }
                },
            ]
        }
    }

    return _lens_search(query, token, max_results=20)


def search_target_patents(
    drug_names:   str,
    company_name: str,
    token:        str,
) -> list[dict]:
    """
    Search for patents filed by the target company on their lead drug.
    Used to check if acquirers are citing these patents.
    """
    terms = [d.strip() for d in drug_names.split(";")[:2] if d.strip()]
    if not terms and company_name:
        terms = [company_name.split()[0]]

    if not terms:
        return []

    query = {
        "bool": {
            "should": [
                {"match": {"applicant.name": company_name[:30]}},
                *[{"match": {"title": t}} for t in terms],
            ],
            "minimum_should_match": 1,
        }
    }

    return _lens_search(query, token, max_results=20)


# ── Mechanism overlap detector ─────────────────────────────────────────────────
MECHANISM_KEYWORDS = {
    "CAR-T":         ["chimeric antigen receptor", "car-t", "cart cell", "t cell therapy"],
    "PD-1/PD-L1":   ["pd-1", "pd-l1", "programmed death", "checkpoint inhibitor"],
    "BTK":           ["btk inhibitor", "bruton tyrosine kinase", "zanubrutinib", "ibrutinib"],
    "TYK2":          ["tyk2", "tyrosine kinase 2", "deucravacitinib"],
    "IL-17":         ["interleukin-17", "il-17", "secukinumab", "ixekizumab"],
    "GLP-1":         ["glucagon-like peptide", "glp-1", "semaglutide", "liraglutide"],
    "mRNA":          ["mrna", "messenger rna", "lipid nanoparticle", "lnp"],
    "gene therapy":  ["aav", "adeno-associated virus", "gene editing", "crispr"],
    "KRAS":          ["kras", "kirsten ras", "g12c", "ras pathway"],
    "anti-CD20":     ["cd20", "rituximab", "anti-cd20", "b cell"],
    "anti-VEGF":     ["vegf", "vascular endothelial", "anti-vegf", "bevacizumab"],
}


def detect_mechanism_overlap(
    patent_title:    str,
    patent_abstract: str,
    drug_names:      str,
    conditions:      str,
) -> tuple[bool, str]:
    """
    Detect if a patent covers the same mechanism as a target company's drug.
    Returns (has_overlap, mechanism_description).
    """
    combined = (patent_title + " " + patent_abstract).lower()
    drug_lower = drug_names.lower()
    cond_lower = conditions.lower()

    for mechanism, keywords in MECHANISM_KEYWORDS.items():
        # Does target drug involve this mechanism?
        drug_has_mech = any(kw in drug_lower or kw in cond_lower for kw in keywords)
        # Does patent cover this mechanism?
        patent_has_mech = any(kw in combined for kw in keywords)

        if drug_has_mech and patent_has_mech:
            return True, mechanism

    return False, ""


# ── Full patent fetch ─────────────────────────────────────────────────────────
def fetch_patents_for_pair(
    acquirer:     str,
    target_ticker: str,
    drug_names:   str,
    conditions:   str,
    token:        str,
    months_back:  int = 36,
) -> list[PatentRecord]:
    """
    Fetch and score all relevant patents for one acquirer-target pair.
    """
    records = []
    cond_lower = conditions.lower()

    # Determine TA from conditions
    ta = "oncology"   # default
    for ta_key in TA_CPC_MAP:
        if ta_key in cond_lower:
            ta = ta_key
            break

    # Strategy 1: acquirer filings in target's TA
    raw1 = search_acquirer_in_ta(acquirer, ta, token, months_back)
    for raw in raw1:
        record = _parse_patent(raw, acquirer, target_ticker)
        # Check mechanism overlap
        has_overlap, mechanism = detect_mechanism_overlap(
            record.title, record.abstract, drug_names, conditions
        )
        record.mechanism_overlap = has_overlap
        if has_overlap:
            record.signal_type = f"MECHANISM_OVERLAP:{mechanism}"
        else:
            record.signal_type = "TA_FILING"
        records.append(record)

    # Strategy 2: text search for drug/mechanism terms
    terms = [d.strip() for d in drug_names.split(";")[:2] if len(d.strip()) > 4]
    if terms:
        raw2 = search_citation_overlap(acquirer, terms, token)
        for raw in raw2:
            record = _parse_patent(raw, acquirer, target_ticker)
            record.cites_target = True
            record.signal_type  = "CITATION_OVERLAP"
            records.append(record)

    # Deduplicate
    seen = set()
    deduped = []
    for r in records:
        if r.lens_id not in seen:
            seen.add(r.lens_id)
            deduped.append(r)

    log.info(
        f"  {acquirer} → {target_ticker}: {len(deduped)} patents "
        f"({sum(1 for r in deduped if r.mechanism_overlap)} mechanism overlap)"
    )
    return deduped


def load_lens_token() -> str:
    """
    Load Lens.org API token from config file or environment.
    Token is free — register at https://www.lens.org/lens/user/subscriptions
    """
    import os

    # Check environment variable
    token = os.environ.get("LENS_API_TOKEN", "")
    if token:
        return token

    # Check config file
    config_path = Path("config/lens_token.txt")
    if config_path.exists():
        return config_path.read_text().strip()

    log.info(
        "No Lens.org token found. Patent search disabled. "
        "Get a free token at: https://www.lens.org/lens/user/subscriptions "
        "Then save it to config/lens_token.txt or set LENS_API_TOKEN env var."
    )
    return ""
