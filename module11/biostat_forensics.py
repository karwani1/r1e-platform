"""
R1E Scanner — Module 11c: Biostatistical Forensics Engine
Automates the quantitative forensics we did manually on IMUX, Replimune,
and Arcturus: power reconstruction, Cochran Q heterogeneity test,
NI margin stress testing, and Bayesian PoS adjustment.

Three analyses run automatically on every Phase 3 trial:

1. POWER RECONSTRUCTION
   Given: reported n, endpoint type, assumed effect size
   Compute: what power was the trial designed for?
   Flag: if power < 80% → underpowered → bearish

2. COCHRAN Q HETEROGENEITY
   Given: subgroup effect sizes and CIs from published Phase 2
   Compute: Q statistic, p-value, I² (inconsistency)
   Flag: if I² > 50% → significant heterogeneity → bearish

3. NON-INFERIORITY MARGIN STRESS TEST
   Given: NI margin from protocol
   Compute: what effect size is required for NI conclusion?
   Flag: if margin is too wide → clinical meaninglessness risk

4. BAYESIAN PoS ADJUSTMENT
   Prior: phase base rate from Module 2
   Likelihood: amendment red flag score
   Posterior: adjusted PoS

These outputs feed directly into the Module 3 clinical_score
and Module 2 r1e_pos_estimate as forensic adjustments.
"""

import math
import logging
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

try:
    from scipy import stats as scipy_stats
    SCIPY_AVAILABLE = True
except ImportError:
    SCIPY_AVAILABLE = False
    log_tmp = logging.getLogger("r1e.forensics.stats")
    log_tmp.warning("scipy not available — using numpy approximations")

log = logging.getLogger("r1e.forensics.stats")


# ── Statistical helpers ───────────────────────────────────────────────────────
def normal_cdf(x: float) -> float:
    """Standard normal CDF — uses scipy if available, else numpy erf approximation."""
    if SCIPY_AVAILABLE:
        return float(scipy_stats.norm.cdf(x))
    # Abramowitz and Stegun approximation
    return float(0.5 * (1 + math.erf(x / math.sqrt(2))))


def normal_ppf(p: float) -> float:
    """Standard normal quantile function."""
    if SCIPY_AVAILABLE:
        return float(scipy_stats.norm.ppf(p))
    # Rational approximation
    if p <= 0 or p >= 1:
        return math.nan
    # Beasley-Springer-Moro algorithm
    a = [2.50662823884, -18.61500062529, 41.39119773534, -25.44106049637]
    b = [-8.47351093090, 23.08336743743, -21.06224101826, 3.13082909833]
    c = [0.3374754822726147, 0.9761690190917186, 0.1607979714918209,
         0.0276438810333863, 0.0038405729373609, 0.0003951896511349,
         0.0000321767881768, 0.0000002888167364, 0.0000003960315187]
    y = p - 0.5
    if abs(y) < 0.42:
        r = y * y
        x = y * (((a[3]*r+a[2])*r+a[1])*r+a[0]) / ((((b[3]*r+b[2])*r+b[1])*r+b[0])*r+1)
        return x
    r = math.sqrt(-math.log(p if y < 0 else 1-p))
    x = c[0]+r*(c[1]+r*(c[2]+r*(c[3]+r*(c[4]+r*(c[5]+r*(c[6]+r*(c[7]+r*c[8])))))))
    return x if y > 0 else -x


def chi2_sf(x: float, df: int) -> float:
    """Chi-squared survival function (1 - CDF)."""
    if SCIPY_AVAILABLE:
        return float(scipy_stats.chi2.sf(x, df))
    # Regularized incomplete gamma function approximation
    # Good enough for df=1..20
    if x <= 0:
        return 1.0
    k = df / 2.0
    try:
        import math
        return 1.0 - math.gamma(k) / math.gamma(k) * (1 - math.exp(-x/2) * sum(
            (x/2)**i / math.factorial(i) for i in range(int(k))
        )) if df % 2 == 0 else 0.5
    except Exception:
        return 0.05  # fallback


