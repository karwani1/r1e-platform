"""
R1E Scanner — Module 4c: HTML Email Renderer
Produces two email types:
  1. Daily digest  — full watchlist ranked by composite score
  2. Event alert   — single-trigger notification for intraday events
  3. IC memo email — extended thesis for names hitting ≥8.5

Uses Jinja2 for templating. All styles are inline (Gmail compatibility).
"""

import math
import logging
from datetime import datetime
from typing import Optional

import pandas as pd
from jinja2 import Environment, BaseLoader

from module4.event_detector import Alert

log = logging.getLogger("r1e.renderer")


# ── Colour palette (matches R¹E brand) ───────────────────────────────────────
COLORS = {
    "bg":           "#FFFFFF",
    "surface":      "#F8F7F4",
    "border":       "#E8E6DF",
    "text_primary": "#1A1A18",
    "text_muted":   "#6B6A64",
    "accent":       "#2563EB",       # blue
    "strong_buy":   "#059669",       # green
    "buy":          "#0284C7",       # blue
    "watch":        "#D97706",       # amber
    "neutral":      "#6B7280",       # gray
    "avoid":        "#DC2626",       # red
    "score_high":   "#059669",
    "score_mid":    "#D97706",
    "score_low":    "#DC2626",
}

RECO_COLORS = {
    "STRONG_BUY": COLORS["strong_buy"],
    "BUY":        COLORS["buy"],
    "WATCH":      COLORS["watch"],
    "NEUTRAL":    COLORS["neutral"],
    "AVOID":      COLORS["avoid"],
}

PRIORITY_COLORS = {
    "HIGH":   COLORS["strong_buy"],
    "MEDIUM": COLORS["watch"],
    "LOW":    COLORS["neutral"],
}


# ── Helpers ───────────────────────────────────────────────────────────────────
def _fmt(val, fmt=".2f", fallback="—"):
    try:
        if val is None or (isinstance(val, float) and math.isnan(val)):
            return fallback
        return format(float(val), fmt)
    except (TypeError, ValueError):
        return fallback

def _pct(val, fallback="—"):
    return _fmt(val, ".0%", fallback)

def _score_color(score: float) -> str:
    if math.isnan(score): return COLORS["neutral"]
    if score >= 7.5: return COLORS["score_high"]
    if score >= 5.0: return COLORS["score_mid"]
    return COLORS["score_low"]

def _score_bar(score: float, max_score: float = 10.0) -> str:
    """Returns an inline HTML progress bar."""
    pct = max(0, min(100, (score / max_score) * 100)) if not math.isnan(score) else 0
    color = _score_color(score)
    return (
        f'<div style="background:{COLORS["border"]};border-radius:3px;height:6px;width:80px;display:inline-block;vertical-align:middle;">'
        f'<div style="background:{color};border-radius:3px;height:6px;width:{pct:.0f}%;"></div>'
        f'</div>'
    )

def _reco_badge(reco: str) -> str:
    color = RECO_COLORS.get(reco, COLORS["neutral"])
    return (
        f'<span style="background:{color};color:#fff;font-size:10px;font-weight:600;'
        f'padding:2px 7px;border-radius:10px;letter-spacing:0.5px;">{reco}</span>'
    )

def _urgency_badge(urgency: str) -> str:
    urg_colors = {"HOT": "#DC2626", "NEAR": "#D97706", "WATCH": "#2563EB", "PIPELINE": "#6B7280"}
    color = urg_colors.get(str(urgency).upper(), "#6B7280")
    return (
        f'<span style="background:{color};color:#fff;font-size:10px;font-weight:500;'
        f'padding:2px 6px;border-radius:10px;">{urgency}</span>'
    )


