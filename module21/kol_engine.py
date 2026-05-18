"""
R¹E Scanner — Module 21a: KOL Intelligence Engine

Key Opinion Leader (KOL) identification and belief scoring
for biopharma investment diligence.

The insight: the 10–20 most published investigators in your
indication are not just scientists — they are the people who
write the FDA briefing document review criteria, chair the
AdComm panels, give the late-breaking trial presentations at
ASCO/ASH/EASL/AAN, and advise management on trial design.

When a KOL who ran the Phase 2 trial accepts an advisory board
role with the company → positive signal.
When that same KOL publishes a critical editorial questioning
the endpoint → negative signal.
When no major KOL has published on this mechanism in 5 years
→ the field has moved on.

Data sources (all free):
  1. PubMed E-utilities — paper search, author extraction,
     citation counts, affiliation parsing
  2. ClinicalTrials.gov — investigator names per trial,
     principal investigator identification
  3. SEC EDGAR 8-K — advisory board disclosures, consultant
     agreements (KOL compensation often disclosed)
  4. CrossRef API — citation network for influence scoring

Output: data/kol_scores.csv
"""

import logging
import math
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from pathlib import Path
from typing import Optional

import requests
import pandas as pd

log = logging.getLogger("r1e.kol")

DATA_DIR    = Path("data")
KOL_FILE    = DATA_DIR / "kol_scores.csv"
HEADERS     = {"User-Agent": "R1E Research Scanner research@r1efund.com"}
DELAY       = 0.34   # NCBI allows 3 req/sec

PUBMED_SEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
PUBMED_FETCH  = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
PUBMED_SUMMARY= "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
CT_API        = "https://clinicaltrials.gov/api/v2/studies"
CROSSREF_API  = "https://api.crossref.org/works"


# ── KOL record ────────────────────────────────────────────────────────────────
@dataclass
class KOL:
    """One key opinion leader."""
    name:              str
    last_name:         str   = ""
    first_name:        str   = ""
    affiliation:       str   = ""
    institution:       str   = ""
    country:           str   = ""

    # Publication metrics
    n_papers_in_ta:    int   = 0    # papers in therapeutic area
    n_phase23_papers:  int   = 0    # Phase 2/3 trial papers
    n_citations:       int   = 0    # estimated total citations in TA
    h_index_proxy:     float = 0.0  # proxy from citation distribution
    most_cited_paper:  str   = ""
    most_cited_pmid:   str   = ""
    years_active:      int   = 0    # years publishing in this TA
    last_pub_year:     int   = 0

    # Trial investigator roles
    n_trials_as_pi:    int   = 0    # principal investigator
    n_trials_as_inv:   int   = 0    # site investigator
    pi_trial_ids:      str   = ""   # NCT IDs as PI

    # Company relationships
    has_advisory_board: bool = False
    advisory_companies: str  = ""
    has_consulting_agreement: bool = False

    # Belief signal (from editorial/commentary analysis)
    sentiment_label:   str   = ""   # BULLISH / NEUTRAL / BEARISH / UNKNOWN
    sentiment_evidence: str  = ""   # the text that drove the sentiment

    # Overall KOL score
    influence_score:   float = 0.0  # 0–100
    kol_tier:          str   = ""   # TIER1 / TIER2 / TIER3
    signal_for_thesis: str   = ""   # POSITIVE / NEUTRAL / NEGATIVE / UNKNOWN


@dataclass
class KOLLandscape:
    """KOL landscape for one ticker's indication."""
    ticker:            str
    indication:        str   = ""
    drug_name:         str   = ""
    search_terms:      str   = ""
    n_kols_found:      int   = 0
    n_tier1:           int   = 0
    n_tier2:           int   = 0
    n_bullish:         int   = 0
    n_bearish:         int   = 0
    top_kol_name:      str   = ""
    top_kol_affil:     str   = ""
    top_kol_signal:    str   = ""
    has_pi_as_advisor: bool  = False  # trial PI also on advisory board
    kol_consensus:     str   = ""     # BULLISH / MIXED / BEARISH / UNKNOWN
    kol_signal:        str   = ""     # STRONG_POSITIVE / POSITIVE / NEUTRAL / NEGATIVE
    signal_rationale:  str   = ""
    pos_adjustment:    float = 0.0
    scan_date:         str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))
    kols:              list  = field(default_factory=list)


