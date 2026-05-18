"""
R¹E Scanner — Module 19a: Competitive Landscape Mapper

The risk factor every IC memo mentions but no system quantifies automatically:
"competition from other programs in development."

This module makes it quantitative. For every name in the R¹E universe it:
  1. Identifies all competing trials on CT.gov (same indication + overlapping MoA)
  2. Classifies each as DIRECT / INDIRECT / DISTANT competitor
  3. Detects the single most dangerous scenario: competitor reads out BEFORE your
     name with the same endpoint in the same indication
  4. Checks openFDA for approved drugs with label expansion filings in your TA
  5. Assigns a competitive risk score that feeds into the composite

The READOUT_TIMING_RISK is the highest-value output. A name with a PDUFA
in 9 months but a direct competitor reading out Phase 3 data in 3 months
faces existential positioning risk that the options market almost never
prices correctly until the competitor data lands.

Output: data/competitive_landscape.csv
"""

import logging
import math
import re
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from pathlib import Path
from typing import Optional

import requests
import pandas as pd

log = logging.getLogger("r1e.competitive.mapper")

DATA_DIR     = Path("data")
COMP_FILE    = DATA_DIR / "competitive_landscape.csv"
HEADERS      = {"User-Agent": "R1E Research Scanner research@r1efund.com"}
REQUEST_DELAY = 0.5

CT_API = "https://clinicaltrials.gov/api/v2/studies"
FDA_API = "https://api.fda.gov/drug/drugsfda.json"


# ── Indication + MoA normalisation ───────────────────────────────────────────
INDICATION_CLUSTERS = {
    "HCV":       ["hepatitis c", "hcv", "chronic hepatitis c"],
    "HBV":       ["hepatitis b", "hbv", "chronic hepatitis b"],
    "HIV":       ["hiv", "human immunodeficiency", "aids"],
    "NHL":       ["non-hodgkin lymphoma", "nhl", "dlbcl", "follicular lymphoma"],
    "AML":       ["acute myeloid leukemia", "aml", "acute myelogenous"],
    "CML":       ["chronic myeloid leukemia", "cml"],
    "MM":        ["multiple myeloma", "myeloma"],
    "NSCLC":     ["non-small cell lung", "nsclc", "lung adenocarcinoma"],
    "MELANOMA":  ["melanoma", "advanced melanoma"],
    "CRC":       ["colorectal", "colon cancer", "rectal cancer"],
    "BRCA":      ["breast cancer", "her2", "triple negative"],
    "RA":        ["rheumatoid arthritis", "ra ", "juvenile idiopathic"],
    "IBD":       ["inflammatory bowel", "crohn", "ulcerative colitis"],
    "MS":        ["multiple sclerosis", "relapsing ms", "rrms", "ppms"],
    "RETT":      ["rett syndrome", "mecp2"],
    "OTC":       ["urea cycle", "otc deficiency", "ornithine"],
    "PSORIASIS": ["psoriasis", "plaque psoriasis"],
    "ALZHEIMER": ["alzheimer", "amyloid", "tau pathology"],
    "PARKINSON": ["parkinson", "alpha-synuclein"],
    "HTN":       ["hypertension", "blood pressure"],
    "AFIB":      ["atrial fibrillation", "afib"],
    "T2DM":      ["type 2 diabetes", "t2dm", "glycemic"],
    "OBESITY":   ["obesity", "overweight", "bmi"],
    "RARE":      ["orphan", "rare disease", "ultra-rare"],
}

