"""
R¹E Scanner — Module 18c: Sentiment Runner

Usage:
  python run_scanner.py --module 18            # scan all universe tickers
  python run_scanner.py --module 18 --backtest # validate on known cases
  python run_scanner.py --module 18 --ticker AVIR  # single ticker
"""

import logging
import math
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import pandas as pd

from module18.transcript_fetcher import (
    Transcript, TranscriptSegment,
    fetch_transcript_for_ticker, save_transcript
)
from module18.sentiment_engine import (
    analyse_transcript, get_prior_scores, save_sentiment_history,
    SentimentResult, SENTIMENT_FILE
)

log = logging.getLogger("r1e.module18")
DATA_DIR = Path("data")


# ── Known case validator ──────────────────────────────────────────────────────
def validate_on_known_cases() -> None:
    """
    Validate sentiment engine on synthetic transcript text
    matching real management language patterns.
    """
    print("\n" + "="*65)
    print("MODULE 18 — SENTIMENT ENGINE VALIDATION")
    print("="*65)

    cases = [
        {
            "name":    "POSITIVE — data confidence + regulatory progress",
            "ticker":  "POSITIVE_TEST",
            "segments": [
                {
                    "speaker_role": "CMO",
                    "section":      "PREPARED_REMARKS",
                    "text": (
                        "We are very encouraged by the robust results we've seen in the trial. "
                        "The data are clear and consistent with our expectations. "
                        "We received breakthrough therapy designation from FDA which reflects "
                        "the clinically meaningful benefit we're observing. "
                        "We're ahead of schedule on enrollment and very pleased with the progress."
                    ),
                },
                {
                    "speaker_role": "CEO",
                    "section":      "QA",
                    "text": (
                        "We have very high conviction in this program. "
                        "The durable response rates we're seeing are compelling. "
                        "We've had very constructive meetings with FDA and alignment with the agency."
                    ),
                },
            ],
            "expected_signal": "STRONG_POSITIVE",
            "expected_score_min": 7.0,
        },
        {
            "name":    "NEGATIVE — FDA concern + hedging + timeline slip",
            "ticker":  "NEGATIVE_TEST",
            "segments": [
                {
                    "speaker_role": "CMO",
                    "section":      "PREPARED_REMARKS",
                    "text": (
                        "We received feedback from FDA that raised some concerns about the primary endpoint. "
                        "We remain cautious about the timeline and need to evaluate additional data. "
                        "There can be no assurance that the agency will accept our resubmission. "
                        "Enrollment has been slower than anticipated."
                    ),
                },
                {
                    "speaker_role": "CEO",
                    "section":      "QA",
                    "text": (
                        "We're not going to comment on that at this time. "
                        "We need additional time to work through the agency feedback. "
                        "Our timeline has been revised due to the partial clinical hold."
                    ),
                },
            ],
            "expected_signal": "NEGATIVE",
            "expected_score_max": 3.5,
        },
        {
            "name":    "NEUTRAL — mixed signals",
            "ticker":  "NEUTRAL_TEST",
            "segments": [
                {
                    "speaker_role": "CEO",
                    "section":      "PREPARED_REMARKS",
                    "text": (
                        "We remain on track with the program and enrollment is proceeding as planned. "
                        "We are evaluating the preliminary data and look forward to sharing results. "
                        "The data are consistent with our phase 2 findings."
                    ),
                },
            ],
            "expected_signal": "CAUTION",
            "expected_score_max": 5.5,
        },
        {
            "name":    "TONE SHIFT — positive shift from weak baseline",
            "ticker":  "SHIFT_TEST",
            "prior_scores": [4.5, 4.2, 4.8],   # weak prior baseline
            "segments": [
                {
                    "speaker_role": "CMO",
                    "section":      "QA",
                    "text": (
                        "We're very confident in the data. The results exceeded our expectations. "
                        "We received priority review and have a PDUFA date set. "
                        "The agency was very pleased with the package."
                    ),
                },
            ],
            "expected_signal": "STRONG_POSITIVE",
            "expected_tone_shift": "POSITIVE_SHIFT",
        },
    ]

    all_passed = True
    for case in cases:
        # Build synthetic transcript
        t = Transcript(
            ticker=case["ticker"],
            call_date="2025-06-01",
            call_type="EARNINGS",
            source="TEST",
        )
        for seg_data in case["segments"]:
            seg = TranscriptSegment(
                speaker_name = f"Test Speaker ({seg_data['speaker_role']})",
                speaker_role = seg_data["speaker_role"],
                section      = seg_data["section"],
                text         = seg_data["text"],
                word_count   = len(seg_data["text"].split()),
            )
            t.segments.append(seg)
            t.n_words_total += seg.word_count
            if seg_data["section"] == "QA":
                t.n_qa_words += seg.word_count

        prior = case.get("prior_scores", [])
        result = analyse_transcript(t, prior)

        checks = []
        if "expected_signal" in case:
            ok = result.sentiment_signal == case["expected_signal"]
            checks.append(("Signal={}".format(case["expected_signal"]), ok, result.sentiment_signal))
        if "expected_score_min" in case:
            ok = result.normalised_score >= case["expected_score_min"]
            checks.append(("Score≥{:.1f}".format(case["expected_score_min"]), ok, f"{result.normalised_score:.1f}"))
        if "expected_score_max" in case:
            ok = result.normalised_score <= case["expected_score_max"]
            checks.append(("Score≤{:.1f}".format(case["expected_score_max"]), ok, f"{result.normalised_score:.1f}"))
        if "expected_tone_shift" in case:
            ok = result.tone_shift_signal == case["expected_tone_shift"]
            checks.append(("Shift={}".format(case["expected_tone_shift"]), ok, result.tone_shift_signal))

        passed = all(ok for _, ok, _ in checks)
        all_passed = all_passed and passed
        status = "✓" if passed else "✗"

        print(f"\n{status} {case['name']}")
        print(f"  Score:       {result.normalised_score:.1f}/10  [{result.sentiment_signal}]")
        print(f"  Tone shift:  {result.tone_shift_signal}  (Δ{result.tone_shift:+.1f})" if not math.isnan(result.tone_shift or math.nan) else f"  Tone shift:  {result.tone_shift_signal}")
        print(f"  CMO score:   {result.cmo_score:+.1f}" if not math.isnan(result.cmo_score or math.nan) else "  CMO score:   —")
        print(f"  Signals:     {result.signal_count} | {result.flags[:60]}")
        for name, ok, actual in checks:
            print(f"  {'✓' if ok else '✗'} {name} → got {actual}")
        print(f"  Rationale:   {result.signal_rationale[:90]}")

    print("\n" + "="*65)
    print("All cases validated." if all_passed else "Some cases failed.")
    print("="*65)


