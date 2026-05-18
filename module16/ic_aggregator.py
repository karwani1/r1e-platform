"""
R¹E Scanner — Module 16a: IC Data Aggregator
Pulls every module's output for one ticker into a single
unified context dictionary ready for IC memo generation.

This is the integration layer — it reads the output files
from M1–M15 and assembles a complete picture of one name
across every analytical dimension we have built.

Output: one dict per ticker with 80+ fields covering
  clinical, biostat, options, M&A, insider, literature,
  regulatory, patent, and risk dimensions.
"""

import math
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

log = logging.getLogger("r1e.ic.aggregator")

DATA_DIR = Path("data")


def _f(row, key):
    """Safe float extraction."""
    try:
        v = row.get(key)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return math.nan
        return float(v)
    except Exception:
        return math.nan


def _s(row, key, default=""):
    """Safe string extraction."""
    v = row.get(key)
    return str(v).strip() if v is not None and str(v) not in ("nan","None","") else default


def _i(row, key, default=0):
    """Safe int extraction."""
    try:
        v = row.get(key)
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return default
        return int(float(v))
    except Exception:
        return default


def _b(row, key):
    """Safe bool extraction."""
    v = row.get(key)
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.lower() in ("true","1","yes")
    try:
        return bool(int(v))
    except Exception:
        return False


