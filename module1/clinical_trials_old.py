"""
R1E Scanner — Module 1a: ClinicalTrials.gov Universe Builder
Pulls Phase 2/3 interventional drug trials with binary readout windows.
Output: data/ct_universe.csv
"""

import requests
import pandas as pd
from datetime import datetime, timedelta
import time
import logging
from pathlib import Path

log = logging.getLogger("r1e.clinicaltrials")

# ── Config ──────────────────────────────────────────────────────────────────
CT_BASE = "https://clinicaltrials.gov/api/v2/studies"
HEADERS = {"User-Agent": "R1E Research Scanner research@r1efund.com"}

# Catalyst window: binary events expected within this range from today
WINDOW_MIN_DAYS = 30
WINDOW_MAX_DAYS = 540  # ~18 months

# Therapeutic areas most likely to have M&A / high-value binary events
TARGET_CONDITIONS = [
    "cancer", "oncology", "leukemia", "lymphoma", "myeloma",
    "immunology", "autoimmune", "rheumatoid arthritis", "lupus", "psoriasis",
    "neurology", "alzheimer", "parkinson", "multiple sclerosis",
    "rare disease", "genetic disorder",
    "cardiovascular", "heart failure",
    "hepatitis", "HIV", "infectious disease",
    "respiratory", "COPD", "pulmonary fibrosis",
]

# Drug modalities that tend to attract M&A interest
HIGH_VALUE_MODALITIES = [
    "biological", "gene therapy", "cell therapy", "CAR-T",
    "monoclonal antibody", "bispecific", "ADC", "RNA", "CRISPR",
    "small molecule", "antisense"
]

