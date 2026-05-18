"""
R1E Scanner — Module 4e: Scheduler & Pipeline Orchestrator
Ties everything together:
  - 06:30 daily: run full pipeline (M1 + M2 + M3) → send digest + IC memos
  - Every 60 min during market hours: run M2 + M3 → detect events → send alerts

Run as a persistent process:
    python run_scanner.py --module 4

Or as a one-shot (for testing / cron via system crontab):
    python run_scanner.py --module 4 --once

System crontab (if you prefer OS-level scheduling):
    30 6 * * 1-5 cd /path/to/r1e_scanner && python run_scanner.py --module 4 --once
    0 * * * 1-5  cd /path/to/r1e_scanner && python run_scanner.py --module 4 --once --intraday
"""

import logging
import time
import sys
from datetime import datetime, date
from pathlib import Path

import schedule
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from module4.config import CONFIG
from module4.event_detector import detect_all_events, save_snapshot
from module4.email_dispatcher import (
    send_daily_digest, send_event_alert, send_ic_memo, preview_digest_html
)

log = logging.getLogger("r1e.scheduler")

DATA_DIR = Path(CONFIG.data_dir)


# ── Pipeline runners ──────────────────────────────────────────────────────────
def run_full_pipeline(manual_overrides: dict = None) -> pd.DataFrame:
    """
    Runs Modules 1 → 2 → 3 in sequence and returns the final scores DataFrame.
    Used for the daily morning run.
    """
    log.info("Starting full pipeline (M1 + M2 + M3)...")

    # Module 1: universe refresh
    try:
        from module1.universe_merger import run_module1
        run_module1()
    except Exception as e:
        log.error(f"Module 1 failed: {e}")
        return _load_last_scores()

    # Module 2: options refresh
    try:
        from module2.run_module2 import run_module2
        run_module2(skip_iv_rank=False)
    except Exception as e:
        log.warning(f"Module 2 failed (will use last options data): {e}")

    # Module 3: composite scoring
    try:
        from module3.run_module3 import run_module3
        scores_df = run_module3(manual_overrides=manual_overrides or {})
        return scores_df
    except Exception as e:
        log.error(f"Module 3 failed: {e}")
        return _load_last_scores()


def run_options_and_score(manual_overrides: dict = None) -> pd.DataFrame:
    """
    Runs Modules 2 + 3 only (faster intraday refresh — no universe scrape).
    """
    log.info("Intraday refresh (M2 + M3)...")

    try:
        from module2.run_module2 import run_module2
        run_module2(skip_iv_rank=True)   # skip IV rank on intraday for speed
    except Exception as e:
        log.warning(f"Module 2 intraday failed: {e}")

    try:
        from module3.run_module3 import run_module3
        return run_module3(manual_overrides=manual_overrides or {})
    except Exception as e:
        log.error(f"Module 3 intraday failed: {e}")
        return _load_last_scores()


def _load_last_scores() -> pd.DataFrame:
    p = DATA_DIR / "scores.csv"
    if p.exists():
        df = pd.read_csv(p)
        log.info(f"Loaded last scores: {len(df)} rows")
        return df
    return pd.DataFrame()


# ── Job functions ─────────────────────────────────────────────────────────────
def daily_digest_job(manual_overrides: dict = None):
    """
    Morning job: full pipeline → digest email + IC memos.
    Fires at configured digest_time (default 06:30).
    """
    if _is_weekend() and CONFIG.schedule.suppress_weekends:
        log.info("Weekend — skipping daily digest")
        return

    log.info("=== DAILY DIGEST JOB ===")

    scores_df = run_full_pipeline(manual_overrides)
    if scores_df.empty:
        log.error("No scores produced — skipping email send")
        return

    # Detect events vs yesterday (saves snapshot as side effect)
    alerts = detect_all_events(scores_df)

    # Send main digest
    ok = send_daily_digest(scores_df)
    log.info(f"Digest {'sent' if ok else 'FAILED'}")

    # Send IC memo emails for triggers
    ic_triggers = scores_df[scores_df.get("ic_memo_trigger", False) == True] if "ic_memo_trigger" in scores_df.columns else pd.DataFrame()
    for _, row in ic_triggers.iterrows():
        ok = send_ic_memo(row)
        log.info(f"IC memo {row.get('ticker','')} {'sent' if ok else 'FAILED'}")

    # Send any HIGH priority event alerts discovered during morning run
    high_alerts = [a for a in alerts if a.priority == "HIGH"]
    for alert in high_alerts:
        ok = send_event_alert(alert)
        log.info(f"Alert {alert.trigger_type}/{alert.ticker} {'sent' if ok else 'FAILED'}")

    log.info(f"Daily job complete — {len(scores_df)} names scored, {len(ic_triggers)} IC memos, {len(high_alerts)} alerts")