# ── Email renderer ────────────────────────────────────────────────────────────
def render_sentiment_email(df: pd.DataFrame) -> tuple[str, str]:
    strong   = df[df["sentiment_signal"].isin(["STRONG_POSITIVE","POSITIVE"])]
    negative = df[df["sentiment_signal"].isin(["NEGATIVE","CAUTION"])]
    shifts   = df[df["tone_shift_signal"].isin(["POSITIVE_SHIFT","NEGATIVE_SHIFT","CAUTION_SHIFT"])]

    subject = (
        f"R¹E Conference Call Sentiment · "
        f"{len(strong)} positive · {len(negative)} caution/negative · "
        f"{len(shifts)} tone shifts · "
        f"{datetime.today().strftime('%Y-%m-%d')}"
    )

    signal_colors = {
        "STRONG_POSITIVE": "#059669", "POSITIVE": "#0284C7",
        "NEUTRAL": "#9CA3AF", "CAUTION": "#D97706", "NEGATIVE": "#DC2626",
    }
    shift_colors = {
        "POSITIVE_SHIFT": "#059669", "MILD_POSITIVE": "#0284C7",
        "NO_SHIFT": "#9CA3AF", "CAUTION_SHIFT": "#D97706",
        "NEGATIVE_SHIFT": "#DC2626", "NO_BASELINE": "#9CA3AF",
    }

    rows = ""
    for _, r in pd.concat([strong, negative]).head(15).iterrows():
        sig_color = signal_colors.get(str(r.get("sentiment_signal","")), "#9CA3AF")
        shift_color = shift_colors.get(str(r.get("tone_shift_signal","")), "#9CA3AF")
        score = float(r.get("normalised_score",5) or 5)
        shift = float(r.get("tone_shift", math.nan) or math.nan)
        shift_str = f"{shift:+.1f}" if not math.isnan(shift) else "—"
        rows += f"""
        <tr style='border-bottom:1px solid #E8E6DF;'>
          <td style='padding:9px 8px;font-weight:700;font-size:13px;'>{r.get('ticker','')}</td>
          <td style='padding:9px 8px;font-size:12px;'>{str(r.get('call_date',''))[:10]}</td>
          <td style='padding:9px 8px;color:{sig_color};font-weight:600;font-size:12px;'>{r.get('sentiment_signal','')}</td>
          <td style='padding:9px 8px;font-size:13px;font-weight:600;color:{sig_color};'>{score:.1f}/10</td>
          <td style='padding:9px 8px;font-size:12px;color:{shift_color};font-weight:600;'>{shift_str}</td>
          <td style='padding:9px 8px;font-size:12px;color:{shift_color};'>{r.get('tone_shift_signal','')}</td>
          <td style='padding:9px 8px;font-size:11px;color:#6B6A64;'>{str(r.get('flags',''))[:55]}</td>
        </tr>"""

    html = f"""<!DOCTYPE html><html><body style='font-family:-apple-system,Arial,sans-serif;background:#F1EFE8;padding:24px;'>
    <div style='max-width:800px;margin:0 auto;background:#fff;border-radius:12px;border:1px solid #E8E6DF;padding:28px;'>
      <h2 style='margin:0 0 4px;font-size:20px;font-weight:600;'>R¹E Conference Call Sentiment</h2>
      <p style='margin:0 0 20px;color:#6B6A64;font-size:13px;'>{datetime.today().strftime("%A, %d %b %Y")} · 80+ linguistic patterns · Speaker role weighting · Tone shift detection</p>
      <table width='100%' cellpadding='0' cellspacing='0' style='border-collapse:collapse;'>
        <tr style='background:#F8F7F4;'>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Ticker</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Call date</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Signal</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Score</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Tone Δ</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Shift</th>
          <th style='padding:8px;text-align:left;font-size:11px;color:#6B6A64;'>Signals detected</th>
        </tr>
        {rows or "<tr><td colspan='7' style='padding:12px;color:#9CA3AF;text-align:center;'>No recent calls found</td></tr>"}
      </table>
      <div style='margin-top:20px;padding:14px;background:#FEF3C7;border-radius:8px;border:1px solid #FCD34D;'>
        <p style='margin:0;font-size:12px;color:#92400E;'>
          <strong>Method:</strong> 80+ linguistic patterns across 8 signal categories →
          speaker role weighting (CMO=2×, CEO=1.5×, Analyst=0.5×) →
          Q&A amplification (1.3×) → tone shift vs 3-call rolling baseline.
          TONE_SHIFT signals are the highest-value output — same language from a previously
          bullish management team is qualitatively different from a declining tone.
        </p>
      </div>
      <p style='margin:16px 0 0;font-size:11px;color:#9CA3AF;'>R¹E Scanner · Conference Call Sentiment · Not investment advice.</p>
    </div></body></html>"""

    return subject, html


