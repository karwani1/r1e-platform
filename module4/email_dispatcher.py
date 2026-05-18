"""
R1E Scanner — Module 4d: Email Dispatcher
Handles actual SMTP delivery with TLS, retry logic, and send receipts.
"""

import logging
import smtplib
import ssl
import time
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Optional

from module4.config import CONFIG, EmailConfig

log = logging.getLogger("r1e.dispatcher")

SEND_LOG = Path(CONFIG.log_dir) / "sent_emails.log"


def _log_sent(recipients: list, subject: str, status: str):
    Path(CONFIG.log_dir).mkdir(exist_ok=True)
    with open(SEND_LOG, "a") as f:
        f.write(f"{datetime.now().isoformat()} | {status} | {','.join(recipients)} | {subject}\n")


def build_message(
    subject: str,
    html_body: str,
    recipients: list[str],
    config: EmailConfig = None,
) -> MIMEMultipart:
    if config is None:
        config = CONFIG.email

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = f"{config.sender_name} <{config.sender_addr}>"
    msg["To"]      = ", ".join(recipients)

    # Plain text fallback
    plain = "R¹E Scanner — please view this email in an HTML-capable client."
    msg.attach(MIMEText(plain,     "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html",  "utf-8"))
    return msg


def send_email(
    subject:    str,
    html_body:  str,
    recipients: list[str],
    config:     EmailConfig = None,
    max_retries: int = 3,
    retry_delay: float = 5.0,
) -> bool:
    """
    Send an HTML email via SMTP with TLS.
    Returns True on success, False on failure.
    """
    if config is None:
        config = CONFIG.email

    if not recipients:
        log.warning("No recipients configured — skipping send")
        return False

    # Validate credentials are set
    if config.smtp_password in ("your_app_password_here", "", None):
        log.error(
            "SMTP credentials not configured.\n"
            "Set SMTP_USER and SMTP_PASSWORD environment variables, or\n"
            "edit module4/config.py with your Gmail app password."
        )
        return False

    msg = build_message(subject, html_body, recipients, config)

    for attempt in range(1, max_retries + 1):
        try:
            ctx = ssl.create_default_context()
            with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=30) as server:
                server.ehlo()
                if config.use_tls:
                    server.starttls(context=ctx)
                    server.ehlo()
                server.login(config.smtp_user, config.smtp_password)
                server.sendmail(config.smtp_user, recipients, msg.as_string())

            log.info(f"Email sent → {recipients} | {subject[:60]}")
            _log_sent(recipients, subject, "OK")
            return True

        except smtplib.SMTPAuthenticationError as e:
            log.error(f"SMTP authentication failed: {e}")
            log.error("Check your Gmail app password — see module4/config.py for setup instructions")
            _log_sent(recipients, subject, f"AUTH_FAIL: {e}")
            return False  # No point retrying auth errors

        except Exception as e:
            log.warning(f"Send attempt {attempt}/{max_retries} failed: {e}")
            if attempt < max_retries:
                time.sleep(retry_delay)
            else:
                log.error(f"Email delivery failed after {max_retries} attempts: {e}")
                _log_sent(recipients, subject, f"FAIL: {e}")
                return False

    return False


def send_daily_digest(scores_df, config: EmailConfig = None):
    """Render and send the daily digest email."""
    from module4.email_renderer import render_daily_digest
    from module4.config import CONFIG

    if config is None:
        config = CONFIG.email

    thresh = CONFIG.thresholds
    subject, html = render_daily_digest(
        scores_df,
        min_score=thresh.min_composite_for_watchlist,
        max_rows=thresh.max_tickers_in_digest,
        highlight_top=thresh.max_tickers_highlighted,
    )
    return send_email(subject, html, config.digest_recipients, config)


def send_event_alert(alert, config: EmailConfig = None):
    """Render and send a single event alert email."""
    from module4.email_renderer import render_event_alert

    if config is None:
        config = CONFIG.email

    subject, html = render_event_alert(alert)
    return send_email(subject, html, config.alert_recipients, config)


def send_ic_memo(row, config: EmailConfig = None):
    """Render and send an IC memo trigger email."""
    from module4.email_renderer import render_ic_memo_email

    if config is None:
        config = CONFIG.email

    subject, html = render_ic_memo_email(row)
    return send_email(subject, html, config.digest_recipients, config)


def preview_digest_html(scores_df, output_path: str = "data/preview_digest.html"):
    """
    Save the daily digest as a local HTML file for previewing in a browser.
    Use this to test your email template before enabling live SMTP sends.
    """
    from module4.email_renderer import render_daily_digest
    from module4.config import CONFIG

    _, html = render_daily_digest(
        scores_df,
        min_score=CONFIG.thresholds.min_composite_for_watchlist,
        max_rows=CONFIG.thresholds.max_tickers_in_digest,
        highlight_top=CONFIG.thresholds.max_tickers_highlighted,
    )
    Path(output_path).write_text(html, encoding="utf-8")
    log.info(f"Digest preview saved → {output_path}")
    print(f"Open in browser: file://{Path(output_path).resolve()}")
    return output_path