# ── PubMed queries ────────────────────────────────────────────────────────────
def build_pubmed_query(
    conditions:  str,
    drug_name:   str = "",
    phase_filter: bool = True,
) -> str:
    """Build a focused PubMed query for KOL identification."""
    cond_clean = conditions.split(",")[0].strip()[:50]
    parts = [f'"{cond_clean}"[MeSH Terms] OR "{cond_clean}"[Title/Abstract]']
    if drug_name:
        drug_short = drug_name.split(";")[0].strip()[:30]
        parts.append(f'"{drug_short}"[Title/Abstract]')
    if phase_filter:
        parts.append('("phase 2"[Title/Abstract] OR "phase 3"[Title/Abstract] OR "phase II"[Title/Abstract] OR "phase III"[Title/Abstract] OR "clinical trial"[Publication Type])')
    # Date filter: last 10 years
    parts.append('"2015/01/01"[Date - Publication] : "3000"[Date - Publication]')
    return " AND ".join(f"({p})" for p in parts)


def search_pubmed(query: str, max_results: int = 200) -> list[str]:
    """Search PubMed, return list of PMIDs."""
    params = {
        "db":      "pubmed",
        "term":    query,
        "retmax":  max_results,
        "retmode": "json",
        "sort":    "relevance",
    }
    try:
        r = requests.get(PUBMED_SEARCH, params=params, headers=HEADERS, timeout=15)
        r.raise_for_status()
        time.sleep(DELAY)
        data = r.json()
        return data.get("esearchresult", {}).get("idlist", [])
    except Exception as e:
        log.debug(f"PubMed search failed: {e}")
        return []


def fetch_paper_details(pmids: list[str]) -> list[dict]:
    """Fetch author + affiliation details for a batch of PMIDs."""
    if not pmids:
        return []
    papers = []
    # Batch in groups of 20
    for i in range(0, len(pmids), 20):
        batch = pmids[i:i+20]
        params = {
            "db":      "pubmed",
            "id":      ",".join(batch),
            "retmode": "xml",
            "rettype": "abstract",
        }
        try:
            r = requests.get(PUBMED_FETCH, params=params, headers=HEADERS, timeout=20)
            r.raise_for_status()
            time.sleep(DELAY)
            papers.extend(_parse_pubmed_xml(r.text))
        except Exception as e:
            log.debug(f"PubMed fetch batch failed: {e}")
    return papers


def _parse_pubmed_xml(xml: str) -> list[dict]:
    """Parse PubMed XML into paper records."""
    papers = []
    articles = re.findall(r"<PubmedArticle>(.*?)</PubmedArticle>", xml, re.DOTALL)

    for art in articles:
        pmid_m = re.search(r"<PMID[^>]*>(\d+)</PMID>", art)
        pmid   = pmid_m.group(1) if pmid_m else ""

        # Title
        title_m = re.search(r"<ArticleTitle>(.*?)</ArticleTitle>", art, re.DOTALL)
        title   = re.sub(r"<[^>]+>", "", title_m.group(1)) if title_m else ""

        # Year
        year_m = re.search(r"<PubDate>.*?<Year>(\d{4})</Year>", art, re.DOTALL)
        year   = int(year_m.group(1)) if year_m else 0

        # Authors with affiliations
        authors = []
        author_blocks = re.findall(r"<Author[^>]*>(.*?)</Author>", art, re.DOTALL)
        for i, block in enumerate(author_blocks):
            ln_m  = re.search(r"<LastName>(.+?)</LastName>", block)
            fn_m  = re.search(r"<ForeName>(.+?)</ForeName>", block)
            affs  = re.findall(r"<Affiliation>(.+?)</Affiliation>", block)
            if ln_m:
                authors.append({
                    "last":    ln_m.group(1).strip(),
                    "first":   fn_m.group(1).strip() if fn_m else "",
                    "affil":   affs[0][:120] if affs else "",
                    "is_first": i == 0,
                    "is_last":  i == len(author_blocks) - 1,
                })

        # Is clinical trial
        pub_types = re.findall(r"<PublicationType[^>]*>(.+?)</PublicationType>", art)
        is_trial  = any("Trial" in pt for pt in pub_types)
        is_review = any("Review" in pt for pt in pub_types)

        # Phase detection from title/abstract
        abstract_m = re.search(r"<AbstractText[^>]*>(.*?)</AbstractText>", art, re.DOTALL)
        abstract   = re.sub(r"<[^>]+>", "", abstract_m.group(1)) if abstract_m else ""
        full_text  = (title + " " + abstract).lower()
        phase      = ""
        if "phase 3" in full_text or "phase iii" in full_text:
            phase = "PHASE3"
        elif "phase 2" in full_text or "phase ii" in full_text:
            phase = "PHASE2"

        papers.append({
            "pmid":     pmid,
            "title":    title[:120],
            "year":     year,
            "authors":  authors,
            "is_trial": is_trial,
            "is_review": is_review,
            "phase":    phase,
            "abstract": abstract[:500],
        })
    return papers


