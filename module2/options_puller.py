"""
R1E Scanner — Module 2b: Options Chain Puller
For each ticker in the universe, fetches:
  - Available expiry dates from IBKR
  - Selects the expiry that best brackets the catalyst date
  - Pulls ATM call + put: bid/ask, IV, OI, mid price
  - Computes straddle price and implied expected move

Output: data/options_data.csv
"""

import logging
import time
import math
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from typing import Optional

import pandas as pd
from ib_insync import IB, Stock, Option, Contract
from ib_insync import util

from module2.ibkr_connection import get_ib, rate_limited_call, IBKRConfig

log = logging.getLogger("r1e.options")


# ── Data structures ───────────────────────────────────────────────────────────
@dataclass
class OptionLeg:
    strike:      float
    right:       str        # 'C' or 'P'
    expiry:      str        # YYYYMMDD
    bid:         float = math.nan
    ask:         float = math.nan
    mid:         float = math.nan
    iv:          float = math.nan   # annualised implied vol (0–1 scale, e.g. 0.85 = 85%)
    open_interest: int = 0
    last:        float = math.nan
    delta:       float = math.nan
    gamma:       float = math.nan
    theta:       float = math.nan
    vega:        float = math.nan


@dataclass
class StraddleSnapshot:
    ticker:            str
    scan_date:         str
    stock_price:       float

    # Chosen expiry
    expiry:            str
    expiry_date:       str          # YYYY-MM-DD
    days_to_expiry:    int
    catalyst_date:     str          # from Module 1

    # ATM strike used
    atm_strike:        float

    # Call leg
    call_bid:          float = math.nan
    call_ask:          float = math.nan
    call_mid:          float = math.nan
    call_iv:           float = math.nan
    call_oi:           int   = 0

    # Put leg
    put_bid:           float = math.nan
    put_ask:           float = math.nan
    put_mid:           float = math.nan
    put_iv:            float = math.nan
    put_oi:            int   = 0

    # Derived
    straddle_mid:          float = math.nan
    straddle_pct:          float = math.nan   # straddle / stock price
    avg_iv:                float = math.nan
    iv_rank_52w:           float = math.nan   # populated in Module 2c
    call_put_oi_ratio:     float = math.nan
    spread_quality:        str   = "unknown"  # GOOD / WIDE / UNTRADEABLE
    error:                 str   = ""


# ── Expiry selection ──────────────────────────────────────────────────────────
def select_best_expiry(
    available_expiries: list[str],   # YYYYMMDD strings from IBKR
    catalyst_date_str: str,          # YYYY-MM-DD from Module 1
    min_days_beyond_catalyst: int = 14,
    max_days_beyond_catalyst: int = 60,
) -> str | None:
    """
    Choose the expiry that sits just beyond the catalyst date.
    Logic: find expiries that are at least 14 days after the catalyst date
    but no more than 60 days beyond — gives time for the stock to react
    while minimising theta decay overpayment.
    Falls back to the nearest expiry at least 45 days out if none bracket cleanly.
    """
    if not catalyst_date_str or pd.isna(catalyst_date_str):
        # No catalyst date — pick nearest expiry ≥ 45 days out
        today = date.today()
        candidates = []
        for e in available_expiries:
            try:
                exp_date = datetime.strptime(e, "%Y%m%d").date()
                if (exp_date - today).days >= 45:
                    candidates.append(e)
            except ValueError:
                continue
        return candidates[0] if candidates else None

    try:
        cat_date = datetime.strptime(catalyst_date_str, "%Y-%m-%d").date()
    except ValueError:
        cat_date = datetime.strptime(catalyst_date_str[:7] + "-01", "%Y-%m-%d").date()

    lo = cat_date + timedelta(days=min_days_beyond_catalyst)
    hi = cat_date + timedelta(days=max_days_beyond_catalyst)

    # Ideal: expiry falls between lo and hi
    for e in sorted(available_expiries):
        try:
            exp_date = datetime.strptime(e, "%Y%m%d").date()
            if lo <= exp_date <= hi:
                return e
        except ValueError:
            continue

    # Fallback: first expiry after the catalyst
    for e in sorted(available_expiries):
        try:
            exp_date = datetime.strptime(e, "%Y%m%d").date()
            if exp_date > cat_date:
                return e
        except ValueError:
            continue

    return None