# ── Fetcher ──────────────────────────────────────────────────────────────────
def fetch_ct_page(condition: str, page_token: str = None) -> dict:
    """Fetch one page of ClinicalTrials results for a condition."""
    params = {
        "query.cond": condition,
        "filter.overallStatus": "RECRUITING,ACTIVE_NOT_RECRUITING",
        "filter.phase": "PHASE2,PHASE3",
        "filter.studyType": "INTERVENTIONAL",
        "pageSize": 100,
        "fields": ",".join([
            "NCTId", "BriefTitle", "OfficialTitle",
            "Phase", "OverallStatus",
            "PrimaryCompletionDate", "CompletionDate", "StartDate",
            "LeadSponsorName", "CollaboratorName",
            "InterventionType", "InterventionName",
            "Condition", "DesignPrimaryPurpose",
            "EnrollmentCount", "WhyStopped",
            "BriefSummary",
        ]),
    }
    if page_token:
        params["pageToken"] = page_token

    resp = requests.get(CT_BASE, params=params, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    return resp.json()


def parse_study(study: dict) -> dict | None:
    """Extract the fields we care about from a raw ClinicalTrials study object."""
    proto = study.get("protocolSection", {})

    id_mod      = proto.get("identificationModule", {})
    status_mod  = proto.get("statusModule", {})
    sponsor_mod = proto.get("sponsorCollaboratorsModule", {})
    design_mod  = proto.get("designModule", {})
    arms_mod    = proto.get("armsInterventionsModule", {})
    cond_mod    = proto.get("conditionsModule", {})
    desc_mod    = proto.get("descriptionModule", {})

    nct_id      = id_mod.get("nctId", "")
    title       = id_mod.get("briefTitle", "")[:120]
    phases      = design_mod.get("phases", [])
    phase_str   = "/".join(phases) if phases else ""
    status      = status_mod.get("overallStatus", "")
    sponsor     = sponsor_mod.get("leadSponsor", {}).get("name", "")
    conditions  = ", ".join(cond_mod.get("conditions", [])[:3])

    # Primary completion date — this is the binary catalyst date
    pcd_struct  = status_mod.get("primaryCompletionDateStruct", {})
    pcd_str     = pcd_struct.get("date", "")
    pcd_type    = pcd_struct.get("type", "")  # ESTIMATED vs ACTUAL

    # Interventions
    interventions = arms_mod.get("interventions", [])
    drug_names    = [i.get("name", "") for i in interventions
                     if i.get("type", "").upper() in ("DRUG", "BIOLOGICAL", "GENETIC", "PROCEDURE")]
    drug_str      = "; ".join(drug_names[:3])
    modalities    = list({i.get("type", "") for i in interventions})

    # Enrollment
    enroll_struct = design_mod.get("enrollmentInfo", {})
    enrollment    = enroll_struct.get("count", None)

    # Brief summary (first 300 chars for NLP later)
    summary       = desc_mod.get("briefSummary", "")[:300].replace("\n", " ")

    return {
        "nct_id":          nct_id,
        "title":           title,
        "phase":           phase_str,
        "status":          status,
        "sponsor":         sponsor,
        "conditions":      conditions,
        "drug_names":      drug_str,
        "modalities":      "; ".join(modalities),
        "primary_completion_date": pcd_str,
        "completion_date_type":    pcd_type,
        "enrollment":      enrollment,
        "summary":         summary,
        "ct_url":          f"https://clinicaltrials.gov/study/{nct_id}",
    }


# ── Catalyst window filter ────────────────────────────────────────────────────
def in_catalyst_window(date_str: str) -> bool:
    """Return True if the primary completion date falls within our window."""
    if not date_str:
        return False
    try:
        # ClinicalTrials returns YYYY-MM or YYYY-MM-DD
        if len(date_str) == 7:
            date_str += "-01"
        pcd = datetime.strptime(date_str, "%Y-%m-%d").date()
        today = datetime.today().date()
        lo = today + timedelta(days=WINDOW_MIN_DAYS)
        hi = today + timedelta(days=WINDOW_MAX_DAYS)
        return lo <= pcd <= hi
    except ValueError:
        return False


def days_to_catalyst(date_str: str) -> int | None:
    """Return integer days from today to the primary completion date."""
    if not date_str:
        return None
    try:
        if len(date_str) == 7:
            date_str += "-01"
        pcd = datetime.strptime(date_str, "%Y-%m-%d").date()
        return (pcd - datetime.today().date()).days
    except ValueError:
        return None


# ── Main scraper ─────────────────────────────────────────────────────────────
def build_ct_universe(max_per_condition: int = 500) -> pd.DataFrame:
    """
    Scrape ClinicalTrials for all target conditions and return a DataFrame
    of Phase 2/3 trials with a binary catalyst in the window.
    """
    all_records = []
    seen_nct_ids = set()

    for condition in TARGET_CONDITIONS:
        log.info(f"Fetching ClinicalTrials for: {condition}")
        page_token = None
        fetched = 0

        while fetched < max_per_condition:
            try:
                data = fetch_ct_page(condition, page_token)
            except requests.HTTPError as e:
                log.warning(f"HTTP error for '{condition}': {e}")
                break
            except Exception as e:
                log.error(f"Unexpected error for '{condition}': {e}")
                break

            studies = data.get("studies", [])
            if not studies:
                break

            for study in studies:
                record = parse_study(study)
                if record is None:
                    continue
                if record["nct_id"] in seen_nct_ids:
                    continue
                if not in_catalyst_window(record["primary_completion_date"]):
                    continue

                record["days_to_catalyst"] = days_to_catalyst(
                    record["primary_completion_date"]
                )
                record["search_condition"] = condition
                all_records.append(record)
                seen_nct_ids.add(record["nct_id"])

            fetched += len(studies)
            page_token = data.get("nextPageToken")
            if not page_token:
                break

            time.sleep(0.3)  # respectful rate limiting

        log.info(f"  → {len(seen_nct_ids)} unique trials so far")
        time.sleep(0.5)

    if not all_records:
        log.warning("No trials found — check network / API availability")
        return pd.DataFrame()

    df = pd.DataFrame(all_records)

    # Sort by days to catalyst ascending (nearest binary events first)
    df = df.sort_values("days_to_catalyst").reset_index(drop=True)

    # Add urgency tier
    df["urgency"] = df["days_to_catalyst"].apply(categorise_urgency)

    log.info(f"ClinicalTrials universe: {len(df)} trials in window")
    return df


def categorise_urgency(days: int | None) -> str:
    if days is None:
        return "unknown"
    if days <= 90:
        return "HOT"       # < 3 months
    if days <= 180:
        return "NEAR"      # 3-6 months
    if days <= 365:
        return "WATCH"     # 6-12 months
    return "PIPELINE"      # 12-18 months


# ── Entry point ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    out_path = Path(__file__).parent.parent / "data" / "ct_universe.csv"
    df = build_ct_universe()
    if not df.empty:
        df.to_csv(out_path, index=False)
        print(f"\n✓ Saved {len(df)} trials → {out_path}")
        print(df[["nct_id","sponsor","phase","urgency","days_to_catalyst","drug_names"]].head(20).to_string())
    else:
        print("No data returned.")
