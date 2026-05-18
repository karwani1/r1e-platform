"""
R1E Scanner — Module 4b: Event Detector
Compares today's scores.csv against yesterday's snapshot to detect
meaningful changes that warrant an intraday alert email.

Six trigger types:
  SCORE_UPGRADE      composite rises >= 0.5 vs prior run
  NEW_BUY_SIGNAL     name enters BUY or STRONG_BUY for the first time
  IV_CHEAP_ENTRY     iv_rank_52w drops below 20 on a watchlist name
  CATALYST_IMMINENT  days_to_catalyst crosses below 60
  POS_GAP_WIDENED    pos_gap widens by >= 5pp vs prior run
  NEW_CATALYST_8K    recent_catalyst_8k flips to True on a scored name

Each detected event becomes an Alert object that Module 4d sends.
History snapshots are persisted in data/history/ as YYYY-MM-DD_scores.csv.
"""

import logging
import math
import shutil
from dataclasses import dataclass, field
from datetime import datetime, date
from pathlib import Path
from typing import Optional

import pandas as pd

from module4.config import CONFIG, AlertThresholds

log = logging.getLogger("r1e.events")

DATA_DIR    = Path(CONFIG.data_dir)
HISTORY_DIR = Path(CONFIG.history_dir)


# ── Alert data structure ──────────────────────────────────────────────────────
@dataclass
class Alert:
    trigger_type:   str          # one of the six types above
    ticker:         str
    timestamp:      str          = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M"))
    priority:       str          = "MEDIUM"    # HIGH / MEDIUM / LOW
    subject_suffix: str          = ""
    headline:       str          = ""          # one-line summary for subject
    body_lines:     list         = field(default_factory=list)  # detail lines for email body

    # Raw values for template rendering
    current_score:  float        = math.nan
    prior_score:    float        = math.nan
    current_reco:   str          = ""
    prior_reco:     str          = ""
    pos_gap:        float        = math.nan
    ev:             float        = math.nan
    iv_rank:        float        = math.nan
    days_to_catalyst: int        = 0
    stock_price:    float        = math.nan
    thesis:         str          = ""


# ── History management ────────────────────────────────────────────────────────
def save_snapshot(scores_df: pd.DataFrame) -> Path:
    """Save today's scores as a dated snapshot in data/history/."""
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    today   = date.today().strftime("%Y-%m-%d")
    out     = HISTORY_DIR / f"{today}_scores.csv"
    scores_df.to_csv(out, index=False)
    log.debug(f"Snapshot saved: {out}")
    return out


def load_prior_snapshot(lookback_days: int = 1) -> Optional[pd.DataFrame]:
    """
    Load the most recent prior snapshot for delta comparison.
    Looks back up to lookback_days to handle weekends / missed runs.
    """
    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today()

    for delta in range(1, lookback_days + 3):
        candidate = today.replace(day=today.day)  # base
        try:
            from datetime import timedelta
            candidate_date = today - timedelta(days=delta)
            path = HISTORY_DIR / f"{candidate_date.strftime('%Y-%m-%d')}_scores.csv"
            if path.exists():
                df = pd.read_csv(path)
                log.debug(f"Prior snapshot loaded: {path} ({len(df)} rows)")
                return df
        except Exception as e:
            log.debug(f"History load error delta={delta}: {e}")

    log.info("No prior snapshot found — first run, no deltas to compute")
    return None


def build_lookup(df: pd.DataFrame) -> dict:
    """Return {ticker: row_series} for fast lookup."""
    if df is None or df.empty:
        return {}
    if "ticker" not in df.columns:
        return {}
    return {row["ticker"]: row for _, row in df.iterrows()}


