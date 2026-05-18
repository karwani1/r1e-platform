"""
R¹E Scanner — Module 22a: Clinical Trial Site Analytics

What site data tells you that headline enrollment numbers do not:

1. LATE SITE ADDITIONS — a trial that adds 15 sites in Eastern
   Europe 18 months after opening was not enrolling on plan at
   its original sites. This is a soft red flag that the drug
   is harder to use or less appealing to investigators than
   management suggested.

2. GEOGRAPHIC CONCENTRATION — trials dominated by Russia, Ukraine,
   Eastern Europe, or Latin America have historically faced FDA
   scrutiny over data quality and site monitoring standards.
   A Phase 3 trial where 70% of patients come from countries
   where site oversight is harder is a regulatory risk.

3. SITE DROPOUT — when active sites stop recruiting mid-trial
   it is sometimes visible in CT.gov history. This is the most
   serious flag — investigators walking away from a trial is
   never random.

4. ENROLLMENT VELOCITY — comparing enrolled patients vs planned
   enrollment vs elapsed time gives a real-time PoS adjustment.
   A trial behind pace will either extend timeline (bad) or
   reduce enrollment (worse for power).

5. ACADEMIC vs COMMUNITY SITES — high academic medical center
   concentration is positive for data quality. High community
   site concentration can indicate the drug is positioned for
   broad use (positive) or that top academic KOLs did not
   want to participate (negative).

Data source: ClinicalTrials.gov facility-level data (free API).
All countries, facility names, and status per location.

Output: data/site_analytics.csv
"""

import logging
import math
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import requests
import pandas as pd

log = logging.getLogger("r1e.sites")

DATA_DIR    = Path("data")
SITES_FILE  = DATA_DIR / "site_analytics.csv"
HEADERS     = {"User-Agent": "R1E Research Scanner research@r1efund.com"}
DELAY       = 0.5
CT_API      = "https://clinicaltrials.gov/api/v2/studies"

# Country risk tiers (FDA scrutiny + data quality precedent)
COUNTRY_TIERS = {
    # Tier 1: High quality, full FDA oversight
    "United States":     1, "Canada":    1, "United Kingdom": 1,
    "Germany":           1, "France":    1, "Netherlands":     1,
    "Switzerland":       1, "Sweden":    1, "Denmark":         1,
    "Norway":            1, "Finland":   1, "Austria":         1,
    "Australia":         1, "Japan":     1, "Israel":          1,
    # Tier 2: Adequate oversight, some variability
    "Spain":             2, "Italy":     2, "Belgium":         2,
    "Portugal":          2, "Czech Republic": 2, "Hungary":    2,
    "Poland":            2, "South Korea": 2, "Singapore":     2,
    "New Zealand":       2, "South Africa": 2,
    # Tier 3: Higher variability, more FDA questions
    "Russia":            3, "Ukraine":   3, "Romania":         3,
    "Bulgaria":          3, "Serbia":    3, "India":           3,
    "China":             3, "Brazil":    3, "Argentina":       3,
    "Mexico":            3, "Turkey":    3, "Philippines":     3,
    "Thailand":          3, "Vietnam":   3, "Colombia":        3,
    "Peru":              3, "Chile":     3,
}

# Academic institution keywords
ACADEMIC_KEYWORDS = [
    "university", "medical center", "medical school", "academic",
    "hospital", "cancer center", "research institute", "clinic",
    "general hospital", "teaching hospital", "medical college",
    "national institute", "national center", "cancer institute", "research institute", "institute of", "cancer institute",
]

COMMUNITY_KEYWORDS = [
    "oncology associates", "medical group", "private practice",
    "community", "physicians", "health system", "healthcare",
    "regional hospital", "district hospital",
]


# ── Site record ───────────────────────────────────────────────────────────────
@dataclass
class TrialSite:
    facility:      str
    city:          str
    country:       str
    status:        str    # RECRUITING / ACTIVE / COMPLETED / WITHDRAWN / NOT_YET_RECRUITING
    country_tier:  int    = 2
    site_type:     str    = ""   # ACADEMIC / COMMUNITY / UNKNOWN
    is_late_add:   bool   = False
    geo_risk:      bool   = False


