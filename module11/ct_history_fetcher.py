"""
R1E Scanner — Module 11a: ClinicalTrials History Fetcher
Fetches the complete amendment history of a clinical trial from
ClinicalTrials.gov API v2.

The history endpoint returns every version of a trial's protocol
section, timestamped. We use this to detect changes between versions:
  - Primary endpoint changes
  - Enrollment target changes
  - Completion date slips
  - Arm additions/removals
  - Statistical plan changes

This is the engine that automates what we did manually on:
  IMUX CALLIPER: endpoint change from OS to progression-free
  IMUX ENSURE: enrollment reduction from 800→600
  Replimune RP1: contribution-of-components added post-hoc
  Arcturus ARCT-810: dose escalation arm removed

Output: structured diff between each consecutive protocol version
"""

import logging
import time
import re
from dataclasses import dataclass, field
from datetime import datetime, date
from typing import Optional

import requests

log = logging.getLogger("r1e.forensics.fetcher")

CT_BASE  = "https://clinicaltrials.gov/api/v2"
HEADERS  = {"User-Agent": "R1E Research Scanner research@r1efund.com"}


# ── Protocol snapshot ─────────────────────────────────────────────────────────
@dataclass
class ProtocolSnapshot:
    """One historical version of a trial's protocol section."""
    nct_id:          str
    version_number:  int
    version_date:    str   # YYYY-MM-DD

    # Primary outcomes
    primary_endpoints:  list = field(default_factory=list)
    # Each: {"measure": str, "timeframe": str, "description": str}

    # Secondary outcomes
    secondary_endpoints: list = field(default_factory=list)

    # Enrollment
    enrollment_target:  Optional[int]  = None
    enrollment_type:    str            = ""  # ESTIMATED / ACTUAL

    # Completion dates
    primary_completion_date: str = ""
    study_completion_date:   str = ""

    # Arms
    arm_groups:      list = field(default_factory=list)
    # Each: {"label": str, "type": str, "description": str}
    n_arms:          int  = 0

    # Design
    allocation:      str  = ""   # RANDOMIZED / NON_RANDOMIZED
    masking:         str  = ""   # NONE / SINGLE / DOUBLE / TRIPLE / QUADRUPLE
    phase:           list = field(default_factory=list)

    # Sites
    n_locations:     Optional[int] = None

    # Status
    overall_status:  str = ""

    # Eligibility
    eligibility_criteria: str = ""

    # Raw for deep comparison
    raw_primary_endpoints_str:   str = ""
    raw_secondary_endpoints_str: str = ""


# ── ClinicalTrials API fetchers ───────────────────────────────────────────────
def fetch_current_record(nct_id: str) -> Optional[dict]:
    """Fetch the current trial record from CT.gov API v2."""
    url = f"{CT_BASE}/studies/{nct_id}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        log.debug(f"{nct_id}: fetch current record failed: {e}")
        return None


def fetch_history_versions(nct_id: str) -> list[dict]:
    """
    Fetch all historical protocol versions from CT.gov history API.
    Returns list of version dicts sorted by version number ascending.
    """
    url = f"{CT_BASE}/studies/{nct_id}/history"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        versions = data.get("studyHistory", [])
        return sorted(versions, key=lambda v: v.get("version", 0))
    except Exception as e:
        log.debug(f"{nct_id}: fetch history failed: {e}")
        return []


def fetch_version_record(nct_id: str, version: int) -> Optional[dict]:
    """Fetch a specific historical version of a trial record."""
    url = f"{CT_BASE}/studies/{nct_id}?version={version}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        log.debug(f"{nct_id} v{version}: fetch failed: {e}")
        return None