# ── Individual trigger detectors ──────────────────────────────────────────────
def detect_score_upgrades(
    today_df: pd.DataFrame,
    prior_lookup: dict,
    thresh: AlertThresholds,
) -> list[Alert]:
    alerts = []
    for _, row in today_df.iterrows():
        ticker = row.get("ticker", "")
        curr   = float(row.get("r1e_composite", math.nan) or math.nan)
        if math.isnan(curr):
            continue

        prior_row = prior_lookup.get(ticker)
        if prior_row is None:
            continue
        prev = float(prior_row.get("r1e_composite", math.nan) or math.nan)
        if math.isnan(prev):
            continue

        delta = curr - prev
        if delta >= thresh.score_upgrade_delta:
            a = Alert(
                trigger_type="SCORE_UPGRADE",
                ticker=ticker,
                priority="HIGH" if curr >= 8.0 else "MEDIUM",
                headline=f"{ticker} score upgraded {prev:.1f} → {curr:.1f} (+{delta:.1f})",
                current_score=curr, prior_score=prev,
                current_reco=str(row.get("recommendation","")),
                prior_reco=str(prior_row.get("recommendation","")),
                pos_gap=float(row.get("pos_gap", math.nan) or math.nan),
                ev=float(row.get("ev_long_equity", math.nan) or math.nan),
                iv_rank=float(row.get("iv_rank_52w", math.nan) or math.nan),
                days_to_catalyst=int(row.get("days_to_catalyst", 0) or 0),
                stock_price=float(row.get("stock_price", math.nan) or math.nan),
                thesis=str(row.get("thesis_summary","")),
            )
            a.body_lines = [
                f"Score: {prev:.2f} → {curr:.2f} (Δ +{delta:.2f})",
                f"Recommendation: {a.prior_reco} → {a.current_reco}",
                f"Catalyst: {row.get('catalyst_date','')} ({a.days_to_catalyst}d)",
                f"PoS gap: {a.pos_gap:+.0%}" if not math.isnan(a.pos_gap) else "",
                f"EV: {a.ev:.2f}x" if not math.isnan(a.ev) else "",
            ]
            alerts.append(a)
    return alerts


def detect_new_buy_signals(
    today_df: pd.DataFrame,
    prior_lookup: dict,
    thresh: AlertThresholds,
) -> list[Alert]:
    """Fire when a ticker enters BUY or STRONG_BUY tier for the first time."""
    alerts = []
    buy_tier = {"BUY", "STRONG_BUY"}
    for _, row in today_df.iterrows():
        ticker = row.get("ticker","")
        reco   = str(row.get("recommendation",""))
        if reco not in buy_tier:
            continue

        prior_row  = prior_lookup.get(ticker)
        prior_reco = str(prior_row.get("recommendation","")) if prior_row is not None else "NEW"

        if prior_reco not in buy_tier:
            curr = float(row.get("r1e_composite", math.nan) or math.nan)
            a = Alert(
                trigger_type="NEW_BUY_SIGNAL",
                ticker=ticker,
                priority="HIGH" if reco == "STRONG_BUY" else "MEDIUM",
                headline=f"{ticker} enters {reco} — composite {curr:.1f}/10",
                current_score=curr,
                current_reco=reco,
                prior_reco=prior_reco,
                pos_gap=float(row.get("pos_gap", math.nan) or math.nan),
                ev=float(row.get("ev_long_equity", math.nan) or math.nan),
                iv_rank=float(row.get("iv_rank_52w", math.nan) or math.nan),
                days_to_catalyst=int(row.get("days_to_catalyst", 0) or 0),
                stock_price=float(row.get("stock_price", math.nan) or math.nan),
                thesis=str(row.get("thesis_summary","")),
            )
            a.body_lines = [
                f"New signal: {reco} (was: {prior_reco})",
                f"Composite: {curr:.2f}/10",
                f"Clinical: {row.get('clinical_score',0):.1f} | "
                f"Options: {row.get('options_score',0):.1f} | "
                f"M&A: {row.get('ma_score',0):.1f} | "
                f"Capital: {row.get('capital_score',0):.1f}",
                f"Catalyst: {row.get('catalyst_date','')} ({a.days_to_catalyst}d)",
                f"PoS gap: {a.pos_gap:+.0%}" if not math.isnan(a.pos_gap) else "",
            ]
            alerts.append(a)
    return alerts


