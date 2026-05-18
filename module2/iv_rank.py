"""
R1E Scanner — Module 2d: IV Rank Calculator
Pulls 52-week historical IV from IBKR to compute IV rank and percentile.

IV Rank = (current IV - 52w low IV) / (52w high IV - 52w low IV)
IV Percentile = % of days in past year where IV was BELOW current IV

The IV rank is the single most useful tactical signal:
  - IV rank < 25 → options are cheap relative to history → BUY options
  - IV rank > 75 → options are expensive → prefer equity over options

AVIR example from our session: IV rank 13 = options at 13th percentile,
meaning options were MORE expensive 87% of the past year. Extremely cheap
heading into a binary catalyst.
"""

import logging
import math
from datetime import date, timedelta, datetime
from pathlib import Path

import pandas as pd
from ib_insync import IB, Stock
from ib_insync import util

from module2.ibkr_connection import get_ib, rate_limited_call, IBKRConfig

log = logging.getLogger("r1e.iv_rank")


def fetch_historical_iv(
    ib: IB,
    ticker: str,
    lookback_days: int = 365,
) -> list[float]:
    """
    Fetch daily historical implied volatility for a ticker from IBKR.
    Uses IBKR's OPTION_IMPLIED_VOLATILITY bar type.
    Returns a list of daily IV values (annualised, 0–1 scale).
    """
    stock = Stock(ticker, "SMART", "USD")
    try:
        qualified = rate_limited_call(ib.qualifyContracts, stock)
        if not qualified:
            return []
        contract = qualified[0]
    except Exception as e:
        log.debug(f"{ticker}: qualify failed: {e}")
        return []

    end_date = datetime.today().strftime("%Y%m%d %H:%M:%S")

    try:
        bars = rate_limited_call(
            ib.reqHistoricalData,
            contract,
            endDateTime=end_date,
            durationStr=f"{lookback_days} D",
            barSizeSetting="1 day",
            whatToShow="OPTION_IMPLIED_VOLATILITY",
            useRTH=True,
            formatDate=1,
            keepUpToDate=False,
        )
    except Exception as e:
        log.debug(f"{ticker}: historical IV request failed: {e}")
        return []

    if not bars:
        return []

    # bars[i].close = daily IV value
    iv_values = [b.close for b in bars if b.close and b.close > 0]
    return iv_values


def compute_iv_rank(iv_values: list[float], current_iv: float) -> dict:
    """
    Compute IV rank and percentile from a list of historical IV values.

    Returns dict with:
      iv_rank:       (current - 52w_low) / (52w_high - 52w_low)
      iv_percentile: fraction of past days where IV was BELOW current
      iv_52w_high:   maximum IV in lookback period
      iv_52w_low:    minimum IV in lookback period
      iv_52w_avg:    mean IV over lookback period
    """
    if not iv_values or math.isnan(current_iv):
        return {
            "iv_rank": math.nan,
            "iv_percentile": math.nan,
            "iv_52w_high": math.nan,
            "iv_52w_low": math.nan,
            "iv_52w_avg": math.nan,
        }

    low  = min(iv_values)
    high = max(iv_values)
    avg  = sum(iv_values) / len(iv_values)

    # IV rank (MarketChameleon style)
    iv_rank = (current_iv - low) / (high - low) if (high - low) > 0 else math.nan

    # IV percentile: % of past days where IV < current
    below_current = sum(1 for v in iv_values if v < current_iv)
    iv_percentile = below_current / len(iv_values)

    return {
        "iv_rank":       round(iv_rank * 100, 1) if not math.isnan(iv_rank) else math.nan,
        "iv_percentile": round(iv_percentile * 100, 1),
        "iv_52w_high":   round(high * 100, 1),   # convert to % display
        "iv_52w_low":    round(low  * 100, 1),
        "iv_52w_avg":    round(avg  * 100, 1),
    }


def enrich_options_df_with_iv_rank(
    options_df: pd.DataFrame,
    config: IBKRConfig = None,
) -> pd.DataFrame:
    """
    Add iv_rank_52w and iv_percentile columns to the options DataFrame.
    Pulls 365 days of historical IV from IBKR for each ticker.
    """
    if config is None:
        config = IBKRConfig()

    ib = get_ib(config)
    df = options_df.copy()

    for i, row in df.iterrows():
        ticker     = row["ticker"]
        current_iv = row.get("avg_iv", math.nan)

        if math.isnan(current_iv) or current_iv <= 0:
            continue

        log.info(f"  IV rank: {ticker} (current IV: {current_iv:.0%})")
        iv_history = fetch_historical_iv(ib, ticker)

        if iv_history:
            stats = compute_iv_rank(iv_history, current_iv)
            df.at[i, "iv_rank_52w"]    = stats["iv_rank"]
            df.at[i, "iv_percentile"]  = stats["iv_percentile"]
            df.at[i, "iv_52w_high"]    = stats["iv_52w_high"]
            df.at[i, "iv_52w_low"]     = stats["iv_52w_low"]
            df.at[i, "iv_52w_avg"]     = stats["iv_52w_avg"]
            log.info(
                f"    rank={stats['iv_rank']:.0f} | "
                f"pct={stats['iv_percentile']:.0f} | "
                f"52w: {stats['iv_52w_low']:.0f}%–{stats['iv_52w_high']:.0f}%"
            )
        else:
            log.debug(f"  {ticker}: no historical IV data")

    return df


def interpret_iv_rank(iv_rank: float, days_to_catalyst: int) -> str:
    """
    Plain-English interpretation of IV rank in context of catalyst proximity.
    This text goes directly into the email digest (Module 4).
    """
    if math.isnan(iv_rank):
        return "IV rank unavailable."

    if iv_rank < 15:
        base = f"IV rank {iv_rank:.0f} — options are historically cheap (cheaper than {100-iv_rank:.0f}% of past year)."
        if days_to_catalyst <= 90:
            return base + " With catalyst <90 days out, this is an unusually attractive entry for calls."
        return base + " IV likely to expand as catalyst approaches."
    elif iv_rank < 35:
        return f"IV rank {iv_rank:.0f} — options moderately cheap. Reasonable entry for long options."
    elif iv_rank < 65:
        return f"IV rank {iv_rank:.0f} — options fairly priced relative to history. Equity may be more efficient than options."
    elif iv_rank < 80:
        return f"IV rank {iv_rank:.0f} — options somewhat elevated. Prefer equity over options; theta drag is meaningful."
    else:
        return f"IV rank {iv_rank:.0f} — options expensive (top {100-iv_rank:.0f}% of 52-week range). Strong preference for equity over options."