# ── ATM strike selection ──────────────────────────────────────────────────────
def select_atm_strike(strikes: list[float], stock_price: float) -> float:
    """Return the available strike closest to the current stock price."""
    return min(strikes, key=lambda s: abs(s - stock_price))


# ── Core option data fetch ────────────────────────────────────────────────────
def fetch_option_chain_params(ib: IB, ticker: str) -> tuple[list, int] | None:
    """
    Fetch option chain parameters for a ticker.
    Returns (list of OptionChain objects, underlying conId) or None on failure.
    """
    # Step 1: qualify the underlying stock contract
    stock = Stock(ticker, "SMART", "USD")
    try:
        contracts = rate_limited_call(ib.qualifyContracts, stock)
    except Exception as e:
        log.warning(f"{ticker}: qualifyContracts failed: {e}")
        return None

    if not contracts:
        log.warning(f"{ticker}: no contract found")
        return None

    underlying = contracts[0]
    con_id = underlying.conId

    # Step 2: get option chain definition (expiries + strikes)
    try:
        chains = rate_limited_call(
            ib.reqSecDefOptParams,
            underlyingSymbol=ticker,
            futFopExchange="",
            underlyingSecType="STK",
            underlyingConId=con_id,
        )
    except Exception as e:
        log.warning(f"{ticker}: reqSecDefOptParams failed: {e}")
        return None

    if not chains:
        log.warning(f"{ticker}: no option chains returned")
        return None

    return chains, con_id


def fetch_option_ticker_data(
    ib: IB,
    ticker: str,
    expiry: str,
    strike: float,
    right: str,          # 'C' or 'P'
    exchange: str = "SMART",
) -> OptionLeg:
    """
    Fetch live market data for a single option contract.
    Returns an OptionLeg with bid/ask/IV/OI populated.
    """
    leg = OptionLeg(strike=strike, right=right, expiry=expiry)

    contract = Option(
        symbol=ticker,
        lastTradeDateOrContractMonth=expiry,
        strike=strike,
        right=right,
        exchange=exchange,
        currency="USD",
    )

    try:
        qualified = rate_limited_call(ib.qualifyContracts, contract)
        if not qualified:
            leg.error = "qualify_failed"
            return leg
        contract = qualified[0]
    except Exception as e:
        leg.error = f"qualify_error: {e}"
        return leg

    # Request market data with generic tick 100 (OI) and 106 (IV)
    try:
        ticker_obj = rate_limited_call(
            ib.reqMktData,
            contract,
            genericTickList="100,101,106",   # 100=OI, 101=bid/ask, 106=impVol
            snapshot=True,
            regulatorySnapshot=False,
        )
        # Wait for snapshot to populate (snapshot=True means one-shot)
        ib.sleep(1.5)

        leg.bid  = ticker_obj.bid  if not math.isnan(ticker_obj.bid)  else math.nan
        leg.ask  = ticker_obj.ask  if not math.isnan(ticker_obj.ask)  else math.nan
        leg.last = ticker_obj.last if not math.isnan(ticker_obj.last) else math.nan

        # Mid price
        if not math.isnan(leg.bid) and not math.isnan(leg.ask) and leg.ask > 0:
            leg.mid = round((leg.bid + leg.ask) / 2, 4)

        # Implied volatility (annualised, 0–1 scale)
        if ticker_obj.modelGreeks:
            g = ticker_obj.modelGreeks
            leg.iv    = g.impliedVol  if g.impliedVol  and g.impliedVol > 0  else math.nan
            leg.delta = g.delta       if g.delta        is not None           else math.nan
            leg.gamma = g.gamma       if g.gamma        is not None           else math.nan
            leg.theta = g.theta       if g.theta        is not None           else math.nan
            leg.vega  = g.vega        if g.vega         is not None           else math.nan
        elif not math.isnan(ticker_obj.impliedVolatility):
            leg.iv = ticker_obj.impliedVolatility

        # Open interest
        if not math.isnan(ticker_obj.callOpenInterest) and right == "C":
            leg.open_interest = int(ticker_obj.callOpenInterest)
        elif not math.isnan(ticker_obj.putOpenInterest) and right == "P":
            leg.open_interest = int(ticker_obj.putOpenInterest)

        # Cancel subscription to free up data lines
        ib.cancelMktData(contract)

    except Exception as e:
        leg.error = f"mktdata_error: {e}"
        log.debug(f"{ticker} {right}{strike} {expiry}: {e}")

    return leg


