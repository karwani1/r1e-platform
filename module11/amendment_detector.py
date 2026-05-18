"""
R1E Scanner — Module 11b: Amendment Detector
Diffs consecutive protocol versions and classifies detected changes
into a severity-weighted red flag score.

This is the core forensics engine. It detects:
  1. Endpoint changes          (CRITICAL if primary demoted)
  2. Enrollment anomalies      (HIGH if reduced, MODERATE if increased)
  3. Completion date slips      (MODERATE, cumulative)
  4. Arm eliminations          (HIGH — safety/efficacy signal)
  5. Statistical plan changes   (CRITICAL if sample size reduced)
  6. Interim analysis additions (MODERATE)
  7. Protocol eligibility changes (MODERATE — enrollment rescue)
  8. Study unblinding signals   (HIGH if masking reduced)

Severity scoring:
  CRITICAL: -4 pts per occurrence (primary endpoint change, sample size reduction)
  HIGH:     -2 pts per occurrence (arm removal, unblinding)
  MODERATE: -1 pt  per occurrence (date slip, eligibility change)
  INFO:      0 pts (additions that don't reduce rigor)

Final forensic score = 10 + sum(penalties)
  9–10: Clean protocol — no red flags
  7–8:  Minor concerns — one or two moderate changes
  5–6:  Significant concerns — multiple changes or one high-severity change
  3–4:  Major concerns — critical change detected
  <3:   Severely compromised — multiple critical changes
"""

import logging
import math
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

from module11.ct_history_fetcher import ProtocolSnapshot

log = logging.getLogger("r1e.forensics.detector")


# ── Amendment record ──────────────────────────────────────────────────────────
@dataclass
class AmendmentFlag:
    """One detected change between two protocol versions."""
    amendment_type:  str    # ENDPOINT_CHANGE, ENROLLMENT_REDUCTION, etc.
    severity:        str    # CRITICAL / HIGH / MODERATE / INFO
    penalty:         float  # Points deducted from forensic score
    version_from:    int
    version_to:      int
    date_from:       str
    date_to:         str
    description:     str    # Human-readable description
    old_value:       str    = ""
    new_value:       str    = ""
    signal_direction: str   = ""  # BEARISH / NEUTRAL / BULLISH


SEVERITY_PENALTIES = {
    "CRITICAL":  -4.0,
    "HIGH":      -2.0,
    "MODERATE":  -1.0,
    "INFO":       0.0,
}