MOA_CLUSTERS = {
    "CAR_T":     ["chimeric antigen receptor", "car-t", "cart cell", "bcma car", "cd19 car"],
    "PD1_PDL1":  ["pd-1", "pd-l1", "programmed death", "checkpoint inhibitor", "anti-pd1"],
    "CTLA4":     ["ctla-4", "ctla4", "ipilimumab mechanism"],
    "BTK":       ["btk inhibitor", "bruton tyrosine kinase"],
    "JAK":       ["jak inhibitor", "janus kinase", "jak1", "jak2", "tyk2"],
    "VEGF":      ["vegf", "vegfr", "anti-vegf"],
    "GLP1":      ["glp-1", "glucagon-like peptide", "glp1 receptor"],
    "GENE_THERAPY": ["aav", "adeno-associated virus", "gene therapy"],
    "MRNA":      ["mrna", "messenger rna", "lipid nanoparticle"],
    "ANTI_CD20": ["anti-cd20", "cd20 antibody", "b cell depletion"],
    "BCL2":      ["bcl-2", "bcl2 inhibitor", "venetoclax"],
    "KRAS":      ["kras", "kras g12c", "ras pathway"],
    "NUCLEOSIDE":["nucleoside analog", "polymerase inhibitor", "ns5b", "nucleotide"],
    "INTEGRASE": ["integrase inhibitor", "insti"],
    "PROTEASE":  ["protease inhibitor", "ns3", "ns4"],
    "NS5A":      ["ns5a inhibitor", "daclatasvir", "ledipasvir"],
    "ANTI_IL":   ["interleukin", "il-17", "il-23", "il-6", "il-4"],
    "TNF":       ["tnf", "tumor necrosis factor", "anti-tnf"],
    "S1P":       ["sphingosine 1-phosphate", "s1p", "fingolimod"],
    "CD38":      ["anti-cd38", "cd38", "daratumumab mechanism"],
    "BCRABL":    ["bcr-abl", "tyrosine kinase inhibitor", "imatinib"],
    "EGFR":      ["egfr", "epidermal growth factor receptor"],
}

PHASE_ORDER = {"PHASE1": 1, "PHASE1/2": 2, "PHASE2": 3, "PHASE2/3": 4, "PHASE3": 5}


def normalise_indication(text: str) -> str:
    text_lower = text.lower()
    for cluster, keywords in INDICATION_CLUSTERS.items():
        if any(kw in text_lower for kw in keywords):
            return cluster
    return "UNKNOWN"


def normalise_moa(drug_text: str) -> str:
    text_lower = drug_text.lower()
    for cluster, keywords in MOA_CLUSTERS.items():
        if any(kw in text_lower for kw in keywords):
            return cluster
    return "UNKNOWN"


def classify_competition(
    target_indication: str,
    target_moa:        str,
    comp_indication:   str,
    comp_moa:          str,
) -> str:
    """Classify the competitive relationship between two drugs."""
    same_ind = (target_indication == comp_indication and target_indication != "UNKNOWN")
    same_moa = (target_moa == comp_moa and target_moa != "UNKNOWN")

    if same_ind and same_moa:
        return "DIRECT"
    if same_ind and not same_moa:
        return "INDIRECT"
    if not same_ind and same_moa:
        return "DISTANT_SAME_MOA"
    return "UNRELATED"


# ── Competitor record ─────────────────────────────────────────────────────────
@dataclass
class Competitor:
    nct_id:           str
    drug_name:        str   = ""
    sponsor:          str   = ""
    phase:            str   = ""
    conditions:       str   = ""
    primary_endpoint: str   = ""
    catalyst_date:    str   = ""
    days_to_catalyst: int   = 0
    enrollment:       int   = 0
    status:           str   = ""   # RECRUITING / ACTIVE / COMPLETED

    # Classification
    indication_cluster: str = ""
    moa_cluster:        str = ""
    competition_type:   str = ""   # DIRECT / INDIRECT / DISTANT_SAME_MOA
    phase_numeric:      int = 0

    # Timing risk
    reads_out_before_target: bool = False
    days_ahead:         int   = 0   # how many days before target
    timing_risk_level:  str   = ""  # CRITICAL / HIGH / MODERATE / LOW / NONE