# ── CT.gov investigator fetch ─────────────────────────────────────────────────
def get_trial_investigators(nct_id: str) -> dict:
    """
    Fetch principal investigators for a specific trial.
    Returns {name: role} dict.
    """
    params = {
        "query.id":  nct_id,
        "fields":    "NCTId,OverallOfficialName,OverallOfficialRole,OverallOfficialAffiliation,ContactName",
        "pageSize":  1,
        "format":    "json",
    }
    investigators = {}
    try:
        r = requests.get(CT_API, params=params, headers=HEADERS, timeout=12)
        r.raise_for_status()
        data  = r.json()
        time.sleep(DELAY)
        studies = data.get("studies", [])
        if studies:
            proto  = studies[0].get("protocolSection", {})
            cmod   = proto.get("contactsLocationsModule", {})
            for official in cmod.get("overallOfficials", []):
                name = official.get("name", "")
                role = official.get("role", "")
                if name:
                    investigators[name] = role
    except Exception as e:
        log.debug(f"CT.gov investigator fetch failed for {nct_id}: {e}")
    return investigators


def get_trials_for_indication(conditions: str, max_results: int = 20) -> list[dict]:
    """Get Phase 2/3 trials in an indication and their investigators."""
    params = {
        "query.cond": conditions[:60],
        "filter.phase": "PHASE2|PHASE3",
        "fields": "NCTId,BriefTitle,OverallOfficialName,OverallOfficialRole,OverallOfficialAffiliation",
        "pageSize": max_results,
        "format": "json",
    }
    trials = []
    try:
        r = requests.get(CT_API, params=params, headers=HEADERS, timeout=15)
        r.raise_for_status()
        data  = r.json()
        time.sleep(DELAY)
        for study in data.get("studies", []):
            proto  = study.get("protocolSection", {})
            ident  = proto.get("identificationModule", {})
            cmod   = proto.get("contactsLocationsModule", {})
            officials = cmod.get("overallOfficials", [])
            nct_id = ident.get("nctId", "")
            title  = ident.get("briefTitle", "")[:80]
            for off in officials:
                trials.append({
                    "nct_id":   nct_id,
                    "title":    title,
                    "name":     off.get("name",""),
                    "role":     off.get("role",""),
                    "affil":    off.get("affiliation","")[:80],
                })
    except Exception as e:
        log.debug(f"CT.gov indication search failed: {e}")
    return trials


# ── Author aggregation ────────────────────────────────────────────────────────
def _extract_institution(affiliation: str) -> str:
    """Extract clean institution name from messy affiliation string."""
    if not affiliation:
        return ""
    # Common patterns: "University of X, City, Country" or "Hospital Name, City"
    parts = affiliation.split(",")
    if parts:
        inst = parts[0].strip()
        # Remove common department prefixes
        for prefix in ["Department of", "Division of", "Section of",
                       "Institute of", "Center for", "Department"]:
            inst = re.sub(f"^{prefix}\\s+\\w+[,;]?\\s*", "", inst, flags=re.IGNORECASE)
        return inst[:60].strip()
    return affiliation[:60]