def detect_iv_cheap_entry(
    today_df: pd.DataFrame,
    prior_lookup: dict,
    thresh: AlertThresholds,
) -> list[Alert]:
    """
    Fire when IV rank drops below the cheap threshold on a watchlist name.
    Only fires if it crossed the threshold (wasn't already below it yesterday).
    """
    alerts = []
    for _, row in today_df.iterrows():
        ticker  = row.get("ticker","")
        score   = float(row.get("r1e_composite", math.nan) or math.nan)
        iv_rank = float(row.get("iv_rank_52w", math.nan) or math.nan)

        if math.isnan(iv_rank) or math.isnan(score):
            continue
        if score < thresh.min_composite_for_watchlist:
            continue  # not on our watchlist
        if iv_rank >= thresh.iv_rank_spike_ceiling:
            continue  # not cheap

        prior_row     = prior_lookup.get(ticker)
        prior_iv_rank = float(prior_row.get("iv_rank_52w", math.nan) or math.nan) if prior_row is not None else math.nan

        # Only alert if it crossed the threshold (or no prior data)
        if not math.isnan(prior_iv_rank) and prior_iv_rank < thresh.iv_rank_spike_ceiling:
            continue  # was already cheap yesterday

        a = Alert(
            trigger_type="IV_CHEAP_ENTRY",
            ticker=ticker,
            priority="HIGH",
            headline=f"{ticker} IV rank {iv_rank:.0f} — historically cheap options, catalyst in {row.get('days_to_catalyst',0)}d",
            current_score=score,
            current_reco=str(row.get("recommendation","")),
            iv_rank=iv_rank,
            days_to_catalyst=int(row.get("days_to_catalyst", 0) or 0),
            stock_price=float(row.get("stock_price", math.nan) or math.nan),
            pos_gap=float(row.get("pos_gap", math.nan) or math.nan),
            ev=float(row.get("ev_long_equity", math.nan) or math.nan),
            thesis=str(row.get("thesis_summary","")),
        )
        avg_iv = float(row.get("avg_iv", math.nan) or math.nan)
        a.body_lines = [
            f"IV rank {iv_rank:.0f} — options cheaper than {100-iv_rank:.0f}% of past year",
            f"Current IV: {avg_iv:.0%}" if not math.isnan(avg_iv) else "",
            f"R¹E composite: {score:.1f}/10 ({a.current_reco})",
            f"Catalyst: {row.get('catalyst_date','')} ({a.days_to_catalyst}d)",
            f"PoS gap: {a.pos_gap:+.0%}" if not math.isnan(a.pos_gap) else "",
            "Tactical: Options cheap heading into binary — consider calls over equity",
        ]
        alerts.append(a)
    return alerts


def detect_catalyst_imminent(
    today_df: pd.DataFrame,
    prior_lookup: dict,
    thresh: AlertThresholds,
) -> list[Alert]:
    """Fire when days_to_catalyst crosses below the imminent threshold."""
    alerts = []
    for _, row in today_df.iterrows():
        ticker = row.get("ticker","")
        days   = int(row.get("days_to_catalyst", 999) or 999)
        score  = float(row.get("r1e_composite", math.nan) or math.nan)

        if math.isnan(score) or score < thresh.min_composite_for_watchlist:
            continue
        if days > thresh.catalyst_imminent_days:
            continue

        prior_row   = prior_lookup.get(ticker)
        prior_days  = int(prior_row.get("days_to_catalyst", 999) or 999) if prior_row is not None else 999

        # Only fire on the crossing, not every day after
        if prior_days <= thresh.catalyst_imminent_days:
            continue

        a = Alert(
            trigger_type="CATALYST_IMMINENT",
            ticker=ticker,
            priority="HIGH",
            headline=f"{ticker} catalyst in {days}d — binary window open",
            current_score=score,
            current_reco=str(row.get("recommendation","")),
            days_to_catalyst=days,
            stock_price=float(row.get("stock_price", math.nan) or math.nan),
            pos_gap=float(row.get("pos_gap", math.nan) or math.nan),
            ev=float(row.get("ev_long_equity", math.nan) or math.nan),
            iv_rank=float(row.get("iv_rank_52w", math.nan) or math.nan),
            thesis=str(row.get("thesis_summary","")),
        )
        a.body_lines = [
            f"Days to catalyst: {days} (crossed below {thresh.catalyst_imminent_days}d threshold)",
            f"Catalyst date: {row.get('catalyst_date','')}",
            f"R¹E composite: {score:.1f}/10 ({a.current_reco})",
            f"EV: {a.ev:.2f}x" if not math.isnan(a.ev) else "",
            f"IV rank: {a.iv_rank:.0f}" if not math.isnan(a.iv_rank) else "",
            f"PoS gap: {a.pos_gap:+.0%}" if not math.isnan(a.pos_gap) else "",
        ]
        alerts.append(a)
    return alerts


