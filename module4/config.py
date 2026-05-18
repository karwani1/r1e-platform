"""
R1E Scanner — Module 4a: Alert Configuration
All email and scheduling settings in one file.

SETUP INSTRUCTIONS
──────────────────
1. Copy this file and rename it config_local.py (it's gitignored).
2. Fill in your real credentials there.
3. Or set environment variables — the config reads those first.

Gmail app password setup (recommended — avoids 2FA issues):
  1. Google Account → Security → 2-Step Verification → ON
  2. Google Account → Security → App passwords
  3. Create app password for "Mail" → copy the 16-char password
  4. Set SMTP_PASSWORD env var to that password

Supported SMTP providers:
  Gmail:   smtp.gmail.com:587  (TLS)
  Outlook: smtp.office365.com:587
  Zoho:    smtp.zoho.com:587
  Custom:  any SMTP with TLS/SSL
"""

import os
from dataclasses import dataclass, field


@dataclass
class EmailConfig:
    # ── Sender credentials ────────────────────────────────────────────────
    smtp_host:     str  = os.getenv("SMTP_HOST",     "smtp.gmail.com")
    smtp_port:     int  = int(os.getenv("SMTP_PORT", "587"))
    smtp_user:     str  = os.getenv("SMTP_USER",     "your_email@gmail.com")
    smtp_password: str  = os.getenv("SMTP_PASSWORD", "your_app_password_here")
    use_tls:       bool = True

    # ── Recipients ────────────────────────────────────────────────────────
    # Daily digest goes to all addresses in this list
    digest_recipients: list = field(default_factory=lambda: [
        os.getenv("DIGEST_EMAIL", "your_email@gmail.com"),
    ])

    # Intraday event alerts go here (can be same or different — e.g. phone SMS gateway)
    alert_recipients: list = field(default_factory=lambda: [
        os.getenv("ALERT_EMAIL", "your_email@gmail.com"),
        # Add SMS gateway for urgent alerts, e.g.:
        # "6505551234@tmomail.net"   (T-Mobile)
        # "6505551234@vtext.com"     (Verizon)
    ])

    # ── Sender display name ───────────────────────────────────────────────
    sender_name:   str  = "R¹E Scanner"
    sender_addr:   str  = os.getenv("SMTP_USER", "your_email@gmail.com")

    # Subject line prefixes
    digest_subject_prefix: str = "R¹E Daily Watchlist"
    alert_subject_prefix:  str = "⚡ R¹E Alert"
    ic_memo_subject_prefix: str = "🎯 R¹E IC Memo Trigger"


@dataclass
class ScheduleConfig:
    # ── Daily digest ──────────────────────────────────────────────────────
    # Runs once per day. Time is local machine time (Dubai = UTC+4).
    digest_time:        str  = "06:30"    # HH:MM 24hr format
    digest_enabled:     bool = True

    # ── Intraday event scan ───────────────────────────────────────────────
    # Checks for event triggers at this interval during market hours.
    intraday_interval_minutes: int  = 60
    intraday_enabled:          bool = True

    # Market hours (local time) — scanner only fires intraday alerts during these
    market_open:   str  = "14:30"   # 14:30 Dubai = 09:30 NY
    market_close:  str  = "21:00"   # 21:00 Dubai = 16:00 NY

    # Weekend suppression — don't send on Sat/Sun
    suppress_weekends: bool = True


@dataclass
class AlertThresholds:
    # ── Score thresholds ─────────────────────────────────────────────────
    min_composite_for_watchlist: float = 6.0    # only names >= this appear in digest
    min_composite_for_highlight: float = 7.5    # highlighted at top of digest
    ic_memo_trigger:             float = 8.5    # triggers full IC memo email

    # ── Event alert thresholds ────────────────────────────────────────────
    score_upgrade_delta:   float = 0.5     # alert if composite rises by >= this
    pos_gap_widen_delta:   float = 0.05    # alert if pos_gap widens by >= 5pp
    iv_rank_spike_ceiling: float = 20.0    # alert if IV rank drops BELOW this (cheap options)
    catalyst_imminent_days: int  = 60      # alert when days_to_catalyst crosses below this

    # ── Digest settings ───────────────────────────────────────────────────
    max_tickers_in_digest:    int = 25     # top N names in daily email
    max_tickers_highlighted:  int = 5      # top N in the "Priority" section
    include_neutral:          bool = False # include NEUTRAL names in digest


@dataclass
class ScannerConfig:
    email:      EmailConfig     = field(default_factory=EmailConfig)
    schedule:   ScheduleConfig  = field(default_factory=ScheduleConfig)
    thresholds: AlertThresholds = field(default_factory=AlertThresholds)

    # ── Data paths ────────────────────────────────────────────────────────
    data_dir:    str = "data"
    history_dir: str = "data/history"
    log_dir:     str = "logs"


# Singleton — import this everywhere in Module 4
CONFIG = ScannerConfig()
