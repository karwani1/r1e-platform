"""
R¹E Scanner — Module 13a: PubMed Literature Fetcher
Searches PubMed for clinical trial publications related to every
name in the R¹E universe using free NCBI E-utilities API.

No API key required. Rate limit: 3 requests/second (we use 0.5/sec).

Two search strategies per ticker:
  1. NCT ID search — finds papers that directly cite the trial
  2. Drug name + disease search — finds efficacy data papers

For each paper found, we fetch the full abstract and pass it
to the CI extractor for statistical signal extraction.

Output: data/pubmed_papers.csv
"""

import logging
import time
import re
import json
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import requests

log = logging.getLogger("r1e.literature.fetcher")

DATA_DIR  = Path("data")
NCBI_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
HEADERS   = {"User-Agent": "R1E Research Scanner research@r1efund.com"}

# Rate limit: NCBI allows 3/sec without key, we use 2/sec to be safe
REQUEST_DELAY = 0.5

# High-impact journals — publications here carry more signal weight
HIGH_IMPACT_JOURNALS = {
    "new england journal of medicine", "nejm",
    "the lancet", "lancet oncology", "lancet haematology",
    "journal of clinical oncology", "jco",
    "nature medicine", "nature",
    "journal of the american medical association", "jama",
    "annals of internal medicine",
    "blood", "journal of hepatology",
    "clinical infectious diseases",
}


# ── Paper record ──────────────────────────────────────────────────────────────
@dataclass
class PubMedPaper:
    pmid:             str
    ticker:           str
    nct_id:           str   = ""
    drug_name:        str   = ""
    search_query:     str   = ""

    # Paper metadata
    title:            str   = ""
    abstract:         str   = ""
    authors:          str   = ""
    journal:          str   = ""
    pub_date:         str   = ""
    pub_year:         int   = 0
    is_high_impact:   bool  = False

    # Study type (extracted from title/abstract)
    study_type:       str   = ""   # PHASE1 / PHASE2 / PHASE3 / META / REVIEW / OTHER
    is_clinical_trial: bool = False
    is_rct:           bool  = False

    # Recency
    days_since_pub:   int   = 0
    is_recent:        bool  = False   # published within 180 days

    scan_date: str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


# ── NCBI API calls ────────────────────────────────────────────────────────────
def _ncbi_get(endpoint: str, params: dict) -> Optional[dict]:
    """Make a rate-limited NCBI API call."""
    url = f"{NCBI_BASE}/{endpoint}"
    params["retmode"] = "json"
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        time.sleep(REQUEST_DELAY)
        return resp.json()
    except Exception as e:
        log.debug(f"NCBI API error ({endpoint}): {e}")
        time.sleep(REQUEST_DELAY)
        return None


def search_pubmed(query: str, max_results: int = 10) -> list[str]:
    """
    Search PubMed and return list of PMIDs.
    """
    data = _ncbi_get("esearch.fcgi", {
        "db":     "pubmed",
        "term":   query,
        "retmax": max_results,
        "sort":   "pub+date",
    })
    if not data:
        return []
    return data.get("esearchresult", {}).get("idlist", [])


def fetch_abstracts(pmids: list[str]) -> list[dict]:
    """
    Fetch full records for a list of PMIDs.
    Returns list of raw paper dicts.
    """
    if not pmids:
        return []

    # Fetch in batches of 20
    results = []
    for i in range(0, len(pmids), 20):
        batch = pmids[i:i+20]
        data  = _ncbi_get("efetch.fcgi", {
            "db":      "pubmed",
            "id":      ",".join(batch),
            "rettype": "abstract",
            "retmode": "xml",
        })
        if data:
            results.extend(_parse_xml_abstracts(str(data)))
        time.sleep(REQUEST_DELAY)

    return results