# ── Stock price fetch ─────────────────────────────────────────────────────────
def fetch_stock_price(ib: IB, ticker: str) -> float:
    """Fetch the current last/mid price for a stock."""
    stock = Stock(ticker, "SMART", "USD")
    try:
        qualified = rate_limited_call(ib.qualifyContracts, stock)
        if not qualified:
            return math.nan
        ticker_obj = rate_limited_call(
            ib.reqMktData, qualified[0], snapshot=True
        )
        ib.sleep(1.0)
        price = ticker_obj.last
        if math.isnan(price) or price <= 0:
            price = (ticker_obj.bid + ticker_obj.ask) / 2
        ib.cancelMktData(qualified[0])
        return round(float(price), 4)
    except Exception as e:
        log.debug(f"{ticker} stock price error: {e}")
        return math.nan


# ── Straddle calculation ──────────────────────────────────────────────────────
def compute_straddle(
    ticker: str,
    stock_price: float,
    catalyst_date: str,
    call_leg: OptionLeg,
    put_leg: OptionLeg,
    expiry: str,
) -> StraddleSnapshot:
    """Combine call + put legs into a StraddleSnapshot with derived metrics."""
    snap = StraddleSnapshot(
        ticker=ticker,
        scan_date=datetime.today().strftime("%Y-%m-%d"),
        stock_price=stock_price,
        expiry=expiry,
        expiry_date=datetime.strptime(expiry, "%Y%m%d").strftime("%Y-%m-%d"),
        days_to_expiry=(datetime.strptime(expiry, "%Y%m%d").date() - date.today()).days,
        catalyst_date=catalyst_date,
        atm_strike=call_leg.strike,
        call_bid=call_leg.bid, call_ask=call_leg.ask, call_mid=call_leg.mid,
        call_iv=call_leg.iv,   call_oi=call_leg.open_interest,
        put_bid=put_leg.bid,   put_ask=put_leg.ask,  put_mid=put_leg.mid,
        put_iv=put_leg.iv,     put_oi=put_leg.open_interest,
    )

    # Straddle mid = sum of both mids
    if not math.isnan(call_leg.mid) and not math.isnan(put_leg.mid):
        snap.straddle_mid = round(call_leg.mid + put_leg.mid, 4)
        if stock_price > 0:
            snap.straddle_pct = round(snap.straddle_mid / stock_price, 4)

    # Average IV
    ivs = [v for v in [call_leg.iv, put_leg.iv] if not math.isnan(v)]
    if ivs:
        snap.avg_iv = round(sum(ivs) / len(ivs), 4)

    # Call/put OI ratio
    total_oi = (call_leg.open_interest or 0) + (put_leg.open_interest or 0)
    if total_oi > 0:
        snap.call_put_oi_ratio = round(call_leg.open_interest / total_oi, 3)

    # Spread quality
    snap.spread_quality = _assess_spread_quality(call_leg, put_leg, stock_price)

    return snap


def _assess_spread_quality(call: OptionLeg, put: OptionLeg, stock_price: float) -> str:
    """
    Classify how tradeable the straddle is based on bid/ask spreads.
    GOOD: spread < 20% of mid
    WIDE: spread 20-50% of mid
    UNTRADEABLE: spread > 50% of mid or no bid
    """
    if math.isnan(call.bid) or math.isnan(put.bid):
        return "NO_DATA"
    if call.bid <= 0 or put.bid <= 0:
        return "UNTRADEABLE"

    call_spread_pct = (call.ask - call.bid) / call.mid if call.mid > 0 else 9
    put_spread_pct  = (put.ask  - put.bid)  / put.mid  if put.mid  > 0 else 9
    avg_spread_pct  = (call_spread_pct + put_spread_pct) / 2

    if avg_spread_pct < 0.20:
        return "GOOD"
    if avg_spread_pct < 0.50:
        return "WIDE"
    return "UNTRADEABLE"