# ── BASE EMAIL WRAPPER ────────────────────────────────────────────────────────
BASE_TEMPLATE = """<!DOCTYPE html>
<html>
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#F1EFE8;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#F1EFE8;">
<tr><td align="center" style="padding:24px 12px;">
<table width="640" cellpadding="0" cellspacing="0" style="background:#FFFFFF;border-radius:12px;border:1px solid #E8E6DF;max-width:640px;">

<!-- HEADER -->
<tr><td style="padding:28px 32px 20px;border-bottom:1px solid #E8E6DF;">
  <table width="100%"><tr>
    <td><span style="font-size:20px;font-weight:600;color:#1A1A18;letter-spacing:-0.3px;">R¹E Scanner</span>
    <span style="font-size:13px;color:#6B6A64;margin-left:8px;">{{ subtitle }}</span></td>
    <td align="right"><span style="font-size:12px;color:#9CA3AF;">{{ date_str }}</span></td>
  </tr></table>
</td></tr>

<!-- BODY -->
<tr><td style="padding:24px 32px;">
  {{ body }}
</td></tr>

<!-- FOOTER -->
<tr><td style="padding:16px 32px;border-top:1px solid #E8E6DF;background:#F8F7F4;border-radius:0 0 12px 12px;">
  <p style="margin:0;font-size:11px;color:#9CA3AF;">
    R¹E Scanner · Research · Risk · Edge · 
    <a href="{{ ct_url }}" style="color:#2563EB;text-decoration:none;">ClinicalTrials</a> · 
    <a href="https://efts.sec.gov/LATEST/search-index?forms=8-K" style="color:#2563EB;text-decoration:none;">EDGAR</a>
    <br>Generated {{ timestamp }}. Not investment advice. For research purposes only.
  </p>
</td></tr>
</table></td></tr></table>
</body></html>"""


# ── DAILY DIGEST ──────────────────────────────────────────────────────────────
def render_daily_digest(
    scores_df: pd.DataFrame,
    min_score: float = 6.0,
    max_rows: int    = 25,
    highlight_top: int = 5,
) -> tuple[str, str]:
    """
    Render the daily watchlist digest email.
    Returns (subject_line, html_body).
    """
    df = scores_df[scores_df["r1e_composite"] >= min_score].copy()
    df = df.sort_values("r1e_composite", ascending=False).head(max_rows)

    n_strong = (df["recommendation"] == "STRONG_BUY").sum()
    n_buy    = (df["recommendation"] == "BUY").sum()
    n_ic     = df["ic_memo_trigger"].sum() if "ic_memo_trigger" in df.columns else 0

    subject = (
        f"R¹E Daily · {len(df)} names · "
        f"{n_strong} STRONG_BUY · {n_buy} BUY"
        + (f" · {n_ic} IC trigger" if n_ic else "")
    )

    # ── Stats bar ──────────────────────────────────────────────────────────
    stats_html = f"""
<table width="100%" style="background:#F8F7F4;border-radius:8px;border:1px solid #E8E6DF;
       margin-bottom:24px;" cellpadding="0" cellspacing="0">
<tr>
  {_stat_cell("Names", str(len(df)))}
  {_stat_cell("STRONG_BUY", str(n_strong), COLORS["strong_buy"])}
  {_stat_cell("BUY", str(n_buy), COLORS["buy"])}
  {_stat_cell("IC triggers", str(n_ic), COLORS["accent"])}
</tr>
</table>"""

    # ── Priority section (top N) ───────────────────────────────────────────
    top_df    = df.head(highlight_top)
    rest_df   = df.iloc[highlight_top:]

    priority_cards = "".join(_render_ticker_card(row, expanded=True) for _, row in top_df.iterrows())

    # ── Watchlist table (remaining names) ─────────────────────────────────
    table_rows = "".join(_render_ticker_row(row) for _, row in rest_df.iterrows())
    watchlist_table = ""
    if table_rows:
        watchlist_table = f"""
<h3 style="font-size:13px;font-weight:600;color:{COLORS['text_muted']};
    text-transform:uppercase;letter-spacing:0.5px;margin:28px 0 12px;">Watchlist</h3>
<table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">
  <tr style="border-bottom:1px solid {COLORS['border']};">
    <td style="font-size:11px;color:{COLORS['text_muted']};padding:6px 4px;font-weight:500;">Ticker</td>
    <td style="font-size:11px;color:{COLORS['text_muted']};padding:6px 4px;">Score</td>
    <td style="font-size:11px;color:{COLORS['text_muted']};padding:6px 4px;">Reco</td>
    <td style="font-size:11px;color:{COLORS['text_muted']};padding:6px 4px;">Catalyst</td>
    <td style="font-size:11px;color:{COLORS['text_muted']};padding:6px 4px;">PoS gap</td>
    <td style="font-size:11px;color:{COLORS['text_muted']};padding:6px 4px;">EV</td>
    <td style="font-size:11px;color:{COLORS['text_muted']};padding:6px 4px;">IV rank</td>
  </tr>
  {table_rows}
</table>"""

    body = f"""
<h2 style="font-size:16px;font-weight:600;color:{COLORS['text_primary']};margin:0 0 16px;">
  Priority opportunities</h2>
{stats_html}
{priority_cards}
{watchlist_table}"""

    env  = Environment(loader=BaseLoader())
    tmpl = env.from_string(BASE_TEMPLATE)
    html = tmpl.render(
        subtitle="Daily Watchlist",
        date_str=datetime.today().strftime("%A, %d %b %Y"),
        body=body,
        timestamp=datetime.now().strftime("%Y-%m-%d %H:%M"),
        ct_url="https://clinicaltrials.gov",
    )
    return subject, html


