"""
R¹E Scanner — Module 16b: IC Memo Generator
Produces an institutional-quality Investment Committee memo
from the aggregated context dict.

The memo is formatted as a self-contained HTML document
styled in R¹E's visual identity — the same look as the
email digest but in long-form IC format.

Triggers automatically when:
  r1e_composite >= 8.5  (IC threshold from Module 3/4)

Can also be triggered manually:
  python run_scanner.py --module 16 --ticker AVIR

Includes:
  - Executive summary with thesis one-liner
  - Full rNPV model (bull/base/bear)
  - Biostatistical diligence summary
  - M&A optionality analysis
  - Insider conviction signal
  - Literature intelligence
  - Regulatory calendar
  - Patent IP landscape
  - Risk factors
  - Position sizing recommendation
  - Calibration context

Output: data/ic_memos/{ticker}_{date}.html
"""

import math
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

log = logging.getLogger("r1e.ic.generator")

DATA_DIR   = Path("data")
MEMOS_DIR  = DATA_DIR / "ic_memos"

# TAM defaults by indication
TAM_DEFAULTS = {
    "antiviral":     {"tam_b": 8.5,  "penetration": 0.08, "multiple": 4.0},
    "hepatitis":     {"tam_b": 6.2,  "penetration": 0.12, "multiple": 4.0},
    "hiv":           {"tam_b": 5.0,  "penetration": 0.15, "multiple": 4.5},
    "oncology":      {"tam_b": 15.0, "penetration": 0.05, "multiple": 5.0},
    "leukemia":      {"tam_b": 4.2,  "penetration": 0.15, "multiple": 5.5},
    "lymphoma":      {"tam_b": 5.0,  "penetration": 0.12, "multiple": 5.0},
    "melanoma":      {"tam_b": 3.5,  "penetration": 0.20, "multiple": 5.0},
    "autoimmune":    {"tam_b": 12.0, "penetration": 0.06, "multiple": 4.5},
    "rare disease":  {"tam_b": 2.5,  "penetration": 0.40, "multiple": 6.0},
    "gene therapy":  {"tam_b": 1.8,  "penetration": 0.50, "multiple": 7.0},
    "neurology":     {"tam_b": 9.0,  "penetration": 0.05, "multiple": 5.0},
    "rett syndrome": {"tam_b": 0.8,  "penetration": 0.60, "multiple": 7.0},
    "cardiovascular":{"tam_b": 20.0, "penetration": 0.03, "multiple": 4.0},
    "default":       {"tam_b": 5.0,  "penetration": 0.10, "multiple": 4.0},
}


def compute_rnpv(ctx: dict) -> dict:
    """Compute rNPV bull/base/bear from context."""
    pos = ctx.get("r1e_pos_estimate", math.nan)
    if math.isnan(pos):
        pos = 0.50

    # Get TAM defaults from conditions
    conditions = ctx.get("conditions", "").lower()
    tam_data   = TAM_DEFAULTS["default"]
    for ta, data in TAM_DEFAULTS.items():
        if ta in conditions:
            tam_data = data
            break

    tam   = tam_data["tam_b"]
    pen   = tam_data["penetration"]
    mult  = tam_data["multiple"]
    peak  = tam * pen

    # Success EV from OVERRIDES if available
    success_ev = ctx.get("success_ev", math.nan)
    mktcap     = ctx.get("stock_price", math.nan)
    shares_m   = ctx.get("shares_m", math.nan)
    market_cap_b = (mktcap * shares_m / 1000) if not (math.isnan(mktcap) or math.isnan(shares_m)) else math.nan

    # rNPV scenarios
    rnpv_base = round(pos       * peak * mult, 2)
    rnpv_bull = round(pos * 1.2 * peak * 1.3 * mult * 1.2, 2)
    rnpv_bear = round(pos * 0.7 * peak * 0.7 * mult * 0.8, 2)

    # Implied upside vs current market cap
    if not math.isnan(market_cap_b) and market_cap_b > 0:
        upside_base = round((rnpv_base - market_cap_b) / market_cap_b, 3)
        upside_bull = round((rnpv_bull - market_cap_b) / market_cap_b, 3)
    else:
        upside_base = math.nan
        upside_bull = math.nan

    # Cash floor
    cash_m     = ctx.get("cash_m", math.nan)
    shares_m_v = ctx.get("shares_m", math.nan)
    cash_per_share = (cash_m / shares_m_v) if (not math.isnan(cash_m) and
                     not math.isnan(shares_m_v) and shares_m_v > 0) else math.nan
    floor_price = ctx.get("floor_price", cash_per_share * 0.8 if not math.isnan(cash_per_share) else math.nan)

    return {
        "rnpv_bull":       rnpv_bull,
        "rnpv_base":       rnpv_base,
        "rnpv_bear":       rnpv_bear,
        "tam_b":           tam,
        "peak_sales_b":    round(peak, 2),
        "penetration":     pen,
        "ev_multiple":     mult,
        "market_cap_b":    round(market_cap_b, 2) if not math.isnan(market_cap_b) else math.nan,
        "upside_base":     upside_base,
        "upside_bull":     upside_bull,
        "cash_per_share":  round(cash_per_share, 2) if not math.isnan(cash_per_share) else math.nan,
        "floor_price":     round(floor_price, 2) if not math.isnan(floor_price) else math.nan,
    }