@dataclass
class SiteAnalyticsResult:
    ticker:               str
    nct_id:               str   = ""
    indication:           str   = ""

    # Site counts
    n_sites_total:        int   = 0
    n_sites_recruiting:   int   = 0
    n_sites_completed:    int   = 0
    n_sites_withdrawn:    int   = 0
    n_countries:          int   = 0

    # Geographic risk
    pct_tier1_countries:  float = math.nan
    pct_tier3_countries:  float = math.nan
    top_country:          str   = ""
    top_country_pct:      float = math.nan
    is_geographically_concentrated: bool = False
    geographic_risk_flag: str   = ""   # NONE / LOW / MODERATE / HIGH / CRITICAL

    # Site type
    pct_academic:         float = math.nan
    n_academic:           int   = 0
    n_community:          int   = 0

    # Late additions
    n_late_additions:     int   = 0
    late_addition_flag:   bool  = False
    countries_added_late: str   = ""

    # Enrollment velocity
    enrollment_current:   int   = 0
    enrollment_target:    int   = 0
    enrollment_pct:       float = math.nan
    days_elapsed:         int   = 0
    enrollment_velocity:  float = math.nan  # patients/site/month
    velocity_flag:        str   = ""   # ON_TRACK / SLOW / CRITICALLY_SLOW

    # Composite risk
    site_quality_score:   float = math.nan  # 0–10, higher = better quality
    site_risk_tier:       str   = ""   # CLEAN / LOW_RISK / MODERATE / HIGH_RISK / CRITICAL
    pos_adjustment:       float = 0.0
    signal_rationale:     str   = ""
    scan_date:            str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Raw site list
    sites:                list  = field(default_factory=list)


# ── CT.gov data fetcher ───────────────────────────────────────────────────────
def fetch_site_data(nct_id: str) -> dict:
    """
    Fetch facility-level data for one trial from CT.gov.
    Returns the full locations module.
    """
    params = {
        "query.id": nct_id,
        "fields":   ",".join([
            "NCTId", "BriefTitle", "Phase", "OverallStatus",
            "EnrollmentCount", "EnrollmentType",
            "StartDate", "PrimaryCompletionDate",
            "LocationFacility", "LocationCity",
            "LocationCountry", "LocationStatus",
        ]),
        "pageSize": 1,
        "format":   "json",
    }
    try:
        r = requests.get(CT_API, params=params, headers=HEADERS, timeout=15)
        r.raise_for_status()
        time.sleep(DELAY)
        data = r.json()
        studies = data.get("studies", [])
        if studies:
            return studies[0].get("protocolSection", {})
    except Exception as e:
        log.debug(f"Site data fetch failed for {nct_id}: {e}")
    return {}


def fetch_competing_trial_sites(
    conditions: str,
    phase:      str = "PHASE3",
    max_trials: int = 10,
) -> list[dict]:
    """
    Fetch site data for competing trials in the same indication.
    Used for benchmarking site quality vs peers.
    """
    params = {
        "query.cond":    conditions[:60],
        "filter.phase":  phase,
        "filter.status": "RECRUITING|ACTIVE_NOT_RECRUITING",
        "fields":        "NCTId,BriefTitle,LocationCountry,EnrollmentCount",
        "pageSize":      max_trials,
        "format":        "json",
    }
    results = []
    try:
        r = requests.get(CT_API, params=params, headers=HEADERS, timeout=15)
        r.raise_for_status()
        time.sleep(DELAY)
        data = r.json()
        for study in data.get("studies", []):
            proto = study.get("protocolSection", {})
            locs  = proto.get("contactsLocationsModule", {}).get("locations", [])
            countries = Counter(loc.get("country","") for loc in locs)
            results.append({
                "nct_id":    proto.get("identificationModule",{}).get("nctId",""),
                "title":     proto.get("identificationModule",{}).get("briefTitle","")[:60],
                "countries": dict(countries),
                "n_sites":   len(locs),
            })
    except Exception as e:
        log.debug(f"Competing trial fetch failed: {e}")
    return results


