"""
R1E Scanner — Module 9a: Collaboration Database Builder (v2 — precision upgrade)

Four precision improvements over v1:
  1. Exhaustive pharma name dictionary (150+ names, all aliases, subsidiaries,
     post-merger names, abbreviated forms)
  2. Explicit UNDISCLOSED detection — when a partner is confidential by design,
     we flag it correctly rather than calling it "unknown"
  3. Extended deal keyword coverage — catches more deal structures
  4. Snippet extraction around the match for human-readable context

Output: data/collaboration_db.csv
"""

import logging
import re
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd
import requests

log = logging.getLogger("r1e.ma.collab_db")

DATA_DIR   = Path("data")
EDGAR_BASE = "https://data.sec.gov"
HEADERS    = {"User-Agent": "R1E Research Scanner research@r1efund.com"}

COLLAB_DB_FILE = DATA_DIR / "collaboration_db.csv"

# ── Deal type patterns ────────────────────────────────────────────────────────
DEAL_TYPE_PATTERNS = [
    ([
        "option to acquire", "option to purchase", "option agreement",
        "option to buy", "acquisition option", "buyout option",
        "right to acquire", "right to buy", "call option",
    ], "OPTION_TO_ACQUIRE", 35),

    ([
        "right of first negotiation", "rofn",
        "right of first refusal", "rofr",
        "right of first offer", "rofo",
        "right to negotiate", "right of first",
        "pre-emptive right", "preemptive right",
    ], "ROFN_ROFR", 28),

    ([
        "co-development agreement", "co-development and commercialization",
        "collaboration and license agreement", "research and development agreement",
        "joint development agreement", "co-development and license",
        "global collaboration", "worldwide collaboration",
        "research collaboration agreement", "development and commercialization",
    ], "CO_DEVELOPMENT", 25),

    ([
        "equity investment", "equity stake", "private placement",
        "common stock purchase", "stock purchase agreement",
        "strategic investment", "preferred stock purchase",
        "convertible note", "equity participation",
    ], "EQUITY_STAKE", 22),

    ([
        "exclusive license", "license agreement", "licensing agreement",
        "exclusive worldwide license", "global license",
        "worldwide exclusive license", "exclusive right to commercialize",
        "sublicense", "royalty-bearing license", "royalty bearing license",
        "license and collaboration", "license and supply",
    ], "LICENSE", 18),

    ([
        "collaboration agreement", "strategic alliance",
        "strategic collaboration", "research collaboration",
        "discovery collaboration", "platform collaboration",
        "master collaboration", "framework agreement",
    ], "COLLABORATION", 15),

    ([
        "amendment to", "amended and restated", "exercise of option",
        "option exercise", "expanded collaboration", "additional target",
        "extension of", "additional indication", "additional program",
        "expanded license", "broadened collaboration", "new target",
        "additional territory",
    ], "RELATIONSHIP_EXPANSION", 18),

    ([
        "milestone payment", "commercialization agreement",
        "profit sharing", "co-promotion", "co-commercialization",
        "profit-sharing", "sales milestone",
    ], "COMMERCIAL_MILESTONE", 10),
]

# ── Undisclosed / confidential partner patterns ───────────────────────────────
# When a company writes these phrases, the partner is intentionally unnamed.
# We should flag this as UNDISCLOSED, not unknown.
UNDISCLOSED_PATTERNS = [
    "undisclosed",
    "unnamed",
    "a leading",               # "a leading global pharmaceutical company"
    "a major pharmaceutical",
    "a global pharmaceutical",
    "a multinational pharmaceutical",
    "a large pharmaceutical",
    "a top-tier pharmaceutical",
    "a biopharmaceutical company",
    "a global biopharmaceutical",
    "confidential",
    "not disclosed",
    "the name of which",       # "the name of which will be disclosed..."
    "to be disclosed",
    "withheld from public",
    "subject to confidentiality",
]

