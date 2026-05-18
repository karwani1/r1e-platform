"""
R1E Scanner — Module 7a: Outcome Logger
The ground truth engine. Records every binary catalyst outcome
against every prediction made at the time of scoring.

This is the most important file in the entire system.
Every entry here is a data point that improves the model.

Data model
──────────
When an event resolves (Phase 3 topline, FDA decision, M&A announcement),
you log it here with:
  - ticker
  - outcome type (SUCCESS / FAILURE / PARTIAL / ACQUISITION / CRL / etc.)
  - date of outcome
  - source URL (8-K, press release, FDA calendar)

The logger automatically:
  1. Retrieves the prediction made at the time (from scores.csv history)
  2. Records the R1E PoS estimate, composite score, all sub-scores
  3. Computes the prediction error
  4. Appends to outcomes.csv (permanent record)

Over time outcomes.csv becomes the most valuable asset in R1E —
a verified, timestamped record of prediction accuracy that no
competitor can replicate without running the same system.

Usage
─────
Manual logging (you call this when you see a readout):
    from module7.outcome_logger import log_outcome
    log_outcome("AVIR", "CLINICAL_SUCCESS", "2025-08-15", 
                source_url="https://...", notes="SVR12 met p<0.001")

Automated logging (Module 1 detects catalyst 8-Ks and calls this):
    Runs automatically when recent_catalyst_8k flips and
    outcome keywords are detected in the filing text.
"""

import logging
import math
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

log = logging.getLogger("r1e.calibration.logger")

DATA_DIR     = Path("data")
OUTCOMES_FILE = DATA_DIR / "outcomes.csv"
HISTORY_DIR   = Path("data/history")


# ── Outcome types ─────────────────────────────────────────────────────────────
OUTCOME_TYPES = {
    "CLINICAL_SUCCESS": {
        "binary_success": 1.0,
        "description": "Phase 3 met primary endpoint",
    },
    "CLINICAL_FAILURE": {
        "binary_success": 0.0,
        "description": "Phase 3 failed primary endpoint",
    },
    "PARTIAL": {
        "binary_success": 0.5,
        "description": "Mixed results — secondary met, primary borderline",
    },
    "FDA_APPROVAL": {
        "binary_success": 1.0,
        "description": "NDA/BLA approved",
    },
    "CRL_CMC": {
        "binary_success": 0.7,
        "description": "CRL issued — CMC/manufacturing (fixable)",
    },
    "CRL_EFFICACY": {
        "binary_success": 0.0,
        "description": "CRL issued — efficacy failure",
    },
    "ACQUISITION": {
        "binary_success": 1.0,
        "description": "M&A acquisition announced — strategic optionality realised",
    },
    "DISCONTINUED": {
        "binary_success": 0.0,
        "description": "Program discontinued — clinical failure",
    },
    "DELAYED": {
        "binary_success": None,
        "description": "Catalyst pushed — not a binary outcome yet",
    },
}


# ── Outcome record ────────────────────────────────────────────────────────────
@dataclass
class OutcomeRecord:
    # Identity
    ticker:           str
    outcome_type:     str
    outcome_date:     str
    logged_date:      str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # The binary outcome (0/1/0.5 for partial)
    binary_outcome:   Optional[float] = None

    # R1E predictions AT TIME OF SCORING (retrieved from history)
    r1e_pos_estimate:     float = math.nan   # from Module 2
    r1e_composite:        float = math.nan   # from Module 3 (0-10)
    clinical_score:       float = math.nan
    options_score:        float = math.nan
    ma_score:             float = math.nan
    capital_score:        float = math.nan
    implied_pos_no_ma:    float = math.nan   # market's implied PoS
    pos_gap:              float = math.nan   # our edge vs market

    # Prediction errors
    pos_error:            float = math.nan   # r1e_pos - binary_outcome
    pos_squared_error:    float = math.nan   # (r1e_pos - binary_outcome)^2
    market_pos_error:     float = math.nan   # implied_pos - binary_outcome
    market_squared_error: float = math.nan

    # Context at time of prediction
    days_to_catalyst_at_score: int   = 0
    stock_price_at_score:      float = math.nan
    phase:                     str   = ""
    conditions:                str   = ""
    drug_names:                str   = ""
    catalyst_date:             str   = ""
    was_manual_override:       bool  = False

    # Source and notes
    source_url: str = ""
    notes:      str = ""
    nct_id:     str = ""