def generate_thesis_one_liner(ctx: dict) -> str:
    """Generate the thesis one-liner sentence."""
    ticker   = ctx.get("ticker", "?")
    company  = ctx.get("company_name", ticker)
    phase    = ctx.get("phase", "")
    cond     = ctx.get("conditions", "").split(",")[0].strip()
    drug     = ctx.get("drug_names", "").split(";")[0].strip()
    pos      = ctx.get("r1e_pos_estimate", math.nan)
    mkt_pos  = ctx.get("implied_pos_no_ma", math.nan)
    pos_gap  = ctx.get("pos_gap", math.nan)
    days     = ctx.get("days_to_catalyst", 0)
    ma_prob  = ctx.get("ma_probability", math.nan)
    acquirer = ctx.get("primary_acquirer", "")

    parts = []

    # Core thesis
    if not math.isnan(pos) and not math.isnan(mkt_pos) and not math.isnan(pos_gap):
        parts.append(
            f"{company} ({ticker}) presents a mispriced {phase} catalyst in {cond}: "
            f"R¹E PoS {pos:.0%} vs market-implied {mkt_pos:.0%} ({pos_gap:+.0%} gap), "
            f"with {days} days to the primary readout."
        )
    else:
        parts.append(
            f"{company} ({ticker}) presents a {phase} binary catalyst in {cond} "
            f"with {days} days to the primary readout."
        )

    # M&A optionality
    if not math.isnan(ma_prob) and ma_prob >= 0.40 and acquirer:
        parts.append(
            f"The M&A optionality is material: {acquirer} has an existing relationship "
            f"with a {ma_prob:.0%} estimated acquisition probability."
        )

    return " ".join(parts)


def format_signal_badge(signal: str, value: str = "") -> str:
    """HTML badge for a signal tier."""
    colors = {
        "STRONG_POSITIVE": ("#059669", "#D1FAE5"),
        "POSITIVE":        ("#0284C7", "#DBEAFE"),
        "NEUTRAL_POSITIVE":("#6B7280", "#F3F4F6"),
        "NEUTRAL":         ("#9CA3AF", "#F9FAFB"),
        "NEUTRAL_NEGATIVE":("#D97706", "#FEF3C7"),
        "NEGATIVE":        ("#DC2626", "#FEE2E2"),
        "CONVICTION":      ("#7C3AED", "#EDE9FE"),
        "STRONG":          ("#059669", "#D1FAE5"),
        "MODERATE":        ("#0284C7", "#DBEAFE"),
        "WEAK":            ("#9CA3AF", "#F9FAFB"),
        "HIGH_CONVICTION": ("#059669", "#D1FAE5"),
        "EXTREME_CONVICTION":("#7C3AED","#EDE9FE"),
        "CLEAN":           ("#059669", "#D1FAE5"),
        "MINOR_CONCERNS":  ("#0284C7", "#DBEAFE"),
        "SIGNIFICANT_CONCERNS": ("#D97706", "#FEF3C7"),
        "MAJOR_CONCERNS":  ("#DC2626", "#FEE2E2"),
        "SEVERELY_COMPROMISED": ("#7F1D1D", "#FEE2E2"),
    }
    fg, bg = colors.get(signal, ("#6B7280","#F3F4F6"))
    label  = f"{signal}" + (f" {value}" if value else "")
    return (
        f"<span style='background:{bg};color:{fg};padding:2px 8px;border-radius:4px;"
        f"font-size:11px;font-weight:600;white-space:nowrap;'>{label}</span>"
    )