# ── COMPREHENSIVE pharma name dictionary ──────────────────────────────────────
# Format: canonical_name → [all aliases, subsidiaries, abbreviations]
# This is what makes the counterparty detection exhaustive.

PHARMA_ALIASES = {
    # ── Big Pharma ──
    "Gilead Sciences":     ["Gilead Sciences, Inc.", "Gilead", "GILD"],
    "AstraZeneca":         ["AstraZeneca PLC", "AstraZeneca plc", "AZ", "AZN",
                            "MedImmune", "Alexion"],  # Alexion = AZ subsidiary
    "Pfizer":              ["Pfizer Inc.", "Pfizer Inc", "PFE", "Warner-Lambert",
                            "Wyeth", "Pharmacia", "Upjohn", "Mylan",  # legacy
                            "Pfizer Global"],
    "Merck":               ["Merck & Co.", "Merck & Co", "Merck Sharp & Dohme",
                            "MSD", "Merck KGaA",  # note: different company
                            "MRK", "Organon",  # Organon spun from Merck
                            "Prometheus Biosciences"],  # acquired 2023
    "Merck KGaA":          ["Merck KGaA", "EMD Serono", "EMD", "Serono",
                            "Millipore Sigma"],  # German Merck — different from US Merck
    "Bristol-Myers Squibb": ["Bristol-Myers Squibb", "Bristol Myers Squibb",
                              "BMS", "BMY", "Celgene",  # acquired 2019
                              "Mirati Therapeutics",     # acquired 2024
                              "Turning Point Therapeutics",
                              "RayzeBio",
                              "Karuna Therapeutics"],
    "Roche":               ["Roche", "Roche Holding", "F. Hoffmann-La Roche",
                            "Hoffmann-La Roche", "Genentech",  # Roche subsidiary
                            "Foundation Medicine",  # Roche subsidiary
                            "RHHBY", "ROG"],
    "Novartis":            ["Novartis AG", "Novartis", "NVS",
                            "Sandoz",          # Novartis generics division
                            "Advanced Accelerator Applications",
                            "Endocyte",
                            "The Medicines Company",
                            "Chinook Therapeutics"],
    "Eli Lilly":           ["Eli Lilly", "Eli Lilly and Company",
                            "Lilly", "LLY",
                            "Prevail Therapeutics",
                            "Dermira",
                            "Retevmo",
                            "Loxo Oncology"],
    "Johnson & Johnson":   ["Johnson & Johnson", "Johnson and Johnson",
                            "J&J", "JNJ", "Janssen",
                            "Janssen Pharmaceuticals",
                            "Janssen Research",
                            "Janssen Biotech",
                            "Ortho-Clinical",
                            "Kenvue"],
    "AbbVie":              ["AbbVie Inc.", "AbbVie", "ABBV",
                            "Allergan",         # acquired 2020
                            "Boehringer Ingelheim Pharma",
                            "ImmunoGen",        # acquired 2024
                            "Cerevel Therapeutics",
                            "Syndesi Therapeutics"],
    "Sanofi":              ["Sanofi", "Sanofi S.A.", "SNY",
                            "Aventis", "Genzyme",  # Sanofi subsidiaries
                            "Regeneron",  # major Sanofi partner (not acquired)
                            "Synthorx",
                            "Kadmon"],
    "GSK":                 ["GSK", "GlaxoSmithKline", "GlaxoSmithKline plc",
                            "Glaxo Smith Kline", "SmithKline",
                            "Beecham", "Glaxo Wellcome", "GSK plc",
                            "Sierra Oncology",
                            "Affinivax",
                            "Bellus Health"],
    "Amgen":               ["Amgen Inc.", "Amgen", "AMGN",
                            "Five Prime Therapeutics",
                            "Teneobio",
                            "Horizon Therapeutics",
                            "ChemoCentryx"],
    "Takeda":              ["Takeda", "Takeda Pharmaceutical",
                            "Takeda Pharmaceuticals", "TAK",
                            "Shire",           # acquired 2019
                            "Ariad Pharmaceuticals",
                            "Millennium Pharmaceuticals"],
    "Bayer":               ["Bayer", "Bayer AG", "BAYRY",
                            "Bayer HealthCare",
                            "Vividion Therapeutics",
                            "Algene Biotechnologies"],
    "Boehringer Ingelheim": ["Boehringer Ingelheim", "BI",
                              "Boehringer Ingelheim GmbH"],
    "Astellas":            ["Astellas", "Astellas Pharma",
                            "Astellas US LLC", "ALPMY"],
    "Daiichi Sankyo":      ["Daiichi Sankyo", "Daiichi-Sankyo", "DSNKY"],
    "Otsuka":              ["Otsuka", "Otsuka Pharmaceutical",
                            "Otsuka Holdings"],
    "Chugai":              ["Chugai", "Chugai Pharmaceutical",
                            "Chugai Pharma"],
    "Sumitomo":            ["Sumitomo", "Sumitomo Pharma",
                            "Sumitomo Dainippon", "DSP Group",
                            "Roivant Sciences"],  # Sumitomo partner
    "UCB":                 ["UCB", "UCB S.A.", "UCB Pharma"],
    "Ipsen":               ["Ipsen", "Ipsen S.A."],
    "Servier":             ["Servier", "Les Laboratoires Servier"],
    "Menarini":            ["Menarini", "A. Menarini"],
    "Almirall":            ["Almirall"],
    "Pierre Fabre":        ["Pierre Fabre"],
    "LEO Pharma":          ["LEO Pharma", "LEO"],
    "Recordati":           ["Recordati"],

    # ── Biotech acquirers / frequent dealmakers ──
    "Regeneron":           ["Regeneron", "Regeneron Pharmaceuticals",
                            "Regeneron Pharmaceuticals, Inc.", "REGN"],
    "Biogen":              ["Biogen", "Biogen Inc.", "BIIB",
                            "Convergence Pharmaceuticals",
                            "Nightstar Therapeutics"],
    "Vertex Pharmaceuticals": ["Vertex", "Vertex Pharmaceuticals",
                                "Vertex Pharmaceuticals Inc.", "VRTX",
                                "Alpine Immune Sciences"],
    "BioNTech":            ["BioNTech", "BioNTech SE", "BNTX"],
    "Moderna":             ["Moderna", "Moderna Inc.", "MRNA"],
    "Alnylam":             ["Alnylam", "Alnylam Pharmaceuticals", "ALNY"],
    "Alexion":             ["Alexion", "Alexion Pharmaceuticals"],  # now AZ sub
    "Celgene":             ["Celgene", "Celgene Corporation"],      # now BMS sub
    "Incyte":              ["Incyte", "Incyte Corporation", "INCY"],
    "Seagen":              ["Seagen", "Seagen Inc.", "SGEN"],       # now Pfizer sub
    "Horizon Therapeutics": ["Horizon Therapeutics", "HZNP"],      # now Amgen sub
    "Global Blood Therapeutics": ["Global Blood Therapeutics", "GBT"],
    "Arena Pharmaceuticals": ["Arena Pharmaceuticals", "ARNA"],
    "Array BioPharma":     ["Array BioPharma", "Array"],
    "Prometheus Biosciences": ["Prometheus Biosciences", "RXDX"],
    "Chinook Therapeutics": ["Chinook Therapeutics", "KDNY"],
    "Mirati Therapeutics": ["Mirati Therapeutics", "MRTX"],

    # ── CROs / CMOs (not acquirers but appear in filings) ──
    # These are NOT acquirers — list them so we can EXCLUDE them
    # They will not be added to the detection list
}

