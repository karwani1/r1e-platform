"""
R¹E Scanner — Module 16d: Automation Runner

IC memo triggers:
  - Automatic: when composite >= 8.5 (from Module 4 scheduler)
  - Manual: python run_scanner.py --module 16 --ticker AVIR

LP report triggers:
  - First of every month (from Module 4 scheduler)
  - Manual: python run_scanner.py --module 16 --lp

Usage:
  python run_scanner.py --module 16 --ticker AVIR   # single IC memo
  python run_scanner.py --module 16                  # IC memos for all triggers
  python run_scanner.py --module 16 --lp             # monthly LP report
"""

import logging
import math
from datetime import datetime
from pathlib import Path

import pandas as pd

from module16.ic_aggregator     import load_ic_context
from module16.ic_memo_generator import (
    compute_rnpv, generate_ic_memo, save_ic_memo
)
from module16.lp_report_generator import generate_lp_report, save_lp_report

log = logging.getLogger("r1e.module16")
DATA_DIR = Path("data")


# ── Single IC memo ────────────────────────────────────────────────────────────
def generate_ic_memo_for_ticker(
    ticker:     str,
    send_email: bool  = True,
    open_html:  bool  = False,
) -> Path:
    """Generate and save IC memo for one ticker."""
    log.info(f"=== Generating IC memo: {ticker} ===")

    ctx  = load_ic_context(ticker)
    rnpv = compute_rnpv(ctx)

    log.info(
        f"Context loaded: composite={ctx.get('r1e_composite','?'):.1f} "
        f"pos={ctx.get('r1e_pos_estimate',math.nan):.0%} "
        f"forensic={ctx.get('forensic_score','?')}"
        if not math.isnan(ctx.get('r1e_composite', math.nan))
        else f"Context loaded for {ticker}"
    )

    html = generate_ic_memo(ctx, rnpv)
    path = save_ic_memo(ticker, html)

    # Print summary
    print(f"\nIC memo generated: {path}")
    print(f"  Composite:   {ctx.get('r1e_composite',math.nan):.1f}/10")
    print(f"  R¹E PoS:     {ctx.get('r1e_pos_estimate',math.nan):.0%}")
    print(f"  Market PoS:  {ctx.get('implied_pos_no_ma',math.nan):.0%}")
    print(f"  PoS gap:     {ctx.get('pos_gap',math.nan):+.0%}")
    print(f"  M&A tier:    {ctx.get('ma_tier','—')}")
    print(f"  Insider:     {ctx.get('insider_tier','—')}")
    print(f"  rNPV base:   ${rnpv.get('rnpv_base',0):.1f}B")
    print(f"  rNPV bull:   ${rnpv.get('rnpv_bull',0):.1f}B")

    # Send email
    if send_email:
        try:
            _email_ic_memo(ticker, html, ctx, rnpv)
        except Exception as e:
            log.warning(f"IC memo email failed: {e}")

    if open_html:
        import subprocess
        subprocess.Popen(["open", str(path)])

    return path


def _email_ic_memo(ticker: str, html: str, ctx: dict, rnpv: dict):
    """Send IC memo via Module 4 email."""
    from module4.email_dispatcher import send_email
    from module4.config import CONFIG

    composite = ctx.get("r1e_composite", math.nan)
    pos       = ctx.get("r1e_pos_estimate", math.nan)
    pos_gap   = ctx.get("pos_gap", math.nan)

    subject = (
        f"R¹E IC MEMO · {ticker} · "
        f"Composite {composite:.1f}/10 · "
        f"PoS {pos:.0%} (gap {pos_gap:+.0%}) · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    send_email(subject, html, CONFIG.email.digest_recipients)
    log.info(f"IC memo emailed: {ticker}")


# ── Batch IC memos (for all trigger-level names) ──────────────────────────────
def generate_all_triggered_memos(
    ic_threshold: float = 8.5,
    send_email:   bool  = True,
) -> list[Path]:
    """Generate IC memos for all names above the composite threshold."""
    scores_path = DATA_DIR / "scores.csv"
    if not scores_path.exists():
        log.warning("scores.csv not found — run Module 3 first")
        return []

    df = pd.read_csv(scores_path)
    if "r1e_composite" not in df.columns:
        return []

    triggered = df[df["r1e_composite"] >= ic_threshold].copy()
    log.info(f"IC trigger threshold {ic_threshold}: {len(triggered)} names qualify")

    paths = []
    for _, row in triggered.iterrows():
        ticker = str(row.get("ticker",""))
        if not ticker:
            continue
        try:
            path = generate_ic_memo_for_ticker(ticker, send_email=send_email)
            paths.append(path)
        except Exception as e:
            log.error(f"IC memo failed for {ticker}: {e}")

    return paths


# ── LP report ─────────────────────────────────────────────────────────────────
def generate_monthly_lp_report(
    month:           str   = None,
    portfolio_value: float = 1_000_000.0,
    benchmark_return: float = math.nan,
    send_email:      bool  = True,
) -> Path:
    """Generate and save the monthly LP report."""
    if month is None:
        month = datetime.today().strftime("%Y-%m")

    log.info(f"=== Generating LP report: {month} ===")

    html = generate_lp_report(month, portfolio_value, benchmark_return)
    path = save_lp_report(month, html)

    print(f"\nLP report generated: {path}")

    if send_email:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            month_label = datetime.strptime(month + "-01", "%Y-%m-%d").strftime("%B %Y")
            subject = f"R¹E Catalyst Fund — {month_label} Investor Letter"
            _send(subject, html, CONFIG.email.digest_recipients)
            log.info("LP report emailed")
        except Exception as e:
            log.warning(f"LP report email failed: {e}")

    return path


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module16(
    ticker:      str   = None,
    lp:          bool  = False,
    send_email:  bool  = True,
) -> None:
    log.info("=== Module 16: IC Automation & LP Reporting ===")

    if lp:
        generate_monthly_lp_report(send_email=send_email)
    elif ticker:
        generate_ic_memo_for_ticker(ticker, send_email=send_email)
    else:
        # Auto mode: generate memos for all triggered names
        paths = generate_all_triggered_memos(send_email=send_email)
        if paths:
            print(f"\n{len(paths)} IC memo(s) generated:")
            for p in paths:
                print(f"  {p}")
        else:
            print("\nNo names above IC threshold (8.5/10) today.")
            print("To generate a memo for a specific ticker:")
            print("  python3.11 run_scanner.py --module 16 --ticker AVIR")


if __name__ == "__main__":
    import sys, argparse
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    parser = argparse.ArgumentParser()
    parser.add_argument("--ticker", type=str, help="Generate IC memo for specific ticker")
    parser.add_argument("--lp",     action="store_true", help="Generate monthly LP report")
    args = parser.parse_args()

    run_module16(ticker=args.ticker, lp=args.lp, send_email=False)
