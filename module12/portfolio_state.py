"""
R1E Scanner — Module 12b: Portfolio State Tracker
Maintains the live state of the entire R1E portfolio across all strategies.

Tracks:
  - All open positions (from M5, M6, M8, M9, M10)
  - Current portfolio heat (total active risk %)
  - Drawdown from peak NAV
  - P&L by strategy and total
  - Concentration by name, TA, and strategy
  - Catalyst calendar (upcoming binary events for open positions)

This is the single source of truth for the portfolio.
All sizing decisions in Module 12a consult this state.

Files:
  data/portfolio_state.json  — current live state
  data/portfolio_history.csv — daily NAV and metrics history
  data/portfolio_positions.csv — all open positions
"""

import json
import logging
import math
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd

log = logging.getLogger("r1e.risk.portfolio")

DATA_DIR       = Path("data")
STATE_FILE     = DATA_DIR / "portfolio_state.json"
HISTORY_FILE   = DATA_DIR / "portfolio_history.csv"
POSITIONS_FILE = DATA_DIR / "portfolio_positions.csv"


# ── Position record ───────────────────────────────────────────────────────────
@dataclass
class Position:
    ticker:           str
    strategy:         str
    position_type:    str    # equity / straddle / calendar_spread
    entry_date:       str
    entry_price:      float
    size_pct:         float  # % of portfolio
    dollar_size:      float
    shares_or_contracts: int
    catalyst_date:    str   = ""
    days_to_catalyst: int   = 0
    ta:               str   = ""    # therapeutic area
    phase:            str   = ""
    r1e_composite:    float = math.nan
    current_price:    float = math.nan
    current_pnl_pct:  float = math.nan
    current_pnl_usd:  float = math.nan
    stop_loss_pct:    float = -0.25   # default -25%
    take_profit_pct:  float = 0.50    # default +50%
    status:           str   = "OPEN"  # OPEN / CLOSED / STOPPED


# ── Portfolio state ───────────────────────────────────────────────────────────
@dataclass
class PortfolioState:
    # NAV tracking
    initial_nav:      float = 1_000_000.0
    current_nav:      float = 1_000_000.0
    peak_nav:         float = 1_000_000.0
    cash_pct:         float = 1.00         # starts 100% cash
    as_of:            str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Heat metrics
    total_heat_pct:   float = 0.0          # total active risk
    equity_heat_pct:  float = 0.0
    options_heat_pct: float = 0.0

    # Drawdown
    current_drawdown: float = 0.0          # from peak (negative = loss)
    max_drawdown:     float = 0.0          # worst ever
    drawdown_regime:  str   = "NORMAL"     # NORMAL / CAUTION / REDUCED / DEFENSIVE

    # P&L
    total_pnl_pct:    float = 0.0
    total_pnl_usd:    float = 0.0
    realized_pnl_usd: float = 0.0
    unrealized_pnl_usd: float = 0.0

    # Position counts
    n_open_positions: int   = 0
    n_by_strategy:    dict  = field(default_factory=dict)
    n_by_ta:          dict  = field(default_factory=dict)

    # Concentration
    max_single_name_pct: float = 0.0
    largest_name:        str   = ""
    max_ta_pct:          float = 0.0
    largest_ta:          str   = ""

    # Catalyst calendar
    catalysts_next_7d:   list  = field(default_factory=list)
    catalysts_next_30d:  list  = field(default_factory=list)
    catalyst_exposure_7d: float = 0.0    # % of portfolio in catalysts next 7 days

    # Alerts
    active_alerts:       list  = field(default_factory=list)


# ── Drawdown regime ───────────────────────────────────────────────────────────
DRAWDOWN_REGIMES = {
    "NORMAL":    (0.00, 0.08, 1.00),    # (from_pct, to_pct, size_multiplier)
    "CAUTION":   (0.08, 0.15, 0.75),
    "REDUCED":   (0.15, 0.25, 0.50),
    "DEFENSIVE": (0.25, 1.00, 0.00),    # 0% = close all positions
}


def get_drawdown_regime(drawdown: float) -> tuple[str, float]:
    """
    Returns (regime_name, size_multiplier) based on current drawdown.
    drawdown should be negative (e.g. -0.12 = 12% down from peak).
    """
    abs_dd = abs(drawdown)
    for regime, (lo, hi, mult) in DRAWDOWN_REGIMES.items():
        if lo <= abs_dd < hi:
            return regime, mult
    return "DEFENSIVE", 0.0