def intraday_event_job(manual_overrides: dict = None):
    """
    Intraday job: options refresh → event detection → send alerts.
    Fires every N minutes during market hours (default: every 60 min).
    """
    if not _is_market_hours():
        log.debug("Outside market hours — skipping intraday scan")
        return
    if _is_weekend() and CONFIG.schedule.suppress_weekends:
        return

    log.info("=== INTRADAY EVENT SCAN ===")

    scores_df = run_options_and_score(manual_overrides)
    if scores_df.empty:
        return

    alerts = detect_all_events(scores_df)
    sent = 0
    for alert in alerts:
        ok = send_event_alert(alert)
        if ok:
            sent += 1

    if alerts:
        log.info(f"Intraday: {len(alerts)} alerts detected, {sent} sent")
    else:
        log.info("Intraday: no alerts triggered")


# ── Helpers ───────────────────────────────────────────────────────────────────
def _is_weekend() -> bool:
    return date.today().weekday() >= 5  # 5=Sat, 6=Sun


def _is_market_hours() -> bool:
    now_str = datetime.now().strftime("%H:%M")
    return CONFIG.schedule.market_open <= now_str <= CONFIG.schedule.market_close


# ── Main scheduler loop ───────────────────────────────────────────────────────
def run_scheduler(manual_overrides: dict = None):
    """
    Start the persistent scheduler.
    Registers both daily and intraday jobs and loops forever.
    """
    cfg = CONFIG.schedule
    log.info("=== R¹E Scanner Scheduler Starting ===")
    log.info(f"Daily digest: {cfg.digest_time}")
    log.info(f"Intraday scan: every {cfg.intraday_interval_minutes} min during {cfg.market_open}–{cfg.market_close}")

    if cfg.digest_enabled:
        schedule.every().day.at(cfg.digest_time).do(daily_digest_job, manual_overrides=manual_overrides)
        log.info(f"Registered: daily digest at {cfg.digest_time}")

    if cfg.intraday_enabled:
        schedule.every(cfg.intraday_interval_minutes).minutes.do(intraday_event_job, manual_overrides=manual_overrides)
        log.info(f"Registered: intraday scan every {cfg.intraday_interval_minutes} min")

    log.info("Scheduler running. Press Ctrl+C to stop.")
    while True:
        schedule.run_pending()
        time.sleep(30)


# ── One-shot modes (for testing and cron) ────────────────────────────────────
def run_once_digest(manual_overrides: dict = None, preview_only: bool = False):
    """Run the full pipeline and send (or preview) the digest once, then exit."""
    scores_df = run_full_pipeline(manual_overrides)
    if scores_df.empty:
        log.error("No scores — cannot send digest")
        return

    if preview_only:
        path = preview_digest_html(scores_df)
        print(f"\nDigest preview: file://{Path(path).resolve()}")
    else:
        detect_all_events(scores_df)   # save snapshot
        send_daily_digest(scores_df)
        ic = scores_df[scores_df.get("ic_memo_trigger", False) == True] if "ic_memo_trigger" in scores_df.columns else pd.DataFrame()
        for _, row in ic.iterrows():
            send_ic_memo(row)


def run_once_intraday(manual_overrides: dict = None):
    """Run one intraday scan and send any alerts, then exit."""
    scores_df = run_options_and_score(manual_overrides)
    if scores_df.empty:
        return
    alerts = detect_all_events(scores_df)
    for alert in alerts:
        send_event_alert(alert)
    log.info(f"Intraday one-shot: {len(alerts)} alerts")


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(Path(CONFIG.log_dir) / "scanner.log"),
        ]
    )
    run_scheduler()