def _nan_str(v, fmt=".1%", default="—"):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return default
    try:
        return format(v, fmt)
    except Exception:
        return str(v)


def generate_ic_memo(ctx: dict, rnpv: dict) -> str:
    """Generate the full IC memo HTML."""
    ticker   = ctx.get("ticker","?")
    company  = ctx.get("company_name", ticker)
    date_str = datetime.today().strftime("%d %B %Y")
    thesis   = generate_thesis_one_liner(ctx)

    composite = ctx.get("r1e_composite", math.nan)
    comp_str  = f"{composite:.1f}/10" if not math.isnan(composite) else "—"

    pos      = ctx.get("r1e_pos_estimate", math.nan)
    mkt_pos  = ctx.get("implied_pos_no_ma", math.nan)
    pos_gap  = ctx.get("pos_gap", math.nan)

    # Score badges
    forensic_badge  = format_signal_badge(ctx.get("forensic_tier",""))
    ma_badge        = format_signal_badge(ctx.get("ma_tier",""))
    insider_badge   = format_signal_badge(ctx.get("insider_tier",""))
    lit_badge       = format_signal_badge(ctx.get("lit_signal",""))
    reg_badge       = format_signal_badge(ctx.get("regulatory_signal",""))
    ip_badge        = format_signal_badge(ctx.get("ip_combined_tier",""))

    # rNPV table
    mcap = rnpv.get("market_cap_b", math.nan)
    mcap_str = f"${mcap:.2f}B" if not math.isnan(mcap) else "n/a"
    upside_base = rnpv.get("upside_base", math.nan)
    upside_bull = rnpv.get("upside_bull", math.nan)

    # Insider section
    insider_sum = ctx.get("insider_purchasers_sum","")
    zero_sales  = ctx.get("insider_zero_sales", False)

    # Risk section
    risks = []
    if ctx.get("n_critical_flags",0) > 0:
        risks.append(f"Protocol: {ctx.get('n_critical_flags',0)} CRITICAL amendment flag(s) — {ctx.get('amendment_summary','')[:80]}")
    if not math.isnan(ctx.get("reconstructed_power",math.nan)):
        power = ctx.get("reconstructed_power",0)
        if power < 0.80:
            risks.append(f"Statistical power: {power:.0%} at current enrollment — {ctx.get('power_flag','')}")
    if ctx.get("has_adcomm") and ctx.get("adcomm_vote","") == "NEGATIVE":
        risks.append("Regulatory: AdComm voted NEGATIVE — FDA override required for approval")
    if ctx.get("insider_has_sales"):
        risks.append("Insider: recent insider sales detected — reduces signal quality")
    if not risks:
        risks.append("No critical risk flags identified across all analytical dimensions")

    risk_items = "".join(f"<li style='margin:4px 0;font-size:13px;'>{r}</li>" for r in risks)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>R¹E IC Memo — {ticker} — {date_str}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, 'Helvetica Neue', Arial, sans-serif;
          background: #F1EFE8; color: #1A1A18; line-height: 1.5; }}
  .page {{ max-width: 860px; margin: 32px auto; background: #fff;
           border-radius: 12px; border: 1px solid #E8E6DF; overflow: hidden; }}
  .header {{ background: #1A1A18; color: #fff; padding: 32px 40px 28px; }}
  .header-sub {{ color: #9CA3AF; font-size: 12px; margin-top: 4px; }}
  .body {{ padding: 32px 40px; }}
  h2 {{ font-size: 14px; font-weight: 600; color: #6B6A64;
        text-transform: uppercase; letter-spacing: 0.06em;
        margin: 28px 0 12px; padding-bottom: 6px;
        border-bottom: 1px solid #E8E6DF; }}
  h2:first-child {{ margin-top: 0; }}
  .thesis {{ font-size: 15px; line-height: 1.7; color: #1A1A18;
             padding: 16px; background: #F8F7F4; border-radius: 8px;
             border-left: 3px solid #1A1A18; margin-bottom: 24px; }}
  .metrics {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px;
              margin-bottom: 24px; }}
  .metric {{ background: #F8F7F4; border-radius: 8px; padding: 14px;
             text-align: center; }}
  .metric-val {{ font-size: 24px; font-weight: 700; }}
  .metric-lbl {{ font-size: 11px; color: #6B6A64; margin-top: 3px; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 16px; }}
  th {{ background: #F8F7F4; padding: 8px 10px; text-align: left;
        font-size: 11px; color: #6B6A64; font-weight: 500; }}
  td {{ padding: 9px 10px; font-size: 13px; border-bottom: 1px solid #F3F2EC; }}
  .green {{ color: #059669; font-weight: 600; }}
  .red   {{ color: #DC2626; font-weight: 600; }}
  .gray  {{ color: #9CA3AF; }}
  .footer {{ padding: 20px 40px; background: #F8F7F4; border-top: 1px solid #E8E6DF;
             font-size: 11px; color: #9CA3AF; }}
  .biblical {{ font-style: italic; color: #6B6A64; font-size: 12px; margin-top: 8px; }}
</style>
</head>
<body>
<div class="page">

  <!-- Header -->
  <div class="header">
    <div style="font-size:11px;color:#9CA3AF;letter-spacing:0.1em;text-transform:uppercase;margin-bottom:8px;">
      R¹E Research · Investment Committee Memo
    </div>
    <div style="font-size:28px;font-weight:700;letter-spacing:-0.02em;">{ticker}</div>
    <div style="font-size:16px;color:#D1D5DB;margin-top:2px;">{company}</div>
    <div class="header-sub">{date_str} · Composite {comp_str} · {ctx.get('phase','')} · {ctx.get('conditions','').split(',')[0].strip()}</div>
  </div>

  <div class="body">

    <!-- Thesis -->
    <h2>Investment Thesis</h2>
    <div class="thesis">{thesis}</div>

    <!-- Key metrics -->
    <div class="metrics">
      <div class="metric">
        <div class="metric-val" style="color:{'#059669' if not math.isnan(pos) and pos>0.5 else '#DC2626'}">
          {_nan_str(pos,'.0%')}
        </div>
        <div class="metric-lbl">R¹E PoS</div>
      </div>
      <div class="metric">
        <div class="metric-val">{_nan_str(mkt_pos,'.0%')}</div>
        <div class="metric-lbl">Market implied PoS</div>
      </div>
      <div class="metric">
        <div class="metric-val" style="color:{'#059669' if not math.isnan(pos_gap) and pos_gap>0 else '#DC2626'}">
          {_nan_str(pos_gap,'+.0%')}
        </div>
        <div class="metric-lbl">PoS gap</div>
      </div>
      <div class="metric">
        <div class="metric-val">{ctx.get('days_to_catalyst',0)}d</div>
        <div class="metric-lbl">Days to catalyst</div>
      </div>
    </div>

    <!-- Signal dashboard -->
    <h2>Signal Dashboard</h2>
    <table>
      <tr>
        <th>Dimension</th><th>Signal</th><th>Score / Value</th><th>Key evidence</th>
      </tr>
      <tr>
        <td><strong>R¹E Composite</strong></td>
        <td>{format_signal_badge('STRONG' if not math.isnan(composite) and composite>=7 else 'MODERATE' if not math.isnan(composite) and composite>=5 else 'WEAK', comp_str)}</td>
        <td>{comp_str}</td>
        <td>Clinical {_nan_str(ctx.get('clinical_score',math.nan),'.1f')} | Options {_nan_str(ctx.get('options_score',math.nan),'.1f')} | M&A {_nan_str(ctx.get('ma_score',math.nan),'.1f')} | Capital {_nan_str(ctx.get('capital_score',math.nan),'.1f')}</td>
      </tr>
      <tr>
        <td><strong>Forensic quality</strong></td>
        <td>{forensic_badge}</td>
        <td>{_nan_str(ctx.get('forensic_score',math.nan),'.1f')}/10</td>
        <td>{ctx.get('amendment_summary','')[:70] or 'No amendments detected'}</td>
      </tr>
      <tr>
        <td><strong>Literature</strong></td>
        <td>{lit_badge}</td>
        <td>{_nan_str(ctx.get('lit_score',math.nan),'.1f')}/10</td>
        <td>{ctx.get('lit_pub_summary','—')[:70]}</td>
      </tr>
      <tr>
        <td><strong>M&A precursor</strong></td>
        <td>{ma_badge}</td>
        <td>{ctx.get('ma_total_score',0)}/120</td>
        <td>{ctx.get('primary_acquirer','—')} · P(M&A) {_nan_str(ctx.get('ma_probability',math.nan),'.0%')}</td>
      </tr>
      <tr>
        <td><strong>Insider signal</strong></td>
        <td>{insider_badge}</td>
        <td>{_nan_str(ctx.get('insider_score',math.nan),'.1f')}</td>
        <td>{ctx.get('insider_purchasers_sum','—')[:70]}</td>
      </tr>
      <tr>
        <td><strong>Regulatory</strong></td>
        <td>{reg_badge}</td>
        <td>PDUFA {ctx.get('pdufa_date','n/a')[:10]}</td>
        <td>{'Breakthrough therapy · ' if ctx.get('is_breakthrough') else ''}{'Priority review · ' if ctx.get('is_priority_review') else ''}AdComm vote: {ctx.get('adcomm_vote','n/a')}</td>
      </tr>
      <tr>
        <td><strong>Patent IP</strong></td>
        <td>{ip_badge}</td>
        <td>{ctx.get('ip_combined_score',0)}/210</td>
        <td>{ctx.get('ip_rationale','—')[:70]}</td>
      </tr>
    </table>

    <!-- rNPV -->
    <h2>Risk-Adjusted NPV (rNPV)</h2>
    <table>
      <tr><th>Scenario</th><th>PoS assumption</th><th>Peak sales</th><th>Multiple</th><th>rNPV</th><th>Upside vs mktcap</th></tr>
      <tr>
        <td><strong>Bull</strong></td>
        <td class="green">{_nan_str(pos*1.2 if not math.isnan(pos) else math.nan,'.0%')}</td>
        <td>${rnpv.get('peak_sales_b',0)*1.3:.1f}B</td>
        <td>{rnpv.get('ev_multiple',0)*1.2:.1f}x</td>
        <td class="green"><strong>${rnpv.get('rnpv_bull',0):.1f}B</strong></td>
        <td class="green">{_nan_str(upside_bull,'+.0%')}</td>
      </tr>
      <tr>
        <td><strong>Base</strong></td>
        <td>{_nan_str(pos,'.0%')}</td>
        <td>${rnpv.get('peak_sales_b',0):.1f}B</td>
        <td>{rnpv.get('ev_multiple',0):.1f}x</td>
        <td><strong>${rnpv.get('rnpv_base',0):.1f}B</strong></td>
        <td>{_nan_str(upside_base,'+.0%')}</td>
      </tr>
      <tr>
        <td><strong>Bear</strong></td>
        <td class="red">{_nan_str(pos*0.7 if not math.isnan(pos) else math.nan,'.0%')}</td>
        <td>${rnpv.get('peak_sales_b',0)*0.7:.1f}B</td>
        <td>{rnpv.get('ev_multiple',0)*0.8:.1f}x</td>
        <td class="red">${rnpv.get('rnpv_bear',0):.1f}B</td>
        <td class="red">—</td>
      </tr>
      <tr style="background:#F8F7F4;">
        <td><strong>Market cap</strong></td><td colspan="3" class="gray">Current: {mcap_str}</td>
        <td><strong>Cash floor</strong></td>
        <td>${_nan_str(rnpv.get('cash_per_share',math.nan),'.2f')}/share</td>
      </tr>
    </table>

    <!-- Clinical + Biostat -->
    <h2>Clinical & Biostatistical Diligence</h2>
    <table>
      <tr><th>Field</th><th>Value</th></tr>
      <tr><td>Trial</td><td>{ctx.get('nct_id','—')} · <a href="{ctx.get('ct_url','#')}" style="color:#0284C7;">{ctx.get('ct_url','')[:50]}</a></td></tr>
      <tr><td>Primary endpoint</td><td>{ctx.get('primary_endpoints','—')[:80]}</td></tr>
      <tr><td>Enrollment</td><td>{ctx.get('current_enrollment',0):,} patients · {ctx.get('n_protocol_versions',0)} protocol versions</td></tr>
      <tr><td>Reconstructed power</td><td>{_nan_str(ctx.get('reconstructed_power',math.nan),'.0%')} [{ctx.get('power_flag','—')}]</td></tr>
      <tr><td>Protocol integrity</td><td>{ctx.get('forensic_tier','—')} · {ctx.get('n_critical_flags',0)} critical flags</td></tr>
      <tr><td>Forensic PoS adjustment</td><td>{_nan_str(ctx.get('adjusted_pos',math.nan),'.0%')} (from {_nan_str(pos,'.0%')}, delta {_nan_str(ctx.get('pos_adjustment_delta',math.nan),'+.0%')})</td></tr>
      <tr><td>Literature (best paper)</td><td>{ctx.get('lit_pub_summary','—')[:80]}</td></tr>
      <tr><td>Phase 2 RR / HR</td><td>RR {_nan_str(ctx.get('lit_response_rate',math.nan),'.0%')} · HR {_nan_str(ctx.get('lit_hazard_ratio',math.nan),'.2f')} · p {_nan_str(ctx.get('lit_p_value',math.nan),'.3f')} · threshold {ctx.get('lit_threshold_signal','—')}</td></tr>
    </table>

    <!-- Options -->
    <h2>Options Mispricing</h2>
    <table>
      <tr><th>Metric</th><th>Value</th><th>Signal</th></tr>
      <tr><td>IV rank (52-week)</td><td>{_nan_str(ctx.get('iv_rank',math.nan),'.0f')}</td>
          <td>{'CHEAP — entry window' if not math.isnan(ctx.get('iv_rank',math.nan)) and ctx.get('iv_rank',100)<25 else 'Elevated' if not math.isnan(ctx.get('iv_rank',math.nan)) and ctx.get('iv_rank',0)>65 else 'Normal'}</td></tr>
      <tr><td>ATM straddle</td><td>${_nan_str(ctx.get('straddle_mid',math.nan),'.2f')} ({_nan_str(ctx.get('straddle_pct',math.nan),'.1%')} of stock)</td><td></td></tr>
      <tr><td>Implied PoS (market)</td><td>{_nan_str(mkt_pos,'.0%')}</td><td></td></tr>
      <tr><td>R¹E PoS</td><td>{_nan_str(pos,'.0%')}</td><td class="green">Gap {_nan_str(pos_gap,'+.0%')}</td></tr>
      <tr><td>Vega signal</td><td>{ctx.get('vega_signal_strength','—')}</td><td>EV {_nan_str(ctx.get('vega_ev',math.nan),'+.0%')}</td></tr>
      <tr><td>Calendar spread</td><td>{ctx.get('calendar_structure','—')} · ratio {_nan_str(ctx.get('calendar_ratio',math.nan),'.2f')}x</td>
          <td>{ctx.get('calendar_strength','—')}</td></tr>
    </table>

    <!-- M&A + Patents -->
    <h2>Strategic Optionality & IP Landscape</h2>
    <table>
      <tr><th>Dimension</th><th>Detail</th></tr>
      <tr><td>Primary acquirer</td><td>{ctx.get('primary_acquirer','—')}</td></tr>
      <tr><td>Deal structure</td><td>{ctx.get('deal_types','—')[:60]} · Option clause: {'Yes' if ctx.get('has_option_clause') else 'No'} · ROFN: {'Yes' if ctx.get('has_rofn') else 'No'}</td></tr>
      <tr><td>Relationship</td><td>{ctx.get('n_collaborations',0)} collaboration(s) · Most recent: {ctx.get('most_recent_deal','—')[:20]}</td></tr>
      <tr><td>Acquirer track record</td><td>{ctx.get('acquirer_prior_deals','—')[:80]}</td></tr>
      <tr><td>Patent IP overlap</td><td>{ctx.get('ip_combined_tier','—')} · {ctx.get('ip_mechanism_count',0)} mechanism overlap · {ctx.get('ip_citation_count',0)} citation · {ctx.get('ip_rationale','—')[:60]}</td></tr>
      <tr><td>Acquisition probability</td><td class="green"><strong>{_nan_str(ctx.get('ma_probability',math.nan),'.0%')}</strong></td></tr>
    </table>

    <!-- Insider -->
    <h2>Insider Conviction Signal</h2>
    <table>
      <tr><th>Metric</th><th>Value</th></tr>
      <tr><td>Signal tier</td><td>{insider_badge}</td></tr>
      <tr><td>Cluster</td><td>{ctx.get('insider_n_purchasers',0)} purchaser(s) · ${ctx.get('insider_total_value',0)/1000:.0f}K total</td></tr>
      <tr><td>Roles buying</td><td>{ctx.get('insider_roles_buying','—')}</td></tr>
      <tr><td>Timing</td><td>{_nan_str(ctx.get('insider_avg_days_before',math.nan),'.0f')}d before catalyst (avg)</td></tr>
      <tr><td>Zero insider sales</td><td>{'Yes ✓ — strong positive signal' if ctx.get('insider_zero_sales') else 'Recent sales noted'}</td></tr>
      <tr><td>Detail</td><td>{ctx.get('insider_purchasers_sum','—')[:80]}</td></tr>
    </table>

    <!-- Risk factors -->
    <h2>Risk Factors</h2>
    <ul style="padding-left:20px;margin-bottom:16px;">{risk_items}</ul>

    <!-- Position sizing -->
    <h2>Position Sizing Recommendation</h2>
    <table>
      <tr><th>Parameter</th><th>Value</th></tr>
      <tr><td>Recommended allocation</td><td class="green"><strong>{_nan_str(ctx.get('recommended_pct',math.nan),'.1%')} of portfolio</strong></td></tr>
      <tr><td>Dollar size (at $1M)</td><td>${ctx.get('dollar_size',0):,.0f}</td></tr>
      <tr><td>Drawdown regime</td><td>{ctx.get('drawdown_regime','NORMAL')}</td></tr>
      <tr><td>Current portfolio heat</td><td>{_nan_str(ctx.get('portfolio_heat',math.nan),'.0%')}</td></tr>
      <tr><td>Entry price</td><td>${_nan_str(ctx.get('stock_price',math.nan),'.2f')}</td></tr>
      <tr><td>Cash floor (stop proxy)</td><td>${_nan_str(rnpv.get('floor_price',math.nan),'.2f')}/share</td></tr>
    </table>

    <!-- Calibration -->
    <h2>Calibration Context</h2>
    <table>
      <tr><th>Metric</th><th>Value</th></tr>
      <tr><td>Outcomes logged</td><td>{ctx.get('n_outcomes_logged',0)} total · {ctx.get('n_similar_phase_outcomes',0)} in this phase</td></tr>
      <tr><td>Historical success rate (similar phase)</td><td>{_nan_str(ctx.get('historical_success_rate_phase',math.nan),'.0%')}</td></tr>
      <tr><td>R¹E PoS estimate</td><td>{_nan_str(pos,'.0%')} (forensic-adjusted: {_nan_str(ctx.get('adjusted_pos',math.nan),'.0%')})</td></tr>
    </table>

  </div>

  <!-- Footer -->
  <div class="footer">
    <div>R¹E Research · {ticker} IC Memo · {date_str}</div>
    <div class="biblical">"The Lord created medicines out of the earth, and he that is wise shall not abhor them." — Sirach 38:4</div>
    <div style="margin-top:6px;">This document is for internal investment committee use only. Not investment advice. Past performance not indicative of future results.</div>
  </div>

</div>
</body>
</html>"""

    return html


def save_ic_memo(ticker: str, html: str) -> Path:
    """Save IC memo HTML to data/ic_memos/."""
    MEMOS_DIR.mkdir(parents=True, exist_ok=True)
    date_str = datetime.today().strftime("%Y-%m-%d")
    filename = MEMOS_DIR / f"{ticker}_{date_str}_IC.html"
    filename.write_text(html, encoding="utf-8")
    log.info(f"IC memo saved: {filename}")
    return filename
