"""
R1E Scanner — Module 7b: Brier Score & Calibration Engine
The statistical backbone of the calibration loop.

Computes:
  1. Brier Score — overall prediction accuracy (lower = better)
  2. Brier Skill Score — edge vs base rate benchmark
  3. Reliability diagram — are 70% predictions right 70% of the time?
  4. Resolution — do predictions spread across the full range?
  5. Sharpness — how confident are predictions?
  6. Log Score — rewards well-calibrated confidence
  7. Dimension isolation — which sub-score drives the most alpha?
  8. Market comparison — are we better than implied PoS?

The Brier Skill Score (BSS) is the key metric:
  BSS > 0     → better than base rates (any edge)
  BSS > 0.10  → meaningful edge (50 events)
  BSS > 0.20  → strong edge, institutional-grade (100 events)
  BSS > 0.30  → exceptional (Renaissance territory for this domain)
"""

import math
import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

log = logging.getLogger("r1e.calibration.brier")

# Reliability diagram bin boundaries
RELIABILITY_BINS = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
MIN_BIN_SIZE = 3   # minimum events per bin for reliable estimate


# ── Calibration metrics ───────────────────────────────────────────────────────
@dataclass
class CalibrationMetrics:
    # Sample info
    n_events:         int   = 0
    n_with_prediction: int  = 0
    base_rate:        float = math.nan   # actual success rate in sample

    # Brier score (primary metric)
    brier_score_r1e:    float = math.nan   # R1E predictions
    brier_score_market: float = math.nan   # market implied PoS
    brier_score_base:   float = math.nan   # base rate benchmark

    # Brier Skill Score (edge over base rate)
    bss_r1e:    float = math.nan   # positive = better than base rates
    bss_market: float = math.nan   # market's skill vs base rate

    # Edge over market
    brier_edge_vs_market: float = math.nan  # r1e brier - market brier (negative = R1E wins)

    # Decomposition (Murphy 1973)
    reliability:  float = math.nan   # calibration error component
    resolution:   float = math.nan   # spread of predictions component
    uncertainty:  float = math.nan   # base rate variance

    # Log score (rewards confidence, penalises overconfidence)
    log_score_r1e:    float = math.nan
    log_score_market: float = math.nan

    # Reliability bins (for calibration curve)
    reliability_bins: list = field(default_factory=list)
    # Each bin: {predicted_range, n, mean_predicted, mean_actual, calibration_error}

    # Dimension performance
    dimension_correlations: dict = field(default_factory=dict)
    # {dimension: correlation with outcome}

    # Error analysis
    mean_pos_error:    float = math.nan   # mean(predicted - actual), signed
    mean_abs_error:    float = math.nan   # mean(|predicted - actual|)
    overconfident_pct: float = math.nan   # % of predictions > actual outcome

    # Performance by prediction range
    by_range: dict = field(default_factory=dict)
    # {range: {n, win_rate, mean_predicted, brier}}

    # Trend (improving over time?)
    early_brier:  float = math.nan   # first half of events
    recent_brier: float = math.nan   # second half
    is_improving: bool  = False

    # Status
    sufficient_data: bool = False
    min_events_needed: int = 10
    status_message: str = ""


def compute_brier_score(
    predictions: np.ndarray,
    outcomes: np.ndarray,
) -> float:
    """Brier Score = mean((prediction - outcome)^2). Range [0,1], lower better."""
    valid = ~(np.isnan(predictions) | np.isnan(outcomes))
    if valid.sum() < 2:
        return math.nan
    p = predictions[valid]
    o = outcomes[valid]
    return float(np.mean((p - o) ** 2))


def compute_bss(
    model_brier: float,
    baseline_brier: float,
) -> float:
    """Brier Skill Score = 1 - model_brier/baseline_brier. Positive = skill."""
    if math.isnan(model_brier) or math.isnan(baseline_brier) or baseline_brier == 0:
        return math.nan
    return round(1 - model_brier / baseline_brier, 4)


def compute_log_score(
    predictions: np.ndarray,
    outcomes: np.ndarray,
    epsilon: float = 1e-6,
) -> float:
    """
    Log Score = mean(o*log(p) + (1-o)*log(1-p)).
    Higher (less negative) = better calibrated confidence.
    """
    valid = ~(np.isnan(predictions) | np.isnan(outcomes))
    if valid.sum() < 2:
        return math.nan
    p = np.clip(predictions[valid], epsilon, 1-epsilon)
    o = outcomes[valid]
    scores = o * np.log(p) + (1-o) * np.log(1-p)
    return float(np.mean(scores))