# ── Portfolio state management ────────────────────────────────────────────────
def load_positions() -> list[Position]:
    """Load all open positions from CSV."""
    if not POSITIONS_FILE.exists():
        return []
    try:
        df = pd.read_csv(POSITIONS_FILE)
        df = df[df["status"] == "OPEN"]
        positions = []
        for _, row in df.iterrows():
            p = Position(
                ticker=str(row.get("ticker","")),
                strategy=str(row.get("strategy","")),
                position_type=str(row.get("position_type","equity")),
                entry_date=str(row.get("entry_date","")),
                entry_price=float(row.get("entry_price",0) or 0),
                size_pct=float(row.get("size_pct",0) or 0),
                dollar_size=float(row.get("dollar_size",0) or 0),
                shares_or_contracts=int(row.get("shares_or_contracts",0) or 0),
                catalyst_date=str(row.get("catalyst_date","")),
                days_to_catalyst=int(row.get("days_to_catalyst",0) or 0),
                ta=str(row.get("ta","")),
                phase=str(row.get("phase","")),
                r1e_composite=float(row.get("r1e_composite",math.nan) or math.nan),
                current_price=float(row.get("current_price",math.nan) or math.nan),
                current_pnl_pct=float(row.get("current_pnl_pct",math.nan) or math.nan),
                current_pnl_usd=float(row.get("current_pnl_usd",math.nan) or math.nan),
                stop_loss_pct=float(row.get("stop_loss_pct",-0.25) or -0.25),
                take_profit_pct=float(row.get("take_profit_pct",0.50) or 0.50),
                status="OPEN",
            )
            positions.append(p)
        return positions
    except Exception as e:
        log.error(f"load_positions error: {e}")
        return []


def save_positions(positions: list[Position]):
    """Save positions to CSV."""
    DATA_DIR.mkdir(exist_ok=True)
    df = pd.DataFrame([asdict(p) for p in positions])

    if POSITIONS_FILE.exists():
        existing = pd.read_csv(POSITIONS_FILE)
        closed   = existing[existing["status"] != "OPEN"]
        df = pd.concat([closed, df], ignore_index=True)

    df.to_csv(POSITIONS_FILE, index=False)


def load_state() -> PortfolioState:
    """Load portfolio state from JSON."""
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text())
            state = PortfolioState(**{
                k: v for k, v in data.items()
                if k in PortfolioState.__dataclass_fields__
            })
            return state
        except Exception as e:
            log.error(f"load_state error: {e}")
    return PortfolioState()


def save_state(state: PortfolioState):
    """Persist portfolio state to JSON."""
    DATA_DIR.mkdir(exist_ok=True)
    STATE_FILE.write_text(json.dumps(asdict(state), indent=2, default=str))


def compute_portfolio_state(
    positions:       list[Position],
    portfolio_value: float,
    peak_nav:        float,
    initial_nav:     float,
) -> PortfolioState:
    """
    Compute the full portfolio state from a list of open positions.
    """
    state = PortfolioState(
        initial_nav=initial_nav,
        current_nav=portfolio_value,
        peak_nav=max(peak_nav, portfolio_value),
        as_of=datetime.today().strftime("%Y-%m-%d"),
    )

    if not positions:
        state.cash_pct = 1.00
        state.drawdown_regime = "NORMAL"
        return state

    # Heat calculations
    equity_heat   = sum(p.size_pct for p in positions if p.position_type == "equity")
    options_heat  = sum(p.size_pct for p in positions if p.position_type in ("straddle","calendar_spread"))
    state.total_heat_pct   = round(equity_heat + options_heat, 4)
    state.equity_heat_pct  = round(equity_heat, 4)
    state.options_heat_pct = round(options_heat, 4)
    state.cash_pct         = round(max(0, 1 - state.total_heat_pct), 4)
    state.n_open_positions = len(positions)

    # P&L
    unrealized = sum(
        p.current_pnl_usd for p in positions
        if not math.isnan(p.current_pnl_usd or math.nan)
    )
    state.unrealized_pnl_usd = round(unrealized, 2)
    state.total_pnl_pct = round((portfolio_value - initial_nav) / initial_nav, 4) if initial_nav > 0 else 0

    # Drawdown
    if peak_nav > 0:
        state.current_drawdown = round((portfolio_value - peak_nav) / peak_nav, 4)
    regime, _ = get_drawdown_regime(state.current_drawdown)
    state.drawdown_regime = regime
    state.max_drawdown    = min(state.max_drawdown, state.current_drawdown)

    # Concentration by name
    name_exposure = {}
    for p in positions:
        name_exposure[p.ticker] = name_exposure.get(p.ticker, 0) + p.size_pct
    if name_exposure:
        state.max_single_name_pct = round(max(name_exposure.values()), 4)
        state.largest_name        = max(name_exposure, key=name_exposure.get)

    # Concentration by TA
    ta_exposure = {}
    for p in positions:
        ta = p.ta or "unknown"
        ta_exposure[ta] = ta_exposure.get(ta, 0) + p.size_pct
    if ta_exposure:
        state.max_ta_pct  = round(max(ta_exposure.values()), 4)
        state.largest_ta  = max(ta_exposure, key=ta_exposure.get)

    # By strategy
    for p in positions:
        state.n_by_strategy[p.strategy] = state.n_by_strategy.get(p.strategy, 0) + 1

    # Catalyst calendar
    today = date.today()
    for p in positions:
        if not p.catalyst_date:
            continue
        try:
            cat_dt = datetime.strptime(p.catalyst_date[:10], "%Y-%m-%d").date()
            days   = (cat_dt - today).days
            p.days_to_catalyst = days
            entry  = {"ticker": p.ticker, "date": p.catalyst_date, "days": days, "size_pct": p.size_pct}
            if 0 <= days <= 7:
                state.catalysts_next_7d.append(entry)
                state.catalyst_exposure_7d += p.size_pct
            elif 0 <= days <= 30:
                state.catalysts_next_30d.append(entry)
        except ValueError:
            pass

    # Alerts
    state.active_alerts = _generate_portfolio_alerts(state, positions)

    return state