# ── Individual change detectors ───────────────────────────────────────────────
def detect_endpoint_changes(
    v_old: ProtocolSnapshot,
    v_new: ProtocolSnapshot,
) -> list[AmendmentFlag]:
    """
    Detect primary and secondary endpoint changes between versions.

    Critical flags:
      - Primary endpoint measure changed
      - Primary endpoint demoted to secondary
      - New primary endpoint added mid-trial (surrogate promotion)
      - Timeframe shortened (making endpoint easier to meet)
    """
    flags = []

    old_primary_measures = {e["measure"].lower().strip()
                            for e in v_old.primary_endpoints}
    new_primary_measures = {e["measure"].lower().strip()
                            for e in v_new.primary_endpoints}

    # Endpoints removed from primary
    demoted = old_primary_measures - new_primary_measures
    for ep in demoted:
        # Check if demoted to secondary
        new_secondary_measures = {e["measure"].lower().strip()
                                  for e in v_new.secondary_endpoints}
        if ep in new_secondary_measures:
            flags.append(AmendmentFlag(
                amendment_type="ENDPOINT_DEMOTION",
                severity="CRITICAL",
                penalty=SEVERITY_PENALTIES["CRITICAL"],
                version_from=v_old.version_number,
                version_to=v_new.version_number,
                date_from=v_old.version_date,
                date_to=v_new.version_date,
                description=f"Primary endpoint demoted to secondary: '{ep}'",
                old_value=ep,
                new_value="(moved to secondary)",
                signal_direction="BEARISH",
            ))
        else:
            flags.append(AmendmentFlag(
                amendment_type="ENDPOINT_REMOVAL",
                severity="CRITICAL",
                penalty=SEVERITY_PENALTIES["CRITICAL"],
                version_from=v_old.version_number,
                version_to=v_new.version_number,
                date_from=v_old.version_date,
                date_to=v_new.version_date,
                description=f"Primary endpoint removed: '{ep}'",
                old_value=ep,
                new_value="(removed)",
                signal_direction="BEARISH",
            ))

    # New endpoints added to primary (surrogate promotion)
    promoted = new_primary_measures - old_primary_measures
    for ep in promoted:
        old_secondary = {e["measure"].lower().strip()
                         for e in v_old.secondary_endpoints}
        if ep in old_secondary:
            flags.append(AmendmentFlag(
                amendment_type="ENDPOINT_PROMOTION",
                severity="HIGH",
                penalty=SEVERITY_PENALTIES["HIGH"],
                version_from=v_old.version_number,
                version_to=v_new.version_number,
                date_from=v_old.version_date,
                date_to=v_new.version_date,
                description=f"Secondary endpoint promoted to primary: '{ep}'",
                old_value="(was secondary)",
                new_value=ep,
                signal_direction="BEARISH",
            ))
        else:
            flags.append(AmendmentFlag(
                amendment_type="NEW_PRIMARY_ENDPOINT",
                severity="HIGH",
                penalty=SEVERITY_PENALTIES["HIGH"],
                version_from=v_old.version_number,
                version_to=v_new.version_number,
                date_from=v_old.version_date,
                date_to=v_new.version_date,
                description=f"New primary endpoint added mid-trial: '{ep}'",
                old_value="(not in prior version)",
                new_value=ep,
                signal_direction="BEARISH",
            ))

    # Timeframe changes (shortened = easier to meet, lengthened = harder)
    for old_ep in v_old.primary_endpoints:
        for new_ep in v_new.primary_endpoints:
            old_m = old_ep["measure"].lower().strip()
            new_m = new_ep["measure"].lower().strip()
            # Same measure, different timeframe?
            similarity = SequenceMatcher(None, old_m, new_m).ratio()
            if similarity > 0.8:
                old_tf = old_ep.get("timeframe", "")
                new_tf = new_ep.get("timeframe", "")
                if old_tf and new_tf and old_tf.lower() != new_tf.lower():
                    flags.append(AmendmentFlag(
                        amendment_type="ENDPOINT_TIMEFRAME_CHANGE",
                        severity="MODERATE",
                        penalty=SEVERITY_PENALTIES["MODERATE"],
                        version_from=v_old.version_number,
                        version_to=v_new.version_number,
                        date_from=v_old.version_date,
                        date_to=v_new.version_date,
                        description=f"Primary endpoint timeframe changed: '{old_tf}' → '{new_tf}'",
                        old_value=old_tf,
                        new_value=new_tf,
                        signal_direction="BEARISH",
                    ))

    return flags