# ── Main per-ticker fetch ─────────────────────────────────────────────────────
def fetch_straddle_for_ticker(
    ib: IB,
    ticker: str,
    catalyst_date: str,
    config: IBKRConfig = None,
) -> StraddleSnapshot | None:
    """
    Full pipeline for one ticker:
      1. Get stock price
      2. Get option chain params (expiries + strikes)
      3. Select best expiry relative to catalyst date
      4. Select ATM strike
      5. Fetch call + put market data
      6. Return StraddleSnapshot
    """
    if config is None:
        config = IBKRConfig()

    log.info(f"  Fetching options: {ticker} (catalyst: {catalyst_date})")

    # Stock price
    stock_price = fetch_stock_price(ib, ticker)
    if math.isnan(stock_price) or stock_price <= 0:
        log.warning(f"  {ticker}: no stock price — skipping")
        return None

    # Option chain params
    result = fetch_option_chain_params(ib, ticker)
    if result is None:
        return None
    chains, con_id = result

    # Use the first chain (usually SMART exchange)
    chain = chains[0]
    expiries = sorted(chain.expirations)
    strikes  = sorted(chain.strikes)

    if not expiries or not strikes:
        log.warning(f"  {ticker}: empty expiries or strikes")
        return None

    # Select expiry
    expiry = select_best_expiry(expiries, catalyst_date)
    if expiry is None:
        log.warning(f"  {ticker}: no suitable expiry found")
        return None

    # Select ATM strike
    atm_strike = select_atm_strike(strikes, stock_price)

    log.info(f"  {ticker}: price={stock_price:.2f} expiry={expiry} ATM={atm_strike}")

    # Fetch call
    time.sleep(config.pause_between_tickers)
    call_leg = fetch_option_ticker_data(ib, ticker, expiry, atm_strike, "C")

    # Fetch put
    time.sleep(config.pause_between_tickers)
    put_leg  = fetch_option_ticker_data(ib, ticker, expiry, atm_strike, "P")

    # Build snapshot
    snap = compute_straddle(ticker, stock_price, catalyst_date, call_leg, put_leg, expiry)
    return snap


# ── Batch fetch across universe ───────────────────────────────────────────────
def fetch_all_straddles(
    universe_df: pd.DataFrame,
    config: IBKRConfig = None,
    max_tickers: int = None,
) -> pd.DataFrame:
    """
    Fetch straddle snapshots for all tickers in the universe DataFrame.
    Expects columns: ticker, primary_completion_date

    Returns DataFrame of StraddleSnapshot records.
    """
    if config is None:
        config = IBKRConfig()

    # Filter to listed tickers only
    df = universe_df[universe_df["ticker"].notna()].copy()
    df = df.drop_duplicates(subset="ticker")

    if max_tickers:
        df = df.head(max_tickers)

    log.info(f"Fetching options for {len(df)} tickers...")

    ib = get_ib(config)
    results = []

    for i, row in df.iterrows():
        ticker       = row["ticker"]
        catalyst_date = row.get("primary_completion_date", "")

        try:
            snap = fetch_straddle_for_ticker(ib, ticker, str(catalyst_date), config)
            if snap:
                results.append(asdict(snap))
        except Exception as e:
            log.error(f"{ticker}: unexpected error: {e}")

        # Pause between tickers to stay well under rate limits
        time.sleep(config.pause_between_tickers * 2)

        if (i + 1) % 10 == 0:
            log.info(f"  Progress: {i+1}/{len(df)} tickers processed")

    if not results:
        return pd.DataFrame()

    return pd.DataFrame(results)


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    DATA_DIR = Path(__file__).parent.parent / "data"
    universe_path = DATA_DIR / "universe.csv"

    if not universe_path.exists():
        print("universe.csv not found. Run Module 1 first: python run_scanner.py --module 1")
        sys.exit(1)

    universe_df = pd.read_csv(universe_path)
    print(f"Universe loaded: {len(universe_df)} rows, {universe_df['ticker'].notna().sum()} with tickers")

    options_df = fetch_all_straddles(universe_df, max_tickers=20)

    if not options_df.empty:
        out = DATA_DIR / "options_data.csv"
        options_df.to_csv(out, index=False)
        print(f"\n✓ Saved {len(options_df)} straddle snapshots → {out}")
        print(options_df[["ticker","stock_price","expiry_date","atm_strike",
                          "straddle_mid","straddle_pct","avg_iv","spread_quality"]].to_string())