def compute_reliability_bins(
    predictions: np.ndarray,
    outcomes: np.ndarray,
    bins: list = RELIABILITY_BINS,
) -> list[dict]:
    """
    Compute reliability diagram bins.
    Each bin shows: what was the actual success rate when we predicted X%?
    Perfect calibration: bin centre == actual rate in bin.
    """
    valid = ~(np.isnan(predictions) | np.isnan(outcomes))
    p = predictions[valid]
    o = outcomes[valid]

    bin_results = []
    for i in range(len(bins)-1):
        lo, hi   = bins[i], bins[i+1]
        in_bin   = (p >= lo) & (p < hi)
        n        = in_bin.sum()
        if n < MIN_BIN_SIZE:
            continue
        mean_pred   = float(p[in_bin].mean())
        mean_actual = float(o[in_bin].mean())
        cal_error   = mean_pred - mean_actual  # positive = overconfident in bin
        bin_results.append({
            "predicted_range": f"{lo:.0%}–{hi:.0%}",
            "n":               int(n),
            "mean_predicted":  round(mean_pred, 3),
            "mean_actual":     round(mean_actual, 3),
            "calibration_error": round(cal_error, 3),
        })
    return bin_results


def compute_murphy_decomposition(
    predictions: np.ndarray,
    outcomes: np.ndarray,
) -> tuple[float, float, float]:
    """
    Murphy (1973) decomposition: Brier = Reliability - Resolution + Uncertainty
    Returns (reliability, resolution, uncertainty).

    Reliability: calibration error (lower = better calibrated)
    Resolution:  spread of predictions (higher = more informative)
    Uncertainty: irreducible base rate variance
    """
    valid = ~(np.isnan(predictions) | np.isnan(outcomes))
    if valid.sum() < 5:
        return math.nan, math.nan, math.nan

    p = predictions[valid]
    o = outcomes[valid]
    base_rate = o.mean()

    # Uncertainty = base_rate * (1 - base_rate)
    uncertainty = float(base_rate * (1 - base_rate))

    # Reliability and resolution via binning
    reliability = 0.0
    resolution  = 0.0
    n_total     = len(p)

    for i in range(len(RELIABILITY_BINS)-1):
        lo, hi = RELIABILITY_BINS[i], RELIABILITY_BINS[i+1]
        in_bin = (p >= lo) & (p < hi)
        n_k    = in_bin.sum()
        if n_k == 0:
            continue
        p_k    = p[in_bin].mean()   # mean predicted
        o_k    = o[in_bin].mean()   # mean actual
        w_k    = n_k / n_total       # weight

        reliability += w_k * (p_k - o_k) ** 2
        resolution  += w_k * (o_k - base_rate) ** 2

    return round(float(reliability), 4), round(float(resolution), 4), round(uncertainty, 4)


def compute_dimension_correlations(outcomes_df: pd.DataFrame) -> dict:
    """
    Compute point-biserial correlation between each sub-score and actual outcome.
    Higher correlation = that dimension has more predictive power.
    Returns {dimension: correlation_coefficient}.
    """
    dimensions = ["clinical_score", "options_score", "ma_score", "capital_score",
                  "r1e_composite", "r1e_pos_estimate", "implied_pos_no_ma"]
    correlations = {}

    outcomes = outcomes_df["binary_outcome"].values.astype(float)
    valid_outcomes = ~np.isnan(outcomes)

    for dim in dimensions:
        if dim not in outcomes_df.columns:
            continue
        scores = pd.to_numeric(outcomes_df[dim], errors="coerce").values
        valid  = valid_outcomes & ~np.isnan(scores)
        if valid.sum() < 5:
            continue
        try:
            corr = float(np.corrcoef(scores[valid], outcomes[valid])[0, 1])
            correlations[dim] = round(corr, 4)
        except Exception:
            continue

    # Sort by absolute correlation descending
    correlations = dict(sorted(
        correlations.items(), key=lambda x: abs(x[1]), reverse=True
    ))
    return correlations