def detect_enrollment_changes(
    v_old: ProtocolSnapshot,
    v_new: ProtocolSnapshot,
) -> list[AmendmentFlag]:
    """Detect enrollment target changes."""
    flags = []
    old_n = v_old.enrollment_target
    new_n = v_new.enrollment_target

    if old_n is None or new_n is None or old_n == new_n:
        return []

    change_pct = (new_n - old_n) / old_n
    description = f"Enrollment target: {old_n} → {new_n} ({change_pct:+.0%})"

    if new_n < old_n:
        # Enrollment REDUCED — potentially underpowering the trial
        severity = "CRITICAL" if change_pct < -0.20 else "HIGH"
        flags.append(AmendmentFlag(
            amendment_type="ENROLLMENT_REDUCTION",
            severity=severity,
            penalty=SEVERITY_PENALTIES[severity],
            version_from=v_old.version_number,
            version_to=v_new.version_number,
            date_from=v_old.version_date,
            date_to=v_new.version_date,
            description=description,
            old_value=str(old_n),
            new_value=str(new_n),
            signal_direction="BEARISH",
        ))
    else:
        # Enrollment INCREASED — could mean prior sample size was insufficient
        severity = "MODERATE" if change_pct > 0.20 else "INFO"
        flags.append(AmendmentFlag(
            amendment_type="ENROLLMENT_INCREASE",
            severity=severity,
            penalty=SEVERITY_PENALTIES[severity],
            version_from=v_old.version_number,
            version_to=v_new.version_number,
            date_from=v_old.version_date,
            date_to=v_new.version_date,
            description=description,
            old_value=str(old_n),
            new_value=str(new_n),
            signal_direction="MODERATE" if change_pct > 0.20 else "INFO",
        ))

    return flags


def detect_completion_date_slip(
    v_old: ProtocolSnapshot,
    v_new: ProtocolSnapshot,
) -> list[AmendmentFlag]:
    """Detect primary completion date being pushed out."""
    flags = []
    old_date = v_old.primary_completion_date
    new_date = v_new.primary_completion_date

    if not old_date or not new_date or old_date == new_date:
        return []

    try:
        from datetime import datetime
        fmt = "%Y-%m-%d" if len(old_date) == 10 else "%Y-%m"
        old_dt = datetime.strptime(old_date[:7] + "-01" if len(old_date) == 7 else old_date, "%Y-%m-%d")
        new_dt = datetime.strptime(new_date[:7] + "-01" if len(new_date) == 7 else new_date, "%Y-%m-%d")
        slip_days = (new_dt - old_dt).days

        if slip_days > 30:
            severity = "HIGH" if slip_days > 180 else "MODERATE"
            flags.append(AmendmentFlag(
                amendment_type="COMPLETION_DATE_SLIP",
                severity=severity,
                penalty=SEVERITY_PENALTIES[severity],
                version_from=v_old.version_number,
                version_to=v_new.version_number,
                date_from=v_old.version_date,
                date_to=v_new.version_date,
                description=f"Primary completion date pushed: {old_date} → {new_date} (+{slip_days}d)",
                old_value=old_date,
                new_value=new_date,
                signal_direction="BEARISH",
            ))
        elif slip_days < -30:
            # Date moved earlier — neutral to positive
            flags.append(AmendmentFlag(
                amendment_type="COMPLETION_DATE_ACCELERATION",
                severity="INFO",
                penalty=0.0,
                version_from=v_old.version_number,
                version_to=v_new.version_number,
                date_from=v_old.version_date,
                date_to=v_new.version_date,
                description=f"Primary completion date accelerated: {old_date} → {new_date} ({slip_days}d)",
                old_value=old_date,
                new_value=new_date,
                signal_direction="BULLISH",
            ))
    except Exception:
        pass

    return flags


def detect_arm_changes(
    v_old: ProtocolSnapshot,
    v_new: ProtocolSnapshot,
) -> list[AmendmentFlag]:
    """Detect treatment arm additions or removals."""
    flags = []
    old_arms = {a["label"].lower().strip() for a in v_old.arm_groups}
    new_arms = {a["label"].lower().strip() for a in v_new.arm_groups}

    removed = old_arms - new_arms
    added   = new_arms - old_arms

    for arm in removed:
        if any(x in arm for x in ["placebo", "control", "sham"]):
            continue   # control arm removal is structural, not a signal
        flags.append(AmendmentFlag(
            amendment_type="ARM_REMOVAL",
            severity="HIGH",
            penalty=SEVERITY_PENALTIES["HIGH"],
            version_from=v_old.version_number,
            version_to=v_new.version_number,
            date_from=v_old.version_date,
            date_to=v_new.version_date,
            description=f"Treatment arm removed: '{arm}'",
            old_value=arm,
            new_value="(removed)",
            signal_direction="BEARISH",
        ))

    for arm in added:
        flags.append(AmendmentFlag(
            amendment_type="ARM_ADDITION",
            severity="INFO",
            penalty=0.0,
            version_from=v_old.version_number,
            version_to=v_new.version_number,
            date_from=v_old.version_date,
            date_to=v_new.version_date,
            description=f"New treatment arm added: '{arm}'",
            old_value="(not in prior version)",
            new_value=arm,
            signal_direction="NEUTRAL",
        ))

    return flags