# ── Site parsing ──────────────────────────────────────────────────────────────
def parse_sites(proto: dict) -> list[TrialSite]:
    """Parse CT.gov location data into TrialSite records."""
    locs = proto.get("contactsLocationsModule", {}).get("locations", [])
    sites = []
    for loc in locs:
        facility = loc.get("facility", "")
        city     = loc.get("city", "")
        country  = loc.get("country", "")
        status   = loc.get("status", "UNKNOWN").upper().replace(" ", "_")

        # Country tier
        tier = COUNTRY_TIERS.get(country, 2)

        # Site type from facility name
        fname_lower = facility.lower()
        if any(kw in fname_lower for kw in ACADEMIC_KEYWORDS):
            site_type = "ACADEMIC"
        elif any(kw in fname_lower for kw in COMMUNITY_KEYWORDS):
            site_type = "COMMUNITY"
        else:
            site_type = "UNKNOWN"

        sites.append(TrialSite(
            facility     = facility[:60],
            city         = city[:30],
            country      = country,
            status       = status,
            country_tier = tier,
            site_type    = site_type,
            geo_risk     = tier >= 3,
        ))
    return sites


def detect_late_additions(proto: dict, sites: list[TrialSite]) -> tuple[int, list[str]]:
    """
    Detect late site additions by comparing start date vs site mix.
    Countries with high Tier 3 concentration that appear alongside
    original Tier 1 sites suggest opportunistic late addition.
    """
    n_late = 0
    late_countries = []

    # If > 40% of sites are Tier 3 AND > 20% are Tier 1, likely mixed enrollment
    n_tier1 = sum(1 for s in sites if s.country_tier == 1)
    n_tier3 = sum(1 for s in sites if s.country_tier == 3)
    total   = len(sites)

    if total > 0 and n_tier1 > 0 and n_tier3 > 0:
        tier3_pct = n_tier3 / total
        if tier3_pct > 0.4:
            # Flag the Tier 3 countries as likely late additions
            tier3_countries = [s.country for s in sites if s.country_tier == 3]
            late_countries  = list(set(tier3_countries))
            n_late          = n_tier3

    return n_late, late_countries


def compute_enrollment_velocity(
    proto:     dict,
    n_sites:   int,
) -> tuple[float, str]:
    """
    Compute enrollment velocity (patients/site/month).
    Returns (velocity, flag).
    """
    status_mod = proto.get("statusModule", {})
    design_mod = proto.get("designModule", {})

    enroll_info = design_mod.get("enrollmentInfo", {})
    current_n   = int(enroll_info.get("count", 0) or 0)
    enroll_type = enroll_info.get("type", "").upper()

    # Start date
    start_struct = status_mod.get("startDateStruct", {})
    start_date   = start_struct.get("date", "") if isinstance(start_struct, dict) else ""

    days_elapsed = 0
    if start_date:
        try:
            start_dt = datetime.strptime(start_date[:10], "%Y-%m-%d").date()
            days_elapsed = (date.today() - start_dt).days
        except ValueError:
            pass

    # If enrollment type is ANTICIPATED (planned, not actual), less reliable
    if enroll_type == "ANTICIPATED" or days_elapsed < 30 or n_sites == 0:
        return math.nan, "UNKNOWN"

    months_elapsed = days_elapsed / 30.0
    velocity = current_n / (n_sites * months_elapsed) if months_elapsed > 0 else math.nan

    if math.isnan(velocity):
        flag = "UNKNOWN"
    elif velocity >= 0.5:
        flag = "ON_TRACK"        # ≥ 0.5 patients/site/month = healthy
    elif velocity >= 0.2:
        flag = "SLOW"            # 0.2–0.5 = concern
    else:
        flag = "CRITICALLY_SLOW" # < 0.2 = serious red flag

    return round(velocity, 3), flag