# ── Main computation ──────────────────────────────────────────────────────────
def compute_all_metrics(outcomes_df: pd.DataFrame) -> CalibrationMetrics:
    """
    Compute the full calibration metrics from outcomes DataFrame.
    Returns CalibrationMetrics with all fields populated.
    """
    metrics = CalibrationMetrics()

    if outcomes_df.empty:
        metrics.status_message = "No outcomes logged yet. Start logging outcomes to build calibration data."
        return metrics

    # Filter to definitive outcomes only
    df = outcomes_df[outcomes_df["binary_outcome"].notna()].copy()
    df["binary_outcome"] = pd.to_numeric(df["binary_outcome"], errors="coerce")
    df = df[df["binary_outcome"].notna()]

    metrics.n_events = len(df)

    if metrics.n_events < metrics.min_events_needed:
        metrics.status_message = (
            f"Only {metrics.n_events} outcomes logged. "
            f"Need {metrics.min_events_needed} for reliable calibration. "
            f"Keep logging!"
        )
        return metrics

    metrics.sufficient_data = True

    # Basic stats
    outcomes = df["binary_outcome"].values.astype(float)
    metrics.base_rate = round(float(np.mean(outcomes)), 4)

    # R1E predictions
    r1e_preds = pd.to_numeric(df["r1e_pos_estimate"], errors="coerce").values
    has_r1e   = ~np.isnan(r1e_preds)
    metrics.n_with_prediction = int(has_r1e.sum())

    # Market predictions
    mkt_preds = pd.to_numeric(df["implied_pos_no_ma"], errors="coerce").values

    # Brier scores
    metrics.brier_score_r1e    = compute_brier_score(r1e_preds, outcomes)
    metrics.brier_score_market = compute_brier_score(mkt_preds, outcomes)
    metrics.brier_score_base   = float(metrics.base_rate * (1 - metrics.base_rate))

    # Brier Skill Scores
    metrics.bss_r1e    = compute_bss(metrics.brier_score_r1e,    metrics.brier_score_base)
    metrics.bss_market = compute_bss(metrics.brier_score_market, metrics.brier_score_base)

    # Edge vs market
    if not math.isnan(metrics.brier_score_r1e) and not math.isnan(metrics.brier_score_market):
        metrics.brier_edge_vs_market = round(
            metrics.brier_score_r1e - metrics.brier_score_market, 4
        )  # negative = R1E is better

    # Murphy decomposition
    metrics.reliability, metrics.resolution, metrics.uncertainty = \
        compute_murphy_decomposition(r1e_preds, outcomes)

    # Log score
    metrics.log_score_r1e    = compute_log_score(r1e_preds, outcomes)
    metrics.log_score_market = compute_log_score(mkt_preds, outcomes)

    # Reliability bins
    metrics.reliability_bins = compute_reliability_bins(r1e_preds, outcomes)

    # Dimension correlations
    metrics.dimension_correlations = compute_dimension_correlations(df)

    # Error analysis
    valid_r1e = has_r1e
    if valid_r1e.sum() > 0:
        errors = r1e_preds[valid_r1e] - outcomes[valid_r1e]
        metrics.mean_pos_error    = round(float(errors.mean()), 4)
        metrics.mean_abs_error    = round(float(np.abs(errors).mean()), 4)
        metrics.overconfident_pct = round(float((errors > 0).mean()), 4)

    # By prediction range
    ranges = [(0.0,0.3,"<30%"), (0.3,0.5,"30-50%"),
              (0.5,0.7,"50-70%"), (0.7,1.0,">70%")]
    for lo, hi, label in ranges:
        in_range = (r1e_preds >= lo) & (r1e_preds < hi) & valid_r1e
        if in_range.sum() >= 3:
            metrics.by_range[label] = {
                "n":             int(in_range.sum()),
                "mean_predicted": round(float(r1e_preds[in_range].mean()), 3),
                "actual_rate":   round(float(outcomes[in_range].mean()), 3),
                "brier":         round(float(compute_brier_score(r1e_preds[in_range], outcomes[in_range])), 4),
            }

    # Trend: is calibration improving?
    if len(df) >= 20:
        half = len(df) // 2
        # Sort by outcome date
        df_sorted = df.sort_values("outcome_date")
        early  = df_sorted.iloc[:half]
        recent = df_sorted.iloc[half:]

        e_pred = pd.to_numeric(early["r1e_pos_estimate"],  errors="coerce").values
        e_out  = early["binary_outcome"].values.astype(float)
        r_pred = pd.to_numeric(recent["r1e_pos_estimate"], errors="coerce").values
        r_out  = recent["binary_outcome"].values.astype(float)

        metrics.early_brier  = compute_brier_score(e_pred, e_out)
        metrics.recent_brier = compute_brier_score(r_pred, r_out)
        if not math.isnan(metrics.early_brier) and not math.isnan(metrics.recent_brier):
            metrics.is_improving = metrics.recent_brier < metrics.early_brier

    # Status message
    bss = metrics.bss_r1e
    if math.isnan(bss):
        metrics.status_message = "Insufficient R1E predictions to compute BSS."
    elif bss >= 0.30:
        metrics.status_message = f"BSS {bss:.3f} — Exceptional forecasting accuracy. Renaissance-level for this domain."
    elif bss >= 0.20:
        metrics.status_message = f"BSS {bss:.3f} — Strong edge. Institutional-grade forecasting demonstrated."
    elif bss >= 0.10:
        metrics.status_message = f"BSS {bss:.3f} — Meaningful edge over base rates. Keep building the dataset."
    elif bss >= 0.0:
        metrics.status_message = f"BSS {bss:.3f} — Marginal edge. Continue logging outcomes."
    else:
        metrics.status_message = f"BSS {bss:.3f} — Below base rate. Review PoS estimation methodology."

    return metrics