def _extract_country(affiliation: str) -> str:
    """Guess country from affiliation string."""
    aff_lower = affiliation.lower()
    countries = {
        "usa": "USA", "united states": "USA", "new york": "USA",
        "boston": "USA", "california": "USA", "houston": "USA",
        "uk": "UK", "united kingdom": "UK", "london": "UK",
        "france": "France", "germany": "Germany", "deutschland": "Germany",
        "italy": "Italy", "spain": "Spain", "netherlands": "Netherlands",
        "australia": "Australia", "canada": "Canada", "japan": "Japan",
        "china": "China", "israel": "Israel", "switzerland": "Switzerland",
    }
    for key, country in countries.items():
        if key in aff_lower:
            return country
    return ""


def aggregate_kols(
    papers:       list[dict],
    trial_invs:   list[dict],
    max_kols:     int = 20,
) -> list[KOL]:
    """
    Aggregate author data into ranked KOL list.
    """
    author_stats = defaultdict(lambda: {
        "papers": [], "phase23": 0, "affiliations": [],
        "is_first": 0, "is_last": 0,
    })

    for paper in papers:
        for auth in paper.get("authors", []):
            key = f"{auth['last'].lower()}_{auth['first'][:1].lower()}"
            st  = author_stats[key]
            st["last"]  = auth["last"]
            st["first"] = auth["first"]
            st["papers"].append(paper["pmid"])
            st["affiliations"].append(auth["affil"])
            if auth["is_first"]: st["is_first"] += 1
            if auth["is_last"]:  st["is_last"]  += 1
            if paper.get("phase") in ("PHASE2","PHASE3"):
                st["phase23"] += 1

    # Build investigator name set from CT.gov
    inv_map = {}   # name → {nct_ids, role}
    for inv in trial_invs:
        name_key = inv["name"].split()[-1].lower() if inv["name"] else ""
        if name_key:
            if name_key not in inv_map:
                inv_map[name_key] = {"ncts":[], "role": inv.get("role",""), "affil":inv.get("affil","")}
            inv_map[name_key]["ncts"].append(inv.get("nct_id",""))

    # Score each author
    kols = []
    for key, st in author_stats.items():
        n_papers = len(set(st["papers"]))
        if n_papers < 2:
            continue   # filter noise

        # Influence score
        score = 0.0
        score += min(30, n_papers * 2)              # publication volume cap 30
        score += min(20, st["phase23"] * 4)         # Phase 2/3 weight
        score += min(15, st["is_first"] * 3)        # first author signal
        score += min(10, st["is_last"] * 2)         # senior/PI author signal

        # CT.gov investigator bonus
        last_name = st.get("last","").lower()
        ct_data   = inv_map.get(last_name, {})
        if ct_data:
            score += 15
            if ct_data.get("role","").upper() == "PRINCIPAL_INVESTIGATOR":
                score += 10

        # Best affiliation
        affs = [a for a in st["affiliations"] if a]
        best_afil = max(affs, key=len) if affs else ""
        institution = _extract_institution(best_afil)
        country     = _extract_country(best_afil)

        # Tier
        if score >= 50:   tier = "TIER1"
        elif score >= 25: tier = "TIER2"
        else:             tier = "TIER3"

        kol = KOL(
            name           = f"{st.get('last','')} {st.get('first','')}".strip(),
            last_name      = st.get("last",""),
            first_name     = st.get("first",""),
            affiliation    = best_afil[:80],
            institution    = institution,
            country        = country,
            n_papers_in_ta = n_papers,
            n_phase23_papers = st["phase23"],
            n_trials_as_pi = 1 if ct_data.get("role","").upper()=="PRINCIPAL_INVESTIGATOR" else 0,
            n_trials_as_inv = len(ct_data.get("ncts",[])),
            pi_trial_ids   = "; ".join(ct_data.get("ncts",[]))[:80],
            influence_score= round(score, 1),
            kol_tier       = tier,
        )
        kols.append(kol)

    # Sort by influence
    kols.sort(key=lambda k: k.influence_score, reverse=True)
    return kols[:max_kols]