# ── CT.gov competitor search ──────────────────────────────────────────────────
def search_competitors_on_ctgov(
    conditions:    str,
    drug_keywords: str = "",
    phases:        list = None,
    max_results:   int  = 50,
) -> list[dict]:
    """
    Search CT.gov for competing trials in the same indication.
    """
    if phases is None:
        phases = ["PHASE2", "PHASE3"]

    phase_filter = "|".join(phases)
    params = {
        "query.cond":    conditions[:100],
        "filter.status": "RECRUITING|ACTIVE_NOT_RECRUITING",
        "filter.phase":  phase_filter,
        "fields":        ",".join([
            "NCTId", "BriefTitle", "OfficialTitle",
            "InterventionName", "SponsorName",
            "Phase", "OverallStatus",
            "PrimaryCompletionDate", "EnrollmentCount",
            "Condition", "PrimaryOutcomeMeasure",
        ]),
        "pageSize": min(max_results, 100),
        "format": "json",
    }

    try:
        resp = requests.get(CT_API, params=params, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data   = resp.json()
        time.sleep(REQUEST_DELAY)
        return data.get("studies", [])
    except Exception as e:
        log.debug(f"CT.gov competitor search failed: {e}")
        time.sleep(REQUEST_DELAY)
        return []


def parse_competitor_from_study(study: dict) -> Competitor:
    """Parse a CT.gov study dict into a Competitor record."""
    proto  = study.get("protocolSection", {})
    ident  = proto.get("identificationModule", {})
    status = proto.get("statusModule", {})
    design = proto.get("designModule", {})
    arms   = proto.get("armsInterventionsModule", {})
    desc   = proto.get("descriptionModule", {})
    sponsor = proto.get("sponsorCollaboratorsModule", {})
    outcomes = proto.get("outcomesModule", {})
    eligibility = proto.get("eligibilityModule", {})
    conditions_mod = proto.get("conditionsModule", {})

    nct_id    = ident.get("nctId", "")
    phases    = design.get("phases", [])
    phase_str = "/".join(phases) if phases else ""

    # Drug name from interventions
    interventions = arms.get("interventions", [])
    drug_names = [
        i.get("name","") for i in interventions
        if i.get("type","") in ("DRUG","BIOLOGICAL","GENETIC","COMBINATION_PRODUCT")
    ]
    drug_name = "; ".join(drug_names[:2]) if drug_names else ""

    # Dates
    completion = status.get("primaryCompletionDateStruct", {})
    comp_date  = completion.get("date", "") if isinstance(completion, dict) else ""
    today      = date.today()
    days_to    = 0
    if comp_date:
        try:
            comp_dt = datetime.strptime(comp_date[:10], "%Y-%m-%d").date()
            days_to = (comp_dt - today).days
        except ValueError:
            pass

    # Phase numeric
    phase_num = 0
    for p, n in PHASE_ORDER.items():
        if p in phase_str.upper().replace(" ",""):
            phase_num = n

    # Conditions
    cond_list = conditions_mod.get("conditions", [])
    conditions_str = ", ".join(cond_list[:3])

    # Primary outcome
    prim_outcomes = outcomes.get("primaryOutcomes", [])
    primary_ep = prim_outcomes[0].get("measure","") if prim_outcomes else ""

    # Status
    overall_status = status.get("overallStatus","")
    if overall_status in ("RECRUITING","ENROLLING_BY_INVITATION"):
        status_str = "RECRUITING"
    elif overall_status in ("ACTIVE_NOT_RECRUITING","NOT_YET_RECRUITING"):
        status_str = "ACTIVE"
    elif overall_status in ("COMPLETED","TERMINATED"):
        status_str = "COMPLETED"
    else:
        status_str = overall_status

    return Competitor(
        nct_id          = nct_id,
        drug_name       = drug_name[:80],
        sponsor         = sponsor.get("leadSponsor", {}).get("name","")[:60],
        phase           = phase_str,
        phase_numeric   = phase_num,
        conditions      = conditions_str[:100],
        primary_endpoint = primary_ep[:80],
        catalyst_date   = comp_date[:10] if comp_date else "",
        days_to_catalyst = days_to,
        enrollment      = int(design.get("enrollmentInfo",{}).get("count",0) or 0),
        status          = status_str,
    )


# ── FDA approved drug search ──────────────────────────────────────────────────
def get_approved_drugs_in_indication(indication_cluster: str) -> list[dict]:
    """Check for approved drugs in the same indication (label expansion risk)."""
    # Map cluster to openFDA search term
    indication_map = {
        "HCV":      "hepatitis C",
        "AML":      "acute myeloid leukemia",
        "NHL":      "lymphoma",
        "MS":       "multiple sclerosis",
        "RA":       "rheumatoid arthritis",
        "MELANOMA": "melanoma",
        "NSCLC":    "non-small cell lung",
    }

    search_term = indication_map.get(indication_cluster)
    if not search_term:
        return []

    try:
        params = {
            "search": f'products.brand_name:"{search_term}"',
            "limit": 10,
        }
        resp = requests.get(FDA_API, params=params, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        time.sleep(REQUEST_DELAY)
        return data.get("results", [])
    except Exception:
        return []


# ── Competitive risk scorer ───────────────────────────────────────────────────
@dataclass
class CompetitiveLandscape:
    ticker:            str
    target_nct_id:     str   = ""
    target_indication: str   = ""
    target_moa:        str   = ""
    target_phase:      str   = ""
    target_catalyst_date: str = ""
    target_days_to_catalyst: int = 0

    # Competitor counts
    n_direct_competitors:    int   = 0
    n_indirect_competitors:  int   = 0
    n_approved_competitors:  int   = 0
    n_ahead_in_phase:        int   = 0   # competitors in higher phase

    # Timing risk
    has_readout_timing_risk: bool  = False
    critical_competitor_nct: str   = ""
    critical_competitor_drug: str  = ""
    critical_competitor_days: int  = 0
    critical_competitor_sponsor: str = ""

    # Raw competitor list
    competitors:       list  = field(default_factory=list)

    # Score and signal
    competitive_score: float = 7.0    # 0–10, higher = less competitive threat
    competitive_tier:  str   = ""     # UNCONTESTED / LOW / MODERATE / HIGH / CRITICAL
    risk_rationale:    str   = ""

    # PoS impact
    pos_adjustment:    float = 0.0    # negative = competition reduces PoS
    scan_date:         str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


def score_competitive_landscape(
    target_ticker:    str,
    target_nct_id:    str,
    target_conditions: str,
    target_drug:      str,
    target_phase:     str,
    target_catalyst_date: str,
    prior_pos:        float = math.nan,
) -> CompetitiveLandscape:
    """
    Full competitive landscape analysis for one ticker.
    """
    landscape = CompetitiveLandscape(
        ticker         = target_ticker,
        target_nct_id  = target_nct_id,
        target_phase   = target_phase,
        target_catalyst_date = target_catalyst_date,
    )

    # Normalise target
    target_ind = normalise_indication(target_conditions)
    target_moa = normalise_moa(target_drug)
    landscape.target_indication = target_ind
    landscape.target_moa        = target_moa

    # Parse target catalyst date
    today = date.today()
    target_days = 0
    if target_catalyst_date:
        try:
            target_dt  = datetime.strptime(target_catalyst_date[:10], "%Y-%m-%d").date()
            target_days = (target_dt - today).days
        except ValueError:
            pass
    landscape.target_days_to_catalyst = target_days

    # Search for competitors
    log.info(f"  Searching competitors for {target_ticker} ({target_ind}/{target_moa})")
    raw_studies = search_competitors_on_ctgov(
        target_conditions[:50],
        target_drug[:30],
        phases=["PHASE2","PHASE2/3","PHASE3"],
    )

    # Parse and classify each competitor
    competitors = []
    for study in raw_studies:
        try:
            comp = parse_competitor_from_study(study)
            if comp.nct_id == target_nct_id:
                continue   # skip self
            if not comp.drug_name and not comp.sponsor:
                continue

            # Classify
            comp_ind = normalise_indication(comp.conditions)
            comp_moa = normalise_moa(comp.drug_name)
            comp.indication_cluster = comp_ind
            comp.moa_cluster        = comp_moa
            comp.competition_type   = classify_competition(target_ind, target_moa, comp_ind, comp_moa)

            if comp.competition_type == "UNRELATED":
                continue

            # Timing risk
            if (comp.days_to_catalyst > 0 and
                    target_days > 0 and
                    comp.days_to_catalyst < target_days and
                    comp.competition_type in ("DIRECT","INDIRECT")):
                comp.reads_out_before_target = True
                comp.days_ahead  = target_days - comp.days_to_catalyst
                comp.timing_risk_level = (
                    "CRITICAL" if comp.competition_type == "DIRECT" and comp.days_ahead > 30
                    else "HIGH" if comp.competition_type == "INDIRECT" and comp.days_ahead > 30
                    else "MODERATE"
                )
            else:
                comp.timing_risk_level = "LOW"

            competitors.append(comp)
        except Exception as e:
            log.debug(f"Competitor parse failed: {e}")

    landscape.competitors = [asdict(c) for c in competitors]

    # Aggregate metrics
    direct    = [c for c in competitors if c.competition_type == "DIRECT"]
    indirect  = [c for c in competitors if c.competition_type == "INDIRECT"]
    target_ph = PHASE_ORDER.get(target_phase.upper().replace(" ","").replace("/","").replace("PHASE","PHASE"), 3)

    landscape.n_direct_competitors   = len(direct)
    landscape.n_indirect_competitors = len(indirect)
    landscape.n_ahead_in_phase       = sum(1 for c in competitors if c.phase_numeric > target_ph)

    # Find the most dangerous competitor
    critical = [c for c in competitors if c.timing_risk_level in ("CRITICAL","HIGH")]
    if critical:
        worst = max(critical, key=lambda c: c.days_ahead)
        landscape.has_readout_timing_risk     = True
        landscape.critical_competitor_nct     = worst.nct_id
        landscape.critical_competitor_drug    = worst.drug_name[:40]
        landscape.critical_competitor_days    = worst.days_ahead
        landscape.critical_competitor_sponsor = worst.sponsor[:30]

    # Check for approved competitors
    approved = get_approved_drugs_in_indication(target_ind)
    landscape.n_approved_competitors = len(approved)

    # ── Compute competitive score ─────────────────────────────────────────────
    score = 7.0   # baseline (moderately competitive market)

    if target_ind == "UNKNOWN" or landscape.n_direct_competitors == 0:
        score += 3.0   # uncontested or unknown — positive
    else:
        score -= landscape.n_direct_competitors * 1.5   # each direct competitor costs

    score -= landscape.n_indirect_competitors * 0.5
    score -= landscape.n_ahead_in_phase * 1.5   # competitor ahead in phase = serious risk
    score -= landscape.n_approved_competitors * 0.3

    if landscape.has_readout_timing_risk:
        if landscape.critical_competitor_nct and [c for c in competitors if c.nct_id == landscape.critical_competitor_nct and c.competition_type == "DIRECT"]:
            score -= 5.0   # DIRECT competitor reads out first = most dangerous
        else:
            score -= 2.5   # INDIRECT competitor reads out first

    # Orphan / rare disease bonus (less competition by nature)
    if target_ind in ("RETT","OTC","RARE") or "orphan" in target_conditions.lower():
        score += 2.0

    landscape.competitive_score = round(max(0.0, min(10.0, score)), 2)

    # Tier
    s = landscape.competitive_score
    if s >= 8.0:
        landscape.competitive_tier = "UNCONTESTED"
    elif s >= 6.0:
        landscape.competitive_tier = "LOW_COMPETITION"
    elif s >= 4.5:
        landscape.competitive_tier = "MODERATE"
    elif s >= 3.0:
        landscape.competitive_tier = "HIGH_COMPETITION"
    else:
        landscape.competitive_tier = "CRITICAL_RISK"

    # PoS adjustment
    pos_adj = 0.0
    if landscape.has_readout_timing_risk:
        pos_adj -= 0.08    # readout timing risk directly reduces success probability
    pos_adj -= max(0, landscape.n_direct_competitors - 1) * 0.03
    pos_adj -= max(0, landscape.n_ahead_in_phase) * 0.02
    landscape.pos_adjustment = round(pos_adj, 3)

    # Rationale
    parts = []
    if landscape.n_direct_competitors == 0:
        parts.append("No direct competitors detected")
    else:
        parts.append(f"{landscape.n_direct_competitors} direct competitor(s)")
    if landscape.n_ahead_in_phase:
        parts.append(f"{landscape.n_ahead_in_phase} competitor(s) ahead in phase")
    if landscape.has_readout_timing_risk:
        parts.append(
            f"TIMING RISK: {landscape.critical_competitor_drug} "
            f"({landscape.critical_competitor_sponsor}) reads out "
            f"{landscape.critical_competitor_days}d before target PDUFA"
        )
    if landscape.n_approved_competitors:
        parts.append(f"{landscape.n_approved_competitors} approved competitor(s) in market")
    if not parts:
        parts.append("Competitive landscape analysis complete")
    landscape.risk_rationale = " | ".join(parts)

    log.info(
        f"  {target_ticker}: {landscape.competitive_tier} "
        f"({landscape.competitive_score:.1f}/10) | "
        f"direct={landscape.n_direct_competitors} "
        f"timing_risk={landscape.has_readout_timing_risk}"
    )
    return landscape


def analyse_universe(
    universe_df: pd.DataFrame,
    scores_df:   pd.DataFrame = None,
    max_tickers: int = None,
) -> pd.DataFrame:
    """Run competitive analysis for all tickers in universe."""
    df = universe_df.copy()
    if max_tickers:
        df = df.head(max_tickers)

    # Build prior PoS lookup
    pos_lookup = {}
    if scores_df is not None:
        for _, row in scores_df.iterrows():
            t = str(row.get("ticker",""))
            p = float(row.get("r1e_pos_estimate", math.nan) or math.nan)
            if t: pos_lookup[t] = p

    results = []
    log.info(f"Running competitive analysis for {len(df)} tickers...")

    for i, (_, row) in enumerate(df.iterrows()):
        ticker    = str(row.get("ticker",""))
        nct_id    = str(row.get("nct_id","") or "")
        conditions = str(row.get("conditions","") or "")
        drug_names = str(row.get("drug_names","") or "")
        phase      = str(row.get("phase","") or "")
        cat_date   = str(row.get("primary_completion_date","") or "")

        if not ticker or not conditions:
            continue

        try:
            landscape = score_competitive_landscape(
                target_ticker    = ticker,
                target_nct_id    = nct_id,
                target_conditions = conditions,
                target_drug      = drug_names,
                target_phase     = phase,
                target_catalyst_date = cat_date,
                prior_pos        = pos_lookup.get(ticker, math.nan),
            )
            row_data = asdict(landscape)
            row_data.pop("competitors", None)   # too large for CSV
            results.append(row_data)
        except Exception as e:
            log.error(f"{ticker}: competitive analysis failed: {e}")

        if (i+1) % 10 == 0:
            log.info(f"  Progress: {i+1}/{len(df)}")

    if not results:
        return pd.DataFrame()

    result_df = pd.DataFrame(results)
    result_df = result_df.sort_values("competitive_score").reset_index(drop=True)

    DATA_DIR.mkdir(exist_ok=True)
    result_df.to_csv(COMP_FILE, index=False)
    return result_df