def print_calibration_report(metrics: CalibrationMetrics):
    """Pretty-print the full calibration report."""
    print("\n" + "="*65)
    print("R¹E CALIBRATION REPORT — PoS ACCURACY SCORECARD")
    print("="*65)
    print(f"Events logged:     {metrics.n_events}")
    print(f"With prediction:   {metrics.n_with_prediction}")
    print(f"Actual success %:  {metrics.base_rate:.0%}")
    print()

    if not metrics.sufficient_data:
        print(f"STATUS: {metrics.status_message}")
        print("="*65)
        return

    print("BRIER SCORES (lower = better):")
    print(f"  R¹E model:       {metrics.brier_score_r1e:.4f}")
    print(f"  Market implied:  {metrics.brier_score_market:.4f}")
    print(f"  Base rate bench: {metrics.brier_score_base:.4f}")
    print()
    print("BRIER SKILL SCORE (positive = edge over base rate):")
    print(f"  R¹E BSS:         {metrics.bss_r1e:+.4f}  ← KEY METRIC")
    print(f"  Market BSS:      {metrics.bss_market:+.4f}")
    r1e_wins = (not math.isnan(metrics.brier_edge_vs_market) and
                metrics.brier_edge_vs_market < 0)
    print(f"  R¹E vs market:   {'R¹E WINS' if r1e_wins else 'Market wins'} "
          f"(Δ {metrics.brier_edge_vs_market:+.4f})")
    print()

    if not math.isnan(metrics.reliability):
        print("MURPHY DECOMPOSITION:")
        print(f"  Reliability:     {metrics.reliability:.4f}  (calibration error, lower better)")
        print(f"  Resolution:      {metrics.resolution:.4f}  (predictive spread, higher better)")
        print(f"  Uncertainty:     {metrics.uncertainty:.4f}  (irreducible)")
    print()

    if metrics.reliability_bins:
        print("RELIABILITY DIAGRAM (predicted vs actual):")
        print(f"  {'Range':12s} {'N':>4} {'Predicted':>10} {'Actual':>8} {'Error':>8}")
        for b in metrics.reliability_bins:
            arrow = "←overconfident" if b["calibration_error"] > 0.05 else (
                    "←underconfident" if b["calibration_error"] < -0.05 else "")
            print(f"  {b['predicted_range']:12s} {b['n']:>4} "
                  f"{b['mean_predicted']:>10.0%} {b['mean_actual']:>8.0%} "
                  f"{b['calibration_error']:>+8.0%} {arrow}")
    print()

    if metrics.dimension_correlations:
        print("DIMENSION CORRELATIONS WITH OUTCOME (higher = more predictive):")
        for dim, corr in list(metrics.dimension_correlations.items())[:6]:
            bar = "█" * int(abs(corr) * 20)
            print(f"  {dim:25s} {corr:+.4f}  {bar}")
    print()

    if metrics.is_improving:
        print(f"TREND: IMPROVING ↑  "
              f"Early Brier {metrics.early_brier:.4f} → "
              f"Recent Brier {metrics.recent_brier:.4f}")
    elif not math.isnan(metrics.early_brier):
        print(f"TREND: Stable/declining "
              f"Early {metrics.early_brier:.4f} → Recent {metrics.recent_brier:.4f}")
    print()
    print(f"STATUS: {metrics.status_message}")
    print("="*65)