# ── History retrieval ─────────────────────────────────────────────────────────
def get_prediction_at_time(
    ticker: str,
    outcome_date: str,
    lookback_window_days: int = 180,
) -> Optional[dict]:
    """
    Retrieve the R1E prediction snapshot closest to (but before) the outcome date.
    Searches data/history/YYYY-MM-DD_scores.csv files.
    Returns the most recent score before the outcome date, or None.
    """
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)

    best_snapshot = None
    best_date     = None

    try:
        from datetime import date, timedelta
        outcome_dt = datetime.strptime(outcome_date, "%Y-%m-%d").date()

        # Search history files
        for snapshot_path in sorted(HISTORY_DIR.glob("*_scores.csv"), reverse=True):
            snap_date_str = snapshot_path.stem.replace("_scores", "")
            try:
                snap_dt = datetime.strptime(snap_date_str, "%Y-%m-%d").date()
            except ValueError:
                continue

            # Only use snapshots BEFORE the outcome
            if snap_dt >= outcome_dt:
                continue
            # Only look back up to lookback_window_days
            if (outcome_dt - snap_dt).days > lookback_window_days:
                break

            try:
                df = pd.read_csv(snapshot_path)
                if "ticker" not in df.columns:
                    continue
                row = df[df["ticker"] == ticker]
                if row.empty:
                    continue

                # Found a valid snapshot — take the most recent one
                if best_date is None or snap_dt > best_date:
                    best_snapshot = row.iloc[0].to_dict()
                    best_date     = snap_dt
                    break   # history is sorted desc, so first match = most recent

            except Exception as e:
                log.debug(f"Error reading {snapshot_path}: {e}")
                continue

    except Exception as e:
        log.warning(f"History retrieval failed for {ticker}: {e}")

    if best_snapshot:
        log.debug(f"Found prediction snapshot for {ticker} from {best_date}")
    else:
        log.debug(f"No historical snapshot found for {ticker} before {outcome_date}")

    return best_snapshot


def get_prediction_from_current(ticker: str) -> Optional[dict]:
    """Fallback: get prediction from current scores.csv."""
    scores_path = DATA_DIR / "scores.csv"
    if not scores_path.exists():
        return None
    try:
        df = pd.read_csv(scores_path)
        row = df[df["ticker"] == ticker]
        if row.empty:
            return None
        return row.iloc[0].to_dict()
    except Exception:
        return None


# ── Core logger ───────────────────────────────────────────────────────────────
def log_outcome(
    ticker:       str,
    outcome_type: str,
    outcome_date: str,
    source_url:   str = "",
    notes:        str = "",
    nct_id:       str = "",
    manual_r1e_pos_at_time: float = None,   # if you know the exact PoS you predicted
) -> OutcomeRecord:
    """
    Log a binary outcome for a ticker.

    This is the primary public interface — call this whenever a catalyst resolves.

    Args:
        ticker:       Stock ticker (e.g. "AVIR")
        outcome_type: One of OUTCOME_TYPES keys (e.g. "CLINICAL_SUCCESS")
        outcome_date: Date of outcome in YYYY-MM-DD format
        source_url:   Link to the 8-K, press release, or FDA announcement
        notes:        Free text notes about the outcome
        nct_id:       ClinicalTrials NCT ID if applicable
        manual_r1e_pos_at_time: If you manually tracked your PoS at time,
                                provide it here for more accurate calibration.
    """
    if outcome_type not in OUTCOME_TYPES:
        raise ValueError(f"Unknown outcome type: {outcome_type}. "
                         f"Valid types: {list(OUTCOME_TYPES.keys())}")

    outcome_config = OUTCOME_TYPES[outcome_type]
    binary_outcome = outcome_config["binary_success"]

    record = OutcomeRecord(
        ticker=ticker,
        outcome_type=outcome_type,
        outcome_date=outcome_date,
        binary_outcome=binary_outcome,
        source_url=source_url,
        notes=notes,
        nct_id=nct_id,
    )

    # Retrieve prediction snapshot
    snapshot = get_prediction_at_time(ticker, outcome_date)
    if snapshot is None:
        snapshot = get_prediction_from_current(ticker)
        log.info(f"{ticker}: using current scores (no historical snapshot found)")

    if snapshot:
        def _f(key): return float(snapshot.get(key, math.nan) or math.nan)
        def _s(key): return str(snapshot.get(key, "") or "")
        def _i(key):
            v = snapshot.get(key)
            try: return int(v) if v and not (isinstance(v,float) and math.isnan(v)) else 0
            except: return 0

        # Use manual override if provided, else use stored estimate
        if manual_r1e_pos_at_time is not None:
            r1e_pos = float(manual_r1e_pos_at_time)
            record.was_manual_override = True
        else:
            r1e_pos = _f("r1e_pos_estimate")

        record.r1e_pos_estimate          = r1e_pos
        record.r1e_composite             = _f("r1e_composite")
        record.clinical_score            = _f("clinical_score")
        record.options_score             = _f("options_score")
        record.ma_score                  = _f("ma_score")
        record.capital_score             = _f("capital_score")
        record.implied_pos_no_ma         = _f("implied_pos_no_ma")
        record.pos_gap                   = _f("pos_gap")
        record.days_to_catalyst_at_score = _i("days_to_catalyst")
        record.stock_price_at_score      = _f("stock_price")
        record.phase                     = _s("phase")
        record.conditions                = _s("conditions")[:80]
        record.drug_names                = _s("drug_names")[:80]
        record.catalyst_date             = _s("catalyst_date")

    # Compute prediction errors (only for definitive outcomes)
    if binary_outcome is not None and not math.isnan(record.r1e_pos_estimate):
        record.pos_error        = round(record.r1e_pos_estimate - binary_outcome, 4)
        record.pos_squared_error = round((record.r1e_pos_estimate - binary_outcome)**2, 4)

    if binary_outcome is not None and not math.isnan(record.implied_pos_no_ma):
        record.market_pos_error      = round(record.implied_pos_no_ma - binary_outcome, 4)
        record.market_squared_error  = round((record.implied_pos_no_ma - binary_outcome)**2, 4)

    # Persist
    _append_outcome(record)

    log.info(
        f"Outcome logged: {ticker} | {outcome_type} | "
        f"R1E predicted {record.r1e_pos_estimate:.0%} | "
        f"Actual: {binary_outcome} | "
        f"Error: {record.pos_error:+.3f}" if not math.isnan(record.pos_error)
        else f"Outcome logged: {ticker} | {outcome_type} | no prediction snapshot"
    )

    return record