# Build flat lookup: alias_lowercase → canonical_name
# Also build a sorted list by length (longest first) to avoid partial matches
_PHARMA_LOOKUP: dict[str, str] = {}
for canonical, aliases in PHARMA_ALIASES.items():
    _PHARMA_LOOKUP[canonical.lower()] = canonical
    for alias in aliases:
        _PHARMA_LOOKUP[alias.lower()] = canonical

# Sort all search terms longest-first to prefer specific over general
# e.g. "Bristol-Myers Squibb" before "Bristol"
_PHARMA_TERMS_SORTED = sorted(_PHARMA_LOOKUP.keys(), key=len, reverse=True)

# Companies that are subsidiaries — don't report them as independent acquirers
# (they'll be mapped to their parent)
_SUBSIDIARY_MAP = {
    "genentech":     "Roche",
    "janssen":       "Johnson & Johnson",
    "celgene":       "Bristol-Myers Squibb",
    "mirati":        "Bristol-Myers Squibb",
    "alexion":       "AstraZeneca",
    "medimmune":     "AstraZeneca",
    "allergan":      "AbbVie",
    "cerevel":       "AbbVie",
    "shire":         "Takeda",
    "seagen":        "Pfizer",
    "wyeth":         "Pfizer",
    "sandoz":        "Novartis",
    "loxo oncology": "Eli Lilly",
    "dermira":       "Eli Lilly",
    "kite pharma":   "Gilead Sciences",
    "immunomedics":  "Gilead Sciences",
    "incyte":        "Incyte",  # independent — keep as is
}