def _stat_cell(label: str, value: str, color: str = None) -> str:
    val_style = f"color:{color};" if color else f"color:{COLORS['text_primary']};"
    return f"""
<td style="padding:14px 20px;text-align:center;border-right:1px solid {COLORS['border']};">
  <div style="font-size:22px;font-weight:600;{val_style}">{value}</div>
  <div style="font-size:11px;color:{COLORS['text_muted']};margin-top:2px;">{label}</div>
</td>"""


def _render_ticker_card(row: pd.Series, expanded: bool = False) -> str:
    """Expanded card for priority section."""
    ticker  = str(row.get("ticker",""))
    score   = float(row.get("r1e_composite", math.nan) or math.nan)
    reco    = str(row.get("recommendation",""))
    urgency = str(row.get("urgency",""))
    days    = int(row.get("days_to_catalyst", 0) or 0)
    cat_dt  = str(row.get("catalyst_date",""))
    phase   = str(row.get("phase","")).replace("PHASE","Phase ")
    conds   = str(row.get("conditions",""))[:70]
    drugs   = str(row.get("drug_names",""))[:80]
    thesis  = str(row.get("thesis_summary",""))[:300]

    c_score = _fmt(row.get("clinical_score"), ".1f")
    o_score = _fmt(row.get("options_score"),  ".1f")
    m_score = _fmt(row.get("ma_score"),       ".1f")
    k_score = _fmt(row.get("capital_score"),  ".1f")
    pos_gap = _pct(row.get("pos_gap"))
    ev      = _fmt(row.get("ev_long_equity"), ".2f")
    iv_rank = _fmt(row.get("iv_rank_52w"),    ".0f")
    cash    = _fmt(row.get("cash_m"),         ".0f")
    floor_r = _pct(row.get("floor_ratio"))
    nct_url = str(row.get("ct_url",""))

    score_color = _score_color(score)

    return f"""
<div style="border:1px solid {COLORS['border']};border-radius:10px;padding:18px 20px;
            margin-bottom:12px;background:{COLORS['bg']};">
  <table width="100%"><tr>
    <td>
      <span style="font-size:18px;font-weight:700;color:{COLORS['text_primary']};">{ticker}</span>
      <span style="margin-left:8px;">{_reco_badge(reco)}</span>
      <span style="margin-left:6px;">{_urgency_badge(urgency)}</span>
    </td>
    <td align="right">
      <span style="font-size:24px;font-weight:700;color:{score_color};">{_fmt(score, ".1f")}</span>
      <span style="font-size:12px;color:{COLORS['text_muted']};">/10</span>
    </td>
  </tr></table>
  <p style="margin:6px 0 10px;font-size:12px;color:{COLORS['text_muted']};">
    {phase} · {conds} · {days}d to catalyst ({cat_dt})
  </p>
  <p style="margin:0 0 12px;font-size:12px;color:{COLORS['text_muted']};font-style:italic;">{drugs}</p>

  <!-- Score bars -->
  <table style="margin-bottom:12px;" cellpadding="0" cellspacing="0">
    <tr>
      <td style="font-size:11px;color:{COLORS['text_muted']};padding-right:12px;">Clinical {c_score}</td>
      <td>{_score_bar(float(row.get("clinical_score", 0) or 0))}</td>
      <td style="width:16px;"></td>
      <td style="font-size:11px;color:{COLORS['text_muted']};padding-right:12px;">Options {o_score}</td>
      <td>{_score_bar(float(row.get("options_score", 0) or 0))}</td>
    </tr>
    <tr><td colspan="5" style="height:6px;"></td></tr>
    <tr>
      <td style="font-size:11px;color:{COLORS['text_muted']};padding-right:12px;">M&amp;A {m_score}</td>
      <td>{_score_bar(float(row.get("ma_score", 0) or 0))}</td>
      <td></td>
      <td style="font-size:11px;color:{COLORS['text_muted']};padding-right:12px;">Capital {k_score}</td>
      <td>{_score_bar(float(row.get("capital_score", 0) or 0))}</td>
    </tr>
  </table>

  <!-- Key metrics row -->
  <table style="background:{COLORS['surface']};border-radius:6px;width:100%;margin-bottom:12px;"
         cellpadding="6" cellspacing="0">
  <tr>
    <td style="font-size:11px;color:{COLORS['text_muted']};">PoS gap<br>
        <strong style="color:{COLORS['text_primary']};font-size:13px;">{pos_gap}</strong></td>
    <td style="font-size:11px;color:{COLORS['text_muted']};">EV multiple<br>
        <strong style="color:{COLORS['text_primary']};font-size:13px;">{ev}x</strong></td>
    <td style="font-size:11px;color:{COLORS['text_muted']};">IV rank<br>
        <strong style="color:{COLORS['text_primary']};font-size:13px;">{iv_rank}</strong></td>
    <td style="font-size:11px;color:{COLORS['text_muted']};">Cash<br>
        <strong style="color:{COLORS['text_primary']};font-size:13px;">${cash}M</strong></td>
    <td style="font-size:11px;color:{COLORS['text_muted']};">Floor<br>
        <strong style="color:{COLORS['text_primary']};font-size:13px;">{floor_r}</strong></td>
  </tr></table>

  <p style="margin:0;font-size:11px;color:{COLORS['text_muted']};line-height:1.5;">{thesis}</p>
  {'<p style="margin:8px 0 0;"><a href="' + nct_url + '" style="font-size:11px;color:' + COLORS["accent"] + ';text-decoration:none;">View on ClinicalTrials →</a></p>' if nct_url else ''}
</div>"""