# ── Sentiment analysis on KOL publications ────────────────────────────────────
BULLISH_PATTERNS = [
    "promising results", "significant improvement", "superior to",
    "breakthrough", "first in class", "unmet need addressed",
    "robust efficacy", "durable response", "practice changing",
    "landmark trial", "positive benefit risk", "clinically meaningful",
]
BEARISH_PATTERNS = [
    "failed to demonstrate", "did not meet", "modest effect",
    "marginal improvement", "concerns about", "safety signal",
    "inconclusive", "cautious interpretation", "limited clinical benefit",
    "further studies needed", "not ready for", "premature to conclude",
    "methodological concerns",
]


def score_kol_sentiment(
    kol:    KOL,
    papers: list[dict],
) -> None:
    """Score KOL's editorial sentiment from their publications."""
    kol_last = kol.last_name.lower()
    kol_papers = [p for p in papers if any(
        a["last"].lower() == kol_last for a in p.get("authors",[])
    )]

    bullish_score = 0
    bearish_score = 0
    evidence      = []

    for paper in kol_papers:
        text  = (paper.get("title","") + " " + paper.get("abstract","")).lower()
        for pat in BULLISH_PATTERNS:
            if pat in text:
                bullish_score += 1
                if not evidence:
                    evidence.append(f"Bullish: '{pat}' in '{paper['title'][:50]}'")
        for pat in BEARISH_PATTERNS:
            if pat in text:
                bearish_score += 1
                if len(evidence) < 2:
                    evidence.append(f"Bearish: '{pat}' in '{paper['title'][:50]}'")

    net = bullish_score - bearish_score
    if net >= 2:
        kol.sentiment_label = "BULLISH"
    elif net >= 0:
        kol.sentiment_label = "NEUTRAL"
    elif net >= -2:
        kol.sentiment_label = "SLIGHTLY_BEARISH"
    else:
        kol.sentiment_label = "BEARISH"

    kol.sentiment_evidence = " | ".join(evidence[:2])
    kol.signal_for_thesis  = (
        "POSITIVE" if kol.sentiment_label in ("BULLISH",) and kol.kol_tier == "TIER1"
        else "NEGATIVE" if kol.sentiment_label in ("BEARISH","SLIGHTLY_BEARISH") and kol.kol_tier == "TIER1"
        else "NEUTRAL"
    )


