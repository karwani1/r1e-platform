"""
R¹E Scanner — Module 17a: Bayesian Clinical Trial Simulator
The most sophisticated analytical tool in the R¹E system.

What this does that nothing else does:
  Replaces a PoS point estimate with a full probability distribution.

The market prices a Phase 3 trial as a single number — implied PoS 38%.
This simulator shows you the SHAPE of uncertainty around that number.
A trial with PoS 60% and tight credible interval [56%, 64%] is a
fundamentally different bet from one with PoS 60% but wide interval
[25%, 88%]. The first is a high-confidence wager. The second is a lottery.

The simulator runs 10,000 Monte Carlo draws from the Bayesian posterior
on the true effect size (informed by Phase 2 data) and asks: for each
possible true effect, what is the probability the Phase 3 trial's test
statistic crosses the significance threshold?

Three statistical models, one per endpoint type:
  SURVIVAL:   Log-rank test approximation via Freedman's formula
  BINARY:     Two-proportion z-test with beta posterior on true RR
  CONTINUOUS: Two-sample t-test with normal-inverse-chi-squared posterior

Key outputs per simulation:
  pos_median:           Median of simulated PoS distribution
  pos_ci_lo/hi:         90% credible interval on PoS
  pos_pessimistic:      PoS if true effect is 20% weaker than Phase 2 showed
  p_underpowered:       Probability trial was designed with inadequate power
  variance_signal:      HIGH if wide CI, LOW if tight — tells you conviction level
  scenario_tree:        Success / borderline / failure probability mass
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

log = logging.getLogger("r1e.simulator")

DEFAULT_N_SIM    = 10_000
DEFAULT_ALPHA    = 0.05
DEFAULT_RNG_SEED = None   # None = random each run


# ── Simulation result ─────────────────────────────────────────────────────────
@dataclass
class SimulationResult:
    ticker:           str
    nct_id:           str   = ""
    endpoint_type:    str   = ""   # SURVIVAL / BINARY / CONTINUOUS
    phase3_n:         int   = 0
    n_simulations:    int   = DEFAULT_N_SIM

    # PoS distribution
    pos_median:       float = math.nan   # median across simulations
    pos_mean:         float = math.nan   # mean (can differ from median if skewed)
    pos_ci_lo:        float = math.nan   # 5th percentile
    pos_ci_hi:        float = math.nan   # 95th percentile
    pos_ci_width:     float = math.nan   # hi - lo (uncertainty measure)

    # Scenario tree
    p_clear_success:  float = math.nan   # PoS > 70%
    p_borderline:     float = math.nan   # PoS 40–70%
    p_likely_failure: float = math.nan   # PoS < 40%

    # Sensitivity analysis
    pos_pessimistic:  float = math.nan   # if true effect 20% weaker than Phase 2
    pos_optimistic:   float = math.nan   # if true effect 20% stronger than Phase 2
    sensitivity_label: str  = ""         # LOW / MODERATE / HIGH uncertainty

    # Power analysis
    reconstructed_power: float = math.nan
    p_underpowered:      float = math.nan  # P(power < 80%)
    optimal_n_for_80pct: Optional[int] = None

    # Effect size posterior
    effect_posterior_mean:  float = math.nan
    effect_posterior_ci_lo: float = math.nan
    effect_posterior_ci_hi: float = math.nan

    # Prior vs posterior comparison
    prior_pos:        float = math.nan   # base rate / Module 3 estimate
    pos_update:       float = math.nan   # simulation median - prior_pos
    pos_update_label: str   = ""         # BULLISH_UPDATE / NEUTRAL / BEARISH_UPDATE

    # Signal quality
    phase2_n:         int   = 0          # Phase 2 sample size (more = better posterior)
    posterior_quality: str  = ""         # RICH / ADEQUATE / THIN / NONE
    confidence_in_simulation: float = 0.0  # 0–1

    # Final output
    simulation_signal:  str  = ""   # STRONG_POSITIVE / POSITIVE / NEUTRAL / NEGATIVE
    signal_rationale:   str  = ""


# ── Statistical helpers ───────────────────────────────────────────────────────
def _norm_ppf(p: float) -> float:
    if SCIPY_AVAILABLE:
        return float(scipy_stats.norm.ppf(p))
    # Rational approximation (Abramowitz & Stegun)
    if p <= 0.5:
        t = math.sqrt(-2 * math.log(p))
    else:
        t = math.sqrt(-2 * math.log(1-p))
    c = [2.515517, 0.802853, 0.010328]
    d = [1.432788, 0.189269, 0.001308]
    z = t - (c[0] + c[1]*t + c[2]*t**2) / (1 + d[0]*t + d[1]*t**2 + d[2]*t**3)
    return z if p > 0.5 else -z


def _norm_cdf(x: float) -> float:
    if SCIPY_AVAILABLE:
        return float(scipy_stats.norm.cdf(x))
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


# ── Survival endpoint simulator ───────────────────────────────────────────────
def simulate_survival(
    phase3_n:    int,
    true_hr:     float,        # Phase 2 HR point estimate
    hr_se:       float,        # SE on log(HR) from Phase 2
    alpha:       float = DEFAULT_ALPHA,
    event_rate:  float = 0.75, # proportion of patients who experience event
    n_sim:       int   = DEFAULT_N_SIM,
    rng:         np.random.Generator = None,
) -> dict:
    """
    Bayesian simulation of a Phase 3 survival trial (log-rank test).

    Model:
      1. Draw true log(HR) from N(Phase2_log_HR, hr_se²) [Phase 2 posterior]
      2. Simulate Phase 3 observed log(HR) from N(true_log_HR, se_phase3²)
      3. Compute test statistic; success if z < -z_alpha (one-sided for benefit)
    """
    if rng is None:
        rng = np.random.default_rng()

    n_events   = max(4, int(phase3_n * event_rate))
    se_phase3  = 2 / math.sqrt(n_events)
    z_alpha    = _norm_ppf(1 - alpha)

    # Posterior on true HR from Phase 2
    log_hr_true = rng.normal(math.log(true_hr), hr_se, n_sim)
    true_hrs    = np.exp(log_hr_true)

    # Phase 3 observed outcomes
    log_hr_obs  = rng.normal(log_hr_true, se_phase3)
    test_stats  = log_hr_obs / se_phase3
    successes   = (test_stats < -z_alpha)  # benefit = HR < 1

    # Sensitivity — use posterior percentiles for scenario range
    # Pessimistic: 75th pct of HR posterior (HR closer to 1 = bad)
    # Optimistic:  25th pct of HR posterior (HR further from 1 = good)
    hr_pess = np.percentile(true_hrs, 75)
    hr_opt  = np.percentile(true_hrs, 25)
    pos_pess = ((rng.normal(math.log(hr_pess), se_phase3, n_sim) / se_phase3) < -z_alpha).mean()
    pos_opt  = ((rng.normal(math.log(hr_opt),  se_phase3, n_sim) / se_phase3) < -z_alpha).mean()

    # Power at various n values (for optimal n calculation)
    optimal_n = None
    for test_n in range(50, 5000, 50):
        n_ev   = test_n * event_rate
        se_t   = 2 / math.sqrt(max(1, n_ev))
        z_beta = abs(math.log(true_hr)) / se_t - z_alpha
        if _norm_cdf(z_beta) >= 0.80:
            optimal_n = test_n
            break

    return {
        "successes":         successes,
        "true_hrs":          true_hrs,
        "pos_pessimistic":   float(pos_pess),
        "pos_optimistic":    float(pos_opt),
        "effect_posterior":  true_hrs,
        "optimal_n":         optimal_n,
        "se_phase3":         se_phase3,
    }


# ── Binary endpoint simulator ─────────────────────────────────────────────────
def simulate_binary(
    phase3_n:    int,
    observed_rr: float,        # Phase 2 response rate
    phase2_n:    int,          # Phase 2 sample size
    threshold:   float,        # approval threshold (one-sided H0: RR <= threshold)
    alpha:       float = DEFAULT_ALPHA,
    n_sim:       int   = DEFAULT_N_SIM,
    rng:         np.random.Generator = None,
) -> dict:
    """
    Bayesian simulation of a Phase 3 binary endpoint trial.

    Model:
      1. Beta posterior: Beta(α = RR*n + 0.5, β = (1-RR)*n + 0.5) [Jeffrey's prior]
      2. Draw true RR from posterior
      3. Simulate Phase 3 observed RR from Binomial(n, true_RR)
      4. One-sided z-test: success if (obs_RR - threshold) / SE > z_alpha
    """
    if rng is None:
        rng = np.random.default_rng()

    # Beta posterior from Phase 2
    a = observed_rr * phase2_n + 0.5
    b = (1 - observed_rr) * phase2_n + 0.5
    true_rrs = rng.beta(a, b, n_sim)

    # Phase 3 simulation
    obs_rrs    = rng.binomial(phase3_n, true_rrs) / phase3_n
    se_null    = math.sqrt(threshold * (1 - threshold) / phase3_n)
    test_stats = (obs_rrs - threshold) / se_null
    z_alpha    = _norm_ppf(1 - alpha)
    successes  = test_stats > z_alpha

    # Sensitivity — use posterior percentiles for scenario range
    # Pessimistic: 25th pct of posterior (bad end), Optimistic: 75th pct (good end)
    rr_25 = np.percentile(true_rrs, 25)
    rr_75 = np.percentile(true_rrs, 75)
    obs_pess = rng.binomial(phase3_n, np.clip(np.full(n_sim, rr_25), 0, 1)) / phase3_n
    obs_opt  = rng.binomial(phase3_n, np.clip(np.full(n_sim, rr_75), 0, 1)) / phase3_n
    pos_pess = ((obs_pess - threshold) / se_null > z_alpha).mean()
    pos_opt  = ((obs_opt  - threshold) / se_null > z_alpha).mean()

    # Optimal n for 80% power at observed RR
    optimal_n = None
    for test_n in range(10, 3000, 10):
        se_t   = math.sqrt(threshold * (1-threshold) / test_n)
        delta  = observed_rr - threshold
        power  = _norm_cdf(delta / se_t - z_alpha)
        if power >= 0.80:
            optimal_n = test_n
            break

    return {
        "successes":         successes,
        "true_rrs":          true_rrs,
        "pos_pessimistic":   float(pos_pess),
        "pos_optimistic":    float(pos_opt),
        "effect_posterior":  true_rrs,
        "optimal_n":         optimal_n,
        "se_null":           se_null,
    }


# ── Continuous endpoint simulator ─────────────────────────────────────────────
def simulate_continuous(
    phase3_n:       int,
    observed_smd:   float,     # Phase 2 standardised mean difference
    phase2_n:       int,
    alpha:          float = DEFAULT_ALPHA,
    n_sim:          int   = DEFAULT_N_SIM,
    rng:            np.random.Generator = None,
) -> dict:
    """Simulate continuous endpoint trial (two-sample t-test)."""
    if rng is None:
        rng = np.random.default_rng()

    # Normal posterior on true SMD from Phase 2
    se_phase2 = math.sqrt(2 / phase2_n)
    true_smds = rng.normal(observed_smd, se_phase2, n_sim)

    # Phase 3 simulation
    se_phase3  = math.sqrt(2 / (phase3_n / 2))
    obs_smds   = rng.normal(true_smds, se_phase3)
    z_alpha    = _norm_ppf(1 - alpha)
    test_stats = obs_smds / se_phase3
    successes  = test_stats > z_alpha

    obs_pess = rng.normal(true_smds * 0.80, se_phase3)
    obs_opt  = rng.normal(true_smds * 1.20, se_phase3)
    pos_pess = ((obs_pess / se_phase3) > z_alpha).mean()
    pos_opt  = ((obs_opt  / se_phase3) > z_alpha).mean()

    optimal_n = None
    for test_n in range(20, 3000, 20):
        se_t  = math.sqrt(2 / (test_n / 2))
        power = _norm_cdf(observed_smd / se_t - z_alpha)
        if power >= 0.80:
            optimal_n = test_n
            break

    return {
        "successes":         successes,
        "true_smds":         true_smds,
        "pos_pessimistic":   float(pos_pess),
        "pos_optimistic":    float(pos_opt),
        "effect_posterior":  true_smds,
        "optimal_n":         optimal_n,
        "se_phase3":         se_phase3,
    }


# ── Master simulation function ─────────────────────────────────────────────────
def run_simulation(
    ticker:           str,
    nct_id:           str   = "",
    endpoint_type:    str   = "SURVIVAL",   # SURVIVAL / BINARY / CONTINUOUS
    phase3_n:         int   = 300,
    # Survival params
    true_hr:          float = 0.75,
    hr_se:            float = 0.15,
    # Binary params
    observed_rr:      float = 0.60,
    phase2_n:         int   = 50,
    threshold:        float = 0.50,
    # Continuous params
    observed_smd:     float = 0.50,
    # Shared
    prior_pos:        float = math.nan,
    alpha:            float = DEFAULT_ALPHA,
    n_sim:            int   = DEFAULT_N_SIM,
    seed:             Optional[int] = None,
) -> SimulationResult:
    """
    Master simulation function — routes to the appropriate model.
    Returns a fully populated SimulationResult.
    """
    rng = np.random.default_rng(seed)
    result = SimulationResult(
        ticker=ticker,
        nct_id=nct_id,
        endpoint_type=endpoint_type,
        phase3_n=phase3_n,
        n_simulations=n_sim,
        prior_pos=prior_pos,
        phase2_n=phase2_n,
    )

    # Run the appropriate simulation
    if endpoint_type == "SURVIVAL":
        sim = simulate_survival(phase3_n, true_hr, hr_se, alpha, n_sim=n_sim, rng=rng)
        eff = sim["effect_posterior"]
        result.effect_posterior_mean  = round(float(eff.mean()), 4)
        result.effect_posterior_ci_lo = round(float(np.percentile(eff, 2.5)), 4)
        result.effect_posterior_ci_hi = round(float(np.percentile(eff, 97.5)), 4)
    elif endpoint_type == "BINARY":
        sim = simulate_binary(phase3_n, observed_rr, phase2_n, threshold, alpha, n_sim=n_sim, rng=rng)
        eff = sim["effect_posterior"]
        result.effect_posterior_mean  = round(float(eff.mean()), 4)
        result.effect_posterior_ci_lo = round(float(np.percentile(eff, 2.5)), 4)
        result.effect_posterior_ci_hi = round(float(np.percentile(eff, 97.5)), 4)
    else:
        sim = simulate_continuous(phase3_n, observed_smd, phase2_n, alpha, n_sim=n_sim, rng=rng)
        eff = sim["effect_posterior"]
        result.effect_posterior_mean  = round(float(eff.mean()), 4)
        result.effect_posterior_ci_lo = round(float(np.percentile(eff, 2.5)), 4)
        result.effect_posterior_ci_hi = round(float(np.percentile(eff, 97.5)), 4)

    # PoS distribution — treat each simulation as a Bernoulli draw
    # Bootstrap: compute PoS in 200 bootstrap samples for CI
    successes = sim["successes"].astype(float)
    n_boot    = 200
    boot_pos  = np.array([
        rng.choice(successes, n_sim, replace=True).mean()
        for _ in range(n_boot)
    ])
    result.pos_mean    = round(float(successes.mean()), 4)
    result.pos_median  = round(float(np.median(boot_pos)), 4)
    result.pos_ci_lo   = round(float(np.percentile(boot_pos, 5)), 4)
    result.pos_ci_hi   = round(float(np.percentile(boot_pos, 95)), 4)
    result.pos_ci_width = round(result.pos_ci_hi - result.pos_ci_lo, 4)

    # Sensitivity
    result.pos_pessimistic = round(sim["pos_pessimistic"], 4)
    result.pos_optimistic  = round(sim["pos_optimistic"], 4)

    # Scenario tree
    result.p_clear_success  = round(float((boot_pos > 0.70).mean()), 4)
    result.p_borderline     = round(float(((boot_pos >= 0.40) & (boot_pos <= 0.70)).mean()), 4)
    result.p_likely_failure = round(float((boot_pos < 0.40).mean()), 4)

    # Power
    result.optimal_n_for_80pct = sim.get("optimal_n")
    se_p3 = sim.get("se_phase3") or sim.get("se_null", 0.1)
    if endpoint_type == "SURVIVAL" and not math.isnan(true_hr):
        z_alpha = _norm_ppf(1 - alpha)
        z_beta  = abs(math.log(true_hr)) / se_p3 - z_alpha
        result.reconstructed_power = round(_norm_cdf(z_beta), 3)
    elif endpoint_type == "BINARY":
        z_alpha = _norm_ppf(1 - alpha)
        delta   = observed_rr - threshold
        result.reconstructed_power = round(_norm_cdf(delta / se_p3 - z_alpha), 3)

    result.p_underpowered = round(
        float((boot_pos < result.pos_mean * 0.70).mean()), 4
    ) if not math.isnan(result.pos_mean) else math.nan

    # Posterior quality
    if phase2_n >= 200:
        result.posterior_quality = "RICH"
        result.confidence_in_simulation = 0.90
    elif phase2_n >= 50:
        result.posterior_quality = "ADEQUATE"
        result.confidence_in_simulation = 0.75
    elif phase2_n >= 15:
        result.posterior_quality = "THIN"
        result.confidence_in_simulation = 0.55
    else:
        result.posterior_quality = "NONE"
        result.confidence_in_simulation = 0.30

    # Sensitivity label — based on scenario range (opt - pess) and posterior quality
    scenario_range = result.pos_optimistic - result.pos_pessimistic
    # Thin posterior = amplify uncertainty tier by one level
    posterior_penalty = 1 if result.posterior_quality in ("THIN","NONE") else 0

    if scenario_range <= 0.15 and posterior_penalty == 0:
        result.sensitivity_label = "LOW_UNCERTAINTY"
    elif scenario_range <= 0.30 and posterior_penalty == 0:
        result.sensitivity_label = "MODERATE_UNCERTAINTY"
    elif scenario_range <= 0.15 and posterior_penalty == 1:
        result.sensitivity_label = "MODERATE_UNCERTAINTY"
    else:
        result.sensitivity_label = "HIGH_UNCERTAINTY"

    # Prior vs posterior update
    if not math.isnan(prior_pos):
        result.pos_update = round(result.pos_median - prior_pos, 4)
        if result.pos_update >= 0.10:
            result.pos_update_label = "BULLISH_UPDATE"
        elif result.pos_update <= -0.10:
            result.pos_update_label = "BEARISH_UPDATE"
        else:
            result.pos_update_label = "NEUTRAL"
    else:
        result.pos_update_label = "NO_PRIOR"

    # Overall simulation signal
    pos   = result.pos_median
    width = result.pos_ci_width
    score = 0

    if pos >= 0.75:                     score += 3
    elif pos >= 0.60:                   score += 2
    elif pos >= 0.45:                   score += 1
    else:                               score -= 1

    if width <= 0.10:                   score += 2   # tight CI = high conviction
    elif width <= 0.20:                 score += 1
    elif width >= 0.40:                 score -= 1   # wide CI = uncertain

    if result.pos_update_label == "BULLISH_UPDATE":  score += 1
    if result.pos_update_label == "BEARISH_UPDATE":  score -= 1

    if result.posterior_quality in ("RICH","ADEQUATE"): score += 1

    if score >= 6:
        result.simulation_signal = "STRONG_POSITIVE"
    elif score >= 4:
        result.simulation_signal = "POSITIVE"
    elif score >= 2:
        result.simulation_signal = "NEUTRAL_POSITIVE"
    elif score >= 0:
        result.simulation_signal = "NEUTRAL"
    elif score >= -1:
        result.simulation_signal = "NEUTRAL_NEGATIVE"
    else:
        result.simulation_signal = "NEGATIVE"

    # Rationale
    parts = [
        f"Simulated PoS {pos:.0%} (90% CI: {result.pos_ci_lo:.0%}–{result.pos_ci_hi:.0%})",
        f"{result.sensitivity_label.replace('_',' ')}",
    ]
    if not math.isnan(result.pos_pessimistic):
        parts.append(f"Pessimistic scenario: {result.pos_pessimistic:.0%}")
    if result.pos_update_label != "NO_PRIOR" and not math.isnan(result.pos_update):
        parts.append(f"vs prior {prior_pos:.0%}: {result.pos_update:+.0%} {result.pos_update_label}")
    if result.optimal_n_for_80pct:
        actual_n = phase3_n
        if actual_n < result.optimal_n_for_80pct:
            parts.append(f"⚠ Underpowered: need n={result.optimal_n_for_80pct} for 80% power (have n={actual_n})")
    result.signal_rationale = " | ".join(parts)

    log.info(
        f"Simulation {ticker}: {endpoint_type} n={phase3_n} → "
        f"PoS {pos:.0%} [{result.pos_ci_lo:.0%}–{result.pos_ci_hi:.0%}] "
        f"[{result.sensitivity_label}] {result.simulation_signal}"
    )
    return result