def _render_ticker_row(row: pd.Series) -> str:
    """Compact table row for watchlist section."""
    ticker  = str(row.get("ticker",""))
    score   = float(row.get("r1e_composite", math.nan) or math.nan)
    reco    = str(row.get("recommendation",""))
    days    = int(row.get("days_to_catalyst", 0) or 0)
    cat_dt  = str(row.get("catalyst_date",""))[:10]
    pos_gap = _pct(row.get("pos_gap"))
    ev      = _fmt(row.get("ev_long_equity"), ".2f")
    iv_rank = _fmt(row.get("iv_rank_52w"), ".0f")
    color   = _score_color(score)

    return f"""
<tr style="border-bottom:1px solid {COLORS['border']};">
  <td style="padding:9px 4px;font-size:13px;font-weight:600;color:{COLORS['text_primary']};">{ticker}</td>
  <td style="padding:9px 4px;font-size:13px;font-weight:700;color:{color};">{_fmt(score, ".1f")}</td>
  <td style="padding:9px 4px;">{_reco_badge(reco)}</td>
  <td style="padding:9px 4px;font-size:12px;color:{COLORS['text_muted']};">{cat_dt} ({days}d)</td>
  <td style="padding:9px 4px;font-size:12px;color:{COLORS['text_primary']};">{pos_gap}</td>
  <td style="padding:9px 4px;font-size:12px;color:{COLORS['text_primary']};">{ev}x</td>
  <td style="padding:9px 4px;font-size:12px;color:{COLORS['text_primary']};">{iv_rank}</td>
</tr>"""


