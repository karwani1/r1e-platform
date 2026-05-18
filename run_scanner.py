"""
R1E Scanner — main entry point

Usage:
  python run_scanner.py --module 1               # build universe
  python run_scanner.py --module 2               # options + implied PoS
  python run_scanner.py --module 3               # composite scoring
  python run_scanner.py --module 4               # start scheduler (runs forever)
  python run_scanner.py --module 4 --once        # one daily digest + exit
  python run_scanner.py --module 4 --once --preview   # save digest as HTML, no email
  python run_scanner.py --module 4 --intraday    # one intraday scan + exit
"""

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def main():
    parser = argparse.ArgumentParser(description="R1E Biopharma Catalyst Scanner")
    parser.add_argument(
        "--module", type=int, choices=list(range(1,23)), default=1,
        help="Which module to run (1=Universe, 2=Options, 3=Scoring, 4=Alerts)"
    )
    parser.add_argument("--debug",    action="store_true", help="Verbose logging")
    parser.add_argument("--once",     action="store_true", help="Module 4: run once then exit")
    parser.add_argument("--preview",  action="store_true", help="Module 4: save HTML digest locally, skip email")
    parser.add_argument("--intraday", action="store_true", help="Module 4: run one intraday event scan")
    parser.add_argument("--backtest", action="store_true", help="Run module backtest")
    parser.add_argument("--log",      action="store_true", help="Module 7: log a new outcome")
    parser.add_argument("--ticker",   default=None,        help="Run module for specific ticker only")
    args = parser.parse_args()

    Path("logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(Path(__file__).parent / "logs" / "scanner.log"),
        ]
    )

    # Shared overrides — add your deep-diligence names here once, they propagate everywhere
    OVERRIDES = {
        # "AVIR": {
        #     "pos": 0.67,            # your Bayesian PoS
        #     "prior_data_score": 8.0,
        #     "biostat_flags": [],
        #     "has_bayesian": True,
        #     "has_collaboration": False,
        #     "acquirers": ["Gilead Sciences", "Roche", "Merck"],
        #     "burn_rate_m": 3.5,
        #     "floor": 2.25,
        #     "success_ev": 10.50,
        #     "ma_prob": 0.35,
        # },
    }

    if args.module == 1:
        from module1.universe_merger import run_module1
        run_module1()

    elif args.module == 2:
        from module2.run_module2 import run_module2
        run_module2(
            manual_pos     ={t: v["pos"]        for t, v in OVERRIDES.items() if "pos"        in v},
            manual_floor   ={t: v["floor"]      for t, v in OVERRIDES.items() if "floor"      in v},
            manual_success_ev={t: v["success_ev"] for t, v in OVERRIDES.items() if "success_ev" in v},
            manual_ma_prob ={t: v["ma_prob"]    for t, v in OVERRIDES.items() if "ma_prob"    in v},
        )

    elif args.module == 3:
        from module3.run_module3 import run_module3
        run_module3(manual_overrides=OVERRIDES)

    elif args.module == 4:
        from module4.scheduler import run_scheduler, run_once_digest, run_once_intraday

        if args.preview:
            run_once_digest(manual_overrides=OVERRIDES, preview_only=True)
        elif args.once:
            run_once_digest(manual_overrides=OVERRIDES, preview_only=False)
        elif args.intraday:
            run_once_intraday(manual_overrides=OVERRIDES)
        else:
            run_scheduler(manual_overrides=OVERRIDES)

    elif args.module == 6:
        from module6.run_module6 import run_module6, run_crl_backtest, print_backtest_report
        if args.backtest:
            metrics = run_crl_backtest(1000)
            print_backtest_report(metrics)
        else:
            run_module6(send_email=False)

    elif args.module == 7:
        from module7.run_module7 import run_module7, run_calibration_backtest
        if args.backtest:
            run_calibration_backtest(n_events=100)
        elif args.log:
            from module7.outcome_logger import log_outcome, OUTCOME_TYPES
            print('Available types:', list(OUTCOME_TYPES.keys()))
            ticker = input('Ticker: ').strip().upper()
            otype  = input('Outcome type: ').strip().upper()
            odate  = input('Date YYYY-MM-DD: ').strip()
            url    = input('Source URL: ').strip()
            notes  = input('Notes: ').strip()
            log_outcome(ticker, otype, odate, url, notes)
            run_module7(send_email=False)
        else:
            run_module7(send_email=False)

    elif args.module == 8:
        from module8.run_module8 import run_module8, run_calendar_backtest, print_backtest_report
        if args.backtest:
            m = run_calendar_backtest(1000)
            print_backtest_report(m)
        else:
            run_module8(send_email=False)

    elif args.module == 9:
        from module9.run_module9 import run_module9, validate_on_known_deals
        if args.backtest:
            validate_on_known_deals()
        elif args.quick:
            run_module9(send_email=False, quick=True)
        else:
            run_module9(send_email=False)

    elif args.module == 10:
        from module10.run_module10 import run_module10, validate_on_avir
        if args.backtest:
            validate_on_avir()
        elif args.quick:
            run_module10(send_email=False, quick=True)
        else:
            run_module10(send_email=False)

    elif args.module == 11:
        from module11.run_module11 import run_module11, validate_on_known_cases
        if args.backtest:
            validate_on_known_cases()
        elif args.quick:
            run_module11(send_email=False, quick=True)
        else:
            run_module11(send_email=False)

    elif args.module == 12:
        from module12.run_module12 import run_module12, size_signal
        portfolio_value = float(getattr(args, 'portfolio', 1_000_000))
        if args.backtest:
            run_module12(portfolio_value=portfolio_value, backtest=True)
        else:
            run_module12(portfolio_value=portfolio_value, send_email=False)

    elif args.module == 13:
        from module13.run_module13 import run_module13, validate_on_known_cases
        if args.backtest:
            validate_on_known_cases()
        elif args.quick:
            run_module13(send_email=False, quick=True)
        else:
            run_module13(send_email=False)

    elif args.module == 14:
        from module14.run_module14 import run_module14, validate_regulatory_signals
        if args.backtest:
            validate_regulatory_signals()
        elif args.quick:
            run_module14(send_email=False, quick=True)
        else:
            run_module14(send_email=False)

    elif args.module == 15:
        from module15.run_module15 import run_module15, validate_on_known_cases
        if args.backtest:
            validate_on_known_cases()
        elif args.quick:
            run_module15(send_email=False, quick=True)
        else:
            run_module15(send_email=False)

    elif args.module == 16:
        from module16.run_module16 import run_module16
        ticker = getattr(args, 'ticker', None)
        lp     = getattr(args, 'lp', False)
        run_module16(ticker=ticker, lp=lp, send_email=False)

    elif args.module == 17:
        from module17.run_module17 import run_module17, validate_on_known_cases
        if args.backtest:
            validate_on_known_cases()
        elif args.ticker:
            run_module17(ticker=args.ticker, send_email=False)
        else:
            run_module17(send_email=False)

    elif args.module == 18:
        from module18.run_module18 import run_module18, validate_on_known_cases
        if args.backtest:
            validate_on_known_cases()
        elif args.ticker:
            run_module18(ticker=args.ticker, send_email=False)
        else:
            run_module18(send_email=False)

    elif args.module == 19:
        from module19.run_module19 import run_module19, validate_on_known_cases
        if args.backtest:
            validate_on_known_cases()
        elif args.ticker:
            run_module19(ticker=args.ticker, send_email=False)
        else:
            run_module19(send_email=False)

    elif args.module == 20:
        from module20.run_module20 import run_module20, validate_on_known_cases
        if args.backtest:
            validate_on_known_cases()
        elif args.ticker:
            run_module20(ticker=args.ticker, send_email=False)
        else:
            run_module20(send_email=False)

    elif args.module == 21:
        from module21.run_module21 import run_module21, validate_on_known_cases
        if args.backtest:
            validate_on_known_cases()
        elif args.ticker:
            run_module21(ticker=args.ticker, send_email=False)
        else:
            run_module21(send_email=False)

    elif args.module == 22:
        from module22.run_module22 import run_module22, validate_on_known_cases
        if args.backtest:
            validate_on_known_cases()
        elif args.ticker:
            run_module22(ticker=args.ticker, send_email=False)
        else:
            run_module22(send_email=False)



    # Auto-snapshot scores after module 3
    if args.module == 3:
        try:
            from pathlib import Path as _P
            import json as _j, csv as _c
            from datetime import datetime as _dt
            hf = _P("data/score_history.json")
            today = _dt.today().strftime("%Y-%m-%d")
            hist = _j.loads(hf.read_text()) if hf.exists() else {}
            sf = _P("data/scores.csv")
            if sf.exists():
                with open(sf) as _f:
                    for row in _c.DictReader(_f):
                        t=row.get("ticker","")
                        if not t: continue
                        if t not in hist: hist[t]=[]
                        if not any(e["date"]==today for e in hist[t]):
                            try: hist[t].append({"date":today,"r1e_composite":float(row.get("r1e_composite") or 0),"r1e_pos":float(row.get("r1e_pos_estimate") or 0)})
                            except: pass
                        hist[t]=hist[t][-90:]
                hf.write_text(_j.dumps(hist,indent=2))
        except Exception as _e:
            pass

if __name__ == "__main__":
    main()