# CROs / service providers to exclude as acquirers
_EXCLUDE_TERMS = {
    "covance", "labcorp", "icon plc", "parexel", "pra health sciences",
    "syneos health", "charles river", "wuxi apptec", "wuxi biologics",
    "lonza", "catalent", "patheon", "piramal", "recipharm", "cambrex",
    "almac", "quotient bioresearch", "chiltern", "ppd",
}

# Option / right clause patterns
OPTION_CLAUSE_PATTERNS = [
    r"option to acquire",
    r"option to purchase all",
    r"right to acquire",
    r"buyout option",
    r"acquisition option",
    r"right of first negotiation",
    r"right of first refusal",
    r"right of first offer",
    r"change of control",
    r"tag-along",
    r"drag-along",
    r"pre-emptive right",
    r"preemptive right",
    r"right to negotiate",
    r"call option",
]

# ── Data structure ─────────────────────────────────────────────────────────────
@dataclass
class CollaborationRecord:
    target_ticker:      str
    target_cik:         str
    target_name:        str
    filing_date:        str
    deal_type:          str
    all_deal_types:     str
    acquirer_name:      str   # canonical name OR "UNDISCLOSED" OR ""
    acquirer_names_all: str
    partner_status:     str   # "NAMED" | "UNDISCLOSED" | "UNKNOWN"
    has_option_clause:  bool  = False
    option_clauses:     str   = ""
    is_expansion:       bool  = False
    deal_weight:        int   = 0
    relationship_score: int   = 0
    filing_snippet:     str   = ""
    accession:          str   = ""
    filing_url:         str   = ""
    days_since_deal:    int   = 0
    scan_date:          str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


# ── Text analysis ──────────────────────────────────────────────────────────────
def detect_deal_types(text: str) -> list[tuple[str, int]]:
    text_lower = text.lower()
    detected = []
    for keywords, deal_type, weight in DEAL_TYPE_PATTERNS:
        if any(kw in text_lower for kw in keywords):
            detected.append((deal_type, weight))
    detected.sort(key=lambda x: -x[1])
    return detected


def is_undisclosed_partner(text: str) -> bool:
    """
    Returns True if the filing explicitly indicates the partner
    is confidential / undisclosed by design.
    """
    text_lower = text.lower()
    return any(phrase in text_lower for phrase in UNDISCLOSED_PATTERNS)