def load_ic_context(ticker: str) -> dict:
    """
    Load all available data for one ticker from every module's output files.
    Returns a unified dict with 80+ fields.
    """
    ctx = {
        "ticker":    ticker,
        "as_of":     datetime.today().strftime("%Y-%m-%d"),
        "generated": datetime.today().strftime("%Y-%m-%d %H:%M"),
    }

    # ── M1/M3: Universe + Composite Score ────────────────────────────────────
    scores_path = DATA_DIR / "scores.csv"
    if scores_path.exists():
        df = pd.read_csv(scores_path)
        row_df = df[df["ticker"] == ticker]
        if not row_df.empty:
            row = row_df.iloc[0].to_dict()
            ctx.update({
                "company_name":        _s(row, "sponsor", ticker),
                "nct_id":              _s(row, "nct_id"),
                "phase":               _s(row, "phase"),
                "conditions":          _s(row, "conditions"),
                "drug_names":          _s(row, "drug_names"),
                "catalyst_date":       _s(row, "primary_completion_date"),
                "days_to_catalyst":    _i(row, "days_to_catalyst"),
                "r1e_composite":       _f(row, "r1e_composite"),
                "clinical_score":      _f(row, "clinical_score"),
                "options_score":       _f(row, "options_score"),
                "ma_score":            _f(row, "ma_score"),
                "capital_score":       _f(row, "capital_score"),
                "r1e_pos_estimate":    _f(row, "r1e_pos_estimate"),
                "implied_pos_no_ma":   _f(row, "implied_pos_no_ma"),
                "pos_gap":             _f(row, "pos_gap"),
                "stock_price":         _f(row, "stock_price"),
                "cash_m":              _f(row, "cash_m"),
                "shares_m":            _f(row, "shares_m"),
                "burn_rate_m":         _f(row, "burn_rate_m"),
                "cash_months_runway":  _f(row, "cash_months_runway"),
                "floor_price":         _f(row, "floor"),
                "success_ev":          _f(row, "success_ev"),
                "ct_url":              _s(row, "ct_url"),
            })

    # ── M2: Options data ──────────────────────────────────────────────────────
    options_path = DATA_DIR / "pos_results.csv"
    if options_path.exists():
        df = pd.read_csv(options_path)
        row_df = df[df["ticker"] == ticker]
        if not row_df.empty:
            row = row_df.iloc[0].to_dict()
            ctx.update({
                "iv_rank":           _f(row, "iv_rank"),
                "iv_pct":            _f(row, "iv_pct"),
                "straddle_mid":      _f(row, "straddle_mid"),
                "straddle_pct":      _f(row, "straddle_pct"),
                "atm_strike":        _f(row, "atm_strike"),
                "expiry":            _s(row, "expiry"),
                "implied_move_pct":  _f(row, "implied_move_pct"),
            })

    # ── M5: Vega signal ───────────────────────────────────────────────────────
    vega_path = DATA_DIR / "vega_positions.csv"
    if vega_path.exists():
        df = pd.read_csv(vega_path)
        row_df = df[df["ticker"] == ticker] if "ticker" in df.columns else pd.DataFrame()
        ctx["has_vega_signal"] = not row_df.empty
        if not row_df.empty:
            row = row_df.iloc[0].to_dict()
            ctx["vega_signal_strength"] = _s(row, "signal_strength")
            ctx["vega_ev"]              = _f(row, "expected_ev")

    # ── M8: Calendar spread signal ────────────────────────────────────────────
    cal_path = DATA_DIR / "calendar_positions.csv"
    if cal_path.exists():
        df = pd.read_csv(cal_path)
        row_df = df[df["ticker"] == ticker] if "ticker" in df.columns else pd.DataFrame()
        ctx["has_calendar_signal"] = not row_df.empty
        if not row_df.empty:
            row = row_df.iloc[0].to_dict()
            ctx["calendar_structure"]  = _s(row, "structure")
            ctx["calendar_ratio"]      = _f(row, "near_far_ratio")
            ctx["calendar_strength"]   = _s(row, "signal_strength")

    # ── M9: M&A precursor ─────────────────────────────────────────────────────
    ma_path = DATA_DIR / "ma_precursor_scores.csv"
    if ma_path.exists():
        df = pd.read_csv(ma_path)
        row_df = df[df["ticker"] == ticker]
        if not row_df.empty:
            row = row_df.iloc[0].to_dict()
            ctx.update({
                "ma_total_score":        _i(row, "total_score"),
                "ma_tier":               _s(row, "tier"),
                "ma_probability":        _f(row, "ma_probability"),
                "primary_acquirer":      _s(row, "primary_acquirer"),
                "acquirer_names":        _s(row, "acquirer_names"),
                "has_option_clause":     _b(row, "has_option_clause"),
                "has_rofn":              _b(row, "has_rofn"),
                "n_collaborations":      _i(row, "n_collaborations"),
                "most_recent_deal":      _s(row, "most_recent_deal"),
                "deal_types":            _s(row, "deal_types"),
                "acquirer_prior_deals":  _s(row, "acquirer_prior_deals_in_ta"),
                "filing_url":            _s(row, "filing_url"),
            })

    # ── M10: Insider signal ───────────────────────────────────────────────────
    insider_path = DATA_DIR / "insider_signals.csv"
    if insider_path.exists():
        df = pd.read_csv(insider_path)
        row_df = df[df["ticker"] == ticker]
        if not row_df.empty:
            row = row_df.iloc[0].to_dict()
            ctx.update({
                "insider_tier":            _s(row, "tier"),
                "insider_score":           _f(row, "final_score"),
                "insider_n_purchasers":    _i(row, "n_purchasers"),
                "insider_total_value":     _f(row, "total_value_usd"),
                "insider_roles_buying":    _s(row, "roles_buying"),
                "insider_avg_days_before": _f(row, "avg_days_before_cat"),
                "insider_zero_sales":      _b(row, "zero_sales_since_ipo"),
                "insider_has_sales":       _b(row, "has_recent_sales"),
                "insider_purchasers_sum":  _s(row, "purchasers_summary"),
                "insider_combined_tier":   _s(row, "combined_tier"),
                "insider_action":          _s(row, "recommended_action"),
                "insider_rationale":       _s(row, "signal_rationale"),
            })

    # ── M11: Trial forensics ──────────────────────────────────────────────────
    forensics_path = DATA_DIR / "trial_forensics.csv"
    if forensics_path.exists():
        df = pd.read_csv(forensics_path)
        row_df = df[df["ticker"] == ticker] if "ticker" in df.columns else pd.DataFrame()
        if not row_df.empty:
            row = row_df.iloc[0].to_dict()
            ctx.update({
                "forensic_score":       _f(row, "composite_forensic_score"),
                "forensic_tier":        _s(row, "composite_tier"),
                "n_critical_flags":     _i(row, "n_critical_flags"),
                "n_high_flags":         _i(row, "n_high_flags"),
                "n_moderate_flags":     _i(row, "n_moderate_flags"),
                "amendment_summary":    _s(row, "amendment_summary"),
                "reconstructed_power":  _f(row, "reconstructed_power"),
                "power_flag":           _s(row, "power_flag"),
                "adjusted_pos":         _f(row, "adjusted_pos"),
                "pos_adjustment_delta": _f(row, "pos_adjustment_delta"),
                "forensic_summary":     _s(row, "forensic_summary"),
                "recommendation_note":  _s(row, "recommendation_note"),
                "enrollment_history":   _s(row, "enrollment_changes"),
                "n_protocol_versions":  _i(row, "n_versions"),
                "current_enrollment":   _i(row, "current_enrollment"),
                "primary_endpoints":    _s(row, "primary_endpoints"),
            })

    # ── M12: Portfolio sizing ─────────────────────────────────────────────────
    # Use size_signal API to get recommended size
    try:
        from module12.run_module12 import size_signal
        sizing = size_signal(
            ticker          = ticker,
            strategy        = "M3_COMPOSITE",
            portfolio_value = 1_000_000,
            signal_strength = ctx.get("insider_tier", "MODERATE"),
            r1e_composite   = ctx.get("r1e_composite", math.nan),
            stock_price     = ctx.get("stock_price", math.nan),
        )
        ctx.update({
            "recommended_pct":    sizing.get("drawdown_adjusted_pct", math.nan),
            "dollar_size":        sizing.get("dollar_size", math.nan),
            "kelly_fraction":     sizing.get("base_kelly_pct", math.nan),
            "drawdown_regime":    sizing.get("drawdown_regime", "NORMAL"),
            "portfolio_heat":     sizing.get("portfolio_heat", math.nan),
        })
    except Exception as e:
        log.debug(f"Sizing unavailable for {ticker}: {e}")

    # ── M13: Literature scores ────────────────────────────────────────────────
    lit_path = DATA_DIR / "literature_scores.csv"
    if lit_path.exists():
        df = pd.read_csv(lit_path)
        row_df = df[df["ticker"] == ticker]
        if not row_df.empty:
            row = row_df.iloc[0].to_dict()
            ctx.update({
                "lit_signal":          _s(row, "literature_signal"),
                "lit_score":           _f(row, "literature_score"),
                "lit_response_rate":   _f(row, "response_rate"),
                "lit_hazard_ratio":    _f(row, "hazard_ratio"),
                "lit_p_value":         _f(row, "p_value"),
                "lit_threshold_signal":_s(row, "threshold_signal"),
                "lit_threshold_margin":_f(row, "threshold_margin"),
                "lit_pub_summary":     _s(row, "pub_summary"),
                "lit_journal":         _s(row, "best_journal"),
                "lit_pub_year":        _i(row, "best_pub_year"),
                "lit_n_papers":        _i(row, "n_papers_found"),
                "lit_n_phase23":       _i(row, "n_phase2_3"),
                "lit_pos_adjustment":  _f(row, "pos_adjustment"),
                "lit_odds_multiplier": _f(row, "pos_odds_multiplier"),
                "lit_signal_rationale":_s(row, "signal_rationale"),
            })

    # ── M14: Regulatory ───────────────────────────────────────────────────────
    pdufa_path = DATA_DIR / "pdufa_calendar.csv"
    if pdufa_path.exists():
        df = pd.read_csv(pdufa_path)
        row_df = df[df["ticker"] == ticker] if "ticker" in df.columns else pd.DataFrame()
        if not row_df.empty:
            row = row_df.sort_values("days_to_pdufa").iloc[0].to_dict()
            ctx.update({
                "pdufa_date":          _s(row, "pdufa_date"),
                "days_to_pdufa":       _i(row, "days_to_pdufa"),
                "nda_number":          _s(row, "nda_number"),
                "application_type":    _s(row, "application_type"),
                "is_breakthrough":     _b(row, "is_breakthrough"),
                "is_priority_review":  _b(row, "is_priority"),
                "regulatory_signal":   _s(row, "regulatory_signal"),
                "has_adcomm":          _b(row, "has_adcomm"),
                "adcomm_date":         _s(row, "adcomm_date"),
                "adcomm_vote":         _s(row, "adcomm_vote"),
                "briefing_score":      _f(row, "adcomm_vote_score"),
            })

    # ── M15: Patent intelligence ──────────────────────────────────────────────
    ip_path = DATA_DIR / "ip_overlap_scores.csv"
    if ip_path.exists():
        df = pd.read_csv(ip_path)
        row_df = df[df["target_ticker"] == ticker] if "target_ticker" in df.columns else pd.DataFrame()
        if not row_df.empty:
            row = row_df.sort_values("combined_score", ascending=False).iloc[0].to_dict()
            ctx.update({
                "ip_signal":           _s(row, "ip_signal"),
                "ip_patent_score":     _i(row, "patent_score_total"),
                "ip_combined_score":   _i(row, "combined_score"),
                "ip_combined_tier":    _s(row, "combined_tier"),
                "ip_mechanism_count":  _i(row, "n_mechanism_overlap"),
                "ip_citation_count":   _i(row, "n_citation_overlap"),
                "ip_best_patent":      _s(row, "best_patent_title"),
                "ip_best_mechanism":   _s(row, "best_mechanism"),
                "ip_rationale":        _s(row, "signal_rationale"),
            })

    # ── M7: Calibration ───────────────────────────────────────────────────────
    outcomes_path = DATA_DIR / "outcomes.csv"
    if outcomes_path.exists():
        df = pd.read_csv(outcomes_path)
        ctx["n_outcomes_logged"] = len(df)
        # Similar calls
        similar = df[df["phase"] == ctx.get("phase","")]
        ctx["n_similar_phase_outcomes"] = len(similar)
        if not similar.empty and "binary_outcome" in similar.columns:
            ctx["historical_success_rate_phase"] = float(
                pd.to_numeric(similar["binary_outcome"], errors="coerce").mean()
            )
        else:
            ctx["historical_success_rate_phase"] = math.nan

    return ctx