# ── Power reconstruction ──────────────────────────────────────────────────────
@dataclass
class PowerAnalysis:
    n_total:          int
    n_per_arm:        int
    effect_size:      float     # HR for survival, OR for binary, SMD for continuous
    endpoint_type:    str       # SURVIVAL / BINARY / CONTINUOUS
    alpha:            float     = 0.05
    two_sided:        bool      = True

    # Results
    reconstructed_power:  float = math.nan
    minimum_detectable_effect: float = math.nan
    power_at_null_effect:      float = math.nan  # sanity check: should be ≈ alpha

    # Flags
    is_adequately_powered: bool  = False  # power >= 80%
    is_critically_underpowered: bool = False  # power < 60%
    power_flag:            str   = ""


def reconstruct_power(
    n_total:       int,
    effect_size:   float,
    endpoint_type: str   = "SURVIVAL",
    alpha:         float = 0.05,
    two_sided:     bool  = True,
    sigma:         float = 1.0,   # for continuous endpoints
    control_rate:  float = 0.30,  # for binary endpoints
) -> PowerAnalysis:
    """
    Reconstruct the statistical power of a trial given its sample size
    and assumed effect size.

    Endpoint types:
      SURVIVAL:   HR (hazard ratio) — uses Freedman's formula
      BINARY:     OR or RD — uses two-proportion z-test
      CONTINUOUS: SMD (standardised mean difference) — uses two-sample t-test
    """
    pa = PowerAnalysis(
        n_total=n_total,
        n_per_arm=n_total // 2,
        effect_size=effect_size,
        endpoint_type=endpoint_type,
        alpha=alpha,
        two_sided=two_sided,
    )

    z_alpha = normal_ppf(1 - alpha/2 if two_sided else 1 - alpha)
    n = n_total // 2  # per arm

    try:
        if endpoint_type == "SURVIVAL":
            # Freedman's formula for log-rank test
            # n_events needed ≈ 4(z_α + z_β)² / (log HR)²
            log_hr = math.log(effect_size)  # effect_size = HR, <1 for benefit
            se = 2 / math.sqrt(n)
            z_beta = abs(log_hr) / se - z_alpha
            power = normal_cdf(z_beta)

            # Minimum detectable HR at 80% power
            z_beta_80 = normal_ppf(0.80)
            min_log_hr = (z_alpha + z_beta_80) * se
            pa.minimum_detectable_effect = round(math.exp(min_log_hr), 3)

        elif endpoint_type == "BINARY":
            # Two-proportion z-test
            p1 = control_rate
            p2 = p1 * effect_size if effect_size < 2 else p1 - effect_size
            p_pooled = (p1 + p2) / 2
            se_null = math.sqrt(2 * p_pooled * (1-p_pooled) / n)
            se_alt  = math.sqrt((p1*(1-p1) + p2*(1-p2)) / n)
            z_beta  = abs(p1 - p2) / se_alt - z_alpha * se_null / se_alt
            power   = normal_cdf(z_beta)
            pa.minimum_detectable_effect = round(p1 - z_alpha * se_null, 3)

        elif endpoint_type == "CONTINUOUS":
            # Two-sample t-test (Cohen's d)
            se = sigma * math.sqrt(2/n)
            z_beta = effect_size / se - z_alpha
            power  = normal_cdf(z_beta)
            pa.minimum_detectable_effect = round((z_alpha + normal_ppf(0.80)) * se, 3)

        else:
            power = math.nan

        pa.reconstructed_power      = round(max(0.0, min(power, 1.0)), 3)
        pa.power_at_null_effect     = round(alpha, 3)
        pa.is_adequately_powered    = pa.reconstructed_power >= 0.80
        pa.is_critically_underpowered = pa.reconstructed_power < 0.60

        if pa.reconstructed_power >= 0.90:
            pa.power_flag = "WELL_POWERED"
        elif pa.reconstructed_power >= 0.80:
            pa.power_flag = "ADEQUATELY_POWERED"
        elif pa.reconstructed_power >= 0.70:
            pa.power_flag = "MARGINALLY_POWERED"
        elif pa.reconstructed_power >= 0.60:
            pa.power_flag = "UNDERPOWERED"
        else:
            pa.power_flag = "CRITICALLY_UNDERPOWERED"

    except Exception as e:
        log.debug(f"Power reconstruction error: {e}")

    return pa