# ── EVENT ALERT EMAIL ─────────────────────────────────────────────────────────
def render_event_alert(alert: Alert) -> tuple[str, str]:
    """Render a single event alert email. Returns (subject, html)."""
    priority_color = PRIORITY_COLORS.get(alert.priority, COLORS["neutral"])
    trigger_labels = {
        "SCORE_UPGRADE":      "Score upgraded",
        "NEW_BUY_SIGNAL":     "New buy signal",
        "IV_CHEAP_ENTRY":     "IV cheap entry",
        "CATALYST_IMMINENT":  "Catalyst imminent",
        "POS_GAP_WIDENED":    "PoS gap widened",
        "NEW_CATALYST_8K":    "Catalyst 8-K filed",
    }
    label = trigger_labels.get(alert.trigger_type, alert.trigger_type)

    subject = f"⚡ R¹E Alert · {alert.ticker} · {label}"

    # Body lines
    detail_rows = "".join(
        f'<tr><td style="padding:5px 0;font-size:13px;color:{COLORS["text_muted"]};">'
        f'{line}</td></tr>'
        for line in alert.body_lines if line
    )

    body = f"""
<div style="border-left:4px solid {priority_color};padding:14px 18px;
            background:{COLORS['surface']};border-radius:0 8px 8px 0;margin-bottom:20px;">
  <div style="font-size:11px;font-weight:600;color:{priority_color};
              text-transform:uppercase;letter-spacing:0.5px;margin-bottom:4px;">{label}</div>
  <div style="font-size:16px;font-weight:600;color:{COLORS['text_primary']};">{alert.headline}</div>
</div>

<table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:20px;">
  {detail_rows}
</table>

{'<div style="background:#F8F7F4;border-radius:8px;padding:14px;font-size:12px;color:#6B6A64;line-height:1.6;"><strong style=\'color:#1A1A18;\'>Thesis:</strong> ' + alert.thesis[:400] + '</div>' if alert.thesis else ''}

<div style="margin-top:20px;">
  <span style="font-size:13px;font-weight:600;color:{COLORS['text_primary']};margin-right:16px;">
    R¹E composite: {_fmt(alert.current_score, ".1f")}/10
  </span>
  {_reco_badge(alert.current_reco)}
</div>"""

    env  = Environment(loader=BaseLoader())
    tmpl = env.from_string(BASE_TEMPLATE)
    html = tmpl.render(
        subtitle=f"Event Alert · {alert.ticker}",
        date_str=alert.timestamp,
        body=body,
        timestamp=datetime.now().strftime("%Y-%m-%d %H:%M"),
        ct_url="https://clinicaltrials.gov",
    )
    return subject, html