def fetch_abstracts_json(pmids: list[str]) -> list[dict]:
    """
    Fetch paper summaries via esummary (JSON, faster than efetch).
    """
    if not pmids:
        return []

    data = _ncbi_get("esummary.fcgi", {
        "db":  "pubmed",
        "id":  ",".join(pmids),
    })
    if not data:
        return []

    result_map = data.get("result", {})
    papers = []
    for pmid in pmids:
        paper = result_map.get(pmid, {})
        if not paper or paper.get("error"):
            continue
        papers.append({
            "pmid":     pmid,
            "title":    paper.get("title", ""),
            "source":   paper.get("source", ""),   # journal
            "pubdate":  paper.get("pubdate", ""),
            "authors":  ", ".join(
                a.get("name", "") for a in paper.get("authors", [])[:5]
            ),
            "abstract": "",   # esummary doesn't include abstract
        })
    return papers


def fetch_full_abstract(pmid: str) -> str:
    """
    Fetch full abstract text for a single PMID via efetch.
    Returns abstract text or empty string.
    """
    try:
        url  = f"{NCBI_BASE}/efetch.fcgi"
        params = {"db": "pubmed", "id": pmid, "rettype": "abstract", "retmode": "text"}
        resp = requests.get(url, params=params, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        time.sleep(REQUEST_DELAY)
        return resp.text.strip()
    except Exception as e:
        log.debug(f"Abstract fetch failed for {pmid}: {e}")
        return ""


def _parse_xml_abstracts(xml_text: str) -> list[dict]:
    """Simple XML parser for PubMed abstract text."""
    import re
    papers = []
    for article in re.findall(r"<PubmedArticle>(.*?)</PubmedArticle>", xml_text, re.DOTALL):
        def extract(tag):
            m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", article, re.DOTALL)
            return m.group(1).strip() if m else ""

        abstract_parts = re.findall(r"<AbstractText[^>]*>(.*?)</AbstractText>", article, re.DOTALL)
        abstract = " ".join(abstract_parts)
        abstract = re.sub(r"<[^>]+>", " ", abstract).strip()

        pmid = extract("PMID")
        if pmid:
            papers.append({
                "pmid":     pmid,
                "title":    re.sub(r"<[^>]+>", "", extract("ArticleTitle")),
                "source":   extract("Title"),
                "pubdate":  extract("PubDate"),
                "authors":  "",
                "abstract": abstract,
            })
    return papers


# ── Study type classifier ─────────────────────────────────────────────────────
def classify_study_type(title: str, abstract: str) -> tuple[str, bool, bool]:
    """
    Classify study type from title and abstract.
    Returns (study_type, is_clinical_trial, is_rct).
    """
    combined = (title + " " + abstract[:500]).lower()

    is_rct = any(x in combined for x in [
        "randomized", "randomised", "double-blind", "placebo-controlled",
        "phase 3", "phase iii", "phase 2", "phase ii",
    ])
    is_ct = is_rct or any(x in combined for x in [
        "clinical trial", "nct", "cohort", "open-label", "dose-escalation",
    ])

    if any(x in combined for x in ["phase 3", "phase iii"]):
        return "PHASE3", is_ct, is_rct
    if any(x in combined for x in ["phase 2", "phase ii"]):
        return "PHASE2", is_ct, is_rct
    if any(x in combined for x in ["phase 1", "phase i"]):
        return "PHASE1", is_ct, is_rct
    if any(x in combined for x in ["meta-analysis", "systematic review"]):
        return "META", False, False
    if any(x in combined for x in ["review"]):
        return "REVIEW", False, False
    return "OTHER", is_ct, is_rct


# ── Main fetcher ──────────────────────────────────────────────────────────────
def fetch_papers_for_ticker(
    ticker:     str,
    nct_id:     str   = "",
    drug_names: str   = "",
    conditions: str   = "",
    max_papers: int   = 15,
) -> list[PubMedPaper]:
    """
    Fetch all relevant PubMed papers for one ticker.
    Uses two search strategies and deduplicates.
    """
    all_pmids = set()
    queries   = []

    # Strategy 1: NCT ID search (most precise)
    if nct_id and nct_id.startswith("NCT"):
        queries.append((nct_id, nct_id))

    # Strategy 2: Drug name + condition
    if drug_names:
        drugs = [d.strip() for d in drug_names.split(";")[:2]]
        for drug in drugs:
            if len(drug) > 3:
                q = f'"{drug}"[Title/Abstract]'
                if conditions:
                    cond = conditions.split(",")[0].strip()
                    q += f' AND "{cond}"[Title/Abstract]'
                q += " AND clinical trial[Publication Type]"
                queries.append((drug, q))

    # Execute searches
    for label, query in queries:
        pmids = search_pubmed(query, max_results=max_papers)
        log.debug(f"  {ticker} [{label}]: {len(pmids)} papers found")
        all_pmids.update(pmids)

    if not all_pmids:
        return []

    # Fetch summaries
    raw_papers = fetch_abstracts_json(list(all_pmids)[:max_papers])

    papers = []
    today  = date.today()

    for raw in raw_papers:
        pmid    = raw.get("pmid", "")
        title   = raw.get("title", "")
        journal = raw.get("source", "").lower()
        pubdate = raw.get("pubdate", "")

        # Parse year
        year_match = re.search(r"(\d{4})", pubdate)
        pub_year   = int(year_match.group(1)) if year_match else 0

        # Days since publication
        try:
            pub_dt      = date(pub_year, 1, 1) if pub_year else today
            days_since  = (today - pub_dt).days
        except Exception:
            days_since = 365

        # Fetch full abstract for recent/relevant papers
        abstract = raw.get("abstract", "")
        if not abstract and days_since < 730:
            abstract = fetch_full_abstract(pmid)

        # Classify
        study_type, is_ct, is_rct = classify_study_type(title, abstract)

        paper = PubMedPaper(
            pmid=pmid,
            ticker=ticker,
            nct_id=nct_id,
            drug_name=drug_names.split(";")[0].strip() if drug_names else "",
            search_query=queries[0][0] if queries else "",
            title=title,
            abstract=abstract[:2000],
            authors=raw.get("authors", ""),
            journal=raw.get("source", ""),
            pub_date=pubdate,
            pub_year=pub_year,
            is_high_impact=journal in HIGH_IMPACT_JOURNALS,
            study_type=study_type,
            is_clinical_trial=is_ct,
            is_rct=is_rct,
            days_since_pub=days_since,
            is_recent=(days_since <= 180),
        )
        papers.append(paper)
        log.debug(f"  {ticker} PMID {pmid}: {study_type} in {raw.get('source','?')} ({pub_year})")

    return papers


def fetch_all_papers(
    universe_df,
    max_tickers:  int = None,
    only_recent:  bool = False,
) -> list[PubMedPaper]:
    """
    Fetch PubMed papers for all tickers in universe.
    """
    import pandas as pd

    df = universe_df.copy()
    if "ticker" not in df.columns:
        return []
    df = df[df["ticker"].notna()].drop_duplicates("ticker")
    if max_tickers:
        df = df.head(max_tickers)

    all_papers = []
    log.info(f"Fetching PubMed papers for {len(df)} tickers...")

    for i, row in df.iterrows():
        ticker     = str(row.get("ticker", ""))
        nct_id     = str(row.get("nct_id", "") or "")
        drug_names = str(row.get("drug_names", "") or "")
        conditions = str(row.get("conditions", "") or "")

        papers = fetch_papers_for_ticker(
            ticker, nct_id, drug_names, conditions
        )
        all_papers.extend(papers)

        if (i + 1) % 10 == 0:
            log.info(f"  Progress: {i+1}/{len(df)} | {len(all_papers)} papers found")
        time.sleep(REQUEST_DELAY)

    log.info(f"PubMed fetch complete: {len(all_papers)} papers across {len(df)} tickers")
    return all_papers