# ── Master function ───────────────────────────────────────────────────────────
def analyse_kol_landscape(
    ticker:     str,
    conditions: str,
    drug_name:  str   = "",
    nct_id:     str   = "",
    max_papers: int   = 150,
) -> KOLLandscape:
    """
    Run full KOL landscape analysis for one ticker.
    """
    landscape = KOLLandscape(
        ticker     = ticker,
        indication = conditions.split(",")[0].strip()[:60],
        drug_name  = drug_name.split(";")[0].strip()[:40],
    )

    log.info(f"  KOL analysis: {ticker} ({landscape.indication})")

    # 1. Build PubMed query
    query = build_pubmed_query(conditions, drug_name)
    landscape.search_terms = query[:100]

    # 2. Search PubMed
    pmids = search_pubmed(query, max_results=max_papers)
    log.info(f"    PubMed: {len(pmids)} papers found")

    if not pmids:
        landscape.kol_signal    = "INSUFFICIENT_DATA"
        landscape.signal_rationale = "No publications found in this indication"
        return landscape

    # 3. Fetch paper details
    papers = fetch_paper_details(pmids[:80])
    log.info(f"    Parsed: {len(papers)} papers with author data")

    # 4. Get CT.gov investigators for this indication
    trial_invs = get_trials_for_indication(conditions, max_results=15)
    log.info(f"    CT.gov: {len(trial_invs)} investigator records")

    # 5. Aggregate KOLs
    kols = aggregate_kols(papers, trial_invs)
    log.info(f"    KOLs identified: {len(kols)}")

    # 6. Score sentiment for each KOL
    for kol in kols:
        score_kol_sentiment(kol, papers)

    landscape.kols      = [asdict(k) for k in kols]
    landscape.n_kols_found = len(kols)
    landscape.n_tier1   = sum(1 for k in kols if k.kol_tier == "TIER1")
    landscape.n_tier2   = sum(1 for k in kols if k.kol_tier == "TIER2")
    landscape.n_bullish = sum(1 for k in kols if k.sentiment_label == "BULLISH")
    landscape.n_bearish = sum(1 for k in kols if k.sentiment_label in ("BEARISH","SLIGHTLY_BEARISH"))

    # 7. Check if PI is also advisory board member (detected via SEC if available)
    # This requires EDGAR search — do a simple name match against trial investigators
    pi_names = {inv["name"].split()[-1].lower() for inv in trial_invs if "principal" in inv.get("role","").lower()}
    for kol in kols:
        if kol.last_name.lower() in pi_names and kol.has_advisory_board:
            landscape.has_pi_as_advisor = True

    # 8. Top KOL
    if kols:
        top = kols[0]
        landscape.top_kol_name  = top.name
        landscape.top_kol_affil = top.institution
        landscape.top_kol_signal = top.signal_for_thesis

    # 9. Consensus signal
    if landscape.n_kols_found == 0:
        landscape.kol_consensus = "UNKNOWN"
    elif landscape.n_bullish > landscape.n_bearish * 2:
        landscape.kol_consensus = "BULLISH"
    elif landscape.n_bearish > landscape.n_bullish * 2:
        landscape.kol_consensus = "BEARISH"
    else:
        landscape.kol_consensus = "MIXED"

    # 10. Overall signal
    tier1_bullish = sum(1 for k in kols if k.kol_tier=="TIER1" and k.sentiment_label=="BULLISH")
    tier1_bearish = sum(1 for k in kols if k.kol_tier=="TIER1" and k.sentiment_label in ("BEARISH","SLIGHTLY_BEARISH"))

    if tier1_bullish >= 2 and landscape.n_tier1 >= 3:
        landscape.kol_signal   = "STRONG_POSITIVE"
        landscape.pos_adjustment = 0.06
    elif tier1_bullish >= 1 or landscape.kol_consensus == "BULLISH":
        landscape.kol_signal   = "POSITIVE"
        landscape.pos_adjustment = 0.03
    elif tier1_bearish >= 2:
        landscape.kol_signal   = "NEGATIVE"
        landscape.pos_adjustment = -0.06
    elif tier1_bearish >= 1 or landscape.kol_consensus == "BEARISH":
        landscape.kol_signal   = "CAUTION"
        landscape.pos_adjustment = -0.03
    else:
        landscape.kol_signal   = "NEUTRAL"
        landscape.pos_adjustment = 0.0

    # Rationale
    parts = [
        f"{landscape.n_kols_found} KOLs identified ({landscape.n_tier1} Tier 1)",
        f"Bullish: {landscape.n_bullish} · Bearish: {landscape.n_bearish}",
    ]
    if landscape.top_kol_name:
        parts.append(f"Top KOL: {landscape.top_kol_name} ({landscape.top_kol_affil}) → {landscape.top_kol_signal}")
    if landscape.has_pi_as_advisor:
        parts.append("PI also on advisory board — positive conviction signal")
    landscape.signal_rationale = " | ".join(parts)

    log.info(
        f"  {ticker}: {landscape.kol_signal} · "
        f"{landscape.n_kols_found} KOLs · consensus={landscape.kol_consensus}"
    )
    return landscape


def run_universe(
    scores_df:   pd.DataFrame,
    max_tickers: int = None,
) -> pd.DataFrame:
    """Run KOL analysis for all tickers in universe."""
    df = scores_df.copy()
    if max_tickers:
        df = df.head(max_tickers)

    results = []
    for _, row in df.iterrows():
        ticker    = str(row.get("ticker",""))
        conditions = str(row.get("conditions","") or "")
        drug_name  = str(row.get("drug_names","") or "")
        nct_id     = str(row.get("nct_id","") or "")
        if not ticker or not conditions:
            continue
        try:
            landscape = analyse_kol_landscape(ticker, conditions, drug_name, nct_id)
            row_data  = asdict(landscape)
            row_data.pop("kols", None)
            results.append(row_data)
        except Exception as e:
            log.error(f"{ticker}: KOL analysis failed: {e}")

    if not results:
        return pd.DataFrame()

    result_df = pd.DataFrame(results)
    DATA_DIR.mkdir(exist_ok=True)
    result_df.to_csv(KOL_FILE, index=False)
    return result_df