# ── IC MEMO EMAIL ─────────────────────────────────────────────────────────────
def render_ic_memo_email(row: pd.Series) -> tuple[str, str]:
    """
    Extended IC memo email for names hitting ≥8.5 composite.
    Full dimension breakdown + thesis + links.
    Returns (subject, html).
    """
    ticker  = str(row.get("ticker",""))
    score   = float(row.get("r1e_composite", math.nan) or math.nan)
    reco    = str(row.get("recommendation",""))
    subject = f"🎯 R¹E IC Memo · {ticker} · {_fmt(score, '.1f')}/10 · {reco}"

    acquirers = row.get("matched_acquirers", [])
    if isinstance(acquirers, str):
        acquirers = acquirers.strip("[]").replace("'","").split(", ")

    acq_str   = ", ".join(acquirers[:5]) if acquirers else "—"
    collab    = "Yes" if row.get("has_collaboration") else "No"

    body = f"""
<div style="border:2px solid {COLORS['accent']};border-radius:10px;padding:20px;margin-bottom:24px;">
  <div style="display:flex;justify-content:space-between;align-items:center;">
    <span style="font-size:22px;font-weight:700;color:{COLORS['text_primary']};">{ticker}</span>
    <span style="font-size:28px;font-weight:700;color:{_score_color(score)};">{_fmt(score, ".1f")}/10</span>
  </div>
  <div style="margin-top:8px;">{_reco_badge(reco)}</div>
</div>

<h3 style="font-size:12px;font-weight:600;color:{COLORS['text_muted']};
           text-transform:uppercase;letter-spacing:0.5px;margin:0 0 12px;">Dimension scores</h3>
<table width="100%" style="background:{COLORS['surface']};border-radius:8px;
       border:1px solid {COLORS['border']};" cellpadding="10" cellspacing="0">
<tr>
  <td style="font-size:12px;color:{COLORS['text_muted']};border-right:1px solid {COLORS['border']};">
    Clinical PoS quality<br>
    <strong style="font-size:18px;color:{_score_color(float(row.get('clinical_score',0) or 0))};">
      {_fmt(row.get('clinical_score'), '.1f')}/10</strong><br>
    <span style="font-size:11px;color:{COLORS['text_muted']};">{row.get('clinical_notes','')}</span>
  </td>
  <td style="font-size:12px;color:{COLORS['text_muted']};border-right:1px solid {COLORS['border']};">
    Options mispricing<br>
    <strong style="font-size:18px;color:{_score_color(float(row.get('options_score',0) or 0))};">
      {_fmt(row.get('options_score'), '.1f')}/10</strong><br>
    <span style="font-size:11px;color:{COLORS['text_muted']};">{row.get('options_notes','')}</span>
  </td>
  <td style="font-size:12px;color:{COLORS['text_muted']};border-right:1px solid {COLORS['border']};">
    M&amp;A / strategic<br>
    <strong style="font-size:18px;color:{_score_color(float(row.get('ma_score',0) or 0))};">
      {_fmt(row.get('ma_score'), '.1f')}/10</strong><br>
    <span style="font-size:11px;color:{COLORS['text_muted']};">{row.get('ma_notes','')}</span>
  </td>
  <td style="font-size:12px;color:{COLORS['text_muted']};">
    Capital / floor<br>
    <strong style="font-size:18px;color:{_score_color(float(row.get('capital_score',0) or 0))};">
      {_fmt(row.get('capital_score'), '.1f')}/10</strong><br>
    <span style="font-size:11px;color:{COLORS['text_muted']};">{row.get('capital_notes','')}</span>
  </td>
</tr></table>

<h3 style="font-size:12px;font-weight:600;color:{COLORS['text_muted']};
           text-transform:uppercase;letter-spacing:0.5px;margin:24px 0 12px;">Key metrics</h3>
<table width="100%" style="background:{COLORS['surface']};border-radius:8px;
       border:1px solid {COLORS['border']};" cellpadding="8" cellspacing="0">
<tr>
  {_ic_metric("Stock price", f"${_fmt(row.get('stock_price'), '.2f')}")}
  {_ic_metric("Days to catalyst", str(int(row.get('days_to_catalyst',0) or 0)))}
  {_ic_metric("PoS gap", _pct(row.get('pos_gap')))}
  {_ic_metric("EV (equity)", f"{_fmt(row.get('ev_long_equity'), '.2f')}x")}
</tr>
<tr>
  {_ic_metric("IV rank", _fmt(row.get('iv_rank_52w'), '.0f'))}
  {_ic_metric("Cash", f"${_fmt(row.get('cash_m'), '.0f')}M")}
  {_ic_metric("Floor ratio", _pct(row.get('floor_ratio')))}
  {_ic_metric("M&A probability", _pct(row.get('ma_probability')))}
</tr>
<tr>
  {_ic_metric("Collaboration", collab)}
  {_ic_metric("Acquirers", acq_str[:50])}
  {_ic_metric("Catalyst date", str(row.get('catalyst_date',''))[:10])}
  {_ic_metric("Phase", str(row.get('phase','')).replace('PHASE','Phase '))}
</tr>
</table>

<h3 style="font-size:12px;font-weight:600;color:{COLORS['text_muted']};
           text-transform:uppercase;letter-spacing:0.5px;margin:24px 0 12px;">Investment thesis</h3>
<div style="background:{COLORS['surface']};border-radius:8px;border:1px solid {COLORS['border']};
            padding:16px;font-size:13px;color:{COLORS['text_muted']};line-height:1.7;">
  {row.get('thesis_summary','')}
</div>

<div style="margin-top:20px;padding:14px;background:#EFF6FF;border-radius:8px;
            border:1px solid #BFDBFE;">
  <p style="margin:0;font-size:12px;color:#1E40AF;font-weight:500;">
    Next step: Run full R¹E diligence framework — biostatistical forensics, rNPV,
    Bayesian PoS, M&A comparable analysis. This IC memo trigger is the starting point,
    not the final recommendation.
  </p>
</div>

{'<p style="margin-top:16px;"><a href="' + str(row.get('ct_url','')) + '" style="color:' + COLORS["accent"] + ';font-size:12px;text-decoration:none;">View on ClinicalTrials →</a></p>' if row.get('ct_url') else ''}
"""

    env  = Environment(loader=BaseLoader())
    tmpl = env.from_string(BASE_TEMPLATE)
    html = tmpl.render(
        subtitle=f"IC Memo · {ticker}",
        date_str=datetime.today().strftime("%A, %d %b %Y"),
        body=body,
        timestamp=datetime.now().strftime("%Y-%m-%d %H:%M"),
        ct_url=str(row.get("ct_url","https://clinicaltrials.gov")),
    )
    return subject, html


def _ic_metric(label: str, value: str) -> str:
    return (
        f'<td style="font-size:11px;color:{COLORS["text_muted"]};'
        f'border-right:1px solid {COLORS["border"]};padding:8px 12px;">'
        f'{label}<br><strong style="font-size:13px;color:{COLORS["text_primary"]};">{value}</strong></td>'
    )