def detect_pos_gap_widened(
    today_df: pd.DataFrame,
    prior_lookup: dict,
    thresh: AlertThresholds,
) -> list[Alert]:
    """Fire when PoS gap widens by >= 5pp — market is mispricing more than yesterday."""
    alerts = []
    for _, row in today_df.iterrows():
        ticker    = row.get("ticker","")
        curr_gap  = float(row.get("pos_gap", math.nan) or math.nan)
        score     = float(row.get("r1e_composite", math.nan) or math.nan)

        if math.isnan(curr_gap) or math.isnan(score):
            continue
        if score < thresh.min_composite_for_watchlist:
            continue

        prior_row  = prior_lookup.get(ticker)
        if prior_row is None:
            continue
        prior_gap  = float(prior_row.get("pos_gap", math.nan) or math.nan)
        if math.isnan(prior_gap):
            continue

        delta = curr_gap - prior_gap
        if delta < thresh.pos_gap_widen_delta:
            continue

        a = Alert(
            trigger_type="POS_GAP_WIDENED",
            ticker=ticker,
            priority="MEDIUM",
            headline=f"{ticker} PoS gap widened to {curr_gap:+.0%} (+{delta:.0%} vs yesterday)",
            current_score=score,
            current_reco=str(row.get("recommendation","")),
            pos_gap=curr_gap,
            ev=float(row.get("ev_long_equity", math.nan) or math.nan),
            iv_rank=float(row.get("iv_rank_52w", math.nan) or math.nan),
            days_to_catalyst=int(row.get("days_to_catalyst",0) or 0),
            stock_price=float(row.get("stock_price", math.nan) or math.nan),
            thesis=str(row.get("thesis_summary","")),
        )
        a.body_lines = [
            f"PoS gap: {prior_gap:+.0%} → {curr_gap:+.0%} (Δ {delta:+.0%})",
            f"Market pricing diverging further from R¹E estimate",
            f"EV: {a.ev:.2f}x" if not math.isnan(a.ev) else "",
            f"Stock: ${a.stock_price:.2f}" if not math.isnan(a.stock_price) else "",
        ]
        alerts.append(a)
    return alerts


def detect_new_catalyst_8k(
    today_df: pd.DataFrame,
    prior_lookup: dict,
    thresh: AlertThresholds,
) -> list[Alert]:
    """Fire when a scored name files a catalyst 8-K (recent_catalyst_8k flips True)."""
    alerts = []
    for _, row in today_df.iterrows():
        ticker     = row.get("ticker","")
        has_8k     = bool(row.get("recent_catalyst_8k", False))
        score      = float(row.get("r1e_composite", math.nan) or math.nan)

        if not has_8k:
            continue
        if math.isnan(score) or score < thresh.min_composite_for_watchlist:
            continue

        prior_row    = prior_lookup.get(ticker)
        prior_had_8k = bool(prior_row.get("recent_catalyst_8k", False)) if prior_row is not None else False

        if prior_had_8k:
            continue   # was already flagged yesterday

        a = Alert(
            trigger_type="NEW_CATALYST_8K",
            ticker=ticker,
            priority="HIGH",
            headline=f"{ticker} filed catalyst 8-K — corporate activity detected",
            current_score=score,
            current_reco=str(row.get("recommendation","")),
            days_to_catalyst=int(row.get("days_to_catalyst",0) or 0),
            stock_price=float(row.get("stock_price", math.nan) or math.nan),
            pos_gap=float(row.get("pos_gap", math.nan) or math.nan),
            thesis=str(row.get("thesis_summary","")),
        )
        a.body_lines = [
            "New catalyst 8-K filed — check SEC EDGAR for filing details",
            f"R¹E composite: {score:.1f}/10 ({a.current_reco})",
            f"Catalyst: {row.get('catalyst_date','')} ({a.days_to_catalyst}d)",
            f"Review: https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={row.get('cik','')}&type=8-K",
        ]
        alerts.append(a)
    return alerts


# ── Main detector ─────────────────────────────────────────────────────────────
def detect_all_events(
    today_df: pd.DataFrame,
    thresh: AlertThresholds = None,
) -> list[Alert]:
    """
    Run all six detectors against today's scores vs yesterday's snapshot.
    Returns a list of Alert objects sorted by priority.
    """
    if thresh is None:
        thresh = CONFIG.thresholds

    prior_df     = load_prior_snapshot()
    prior_lookup = build_lookup(prior_df)

    all_alerts: list[Alert] = []
    all_alerts += detect_score_upgrades(today_df, prior_lookup, thresh)
    all_alerts += detect_new_buy_signals(today_df, prior_lookup, thresh)
    all_alerts += detect_iv_cheap_entry(today_df, prior_lookup, thresh)
    all_alerts += detect_catalyst_imminent(today_df, prior_lookup, thresh)
    all_alerts += detect_pos_gap_widened(today_df, prior_lookup, thresh)
    all_alerts += detect_new_catalyst_8k(today_df, prior_lookup, thresh)

    # Sort: HIGH first, then by score descending
    priority_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    all_alerts.sort(key=lambda a: (
        priority_order.get(a.priority, 9),
        -a.current_score if not math.isnan(a.current_score) else 0
    ))

    if all_alerts:
        log.info(f"Event detection: {len(all_alerts)} alerts "
                 f"({sum(1 for a in all_alerts if a.priority=='HIGH')} HIGH, "
                 f"{sum(1 for a in all_alerts if a.priority=='MEDIUM')} MEDIUM)")
    else:
        log.info("Event detection: no alerts triggered")

    # Save today's snapshot after detection
    save_snapshot(today_df)

    return all_alerts
