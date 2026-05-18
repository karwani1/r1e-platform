"""
R1E Scanner — Module 2a: IBKR Connection Manager
Handles connect/disconnect, rate limiting, and reconnection logic.
All Module 2 components import from here.

Prerequisites on your machine:
  1. TWS or IB Gateway running (paper or live account)
  2. API connections enabled in TWS: Edit → Global Configuration → API → Settings
     - Enable ActiveX and Socket Clients: ON
     - Socket port: 7497 (paper) or 7496 (live)
     - Allow connections from localhost: ON
  3. pip install ib_insync
"""

import asyncio
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass

from ib_insync import IB, util

log = logging.getLogger("r1e.ibkr")

# ── Config ────────────────────────────────────────────────────────────────────
@dataclass
class IBKRConfig:
    host:       str  = "127.0.0.1"
    port:       int  = 7497          # 7497 = TWS paper | 7496 = TWS live | 4002 = Gateway paper
    client_id:  int  = 12            # arbitrary client ID — must be unique per connection
    timeout:    int  = 20            # seconds to wait for connection
    readonly:   bool = True          # safety: read-only mode, no order placement possible

    # Rate limiting — IBKR allows ~50 requests/second, we stay well under
    requests_per_second: float = 5.0
    pause_between_tickers: float = 0.25   # seconds between option chain requests


# ── Singleton connection ──────────────────────────────────────────────────────
_ib_instance: IB | None = None


def get_ib(config: IBKRConfig = None) -> IB:
    """
    Return a connected IB instance, creating one if needed.
    Uses a module-level singleton so all Module 2 components share one connection.
    """
    global _ib_instance
    if config is None:
        config = IBKRConfig()

    if _ib_instance is not None and _ib_instance.isConnected():
        return _ib_instance

    ib = IB()
    log.info(f"Connecting to IBKR at {config.host}:{config.port} (clientId={config.client_id})")
    try:
        ib.connect(
            host=config.host,
            port=config.port,
            clientId=config.client_id,
            timeout=config.timeout,
            readonly=config.readonly,
        )
        log.info(f"Connected. Account: {ib.managedAccounts()}")
    except Exception as e:
        log.error(f"IBKR connection failed: {e}")
        log.error(
            "Make sure TWS or IB Gateway is running with API enabled.\n"
            "TWS: Edit → Global Configuration → API → Settings → Enable Socket Clients"
        )
        raise

    _ib_instance = ib
    return ib


def disconnect():
    global _ib_instance
    if _ib_instance and _ib_instance.isConnected():
        _ib_instance.disconnect()
        log.info("Disconnected from IBKR")
    _ib_instance = None


@contextmanager
def ibkr_session(config: IBKRConfig = None):
    """
    Context manager for a clean IBKR session.
    Usage:
        with ibkr_session() as ib:
            chains = ib.reqSecDefOptParams(...)
    """
    ib = get_ib(config)
    try:
        yield ib
    finally:
        disconnect()


# ── Rate limiter ──────────────────────────────────────────────────────────────
class RateLimiter:
    """Simple token-bucket rate limiter for IBKR API calls."""

    def __init__(self, rps: float = 5.0):
        self.min_interval = 1.0 / rps
        self._last_call   = 0.0

    def wait(self):
        elapsed = time.monotonic() - self._last_call
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_call = time.monotonic()


_rate_limiter = RateLimiter(rps=5.0)


def rate_limited_call(fn, *args, **kwargs):
    """Wrap any IBKR API call with rate limiting."""
    _rate_limiter.wait()
    return fn(*args, **kwargs)


# ── Health check ──────────────────────────────────────────────────────────────
def check_connection() -> bool:
    """Quick connectivity check. Returns True if IBKR is reachable."""
    try:
        ib = get_ib()
        return ib.isConnected()
    except Exception:
        return False