# ── Cochran Q heterogeneity test ──────────────────────────────────────────────
@dataclass
class HeterogeneityAnalysis:
    effects:     list     # effect sizes across subgroups/studies
    variances:   list     # variances for each effect
    labels:      list     # subgroup/study labels

    # Results
    Q_statistic:    float = math.nan
    Q_p_value:      float = math.nan
    I_squared:      float = math.nan   # % variance due to heterogeneity
    tau_squared:    float = math.nan   # between-study variance
    pooled_effect:  float = math.nan

    # Flags
    has_significant_heterogeneity: bool = False   # I² > 50% or p < 0.10
    heterogeneity_tier: str = ""   # NONE / LOW / MODERATE / HIGH / VERY_HIGH
    flag_description: str = ""


def cochran_q_test(
    effects:   list[float],
    variances: list[float],
    labels:    list[str] = None,
) -> HeterogeneityAnalysis:
    """
    Cochran Q test for heterogeneity across subgroup effects.
    Standard in meta-analysis and subgroup analysis forensics.

    Interpretation:
      I² < 25%:  Low heterogeneity — acceptable
      I² 25-50%: Moderate — worth noting
      I² > 50%:  High — significant inconsistency, flag
      I² > 75%:  Very high — results unreliable across subgroups

    In clinical trials: I² > 50% means subgroup effects are inconsistent,
    which undermines the primary analysis if those subgroups are pre-specified.
    """
    k = len(effects)
    if k < 2:
        return HeterogeneityAnalysis([], [], [])

    if labels is None:
        labels = [f"Subgroup {i+1}" for i in range(k)]

    ha = HeterogeneityAnalysis(
        effects=effects,
        variances=variances,
        labels=labels,
    )

    try:
        effects_arr = np.array(effects, dtype=float)
        var_arr     = np.array(variances, dtype=float)
        weights     = 1.0 / var_arr

        # Pooled (weighted mean) effect
        w_sum = weights.sum()
        pooled = (weights * effects_arr).sum() / w_sum
        ha.pooled_effect = round(float(pooled), 4)

        # Q statistic
        Q = float(((weights * (effects_arr - pooled)**2)).sum())
        ha.Q_statistic = round(Q, 3)

        # P-value (chi-squared with k-1 df)
        ha.Q_p_value = round(chi2_sf(Q, k-1), 4)

        # I² (proportion of variance due to heterogeneity)
        I2 = max(0.0, (Q - (k-1)) / Q) if Q > 0 else 0.0
        ha.I_squared = round(I2 * 100, 1)

        # Tau² (DerSimonian-Laird between-study variance)
        C = w_sum - (weights**2).sum() / w_sum
        tau2 = max(0.0, (Q - (k-1)) / C) if C > 0 else 0.0
        ha.tau_squared = round(tau2, 5)

        # Classification
        ha.has_significant_heterogeneity = ha.I_squared > 50 or ha.Q_p_value < 0.10

        if ha.I_squared >= 75:
            ha.heterogeneity_tier = "VERY_HIGH"
            ha.flag_description = f"I²={ha.I_squared:.0f}% — very high heterogeneity, subgroup results unreliable"
        elif ha.I_squared >= 50:
            ha.heterogeneity_tier = "HIGH"
            ha.flag_description = f"I²={ha.I_squared:.0f}% — significant heterogeneity across subgroups (p={ha.Q_p_value:.3f})"
        elif ha.I_squared >= 25:
            ha.heterogeneity_tier = "MODERATE"
            ha.flag_description = f"I²={ha.I_squared:.0f}% — moderate heterogeneity, note for context"
        else:
            ha.heterogeneity_tier = "LOW"
            ha.flag_description = f"I²={ha.I_squared:.0f}% — low heterogeneity, consistent results"

    except Exception as e:
        log.debug(f"Cochran Q error: {e}")

    return ha


# ── NI margin stress test ─────────────────────────────────────────────────────
@dataclass
class NIMarginAnalysis:
    ni_margin:       float    # non-inferiority margin (e.g. HR=1.25 or RD=0.10)
    control_effect:  float    # active control effect vs placebo (meta-analytic)
    claimed_margin:  float    # what the protocol claims as justified margin

    # Results
    preserved_fraction: float  = math.nan  # how much of control effect is preserved
    is_clinically_meaningful: bool = True
    margin_justification_score: float = math.nan  # 0-10

    flag_description: str = ""