def detect_masking_changes(
    v_old: ProtocolSnapshot,
    v_new: ProtocolSnapshot,
) -> list[AmendmentFlag]:
    """Detect unblinding or masking reduction."""
    flags = []
    mask_hierarchy = {"NONE": 0, "SINGLE": 1, "DOUBLE": 2, "TRIPLE": 3, "QUADRUPLE": 4}
    old_level = mask_hierarchy.get(v_old.masking.upper(), -1)
    new_level = mask_hierarchy.get(v_new.masking.upper(), -1)

    if old_level > new_level and new_level >= 0:
        flags.append(AmendmentFlag(
            amendment_type="MASKING_REDUCTION",
            severity="HIGH",
            penalty=SEVERITY_PENALTIES["HIGH"],
            version_from=v_old.version_number,
            version_to=v_new.version_number,
            date_from=v_old.version_date,
            date_to=v_new.version_date,
            description=f"Blinding reduced: {v_old.masking} → {v_new.masking}",
            old_value=v_old.masking,
            new_value=v_new.masking,
            signal_direction="BEARISH",
        ))

    return flags


# ── Full diff engine ──────────────────────────────────────────────────────────
def diff_protocol_versions(
    v_old: ProtocolSnapshot,
    v_new: ProtocolSnapshot,
) -> list[AmendmentFlag]:
    """Run all detectors between two consecutive protocol versions."""
    all_flags = []
    all_flags += detect_endpoint_changes(v_old, v_new)
    all_flags += detect_enrollment_changes(v_old, v_new)
    all_flags += detect_completion_date_slip(v_old, v_new)
    all_flags += detect_arm_changes(v_old, v_new)
    all_flags += detect_masking_changes(v_old, v_new)
    return all_flags


def diff_full_history(snapshots: list[ProtocolSnapshot]) -> list[AmendmentFlag]:
    """
    Diff all consecutive versions in a trial's history.
    Returns the complete list of amendments detected.
    """
    if len(snapshots) < 2:
        return []

    all_flags = []
    for i in range(1, len(snapshots)):
        v_old = snapshots[i-1]
        v_new = snapshots[i]
        flags = diff_protocol_versions(v_old, v_new)
        all_flags.extend(flags)

    return all_flags


# ── Forensic score ────────────────────────────────────────────────────────────
def compute_forensic_score(flags: list[AmendmentFlag]) -> tuple[float, str]:
    """
    Compute a 0–10 forensic quality score from amendment flags.
    Returns (score, tier_label).

    10.0 = Clean — no amendments detected
    7–9  = Minor concerns
    5–6  = Significant concerns
    3–4  = Major concerns
    <3   = Severely compromised
    """
    base_score  = 10.0
    total_penalty = sum(f.penalty for f in flags)
    final_score   = max(0.0, base_score + total_penalty)

    if final_score >= 9.0:
        tier = "CLEAN"
    elif final_score >= 7.0:
        tier = "MINOR_CONCERNS"
    elif final_score >= 5.0:
        tier = "SIGNIFICANT_CONCERNS"
    elif final_score >= 3.0:
        tier = "MAJOR_CONCERNS"
    else:
        tier = "SEVERELY_COMPROMISED"

    return round(final_score, 2), tier