# ── Main runner ───────────────────────────────────────────────────────────────
def run_module18(
    ticker:     str  = None,
    send_email: bool = True,
) -> pd.DataFrame:
    log.info("=== Module 18: Conference Call Sentiment ===")

    scores_path = DATA_DIR / "scores.csv"
    if not scores_path.exists():
        log.error("scores.csv not found — run Module 3 first")
        return pd.DataFrame()

    universe_df = pd.read_csv(scores_path)
    tickers = [ticker] if ticker else list(universe_df["ticker"].dropna().unique())

    results = []
    for t in tickers[:30]:   # cap at 30 to respect rate limits
        try:
            transcript = fetch_transcript_for_ticker(str(t), days_back=90)
            if not transcript:
                log.debug(f"  {t}: no transcript found")
                continue

            save_transcript(transcript)
            prior = get_prior_scores(str(t))
            result = analyse_transcript(transcript, prior)
            save_sentiment_history(result)
            results.append(asdict(result))
        except Exception as e:
            log.error(f"{t}: sentiment failed: {e}")

    if not results:
        log.info("No transcripts found — check internet access and ticker universe")
        return pd.DataFrame()

    df = pd.DataFrame(results)
    df = df.sort_values("normalised_score", ascending=False).reset_index(drop=True)
    DATA_DIR.mkdir(exist_ok=True)
    df.to_csv(SENTIMENT_FILE, index=False)

    # Print summary
    print(f"\n{'='*60}")
    print(f"R¹E CONFERENCE CALL SENTIMENT  {datetime.today().strftime('%Y-%m-%d')}")
    print(f"{'='*60}")
    for sig in ["STRONG_POSITIVE","POSITIVE","NEUTRAL","CAUTION","NEGATIVE"]:
        n = (df["sentiment_signal"] == sig).sum()
        if n: print(f"  {sig:20s}  {n}")
    for shift in ["POSITIVE_SHIFT","NEGATIVE_SHIFT","CAUTION_SHIFT"]:
        n = (df["tone_shift_signal"] == shift).sum()
        if n: print(f"  TONE {shift:18s}  {n}")

    top = df[df["sentiment_signal"].isin(["STRONG_POSITIVE","POSITIVE","NEGATIVE"])].head(10)
    if not top.empty:
        print("\nKEY SIGNALS:")
        for _, r in top.iterrows():
            print(
                f"  {str(r['ticker']):8s} | {r['normalised_score']:.1f}/10 | "
                f"{r['sentiment_signal']:16s} | {r['tone_shift_signal']:16s} | "
                f"{str(r['flags'])[:50]}"
            )
    print(f"{'='*60}")

    if send_email:
        try:
            from module4.email_dispatcher import send_email as _send
            from module4.config import CONFIG
            subj, html = render_sentiment_email(df)
            _send(subj, html, CONFIG.email.digest_recipients)
            log.info("Sentiment email sent")
        except Exception as e:
            log.warning(f"Email failed: {e}")

    return df


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
                        datefmt="%H:%M:%S")
    if "--backtest" in sys.argv:
        validate_on_known_cases()
    elif "--ticker" in sys.argv:
        idx = sys.argv.index("--ticker")
        t   = sys.argv[idx+1] if idx+1 < len(sys.argv) else None
        run_module18(ticker=t, send_email=False)
    else:
        run_module18(send_email=False)