def detect_counterparty(text: str) -> tuple[list[str], str]:
    """
    Detect pharma counterparty names in filing text.

    Returns:
        (list_of_canonical_names, partner_status)
        partner_status: "NAMED" | "UNDISCLOSED" | "UNKNOWN"

    Logic:
        1. Scan text for all known pharma names (exhaustive dictionary)
        2. If found → NAMED, return canonical names
        3. If not found but undisclosed language present → UNDISCLOSED
        4. If neither → UNKNOWN (genuine gap in our dictionary)
    """
    found_canonicals = []
    seen_canonical = set()

    for term in _PHARMA_TERMS_SORTED:
        # Skip if this term is a CRO/service provider
        if term in _EXCLUDE_TERMS:
            continue

        # Word-boundary aware match (handles "Roche" not matching "Roche's" wrong)
        pattern = r'(?<![A-Za-z])' + re.escape(term) + r'(?![A-Za-z])'
        if re.search(pattern, text, re.IGNORECASE):
            canonical = _PHARMA_LOOKUP[term.lower()]
            # Resolve subsidiaries to parent
            canonical = _SUBSIDIARY_MAP.get(canonical.lower(), canonical)
            if canonical not in seen_canonical:
                found_canonicals.append(canonical)
                seen_canonical.add(canonical)

    if found_canonicals:
        return found_canonicals, "NAMED"

    # No named pharma found — check if deliberately undisclosed
    if is_undisclosed_partner(text):
        return [], "UNDISCLOSED"

    # Genuine gap
    return [], "UNKNOWN"


def detect_option_clauses(text: str) -> list[str]:
    text_lower = text.lower()
    return [clause for clause in OPTION_CLAUSE_PATTERNS if re.search(clause, text_lower)]


def extract_snippet(text: str, keyword: str, window: int = 200) -> str:
    """Extract text around a keyword for human-readable context."""
    idx = text.lower().find(keyword.lower())
    if idx == -1:
        return text[:300]
    start = max(0, idx - 80)
    end   = min(len(text), idx + window)
    return "…" + text[start:end].replace("\n", " ").strip() + "…"


def is_collaboration_filing(text: str) -> bool:
    """Pre-filter: does this 8-K contain any collaboration language?"""
    text_lower = text.lower()
    # Must hit at least one deal keyword
    has_deal = any(
        kw in text_lower
        for keywords, _, _ in DEAL_TYPE_PATTERNS
        for kw in keywords[:3]
    )
    # AND have "agreement" or a pharma name or undisclosed language
    has_partner_signal = (
        "agreement" in text_lower
        or any(term in text_lower for term in list(_PHARMA_LOOKUP.keys())[:30])
        or is_undisclosed_partner(text_lower)
    )
    return has_deal and has_partner_signal


# ── EDGAR scraper ──────────────────────────────────────────────────────────────
def fetch_8k_text(cik: str, accession: str, doc: str, max_chars: int = 12000) -> str:
    """Fetch and clean 8-K filing text. Increased to 12K chars for better coverage."""
    url = (
        f"https://www.sec.gov/Archives/edgar/data/"
        f"{int(cik)}/{accession}/{doc}"
    )
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        text = re.sub(r"<[^>]+>", " ", resp.text)
        text = re.sub(r"\s+", " ", text).strip()
        return text[:max_chars]
    except Exception:
        return ""