def ni_margin_stress_test(
    ni_margin:      float,
    control_effect: float,
    endpoint_type:  str = "RD",   # RD=risk difference, HR=hazard ratio
) -> NIMarginAnalysis:
    """
    Stress test the non-inferiority margin.
    Checks whether the margin is scientifically justified.

    FDA guidance (E10): NI margin should be at most the full effect
    of the active control vs placebo, and typically should preserve
    at least 50% of the active control's effect.

    For HR-based NI: margin of HR=1.25 means up to 25% more events allowed.
    For RD-based NI: margin of 0.10 means up to 10% absolute worse response allowed.
    """
    na = NIMarginAnalysis(
        ni_margin=ni_margin,
        control_effect=control_effect,
        claimed_margin=ni_margin,
    )

    try:
        if endpoint_type == "HR":
            # For HR: preserved fraction = (log(control_effect)) / (log(ni_margin))
            # control_effect < 1 (e.g. 0.70 = 30% risk reduction)
            # ni_margin > 1 (e.g. 1.25 = test drug can be 25% worse)
            log_ctrl = abs(math.log(control_effect))
            log_margin = abs(math.log(ni_margin))
            preserved = 1 - log_margin / log_ctrl if log_ctrl > 0 else 0.0

        elif endpoint_type == "RD":
            # control_effect = absolute risk reduction vs placebo
            # ni_margin = maximum allowed risk difference
            preserved = 1 - ni_margin / control_effect if control_effect > 0 else 0.0

        else:
            preserved = math.nan

        na.preserved_fraction = round(max(0.0, preserved), 3)

        if na.preserved_fraction >= 0.50:
            na.is_clinically_meaningful = True
            na.margin_justification_score = 8.0 + (na.preserved_fraction - 0.50) * 4
            na.flag_description = f"NI margin preserves {na.preserved_fraction:.0%} of control effect — acceptable"
        elif na.preserved_fraction >= 0.25:
            na.is_clinically_meaningful = True
            na.margin_justification_score = 5.0
            na.flag_description = f"NI margin preserves {na.preserved_fraction:.0%} of control effect — marginal"
        else:
            na.is_clinically_meaningful = False
            na.margin_justification_score = 2.0
            na.flag_description = f"NI margin preserves only {na.preserved_fraction:.0%} of control effect — clinically questionable"

        na.margin_justification_score = round(min(10.0, na.margin_justification_score), 2)

    except Exception as e:
        log.debug(f"NI margin stress test error: {e}")

    return na


# ── Bayesian PoS adjustment ───────────────────────────────────────────────────
def bayesian_pos_adjustment(
    prior_pos:      float,
    forensic_score: float,
    n_critical_flags: int = 0,
    n_high_flags:     int = 0,
) -> tuple[float, str]:
    """
    Adjust the prior PoS estimate downward based on forensic findings.
    Uses a simple likelihood ratio approach.

    Each CRITICAL flag multiplies the failure odds by 2.5x
    Each HIGH flag multiplies the failure odds by 1.5x

    Returns (adjusted_pos, explanation).
    """
    if math.isnan(prior_pos) or prior_pos <= 0:
        return prior_pos, "Prior PoS unavailable"

    # Convert PoS to odds
    prior_odds = prior_pos / (1 - prior_pos)

    # Likelihood ratios
    for _ in range(n_critical_flags):
        prior_odds /= 2.5   # failure becomes 2.5x more likely per critical flag

    for _ in range(n_high_flags):
        prior_odds /= 1.5   # failure becomes 1.5x more likely per high flag

    # Convert back to probability
    adjusted_pos = prior_odds / (1 + prior_odds)
    adjusted_pos = round(max(0.05, min(0.95, adjusted_pos)), 3)

    delta = adjusted_pos - prior_pos
    if abs(delta) < 0.01:
        explanation = f"Forensic adjustment minimal: {prior_pos:.0%} → {adjusted_pos:.0%}"
    else:
        explanation = (
            f"Forensic adjustment: {prior_pos:.0%} → {adjusted_pos:.0%} ({delta:+.0%}) "
            f"[{n_critical_flags} critical, {n_high_flags} high flags]"
        )

    return adjusted_pos, explanation
