"""
R¹E Scanner — Module 16c: LP Report Generator
Generates the monthly investor letter with:
  - Portfolio performance vs benchmarks
  - Brier Skill Score progress (the verifiable edge)
  - Strategy attribution
  - Pipeline summary (sanitised for LP consumption)
  - Calibration loop progress
  - Notable calls and outcomes

This is the document that builds institutional credibility over time.
The BSS section is the most important — it is the quantitative proof
that R¹E's PoS estimates are better than base rates and better
than market-implied probabilities.
"""

import math
import logging
from datetime import datetime, date
from pathlib import Path

import pandas as pd

log = logging.getLogger("r1e.lp.report")

DATA_DIR    = Path("data")
REPORTS_DIR = DATA_DIR / "lp_reports"


def generate_lp_report(
    month:          str = None,   # YYYY-MM, defaults to current month
    portfolio_value: float = 1_000_000.0,
    benchmark_return: float = math.nan,  # NBI or RTW comparable
) -> str:
    """Generate monthly LP report HTML."""

    if month is None:
        month = datetime.today().strftime("%Y-%m")
    month_label = datetime.strptime(month + "-01", "%Y-%m-%d").strftime("%B %Y")
    date_str    = datetime.today().strftime("%d %B %Y")

    # ── Load data ─────────────────────────────────────────────────────────────
    # Portfolio history
    history_path = DATA_DIR / "portfolio_history.csv"
    hist_df = pd.read_csv(history_path) if history_path.exists() else pd.DataFrame()

    # Compute returns
    total_return = math.nan
    monthly_return = math.nan
    max_drawdown   = math.nan
    if not hist_df.empty and "nav" in hist_df.columns:
        hist_df = hist_df.sort_values("date")
        first_nav = hist_df["nav"].iloc[0]
        last_nav  = hist_df["nav"].iloc[-1]
        if first_nav > 0:
            total_return = (last_nav - first_nav) / first_nav
        if len(hist_df) >= 2:
            prev_nav = hist_df["nav"].iloc[-2]
            if prev_nav > 0:
                monthly_return = (last_nav - prev_nav) / prev_nav
        if "current_drawdown" in hist_df.columns:
            max_drawdown = hist_df["current_drawdown"].min()

    # Outcomes / Brier score
    outcomes_path = DATA_DIR / "outcomes.csv"
    n_outcomes = 0
    bss_str    = "Insufficient data"
    bss_trend  = ""
    if outcomes_path.exists():
        out_df = pd.read_csv(outcomes_path)
        n_outcomes = len(out_df)
        if n_outcomes >= 10:
            try:
                from module7.brier_engine import compute_all_metrics
                metrics = compute_all_metrics(out_df)
                bss = metrics.bss_r1e
                if not math.isnan(bss):
                    if bss >= 0.20:
                        bss_str = f"BSS {bss:+.4f} — Strong institutional-grade edge"
                        bss_color = "#059669"
                    elif bss >= 0.10:
                        bss_str = f"BSS {bss:+.4f} — Meaningful edge over base rates"
                        bss_color = "#0284C7"
                    elif bss >= 0:
                        bss_str = f"BSS {bss:+.4f} — Marginal edge, building dataset"
                        bss_color = "#D97706"
                    else:
                        bss_str = f"BSS {bss:+.4f} — Below base rate, methodology review"
                        bss_color = "#DC2626"

                    if metrics.is_improving:
                        bss_trend = "↑ Improving vs prior period"
                    else:
                        bss_trend = "→ Stable"
            except Exception:
                pass

    bss_color = "#6B7280"  # default

    # Strategy attribution
    trades_path = DATA_DIR / "portfolio_history.csv"
    strategy_rows = ""
    strategy_data = {
        "M5 Vega expansion":    {"return": math.nan, "n_trades": 0},
        "M6 Post-CRL":          {"return": math.nan, "n_trades": 0},
        "M8 Term structure":    {"return": math.nan, "n_trades": 0},
        "M9 M&A precursor":     {"return": math.nan, "n_trades": 0},
        "M10 Insider timing":   {"return": math.nan, "n_trades": 0},
    }
    for strat, data in strategy_data.items():
        ret_str = f"{data['return']:+.1%}" if not math.isnan(data["return"]) else "—"
        strategy_rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:8px 10px;font-size:13px;'>{strat}</td>
          <td style='padding:8px 10px;font-size:13px;text-align:right;'>{data['n_trades']}</td>
          <td style='padding:8px 10px;font-size:13px;text-align:right;
              color:{"#059669" if not math.isnan(data["return"]) and data["return"]>0 else "#DC2626"};
              font-weight:600;'>{ret_str}</td>
        </tr>"""

    # Pipeline signals (sanitised)
    signals_path = DATA_DIR / "scores.csv"
    pipeline_rows = ""
    if signals_path.exists():
        scores_df = pd.read_csv(signals_path)
        top_scores = scores_df[scores_df["r1e_composite"] >= 7.0].head(8) if "r1e_composite" in scores_df.columns else pd.DataFrame()
        for _, row in top_scores.iterrows():
            comp = float(row.get("r1e_composite", math.nan) or math.nan)
            days = int(row.get("days_to_catalyst", 0) or 0)
            phase = str(row.get("phase",""))
            comp_str = f"{comp:.1f}/10" if not math.isnan(comp) else "—"
            pipeline_rows += f"""
            <tr style='border-bottom:1px solid #E8E6DF;'>
              <td style='padding:8px 10px;font-size:13px;font-weight:600;'>{row.get('ticker','')}</td>
              <td style='padding:8px 10px;font-size:13px;'>{phase}</td>
              <td style='padding:8px 10px;font-size:13px;font-weight:600;color:#059669;'>{comp_str}</td>
              <td style='padding:8px 10px;font-size:13px;'>{days}d</td>
            </tr>"""

    # Notable outcomes
    notable_rows = ""
    if outcomes_path.exists() and n_outcomes > 0:
        out_df_sorted = pd.read_csv(outcomes_path).sort_values("outcome_date", ascending=False).head(5)
        for _, row in out_df_sorted.iterrows():
            outcome = str(row.get("outcome_type",""))
            pos_est = float(row.get("r1e_pos_estimate", math.nan) or math.nan)
            actual  = float(row.get("binary_outcome", math.nan) or math.nan)
            delta   = float(row.get("pos_error", math.nan) or math.nan)
            icon    = "✓" if actual == 1.0 else "✗" if actual == 0.0 else "~"
            color   = "#059669" if actual == 1.0 else "#DC2626" if actual == 0.0 else "#D97706"
            notable_rows += f"""
            <tr style='border-bottom:1px solid #E8E6DF;'>
              <td style='padding:8px 10px;font-size:13px;font-weight:600;'>{row.get('ticker','')}</td>
              <td style='padding:8px 10px;font-size:13px;'>{outcome[:25]}</td>
              <td style='padding:8px 10px;font-size:13px;'>{row.get('outcome_date','')[:10]}</td>
              <td style='padding:8px 10px;font-size:13px;'>{_nan_str(pos_est,'.0%')}</td>
              <td style='padding:8px 10px;font-size:13px;color:{color};font-weight:600;'>{icon}</td>
              <td style='padding:8px 10px;font-size:13px;'>{_nan_str(delta,'+.0%')}</td>
            </tr>"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>R¹E Catalyst Fund — {month_label} LP Report</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, 'Helvetica Neue', Arial, sans-serif;
          background: #F1EFE8; color: #1A1A18; line-height: 1.6; }}
  .page {{ max-width: 820px; margin: 32px auto; background: #fff;
           border-radius: 12px; border: 1px solid #E8E6DF; overflow: hidden; }}
  .header {{ background: #1A1A18; color: #fff; padding: 32px 40px; }}
  .body {{ padding: 32px 40px; }}
  h2 {{ font-size: 13px; font-weight: 600; color: #6B6A64;
        text-transform: uppercase; letter-spacing: 0.06em;
        margin: 28px 0 12px; padding-bottom: 6px;
        border-bottom: 1px solid #E8E6DF; }}
  .metrics {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 24px; }}
  .metric {{ background: #F8F7F4; border-radius: 8px; padding: 16px; text-align: center; }}
  .metric-val {{ font-size: 26px; font-weight: 700; }}
  .metric-lbl {{ font-size: 11px; color: #6B6A64; margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
  th {{ background: #F8F7F4; padding: 8px 10px; text-align: left;
        font-size: 11px; color: #6B6A64; font-weight: 500; }}
  td {{ padding: 9px 10px; font-size: 13px; border-bottom: 1px solid #F3F2EC; }}
  .bss-box {{ background: #F8F7F4; border-radius: 10px; padding: 20px; margin-bottom: 24px; }}
  .footer {{ padding: 20px 40px; background: #F8F7F4;
             border-top: 1px solid #E8E6DF; font-size: 11px; color: #9CA3AF; }}
  .biblical {{ font-style: italic; color: #6B6A64; font-size: 12px; margin-top: 6px; }}
</style>
</head>
<body>
<div class="page">

  <div class="header">
    <div style="font-size:11px;color:#9CA3AF;letter-spacing:0.1em;text-transform:uppercase;margin-bottom:8px;">
      Investor Letter · Confidential
    </div>
    <div style="font-size:26px;font-weight:700;">R¹E Catalyst Fund</div>
    <div style="font-size:16px;color:#D1D5DB;margin-top:4px;">{month_label} — Monthly Report</div>
    <div style="font-size:12px;color:#9CA3AF;margin-top:8px;">{date_str}</div>
  </div>

  <div class="body">

    <h2>Performance Summary</h2>
    <div class="metrics">
      <div class="metric">
        <div class="metric-val" style="color:{'#059669' if not math.isnan(monthly_return) and monthly_return>0 else '#DC2626'}">
          {f"{monthly_return:+.1%}" if not math.isnan(monthly_return) else "—"}
        </div>
        <div class="metric-lbl">Month return</div>
      </div>
      <div class="metric">
        <div class="metric-val" style="color:{'#059669' if not math.isnan(total_return) and total_return>0 else '#DC2626'}">
          {f"{total_return:+.1%}" if not math.isnan(total_return) else "—"}
        </div>
        <div class="metric-lbl">Total return</div>
      </div>
      <div class="metric">
        <div class="metric-val">{f"{benchmark_return:+.1%}" if not math.isnan(benchmark_return) else "—"}</div>
        <div class="metric-lbl">Benchmark (NBI)</div>
      </div>
      <div class="metric">
        <div class="metric-val" style="color:#DC2626;">
          {f"{max_drawdown:.1%}" if not math.isnan(max_drawdown) else "—"}
        </div>
        <div class="metric-lbl">Max drawdown</div>
      </div>
    </div>

    <h2>Brier Skill Score — Verifiable Forecasting Edge</h2>
    <div class="bss-box">
      <div style="font-size:13px;margin-bottom:12px;">
        The Brier Skill Score (BSS) measures whether R¹E's clinical probability of success
        estimates are more accurate than simply using base rates. A positive BSS demonstrates
        quantifiable edge — the core of our analytical moat.
      </div>
      <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;text-align:center;">
        <div>
          <div style="font-size:28px;font-weight:700;color:{bss_color};">{bss_str.split('—')[0].strip()}</div>
          <div style="font-size:11px;color:#6B6A64;margin-top:4px;">R¹E Brier Skill Score</div>
        </div>
        <div>
          <div style="font-size:28px;font-weight:700;">{n_outcomes}</div>
          <div style="font-size:11px;color:#6B6A64;margin-top:4px;">Binary outcomes logged</div>
        </div>
        <div>
          <div style="font-size:16px;font-weight:600;color:#059669;padding-top:6px;">{bss_trend}</div>
          <div style="font-size:11px;color:#6B6A64;margin-top:4px;">Trend vs prior period</div>
        </div>
      </div>
      <div style="margin-top:16px;padding:12px;background:#fff;border-radius:8px;font-size:12px;color:#6B6A64;">
        BSS interpretation: &gt;0.20 = institutional-grade edge · &gt;0.10 = meaningful edge · &gt;0 = better than base rates · &lt;0 = below base rates
      </div>
    </div>

    <h2>Strategy Attribution</h2>
    <table>
      <tr><th>Strategy</th><th style="text-align:right;">Trades</th><th style="text-align:right;">Return</th></tr>
      {strategy_rows or "<tr><td colspan='3' style='padding:12px;color:#9CA3AF;text-align:center;'>No closed trades this month</td></tr>"}
    </table>

    <h2>Active Signal Pipeline</h2>
    <p style="font-size:12px;color:#6B6A64;margin-bottom:12px;">
      Names scoring ≥7.0/10 on the R¹E composite framework.
      Full thesis available on request.
    </p>
    <table>
      <tr><th>Ticker</th><th>Phase</th><th>Composite</th><th>Catalyst</th></tr>
      {pipeline_rows or "<tr><td colspan='4' style='padding:12px;color:#9CA3AF;text-align:center;'>Run Module 3 to populate pipeline</td></tr>"}
    </table>

    <h2>Notable Outcomes — Calibration Log</h2>
    <p style="font-size:12px;color:#6B6A64;margin-bottom:12px;">
      Every binary event is logged with the R¹E predicted probability at time of position entry.
      This record is the foundation of our verifiable track record.
    </p>
    <table>
      <tr><th>Ticker</th><th>Outcome</th><th>Date</th><th>R¹E PoS</th><th>Result</th><th>Error</th></tr>
      {notable_rows or "<tr><td colspan='6' style='padding:12px;color:#9CA3AF;text-align:center;'>No outcomes logged yet — use Module 7 to log outcomes</td></tr>"}
    </table>

    <h2>R¹E Methodology Note</h2>
    <p style="font-size:13px;line-height:1.7;margin-bottom:16px;">
      R¹E employs a proprietary 15-module systematic framework combining clinical trial
      biostatistics, protocol amendment forensics, options mispricing analysis, M&A pattern
      recognition, insider conviction scoring, published literature CI extraction, and
      regulatory calendar intelligence. Every position recommendation is sized via fractional
      Kelly with correlation adjustment and drawdown regime control.
    </p>
    <p style="font-size:13px;line-height:1.7;">
      The Brier Skill Score reported above is computed weekly from every binary clinical
      event outcome logged since inception. It is the only objective, audit-trail-backed
      measure of PoS estimation accuracy available in the biopharma investment community.
    </p>

  </div>

  <div class="footer">
    <div>R¹E Catalyst Fund · {month_label} Investor Letter · Confidential</div>
    <div class="biblical">"The Lord created medicines out of the earth, and he that is wise shall not abhor them." — Sirach 38:4</div>
    <div style="margin-top:6px;">
      This document is for existing limited partners only. Past performance is not indicative of future results.
      Nothing herein constitutes investment advice. R¹E Research / CES Investments DIFC.
    </div>
  </div>

</div>
</body>
</html>"""

    return html


def _nan_str(v, fmt=".1%", default="—"):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return default
    try:
        return format(v, fmt)
    except Exception:
        return str(v)


def save_lp_report(month: str, html: str) -> Path:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    filename = REPORTS_DIR / f"R1E_LP_Report_{month}.html"
    filename.write_text(html, encoding="utf-8")
    log.info(f"LP report saved: {filename}")
    return filename