def scan_company_for_collaborations(
    cik: str,
    ticker: str,
    name: str,
    lookback_days: int = 1095,
) -> list[CollaborationRecord]:
    records = []
    cutoff = (date.today() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")

    url = f"{EDGAR_BASE}/submissions/CIK{cik.zfill(10)}.json"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        log.debug(f"CIK {cik} error: {e}")
        return []

    recent = data.get("filings", {}).get("recent", {})
    forms  = recent.get("form",             [])
    dates  = recent.get("filingDate",        [])
    accnos = recent.get("accessionNumber",   [])
    docs   = recent.get("primaryDocument",   [])

    for form, dt, acc, doc in zip(forms, dates, accnos, docs):
        if form != "8-K":
            continue
        if dt < cutoff:
            break

        text = fetch_8k_text(cik, acc.replace("-", ""), doc)
        if not text or not is_collaboration_filing(text):
            continue

        deal_types = detect_deal_types(text)
        if not deal_types:
            continue

        counterparties, partner_status = detect_counterparty(text)
        option_clauses = detect_option_clauses(text)

        primary_type, primary_weight = deal_types[0]
        is_expansion = any(dt == "RELATIONSHIP_EXPANSION" for dt, _ in deal_types)

        try:
            deal_dt   = datetime.strptime(dt, "%Y-%m-%d").date()
            days_since = (date.today() - deal_dt).days
        except ValueError:
            days_since = 0

        # Choose acquirer_name display
        if counterparties:
            acquirer_display = counterparties[0]
        elif partner_status == "UNDISCLOSED":
            acquirer_display = "UNDISCLOSED"
        else:
            acquirer_display = ""  # genuine gap

        # Extract a readable snippet
        snip_kw = next(
            (kw for keywords, _, _ in DEAL_TYPE_PATTERNS for kw in keywords if kw in text.lower()),
            "agreement"
        )
        snippet = extract_snippet(text, snip_kw, window=250)

        record = CollaborationRecord(
            target_ticker=ticker,
            target_cik=cik,
            target_name=name,
            filing_date=dt,
            deal_type=primary_type,
            all_deal_types=",".join(dt for dt, _ in deal_types),
            acquirer_name=acquirer_display,
            acquirer_names_all=",".join(counterparties),
            partner_status=partner_status,
            has_option_clause=bool(option_clauses),
            option_clauses=",".join(option_clauses),
            is_expansion=is_expansion,
            deal_weight=primary_weight + sum(w for _, w in deal_types[1:3]),
            filing_snippet=snippet[:400],
            accession=acc.replace("-", ""),
            filing_url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-','')}/{doc}",
            days_since_deal=days_since,
        )
        records.append(record)

        # Log clearly — differentiate NAMED / UNDISCLOSED / UNKNOWN
        if partner_status == "NAMED":
            partner_label = counterparties[0]
        elif partner_status == "UNDISCLOSED":
            partner_label = "UNDISCLOSED (confidential by design)"
        else:
            partner_label = "unknown (not in pharma dictionary)"

        log.info(f"  {ticker}: {primary_type} with {partner_label} ({dt})")
        time.sleep(0.2)

    return records


# ── Relationship strength aggregator ──────────────────────────────────────────
def aggregate_relationship_scores(records: list[CollaborationRecord]) -> pd.DataFrame:
    if not records:
        return pd.DataFrame()

    df = pd.DataFrame([asdict(r) for r in records])

    # For aggregation, group UNDISCLOSED partners together under "UNDISCLOSED"
    # so they accumulate score rather than staying isolated
    df["acquirer_name_for_group"] = df["acquirer_name"].apply(
        lambda x: x if x else "UNKNOWN"
    )

    grouped = df.groupby(["target_ticker", "acquirer_name_for_group"]).agg(
        target_name            =("target_name",      "first"),
        target_cik             =("target_cik",       "first"),
        partner_status         =("partner_status",   "first"),
        n_filings              =("filing_date",       "count"),
        most_recent_date       =("filing_date",       "max"),
        oldest_date            =("filing_date",       "min"),
        total_deal_weight      =("deal_weight",        "sum"),
        has_option_clause      =("has_option_clause", "max"),
        has_expansion          =("is_expansion",      "max"),
        deal_types_all         =("all_deal_types",    lambda x: "|".join(set(",".join(x).split(",")))),
        option_clauses_all     =("option_clauses",    lambda x: ",".join(set(",".join(x).split(",")))),
        most_recent_url        =("filing_url",        "last"),
        most_recent_snippet    =("filing_snippet",    "last"),
    ).reset_index().rename(columns={"acquirer_name_for_group": "acquirer_name"})

    today = date.today()
    grouped["days_since_most_recent"] = grouped["most_recent_date"].apply(
        lambda d: (today - datetime.strptime(d, "%Y-%m-%d").date()).days
    )
    grouped["recency_mult"] = grouped["days_since_most_recent"].apply(
        lambda d: 1.5 if d < 180 else 1.2 if d < 365 else 1.0
    )
    grouped["expansion_bonus"] = grouped["has_expansion"].apply(lambda x: 18 if x else 0)
    grouped["option_bonus"]    = grouped["has_option_clause"].apply(lambda x: 35 if x else 0)

    grouped["relationship_score"] = (
        grouped["total_deal_weight"] * grouped["recency_mult"] +
        grouped["expansion_bonus"] +
        grouped["option_bonus"] +
        grouped["n_filings"] * 5
    ).astype(int)

    grouped = grouped.sort_values("relationship_score", ascending=False)
    return grouped


# ── Full database build ────────────────────────────────────────────────────────
def build_collaboration_db(
    lookback_days: int = 1095,
    max_companies: int = None,
) -> pd.DataFrame:
    DATA_DIR.mkdir(exist_ok=True)

    uni_path = DATA_DIR / "universe.csv"
    if not uni_path.exists():
        log.error("universe.csv not found — run Module 1 first")
        return pd.DataFrame()

    uni_df = pd.read_csv(uni_path)
    uni_df = uni_df[uni_df["cik"].notna() & uni_df["ticker"].notna()].drop_duplicates("ticker")
    if max_companies:
        uni_df = uni_df.head(max_companies)

    log.info(f"Scanning {len(uni_df)} companies for collaboration filings (last {lookback_days//365:.0f}y)...")

    all_records = []
    for i, row in uni_df.iterrows():
        cik    = str(row["cik"]).zfill(10)
        ticker = str(row["ticker"])
        name   = str(row.get("sponsor", ticker))

        records = scan_company_for_collaborations(cik, ticker, name, lookback_days)
        all_records.extend(records)

        if (i + 1) % 20 == 0:
            named      = sum(1 for r in all_records if r.partner_status == "NAMED")
            undisclosed = sum(1 for r in all_records if r.partner_status == "UNDISCLOSED")
            unknown    = sum(1 for r in all_records if r.partner_status == "UNKNOWN")
            log.info(
                f"  Progress: {i+1}/{len(uni_df)} | "
                f"{len(all_records)} records "
                f"(named={named}, undisclosed={undisclosed}, unknown={unknown})"
            )
        time.sleep(0.3)

    if not all_records:
        log.warning("No collaboration records found")
        return pd.DataFrame()

    raw_df = pd.DataFrame([asdict(r) for r in all_records])
    raw_df.to_csv(DATA_DIR / "collaboration_raw.csv", index=False)

    # Summary stats
    named       = (raw_df["partner_status"] == "NAMED").sum()
    undisclosed = (raw_df["partner_status"] == "UNDISCLOSED").sum()
    unknown     = (raw_df["partner_status"] == "UNKNOWN").sum()
    log.info(
        f"Raw records: {len(raw_df)} "
        f"| Named: {named} ({named/len(raw_df)*100:.0f}%) "
        f"| Undisclosed: {undisclosed} ({undisclosed/len(raw_df)*100:.0f}%) "
        f"| Unknown: {unknown} ({unknown/len(raw_df)*100:.0f}%)"
    )

    agg_df = aggregate_relationship_scores(all_records)
    agg_df.to_csv(COLLAB_DB_FILE, index=False)
    log.info(f"Aggregated relationships: {len(agg_df)} target-acquirer pairs")

    return agg_df