# ── Protocol parser ───────────────────────────────────────────────────────────
def parse_protocol_snapshot(
    nct_id:         str,
    version_number: int,
    version_date:   str,
    record:         dict,
) -> ProtocolSnapshot:
    """Extract structured fields from a raw CT.gov protocol record."""
    snap = ProtocolSnapshot(
        nct_id=nct_id,
        version_number=version_number,
        version_date=version_date,
    )

    if not record:
        return snap

    proto       = record.get("protocolSection", {})
    outcomes    = proto.get("outcomesModule", {})
    design      = proto.get("designModule", {})
    status      = proto.get("statusModule", {})
    arms_module = proto.get("armsInterventionsModule", {})
    elig        = proto.get("eligibilityModule", {})

    # Primary endpoints
    primary_raw = outcomes.get("primaryOutcomes", [])
    snap.primary_endpoints = [
        {
            "measure":     o.get("measure", ""),
            "timeframe":   o.get("timeFrame", ""),
            "description": o.get("description", ""),
        }
        for o in primary_raw
    ]
    snap.raw_primary_endpoints_str = " | ".join(
        o.get("measure", "") for o in primary_raw
    ).lower()

    # Secondary endpoints
    secondary_raw = outcomes.get("secondaryOutcomes", [])
    snap.secondary_endpoints = [
        {
            "measure":   o.get("measure", ""),
            "timeframe": o.get("timeFrame", ""),
        }
        for o in secondary_raw
    ]
    snap.raw_secondary_endpoints_str = " | ".join(
        o.get("measure", "") for o in secondary_raw
    ).lower()

    # Enrollment
    enroll_info = design.get("enrollmentInfo", {})
    enroll_count = enroll_info.get("count")
    snap.enrollment_target = int(enroll_count) if enroll_count else None
    snap.enrollment_type   = enroll_info.get("type", "")

    # Completion dates
    pcd = status.get("primaryCompletionDateStruct", {})
    snap.primary_completion_date = pcd.get("date", "")
    scd = status.get("completionDateStruct", {})
    snap.study_completion_date = scd.get("date", "")

    # Arm groups
    arm_groups = arms_module.get("armGroups", [])
    snap.arm_groups = [
        {
            "label":       a.get("label", ""),
            "type":        a.get("type", ""),
            "description": a.get("description", "")[:100],
        }
        for a in arm_groups
    ]
    snap.n_arms = len(arm_groups)

    # Design
    design_info = design.get("designInfo", {})
    snap.allocation = design_info.get("allocation", "")
    masking_info = design_info.get("maskingInfo", {})
    snap.masking = masking_info.get("masking", "")
    snap.phase   = design.get("phases", [])

    # Overall status
    snap.overall_status = status.get("overallStatus", "")

    # Eligibility (first 500 chars for amendment detection)
    snap.eligibility_criteria = elig.get("eligibilityCriteria", "")[:500]

    return snap


# ── Full history builder ──────────────────────────────────────────────────────
def build_trial_history(nct_id: str) -> list[ProtocolSnapshot]:
    """
    Fetch and parse all historical versions of a trial.
    Returns list of ProtocolSnapshot objects sorted oldest→newest.
    Falls back to just the current record if history unavailable.
    """
    log.info(f"Fetching history: {nct_id}")
    snapshots = []

    # Try to get version history
    versions = fetch_history_versions(nct_id)

    if versions:
        for v in versions:
            version_number = v.get("version", 0)
            version_date   = v.get("date", "")
            record = fetch_version_record(nct_id, version_number)
            if record:
                snap = parse_protocol_snapshot(
                    nct_id, version_number, version_date, record
                )
                snapshots.append(snap)
            time.sleep(0.3)
        log.info(f"  {nct_id}: {len(snapshots)} historical versions")
    else:
        # History endpoint unavailable — use current record only
        record = fetch_current_record(nct_id)
        if record:
            snap = parse_protocol_snapshot(nct_id, 1, date.today().strftime("%Y-%m-%d"), record)
            snapshots.append(snap)
        log.debug(f"  {nct_id}: history unavailable, using current record only")

    return snapshots