# ── Master analysis function ──────────────────────────────────────────────────
def analyse_trial_sites(
    ticker:     str,
    nct_id:     str,
    conditions: str  = "",
    phase:      str  = "PHASE3",
) -> SiteAnalyticsResult:
    """
    Full site analytics for one trial.
    """
    result = SiteAnalyticsResult(
        ticker     = ticker,
        nct_id     = nct_id,
        indication = conditions.split(",")[0].strip()[:50],
    )

    if not nct_id:
        result.site_risk_tier  = "NO_DATA"
        result.signal_rationale = "No NCT ID available"
        return result

    log.info(f"  Site analytics: {ticker} ({nct_id})")

    # Fetch protocol data
    proto = fetch_site_data(nct_id)
    if not proto:
        result.site_risk_tier   = "NO_DATA"
        result.signal_rationale = "CT.gov data unavailable"
        return result

    # Parse sites
    sites = parse_sites(proto)
    result.sites = [asdict(s) for s in sites]

    if not sites:
        result.site_risk_tier   = "NO_DATA"
        result.signal_rationale = "No site location data in CT.gov"
        return result

    # Basic counts
    result.n_sites_total      = len(sites)
    result.n_sites_recruiting = sum(1 for s in sites if "RECRUIT" in s.status)
    result.n_sites_completed  = sum(1 for s in sites if s.status == "COMPLETED")
    result.n_sites_withdrawn  = sum(1 for s in sites if "WITHDRAWN" in s.status or "TERMINATED" in s.status)

    # Country analysis
    country_counts = Counter(s.country for s in sites)
    result.n_countries   = len(country_counts)
    top_country          = country_counts.most_common(1)
    if top_country:
        result.top_country     = top_country[0][0]
        result.top_country_pct = round(top_country[0][1] / len(sites), 3)

    n_tier1 = sum(1 for s in sites if s.country_tier == 1)
    n_tier3 = sum(1 for s in sites if s.country_tier == 3)
    result.pct_tier1_countries = round(n_tier1 / len(sites), 3)
    result.pct_tier3_countries = round(n_tier3 / len(sites), 3)

    # Geographic concentration risk
    if result.top_country_pct >= 0.70:
        result.is_geographically_concentrated = True
    if result.pct_tier3_countries >= 0.60:
        result.geographic_risk_flag = "CRITICAL"
    elif result.pct_tier3_countries >= 0.40:
        result.geographic_risk_flag = "HIGH"
    elif result.pct_tier3_countries >= 0.25:
        result.geographic_risk_flag = "MODERATE"
    elif result.pct_tier3_countries >= 0.10:
        result.geographic_risk_flag = "LOW"
    else:
        result.geographic_risk_flag = "NONE"

    # Academic vs community
    n_academic  = sum(1 for s in sites if s.site_type == "ACADEMIC")
    n_community = sum(1 for s in sites if s.site_type == "COMMUNITY")
    result.n_academic   = n_academic
    result.n_community  = n_community
    result.pct_academic = round(n_academic / len(sites), 3) if sites else math.nan

    # Late site additions
    n_late, late_countries = detect_late_additions(proto, sites)
    result.n_late_additions    = n_late
    result.late_addition_flag  = n_late > 0
    result.countries_added_late = "; ".join(late_countries[:5])

    # Enrollment velocity
    design_mod  = proto.get("designModule", {})
    enroll_info = design_mod.get("enrollmentInfo", {})
    result.enrollment_target  = int(enroll_info.get("count", 0) or 0)
    result.enrollment_current = result.enrollment_target  # CT.gov shows target; actual in status
    velocity, vel_flag = compute_enrollment_velocity(proto, len(sites))
    result.enrollment_velocity = velocity
    result.velocity_flag       = vel_flag

    # ── Composite site quality score ─────────────────────────────────────────
    score = 7.0  # baseline

    # Geographic quality
    score += result.pct_tier1_countries * 3.0   # more Tier 1 = better
    score -= result.pct_tier3_countries * 3.0   # more Tier 3 = worse

    # Geographic concentration
    if result.is_geographically_concentrated:
        score -= 1.5
    if result.geographic_risk_flag == "CRITICAL":
        score -= 2.5
    elif result.geographic_risk_flag == "HIGH":
        score -= 1.5

    # Academic concentration (positive)
    if not math.isnan(result.pct_academic):
        score += result.pct_academic * 2.0

    # Late additions
    if result.late_addition_flag:
        score -= 1.5

    # Site withdrawal
    if result.n_sites_withdrawn > 0:
        score -= min(2.0, result.n_sites_withdrawn * 0.5)

    # Enrollment velocity
    if vel_flag == "CRITICALLY_SLOW":
        score -= 2.0
    elif vel_flag == "SLOW":
        score -= 1.0
    elif vel_flag == "ON_TRACK":
        score += 0.5

    result.site_quality_score = round(max(0.0, min(10.0, score)), 2)

    # Tier
    s = result.site_quality_score
    if s >= 8.0:   result.site_risk_tier = "CLEAN"
    elif s >= 6.5: result.site_risk_tier = "LOW_RISK"
    elif s >= 5.0: result.site_risk_tier = "MODERATE"
    elif s >= 3.5: result.site_risk_tier = "HIGH_RISK"
    else:          result.site_risk_tier = "CRITICAL"

    # PoS adjustment
    if result.site_risk_tier == "CRITICAL":
        result.pos_adjustment = -0.08
    elif result.site_risk_tier == "HIGH_RISK":
        result.pos_adjustment = -0.04
    elif result.site_risk_tier == "LOW_RISK":
        result.pos_adjustment = 0.02
    elif result.site_risk_tier == "CLEAN":
        result.pos_adjustment = 0.03
    else:
        result.pos_adjustment = 0.0

    # Rationale
    parts = []
    parts.append(f"{result.n_sites_total} sites across {result.n_countries} countries")
    parts.append(f"Tier 1: {result.pct_tier1_countries:.0%} · Tier 3: {result.pct_tier3_countries:.0%}")
    if result.geographic_risk_flag not in ("NONE","LOW"):
        parts.append(f"Geographic risk: {result.geographic_risk_flag} ({result.top_country} {result.top_country_pct:.0%})")
    if result.late_addition_flag:
        parts.append(f"Late additions detected: {result.countries_added_late[:40]}")
    if result.n_sites_withdrawn > 0:
        parts.append(f"{result.n_sites_withdrawn} site(s) withdrawn/terminated")
    if not math.isnan(result.pct_academic):
        parts.append(f"Academic: {result.pct_academic:.0%}")
    if vel_flag not in ("UNKNOWN", "ON_TRACK"):
        parts.append(f"Enrollment velocity: {vel_flag}")
    result.signal_rationale = " | ".join(parts)

    log.info(
        f"  {ticker}: {result.site_risk_tier} ({result.site_quality_score:.1f}/10) | "
        f"{result.n_sites_total} sites | "
        f"geo_risk={result.geographic_risk_flag} | "
        f"vel={vel_flag}"
    )
    return result


def run_universe(
    scores_df:   pd.DataFrame,
    max_tickers: int = None,
) -> pd.DataFrame:
    df = scores_df.copy()
    if max_tickers:
        df = df.head(max_tickers)

    results = []
    for _, row in df.iterrows():
        ticker = str(row.get("ticker",""))
        nct_id = str(row.get("nct_id","") or "")
        conditions = str(row.get("conditions","") or "")
        phase = str(row.get("phase","") or "PHASE3")
        if not ticker:
            continue
        try:
            result = analyse_trial_sites(ticker, nct_id, conditions, phase)
            row_data = asdict(result)
            row_data.pop("sites", None)
            results.append(row_data)
        except Exception as e:
            log.error(f"{ticker}: site analytics failed: {e}")

    if not results:
        return pd.DataFrame()

    result_df = pd.DataFrame(results)
    DATA_DIR.mkdir(exist_ok=True)
    result_df.to_csv(SITES_FILE, index=False)
    return result_df
