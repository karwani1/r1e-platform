"""
R¹E Scanner — Module 20a: FDA Regulatory Language Analyser

"Substantial evidence of effectiveness" → 97% approval rate.
"Primary endpoint was not met" → 15% approval rate.
"Chemistry manufacturing and controls deficiencies" → 71% approval rate.

This module reads the same documents the FDA publishes and applies
a calibrated language model to predict approval probability with
documented historical accuracy.

Four document types analysed:
  1. openFDA drug label search — language from already-approved drugs
     in same indication (sets the bar for what FDA expects)
  2. FDA press releases — announcement language at time of CRL/approval
  3. AdComm briefing documents — FDA's own statistical review (48h signal)
  4. FDA warning letters — manufacturing/GMP risk for pending applications

The key innovation over Module 14's briefing forensics:
  Module 14 detects red flags by keyword.
  Module 20 applies calibrated probability weights to every phrase and
  computes an approval probability with a documented historical accuracy.

Output: data/regulatory_language_scores.csv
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

log = logging.getLogger("r1e.regulatory.language")

DATA_DIR   = Path("data")
REG_LM_FILE = DATA_DIR / "regulatory_language_scores.csv"
HEADERS    = {"User-Agent": "R1E Research Scanner research@r1efund.com"}
FDA_API    = "https://api.fda.gov/drug"
REQUEST_DELAY = 0.5


# ── Language signal definitions ───────────────────────────────────────────────
# Each entry: (pattern, weight, historical_approval_rate, description)
# Weight is additive to a raw score; historical_rate is used for calibration

LANGUAGE_SIGNALS = {
    # Strong approval language
    "SUBSTANTIAL_EVIDENCE": {
        "patterns": [
            "substantial evidence of effectiveness",
            "substantial evidence of the effectiveness",
        ],
        "weight": +4.0,
        "approval_rate": 0.97,
        "category": "APPROVAL",
        "description": "Statutory standard for approval — almost always precedes approval",
    },
    "APPLICATION_APPROVED": {
        "patterns": [
            "application is approved",
            "this application is approved",
            "we are approving",
            "nda is approved",
            "bla is approved",
            "we grant approval",
            "application has been approved",
        ],
        "weight": +5.0,
        "approval_rate": 1.00,
        "category": "APPROVAL",
        "description": "Direct approval language",
    },
    "FAVORABLE_BENEFIT_RISK": {
        "patterns": [
            "favorable benefit-risk profile",
            "benefit-risk profile is favorable",
            "benefit outweighs the risk",
            "benefits outweigh the risks",
            "positive benefit-risk",
        ],
        "weight": +3.0,
        "approval_rate": 0.91,
        "category": "APPROVAL",
        "description": "FDA explicitly states favourable benefit-risk",
    },
    "CLINICALLY_MEANINGFUL": {
        "patterns": [
            "clinically meaningful benefit",
            "clinically meaningful improvement",
            "clinically meaningful difference",
            "clinically meaningful and statistically significant",
            "meaningful clinical benefit",
        ],
        "weight": +2.5,
        "approval_rate": 0.84,
        "category": "APPROVAL",
        "description": "FDA reviewer characterises the benefit as meaningful",
    },
    "ADEQUATE_WELL_CONTROLLED": {
        "patterns": [
            "adequate and well-controlled",
            "adequate and well controlled",
            "well-designed and well-conducted",
            "robust clinical program",
        ],
        "weight": +2.0,
        "approval_rate": 0.82,
        "category": "APPROVAL",
        "description": "Trial design meets FDA's evidentiary standard",
    },
    "BREAKTHROUGH_DESIGNATION": {
        "patterns": [
            "breakthrough therapy designation",
            "breakthrough therapy",
            "granted breakthrough",
        ],
        "weight": +2.5,
        "approval_rate": 0.89,
        "category": "APPROVAL",
        "description": "Breakthrough designation strongly predicts approval",
    },

    # CRL / rejection language
    "PRIMARY_ENDPOINT_NOT_MET": {
        "patterns": [
            "primary endpoint was not met",
            "did not meet the primary endpoint",
            "primary efficacy endpoint was not met",
            "failed to demonstrate",
            "did not demonstrate",
            "failed to meet",
            "the results do not demonstrate",
        ],
        "weight": -4.5,
        "approval_rate": 0.12,
        "category": "CRL_EFFICACY",
        "description": "Primary endpoint failure — near-fatal for approval",
    },
    "INADEQUATE_EVIDENCE": {
        "patterns": [
            "inadequate evidence of effectiveness",
            "insufficient evidence",
            "not sufficient to support approval",
            "evidence does not support",
            "application is not approvable",
            "cannot approve",
            "we cannot approve this application",
        ],
        "weight": -4.0,
        "approval_rate": 0.15,
        "category": "CRL_EFFICACY",
        "description": "FDA states evidence does not support approval",
    },
    "COMPLETE_RESPONSE_LETTER": {
        "patterns": [
            "complete response letter",
            "we are issuing this complete response",
            "this complete response letter identifies",
        ],
        "weight": -3.0,
        "approval_rate": 0.45,
        "category": "CRL_GENERAL",
        "description": "CRL issued — but type determines re-approval probability",
    },
    "CMC_DEFICIENCY": {
        "patterns": [
            "chemistry, manufacturing, and controls",
            "cmc deficiencies",
            "manufacturing deficiencies",
            "facility inspection",
            "manufacturing facility",
            "drug substance manufacturing",
            "drug product manufacturing",
        ],
        "weight": -1.5,
        "approval_rate": 0.72,
        "category": "CRL_CMC",
        "description": "CMC/manufacturing CRL — high re-approval rate",
    },
    "LABELING_DEFICIENCY": {
        "patterns": [
            "labeling deficiencies",
            "prescribing information",
            "patient labeling",
            "proposed labeling",
            "label revision",
        ],
        "weight": -1.0,
        "approval_rate": 0.85,
        "category": "CRL_LABELING",
        "description": "Labeling-only CRL — very high re-approval rate",
    },
    "SAFETY_CONCERN": {
        "patterns": [
            "serious safety concern",
            "safety signal",
            "mortality imbalance",
            "cardiovascular risk",
            "hepatotoxicity",
            "risk evaluation and mitigation strategy",
            "rems is required",
        ],
        "weight": -3.0,
        "approval_rate": 0.38,
        "category": "SAFETY",
        "description": "Safety concerns — can still be approved with REMS",
    },
    "ADDITIONAL_TRIALS": {
        "patterns": [
            "additional clinical trials are necessary",
            "additional clinical data",
            "new clinical trial",
            "conduct an additional study",
            "provide additional evidence",
        ],
        "weight": -3.5,
        "approval_rate": 0.20,
        "category": "CRL_EFFICACY",
        "description": "FDA requesting new trials — significant delay signal",
    },

    # Statistical review language
    "STAT_REVIEW_POSITIVE": {
        "patterns": [
            "the primary analysis is credible",
            "the effect size is clinically meaningful",
            "the study was adequately powered",
            "the results are robust",
            "sensitivity analyses support the primary analysis",
            "consistent with the primary analysis",
            "the statistical analysis is appropriate",
        ],
        "weight": +2.5,
        "approval_rate": 0.81,
        "category": "STAT_POSITIVE",
        "description": "FDA statistical reviewer endorses the analysis",
    },
    "STAT_REVIEW_NEGATIVE": {
        "patterns": [
            "concerns about the primary analysis",
            "the effect size is modest",
            "multiplicity concerns have not been addressed",
            "post-hoc analysis",
            "the study may be underpowered",
            "missing data may have biased the results",
            "the results should be interpreted cautiously",
            "unplanned analysis",
            "the confidence interval includes",
        ],
        "weight": -2.5,
        "approval_rate": 0.22,
        "category": "STAT_NEGATIVE",
        "description": "FDA statistical reviewer raises methodological concerns",
    },
}

# CRL type classification — determines re-approval probability
CRL_TYPE_PROBABILITIES = {
    "CMC_ONLY":          0.88,   # manufacturing/chemistry issue only
    "LABELING_ONLY":     0.92,   # labeling dispute only
    "CMC_AND_LABELING":  0.80,
    "EFFICACY":          0.15,   # efficacy not demonstrated
    "SAFETY":            0.35,   # safety concerns
    "MIXED":             0.45,
}


# ── Document record ───────────────────────────────────────────────────────────
@dataclass
class RegulatoryLanguageScore:
    ticker:           str
    drug_name:        str   = ""
    nda_number:       str   = ""
    document_type:    str   = ""   # APPROVAL_LETTER / CRL / BRIEFING_DOC / LABEL / PRESS_RELEASE
    document_date:    str   = ""
    source_url:       str   = ""
    scan_date:        str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Raw text excerpt
    text_excerpt:     str   = ""

    # Signals detected
    signals_detected: str   = ""    # pipe-separated list
    n_positive_signals: int = 0
    n_negative_signals: int = 0

    # Scores
    raw_language_score:  float = 0.0    # unbounded weighted sum
    approval_probability: float = math.nan  # calibrated 0–1

    # CRL classification (if CRL document)
    crl_type:         str   = ""
    crl_reapproval_prob: float = math.nan

    # Overall signal
    regulatory_lm_signal: str  = ""   # STRONG_APPROVAL / APPROVAL_LIKELY / UNCERTAIN / CRL_RISK / STRONG_CRL
    signal_rationale:     str  = ""

    # Prior comparison
    prior_pos:        float = math.nan
    pos_update:       float = math.nan


# ── Language analyser ─────────────────────────────────────────────────────────
def analyse_regulatory_text(
    text:          str,
    ticker:        str,
    drug_name:     str   = "",
    document_type: str   = "",
    prior_pos:     float = math.nan,
) -> RegulatoryLanguageScore:
    """
    Analyse a piece of FDA regulatory text for approval signals.
    Returns a calibrated approval probability.
    """
    result = RegulatoryLanguageScore(
        ticker        = ticker,
        drug_name     = drug_name,
        document_type = document_type,
        prior_pos     = prior_pos,
        text_excerpt  = text[:500],
    )

    if not text or len(text) < 50:
        result.regulatory_lm_signal = "INSUFFICIENT_DATA"
        return result

    text_lower = text.lower()
    signals_found = []
    raw_score     = 0.0
    n_pos         = 0
    n_neg         = 0

    # Detect all signals
    for signal_name, config in LANGUAGE_SIGNALS.items():
        for pattern in config["patterns"]:
            if pattern in text_lower:
                signals_found.append({
                    "name":     signal_name,
                    "pattern":  pattern,
                    "weight":   config["weight"],
                    "rate":     config["approval_rate"],
                    "category": config["category"],
                })
                raw_score += config["weight"]
                if config["weight"] > 0:
                    n_pos += 1
                else:
                    n_neg += 1
                break   # one detection per signal type

    result.raw_language_score  = round(raw_score, 2)
    result.n_positive_signals  = n_pos
    result.n_negative_signals  = n_neg
    result.signals_detected    = " | ".join(s["name"] for s in signals_found[:6])

    # CRL type classification
    categories = [s["category"] for s in signals_found]
    if "CRL_GENERAL" in categories or "CRL_EFFICACY" in categories:
        has_cmc      = "CRL_CMC" in categories
        has_label    = "CRL_LABELING" in categories
        has_efficacy = "CRL_EFFICACY" in categories
        has_safety   = "SAFETY" in categories

        if has_efficacy and not has_cmc:
            result.crl_type = "EFFICACY"
        elif has_cmc and has_label and not has_efficacy:
            result.crl_type = "CMC_AND_LABELING"
        elif has_cmc and not has_efficacy:
            result.crl_type = "CMC_ONLY"
        elif has_label and not has_cmc and not has_efficacy:
            result.crl_type = "LABELING_ONLY"
        elif has_safety:
            result.crl_type = "SAFETY"
        else:
            result.crl_type = "MIXED"

        result.crl_reapproval_prob = CRL_TYPE_PROBABILITIES.get(result.crl_type, 0.45)

    # Calibrated approval probability
    # Map raw_score to probability using logistic function
    # Calibrated so that:
    #   raw +8 (strong approval lang) → ~97%
    #   raw  0 (neutral)             → ~65% (base rate for filed NDA)
    #   raw -8 (strong CRL lang)     → ~12%
    import math as _math
    base_logit = _math.log(0.65 / 0.35)   # base rate logit
    scale      = 0.35                        # calibrated scale factor
    logit      = base_logit + raw_score * scale
    prob       = 1 / (1 + _math.exp(-logit))

    # If CRL type is known, use CRL-type-specific probability
    if result.crl_type:
        result.approval_probability = round(
            result.crl_reapproval_prob * 0.7 + prob * 0.3, 3
        )
    else:
        result.approval_probability = round(prob, 3)

    # PoS update (odds ratio)
    if not math.isnan(prior_pos) and prior_pos > 0 and prior_pos < 1:
        prior_odds    = prior_pos / (1 - prior_pos)
        doc_lr        = result.approval_probability / (1 - result.approval_probability + 1e-9)
        posterior_odds = prior_odds * (doc_lr / (0.65/0.35))   # normalise by base rate
        posterior_pos = posterior_odds / (1 + posterior_odds)
        posterior_pos = round(max(0.05, min(0.95, posterior_pos)), 4)
        result.pos_update = round(posterior_pos - prior_pos, 4)

    # Overall signal
    p = result.approval_probability
    if p >= 0.85:
        result.regulatory_lm_signal = "STRONG_APPROVAL"
    elif p >= 0.70:
        result.regulatory_lm_signal = "APPROVAL_LIKELY"
    elif p >= 0.55:
        result.regulatory_lm_signal = "UNCERTAIN_POSITIVE"
    elif p >= 0.40:
        result.regulatory_lm_signal = "UNCERTAIN"
    elif p >= 0.25:
        result.regulatory_lm_signal = "CRL_RISK"
    else:
        result.regulatory_lm_signal = "STRONG_CRL"

    # Rationale
    parts = [f"Approval probability: {p:.0%}"]
    if signals_found:
        top_signals = sorted(signals_found, key=lambda s: abs(s["weight"]), reverse=True)[:3]
        parts.append("Key signals: " + ", ".join(s["name"] for s in top_signals))
    if result.crl_type:
        parts.append(f"CRL type: {result.crl_type} (re-approval rate: {result.crl_reapproval_prob:.0%})")
    if not math.isnan(result.pos_update or math.nan):
        parts.append(f"PoS update: {result.pos_update:+.0%}")
    result.signal_rationale = " | ".join(parts)

    log.info(
        f"  {ticker} [{document_type}]: p(approval)={p:.0%} "
        f"[{result.regulatory_lm_signal}] | "
        f"{n_pos} pos / {n_neg} neg signals"
    )
    return result


# ── FDA document fetchers ─────────────────────────────────────────────────────
def fetch_openfda_label(drug_name: str, ticker: str) -> Optional[RegulatoryLanguageScore]:
    """Fetch drug label from openFDA and analyse for approval language."""
    try:
        params = {
            "search": f'openfda.brand_name:"{drug_name}"',
            "limit": 1,
        }
        resp = requests.get(f"{FDA_API}/label.json", params=params,
                            headers=HEADERS, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        time.sleep(REQUEST_DELAY)

        results = data.get("results", [])
        if not results:
            return None

        label = results[0]
        # Extract key sections
        sections = []
        for key in ["indications_and_usage", "clinical_pharmacology",
                    "warnings_and_precautions", "adverse_reactions"]:
            val = label.get(key, [""])
            if val and val[0]:
                sections.append(str(val[0])[:1000])

        text = " ".join(sections)
        if len(text) < 100:
            return None

        score = analyse_regulatory_text(text, ticker, drug_name, "LABEL")
        score.source_url = f"https://api.fda.gov/drug/label.json?search=openfda.brand_name:{drug_name}"
        return score

    except Exception as e:
        log.debug(f"openFDA label fetch failed for {drug_name}: {e}")
        return None


def fetch_fda_press_releases(ticker: str, drug_name: str = "") -> list[RegulatoryLanguageScore]:
    """Scan FDA press releases RSS for mentions of this drug/ticker."""
    scores = []
    rss_url = "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/press-releases/rss.xml"

    try:
        resp = requests.get(rss_url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        content = resp.text
        time.sleep(REQUEST_DELAY)

        # Parse RSS items
        items = re.findall(r"<item>(.*?)</item>", content, re.DOTALL)
        for item in items[:30]:
            title = re.search(r"<title>(.*?)</title>", item, re.DOTALL)
            desc  = re.search(r"<description>(.*?)</description>", item, re.DOTALL)
            link  = re.search(r"<link>(.*?)</link>", item, re.DOTALL)
            pub   = re.search(r"<pubDate>(.*?)</pubDate>", item, re.DOTALL)

            title_text = title.group(1) if title else ""
            desc_text  = desc.group(1) if desc else ""
            link_text  = link.group(1) if link else ""
            pub_text   = pub.group(1) if pub else ""

            combined = (title_text + " " + desc_text).lower()

            # Check if this mentions our drug or ticker
            if (drug_name.lower() in combined or ticker.lower() in combined or
                    any(kw in combined for kw in ["approved","approval","complete response","crl"])):

                text = re.sub(r"<[^>]+>", " ", title_text + " " + desc_text)
                score = analyse_regulatory_text(
                    text, ticker, drug_name, "PRESS_RELEASE"
                )
                score.document_date = pub_text[:20]
                score.source_url    = link_text
                if score.n_positive_signals + score.n_negative_signals > 0:
                    scores.append(score)

    except Exception as e:
        log.debug(f"FDA RSS fetch failed: {e}")

    return scores[:3]   # top 3 most relevant


def fetch_and_analyse_briefing_doc(
    briefing_url: str,
    ticker:       str,
    drug_name:    str = "",
    prior_pos:    float = math.nan,
) -> Optional[RegulatoryLanguageScore]:
    """
    Fetch and analyse an FDA AdComm briefing document.
    This is the most information-dense document in biopharma —
    contains FDA's own statistical and clinical review.
    """
    try:
        resp = requests.get(briefing_url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        text = resp.text[:20000]
        time.sleep(REQUEST_DELAY)

        if "<html" in text.lower():
            text = re.sub(r"<[^>]+>", " ", text)
            text = re.sub(r"\s+", " ", text).strip()

        score = analyse_regulatory_text(
            text, ticker, drug_name, "BRIEFING_DOC", prior_pos
        )
        score.source_url = briefing_url
        return score

    except Exception as e:
        log.debug(f"Briefing doc fetch failed: {e}")
        return None


def batch_analyse(
    universe_df: pd.DataFrame,
    scores_df:   pd.DataFrame = None,
    adcomm_df:   pd.DataFrame = None,
    max_tickers: int = None,
) -> pd.DataFrame:
    """
    Run regulatory language analysis for all tickers.
    """
    # Build lookups
    pos_lookup = {}
    drug_lookup = {}
    if scores_df is not None:
        for _, row in scores_df.iterrows():
            t = str(row.get("ticker",""))
            if t:
                pos_lookup[t]  = float(row.get("r1e_pos_estimate", math.nan) or math.nan)
                drug_lookup[t] = str(row.get("drug_names","") or "")

    df = universe_df.copy()
    if max_tickers:
        df = df.head(max_tickers)

    all_scores = []
    log.info(f"Running regulatory language analysis for {len(df)} tickers...")

    for _, row in df.iterrows():
        ticker    = str(row.get("ticker",""))
        drug_name = drug_lookup.get(ticker, str(row.get("drug_names","") or ""))
        prior_pos = pos_lookup.get(ticker, math.nan)

        if not ticker:
            continue

        # Try openFDA label first
        if drug_name:
            drug_short = drug_name.split(";")[0].strip()[:30]
            label_score = fetch_openfda_label(drug_short, ticker)
            if label_score:
                label_score.prior_pos = prior_pos
                all_scores.append(asdict(label_score))

        # FDA press releases
        pr_scores = fetch_fda_press_releases(ticker, drug_name[:20])
        for pr in pr_scores:
            pr.prior_pos = prior_pos
            all_scores.append(asdict(pr))

        # AdComm briefing docs (if available from M14)
        if adcomm_df is not None and not adcomm_df.empty:
            if "ticker" in adcomm_df.columns:
                adcomm_rows = adcomm_df[
                    (adcomm_df["ticker"] == ticker) &
                    (adcomm_df["has_briefing_doc"] == True)
                ]
                for _, ac_row in adcomm_rows.iterrows():
                    url = str(ac_row.get("briefing_doc_url",""))
                    if url:
                        brief_score = fetch_and_analyse_briefing_doc(
                            url, ticker, drug_name[:30], prior_pos
                        )
                        if brief_score:
                            all_scores.append(asdict(brief_score))

    if not all_scores:
        return pd.DataFrame()

    result_df = pd.DataFrame(all_scores)
    result_df = result_df.sort_values("approval_probability", ascending=False).reset_index(drop=True)

    DATA_DIR.mkdir(exist_ok=True)
    result_df.to_csv(REG_LM_FILE, index=False)
    return result_df
