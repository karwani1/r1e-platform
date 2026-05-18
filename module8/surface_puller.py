"""
R1E Scanner — Module 8b: Multi-Expiry IBKR Puller
Extends Module 2's single-expiry options fetch to pull IV
across the full term structure (NEAR / MID / FAR / EVENT expiries).

Reuses all of Module 2's IBKR infrastructure:
  - ibkr_connection.py for session management
  - options_puller.py for fetch_option_chain_params, fetch_option_ticker_data

Adds:
  - select_term_structure_expiries() call for multi-expiry selection
  - Fetches ATM straddle for each expiry
  - Assembles into VolSurface
  - Saves to data/vol_surface.csv
"""

import logging
import math
import time
from datetime import datetime, date
from pathlib import Path

import pandas as pd

from module2.ibkr_connection import get_ib, IBKRConfig, rate_limited_call
from module2.options_puller import (
    fetch_option_chain_params, fetch_option_ticker_data,
    fetch_stock_price, select_atm_strike,
)
from module8.vol_surface import (
    ExpirySnapshot, VolSurface,
    select_term_structure_expiries,
    build_vol_surface_from_snapshots,
    vol_surface_to_rows,
)

log = logging.getLogger("r1e.termstructure.puller")

DATA_DIR = Path("data")


def fetch_expiry_snapshot(
    ib,
    ticker:       str,
    expiry:       str,
    expiry_label: str,
    strikes:      list[float],
    stock_price:  float,
    catalyst_date: str,
    days_to_catalyst: int,
    config:       IBKRConfig = None,
) -> ExpirySnapshot | None:
    """
    Fetch ATM straddle for one expiry and return an ExpirySnapshot.
    Reuses Module 2's fetch_option_ticker_data directly.
    """
    if config is None:
        config = IBKRConfig()

    atm_strike  = select_atm_strike(strikes, stock_price)
    exp_date    = datetime.strptime(expiry, "%Y%m%d").date()
    days_to_exp = (exp_date - date.today()).days

    snap = ExpirySnapshot(
        ticker=ticker,
        expiry=expiry,
        expiry_date=exp_date.strftime("%Y-%m-%d"),
        expiry_label=expiry_label,
        days_to_expiry=days_to_exp,
        days_to_catalyst=days_to_catalyst,
        atm_strike=atm_strike,
    )

    # Fetch call
    time.sleep(config.pause_between_tickers)
    call = fetch_option_ticker_data(ib, ticker, expiry, atm_strike, "C")

    # Fetch put
    time.sleep(config.pause_between_tickers)
    put  = fetch_option_ticker_data(ib, ticker, expiry, atm_strike, "P")

    # Populate snapshot
    snap.call_mid = call.mid
    snap.put_mid  = put.mid
    snap.call_oi  = call.open_interest
    snap.put_oi   = put.open_interest

    # Straddle
    if not math.isnan(call.mid) and not math.isnan(put.mid):
        snap.straddle_mid = round(call.mid + put.mid, 4)
        if stock_price > 0:
            snap.straddle_pct = round(snap.straddle_mid / stock_price, 4)

    # Average IV across legs
    ivs = [v for v in [call.iv, put.iv] if not math.isnan(v) and v > 0]
    if ivs:
        snap.avg_iv = round(sum(ivs) / len(ivs), 4)

    # Spread quality
    total_spread = 0.0
    n_legs = 0
    for leg in [call, put]:
        if not math.isnan(leg.bid) and not math.isnan(leg.ask) and leg.mid > 0:
            total_spread += (leg.ask - leg.bid) / leg.mid
            n_legs += 1
    if n_legs > 0:
        avg_spread = total_spread / n_legs
        if avg_spread < 0.20:
            snap.spread_quality = "GOOD"
        elif avg_spread < 0.50:
            snap.spread_quality = "WIDE"
        else:
            snap.spread_quality = "UNTRADEABLE"

    log.info(
        f"    {ticker} {expiry_label} {expiry}: "
        f"IV={snap.avg_iv:.0%} straddle=${snap.straddle_mid:.2f} "
        f"({snap.spread_quality})"
        if not math.isnan(snap.avg_iv) and not math.isnan(snap.straddle_mid)
        else f"    {ticker} {expiry_label} {expiry}: no data"
    )

    return snap


def fetch_vol_surface(
    ticker:           str,
    catalyst_date:    str,
    days_to_catalyst: int,
    config:           IBKRConfig = None,
) -> VolSurface | None:
    """
    Fetch the full IV term structure for one ticker.
    Returns a VolSurface with NEAR/MID/FAR/EVENT expiry snapshots.
    """
    if config is None:
        config = IBKRConfig()

    ib = get_ib(config)

    log.info(f"Fetching vol surface: {ticker} (catalyst: {catalyst_date})")

    # Stock price
    stock_price = fetch_stock_price(ib, ticker)
    if math.isnan(stock_price) or stock_price <= 0:
        log.warning(f"{ticker}: no stock price")
        return None

    # Option chain params
    result = fetch_option_chain_params(ib, ticker)
    if result is None:
        return None
    chains, con_id = result

    chain    = chains[0]
    expiries = sorted(chain.expirations)
    strikes  = sorted(chain.strikes)

    if not expiries:
        log.warning(f"{ticker}: no expiries")
        return None

    # Select term structure expiries
    expiry_map = select_term_structure_expiries(
        expiries, catalyst_date
    )
    log.info(f"  Expiries selected: {expiry_map}")

    # Fetch each expiry
    snapshots = {}
    for label, expiry in expiry_map.items():
        snap = fetch_expiry_snapshot(
            ib, ticker, expiry, label, strikes,
            stock_price, catalyst_date, days_to_catalyst, config
        )
        if snap:
            snapshots[label] = snap
        time.sleep(config.pause_between_tickers * 2)

    if len(snapshots) < 2:
        log.warning(f"{ticker}: insufficient expiry data ({len(snapshots)} expiries)")
        return None

    surface = build_vol_surface_from_snapshots(
        ticker, stock_price, catalyst_date, days_to_catalyst, snapshots
    )

    log.info(
        f"  {ticker}: structure={surface.structure} "
        f"near/far={surface.near_far_ratio:.2f} "
        f"calendar_opp={surface.has_calendar_opportunity}"
    )

    return surface


def fetch_all_vol_surfaces(
    universe_df: pd.DataFrame,
    config:      IBKRConfig = None,
    max_tickers: int = None,
) -> pd.DataFrame:
    """
    Fetch vol surfaces for all tickers in universe.
    Returns flat DataFrame of ExpirySnapshot rows with surface metrics.
    """
    if config is None:
        config = IBKRConfig()

    df  = universe_df[universe_df["ticker"].notna()].drop_duplicates("ticker")
    if max_tickers:
        df = df.head(max_tickers)

    all_rows = []
    for i, row in df.iterrows():
        ticker        = row["ticker"]
        catalyst_date = str(row.get("primary_completion_date", "") or
                            row.get("catalyst_date", ""))
        days_to_cat   = int(row.get("days_to_catalyst", 180) or 180)

        try:
            surface = fetch_vol_surface(ticker, catalyst_date, days_to_cat, config)
            if surface:
                rows = vol_surface_to_rows(surface)
                all_rows.extend(rows)
        except Exception as e:
            log.error(f"{ticker}: surface fetch error: {e}")

        time.sleep(config.pause_between_tickers * 3)

        if (i + 1) % 10 == 0:
            log.info(f"Progress: {i+1}/{len(df)} tickers")

    return pd.DataFrame(all_rows) if all_rows else pd.DataFrame()