def _generate_portfolio_alerts(
    state: PortfolioState,
    positions: list[Position],
) -> list[str]:
    """Generate portfolio-level risk alerts."""
    alerts = []

    if state.current_drawdown <= -0.08:
        alerts.append(f"DRAWDOWN ALERT: {state.current_drawdown:.1%} from peak — regime {state.drawdown_regime}")

    if state.total_heat_pct >= 0.20:
        alerts.append(f"HEAT ALERT: portfolio {state.total_heat_pct:.0%} invested — approaching max 25%")

    if state.max_single_name_pct >= 0.07:
        alerts.append(f"CONCENTRATION: {state.largest_name} at {state.max_single_name_pct:.1%} of portfolio")

    if state.catalyst_exposure_7d >= 0.10:
        tickers = [c["ticker"] for c in state.catalysts_next_7d]
        alerts.append(f"CATALYST CLUSTER: {state.catalyst_exposure_7d:.0%} of portfolio reading out this week: {', '.join(tickers)}")

    if state.options_heat_pct >= 0.13:
        alerts.append(f"OPTIONS EXPOSURE: {state.options_heat_pct:.0%} in options positions — near 15% cap")

    # Stop loss checks
    for p in positions:
        if not math.isnan(p.current_pnl_pct or math.nan) and p.current_pnl_pct <= p.stop_loss_pct:
            alerts.append(f"STOP LOSS: {p.ticker} ({p.strategy}) at {p.current_pnl_pct:.1%} — at or past stop {p.stop_loss_pct:.1%}")

    return alerts


def add_position(pos: Position, portfolio_value: float):
    """Add a new position to the portfolio."""
    positions = load_positions()
    positions.append(pos)
    save_positions(positions)

    state = load_state()
    new_state = compute_portfolio_state(
        positions, portfolio_value, state.peak_nav, state.initial_nav
    )
    save_state(new_state)
    log.info(f"Position added: {pos.ticker} {pos.strategy} {pos.size_pct:.1%}")


def close_position(ticker: str, strategy: str, exit_price: float, portfolio_value: float):
    """Close a position and update portfolio state."""
    positions = load_positions()
    state     = load_state()

    closed_pnl = 0.0
    updated = []
    for p in positions:
        if p.ticker == ticker and p.strategy == strategy and p.status == "OPEN":
            if p.entry_price > 0:
                pnl_pct = (exit_price - p.entry_price) / p.entry_price
                pnl_usd = p.dollar_size * pnl_pct
                p.current_pnl_pct = round(pnl_pct, 4)
                p.current_pnl_usd = round(pnl_usd, 2)
                closed_pnl += pnl_usd
            p.status = "CLOSED"
        updated.append(p)

    save_positions(updated)

    state.realized_pnl_usd += closed_pnl
    state.current_nav       = portfolio_value
    state.peak_nav          = max(state.peak_nav, portfolio_value)
    remaining = [p for p in updated if p.status == "OPEN"]
    new_state = compute_portfolio_state(remaining, portfolio_value, state.peak_nav, state.initial_nav)
    new_state.realized_pnl_usd = state.realized_pnl_usd
    save_state(new_state)
    log.info(f"Position closed: {ticker} {strategy} | P&L: ${closed_pnl:+.0f}")


def save_daily_snapshot(state: PortfolioState):
    """Append today's portfolio metrics to history CSV."""
    row = {
        "date":               state.as_of,
        "nav":                state.current_nav,
        "total_pnl_pct":      state.total_pnl_pct,
        "total_heat_pct":     state.total_heat_pct,
        "current_drawdown":   state.current_drawdown,
        "drawdown_regime":    state.drawdown_regime,
        "n_positions":        state.n_open_positions,
        "catalyst_exposure_7d": state.catalyst_exposure_7d,
    }
    df_new = pd.DataFrame([row])
    if HISTORY_FILE.exists():
        df_existing = pd.read_csv(HISTORY_FILE)
        df_new = pd.concat([df_existing, df_new], ignore_index=True)
        df_new = df_new.drop_duplicates("date", keep="last")
    DATA_DIR.mkdir(exist_ok=True)
    df_new.to_csv(HISTORY_FILE, index=False)