def _append_outcome(record: OutcomeRecord):
    """Append outcome record to outcomes.csv."""
    DATA_DIR.mkdir(exist_ok=True)
    new_row = pd.DataFrame([asdict(record)])

    if OUTCOMES_FILE.exists():
        existing = pd.read_csv(OUTCOMES_FILE)
        # Avoid exact duplicates
        combined = pd.concat([existing, new_row], ignore_index=True)
        combined = combined.drop_duplicates(
            subset=["ticker", "outcome_date", "outcome_type"], keep="last"
        )
    else:
        combined = new_row

    combined.to_csv(OUTCOMES_FILE, index=False)


# ── Outcome retrieval ─────────────────────────────────────────────────────────
def load_outcomes(min_n: int = 0) -> pd.DataFrame:
    """Load all logged outcomes. Returns empty DataFrame if file doesn't exist."""
    if not OUTCOMES_FILE.exists():
        return pd.DataFrame()
    df = pd.read_csv(OUTCOMES_FILE)
    # Only return definitive outcomes (not DELAYED)
    df = df[df["outcome_type"] != "DELAYED"].copy()
    if len(df) < min_n:
        return pd.DataFrame()
    return df


def get_outcome_summary() -> dict:
    """Quick summary of logged outcomes."""
    df = load_outcomes()
    if df.empty:
        return {"total": 0, "status": "no outcomes logged yet"}

    return {
        "total":           len(df),
        "successes":       (df["binary_outcome"] == 1.0).sum(),
        "failures":        (df["binary_outcome"] == 0.0).sum(),
        "partial":         (df["binary_outcome"] == 0.5).sum(),
        "with_prediction": df["r1e_pos_estimate"].notna().sum(),
        "date_range":      f"{df['outcome_date'].min()} to {df['outcome_date'].max()}",
        "tickers":         df["ticker"].unique().tolist(),
    }


# ── Bulk logging from known historical events ─────────────────────────────────
def log_known_outcomes():
    """
    Seed the outcomes database with your known historical calls.
    Add your verified pre-bid calls and other outcomes here.
    These bootstrap the calibration loop from day 1.
    """
    known = [
        # Your verified track record — Ventyx/Eli Lilly pre-bid call
        {
            "ticker": "VTYX",
            "outcome_type": "ACQUISITION",
            "outcome_date": "2023-10-02",
            "source_url": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=VTYX&type=8-K",
            "notes": "Eli Lilly acquisition at $1bn — pre-bid call validated",
            "manual_r1e_pos_at_time": 0.72,
        },
        # Tourmaline Bio/Novartis pre-bid call
        {
            "ticker": "TRML",
            "outcome_type": "ACQUISITION",
            "outcome_date": "2024-01-08",
            "source_url": "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=TRML&type=8-K",
            "notes": "Novartis acquisition — pre-bid call validated",
            "manual_r1e_pos_at_time": 0.68,
        },
    ]

    logged = []
    for entry in known:
        try:
            record = log_outcome(**entry)
            logged.append(record)
        except Exception as e:
            log.warning(f"Could not log {entry['ticker']}: {e}")

    log.info(f"Seeded {len(logged)} known historical outcomes")
    return logged
