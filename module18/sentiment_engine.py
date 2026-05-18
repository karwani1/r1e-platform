"""
R¹E Scanner — Module 18b: Sentiment Analysis Engine
Extracts quantitative signals from biotech conference call transcripts.

Three analytical layers:
  1. Linguistic pattern matching — 8 signal categories, 80+ patterns
  2. Speaker role weighting — CMO language weighted 2x vs IR language
  3. Tone shift detection — current call vs historical baseline

The key insight: it is not what management says but HOW they say it
relative to their previous calls. A CMO who has been saying
"we're very encouraged" for three quarters and then says "we're
monitoring the data carefully" is a NEGATIVE_SHIFT even though
"monitoring carefully" sounds responsible.

All scores normalised to 0–10 scale (5 = neutral baseline).
Anything below 4 = caution; anything above 7 = positive signal.

Output: data/sentiment_scores.csv
"""

import math
import logging
import re
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

import pandas as pd

from module18.transcript_fetcher import (
    Transcript, TranscriptSegment,
    load_transcript, TRANSCRIPTS_DIR
)

log = logging.getLogger("r1e.sentiment.engine")

DATA_DIR         = Path("data")
SENTIMENT_FILE   = DATA_DIR / "sentiment_scores.csv"
HISTORY_FILE     = DATA_DIR / "sentiment_history.csv"


# ── Signal patterns ───────────────────────────────────────────────────────────
SENTIMENT_SIGNALS = {
    "HEDGING_CRITICAL": {
        "patterns": [
            "remain cautious", "subject to change", "no guarantee",
            "we may not", "there can be no assurance", "significant uncertainty",
            "cannot predict", "too early to comment", "still analyzing",
            "we are evaluating", "not prepared to", "cannot be certain",
            "may not be successful", "additional analysis required",
        ],
        "weight": -3.0,
        "description": "Management hedging on data or outcomes",
    },
    "TIMELINE_SLIP": {
        "patterns": [
            "revised timeline", "later than expected", "extended enrollment",
            "slower than anticipated", "additional time needed", "pushed back",
            "behind schedule", "modified our timeline", "delay in",
            "enrollment has been slower", "extended the study", "enrollment challenges",
        ],
        "weight": -2.5,
        "description": "Enrollment or readout timeline slippage",
    },
    "FDA_CONCERN": {
        "patterns": [
            "clinical hold", "partial clinical hold", "fda raised concerns",
            "complete response letter", "agency has concerns", "feedback from fda",
            "additional data requested by", "resubmission", "responding to fda",
            "agency feedback", "type b meeting", "type c meeting",
        ],
        "weight": -3.5,
        "description": "FDA interaction indicating regulatory risk",
    },
    "FINANCING_PRESSURE": {
        "patterns": [
            "exploring strategic alternatives", "evaluating all options",
            "require additional capital", "need to raise capital",
            "runway through", "going concern", "additional financing needed",
            "exploring partnerships to fund", "actively seeking partners",
        ],
        "weight": -2.0,
        "description": "Balance sheet stress or strategic review",
    },
    "DATA_CONFIDENCE": {
        "patterns": [
            "very encouraged by", "compelling data", "robust results",
            "consistent with our expectations", "exceeded our expectations",
            "ahead of schedule", "very pleased", "meaningful clinical benefit",
            "durable response", "clinically meaningful", "strong signal",
            "high conviction", "data are clear", "very confident",
        ],
        "weight": +2.5,
        "description": "Management expressing confidence in clinical data",
    },
    "REGULATORY_PROGRESS": {
        "patterns": [
            "breakthrough therapy designation", "fast track designation",
            "priority review", "nda accepted for review", "bla accepted",
            "pdufa date of", "positive feedback from fda", "constructive meeting with fda",
            "alignment with the agency", "agreed upon endpoints",
            "rolling review", "accelerated approval pathway",
        ],
        "weight": +3.0,
        "description": "Positive regulatory interactions or designations",
    },
    "PARTNERSHIP_SIGNAL": {
        "patterns": [
            "partnership discussions", "licensing discussions", "bd discussions",
            "strategic interest", "term sheet", "exclusive negotiations",
            "several parties have expressed", "inbound interest",
            "evaluating partnership opportunities", "collaboration discussions",
        ],
        "weight": +2.0,
        "description": "Business development suggesting M&A or licensing interest",
    },
    "EVASIVE_QA": {
        "patterns": [
            "not going to comment on that",
            "not going to provide guidance on",
            "prefer not to discuss",
            "address that at a later time",
            "not prepared to discuss that",
            "don't have that in front of me",
            "will discuss at a later date",
        ],
        "weight": -2.0,
        "description": "Management evasion in Q&A session",
    },
    "POSITIVE_QA": {
        "patterns": [
            "great question", "happy to address", "very confident in",
            "clear and unambiguous", "very excited about",
            "we have very high conviction",
        ],
        "weight": +1.0,
        "description": "Confident, direct Q&A responses",
    },
}

# Speaker role multipliers
SPEAKER_WEIGHTS = {
    "CEO":      1.5,
    "CMO":      2.0,   # Clinical signal most important
    "CSO":      1.8,
    "CFO":      1.2,
    "COO":      1.1,
    "IR":       0.8,
    "Analyst":  0.5,
    "Operator": 0.0,
    "UNKNOWN":  1.0,
}

# Q&A section amplifier — same language in Q&A is more significant
QA_AMPLIFIER = 1.3


# ── Sentiment result ──────────────────────────────────────────────────────────
@dataclass
class SentimentResult:
    ticker:        str
    call_date:     str   = ""
    call_type:     str   = ""
    source:        str   = ""
    scan_date:     str   = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))

    # Raw scores
    raw_score:          float = 0.0    # unbounded weighted sum
    normalised_score:   float = 5.0   # 0–10, 5=neutral
    signal_count:       int   = 0

    # By signal category
    hedging_score:      float = 0.0
    timeline_score:     float = 0.0
    fda_score:          float = 0.0
    financing_score:    float = 0.0
    data_confidence:    float = 0.0
    regulatory_score:   float = 0.0
    partnership_score:  float = 0.0
    qa_tone_score:      float = 0.0

    # Speaker breakdown
    cmo_score:          float = math.nan
    ceo_score:          float = math.nan
    cfo_score:          float = math.nan

    # Flags found
    flags:              str   = ""    # serialised list of signals detected

    # Tone shift
    prior_avg_score:    float = math.nan
    tone_shift:         float = math.nan   # normalised_score - prior_avg
    tone_shift_signal:  str   = ""   # POSITIVE_SHIFT / NO_SHIFT / CAUTION_SHIFT / NEGATIVE_SHIFT

    # Overall signal
    sentiment_signal:   str   = ""   # STRONG_POSITIVE / POSITIVE / NEUTRAL / NEGATIVE
    signal_rationale:   str   = ""

    # Transcript metadata
    n_words:            int   = 0
    n_qa_words:         int   = 0
    n_analyst_questions: int  = 0
    data_quality:       str   = ""   # RICH / ADEQUATE / THIN / NONE


# ── Pattern detector ──────────────────────────────────────────────────────────
def detect_signals_in_text(
    text:         str,
    speaker_role: str = "UNKNOWN",
    section:      str = "PREPARED_REMARKS",
) -> list[dict]:
    """
    Detect sentiment signals in one segment of text.
    Returns list of {signal_type, pattern, weight, adjusted_weight} dicts.
    """
    text_lower = text.lower()
    signals    = []

    role_mult = SPEAKER_WEIGHTS.get(speaker_role, 1.0)
    qa_mult   = QA_AMPLIFIER if section == "QA" else 1.0

    for signal_type, config in SENTIMENT_SIGNALS.items():
        for pattern in config["patterns"]:
            if pattern in text_lower:
                base_weight    = config["weight"]
                adjusted       = base_weight * role_mult * qa_mult
                signals.append({
                    "signal_type":     signal_type,
                    "pattern":         pattern,
                    "base_weight":     base_weight,
                    "role_mult":       role_mult,
                    "qa_mult":         qa_mult,
                    "adjusted_weight": adjusted,
                    "speaker_role":    speaker_role,
                    "section":         section,
                })
                break   # one detection per signal type per segment

    return signals


def analyse_transcript(
    t:          Transcript,
    prior_scores: list[float] = None,   # last 3 sentiment scores for this ticker
) -> SentimentResult:
    """
    Run full sentiment analysis on a transcript.
    """
    result = SentimentResult(
        ticker    = t.ticker,
        call_date = t.call_date,
        call_type = t.call_type,
        source    = t.source,
        n_words   = t.n_words_total,
        n_qa_words = t.n_qa_words,
        n_analyst_questions = t.n_analyst_questions,
    )

    if not t.n_words_total:
        result.sentiment_signal = "NEUTRAL"
        result.signal_rationale = "No transcript content available"
        result.data_quality     = "NONE"
        return result

    # ── Analyse each segment ──────────────────────────────────────────────────
    all_signals   = []
    cmo_signals   = []
    ceo_signals   = []
    cfo_signals   = []

    if t.segments:
        for seg in t.segments:
            sigs = detect_signals_in_text(seg.text, seg.speaker_role, seg.section)
            all_signals.extend(sigs)
            if seg.speaker_role == "CMO":
                cmo_signals.extend(sigs)
            elif seg.speaker_role == "CEO":
                ceo_signals.extend(sigs)
            elif seg.speaker_role == "CFO":
                cfo_signals.extend(sigs)
    else:
        # Fallback: analyse raw text without speaker context
        sigs = detect_signals_in_text(t.raw_text, "UNKNOWN", "PREPARED_REMARKS")
        all_signals.extend(sigs)

    result.signal_count = len(all_signals)

    # ── Aggregate by category ─────────────────────────────────────────────────
    cat_scores = {
        "HEDGING_CRITICAL":  0.0,
        "TIMELINE_SLIP":     0.0,
        "FDA_CONCERN":       0.0,
        "FINANCING_PRESSURE":0.0,
        "DATA_CONFIDENCE":   0.0,
        "REGULATORY_PROGRESS":0.0,
        "PARTNERSHIP_SIGNAL":0.0,
        "EVASIVE_QA":        0.0,
        "POSITIVE_QA":       0.0,
    }
    total_adjusted = 0.0
    flags_found    = []

    for sig in all_signals:
        cat   = sig["signal_type"]
        adj   = sig["adjusted_weight"]
        cat_scores[cat] = cat_scores.get(cat, 0) + adj
        total_adjusted  += adj
        flag_str = f"{cat}({sig['pattern'][:20]})"
        if flag_str not in flags_found:
            flags_found.append(flag_str)

    result.hedging_score    = round(cat_scores["HEDGING_CRITICAL"], 2)
    result.timeline_score   = round(cat_scores["TIMELINE_SLIP"], 2)
    result.fda_score        = round(cat_scores["FDA_CONCERN"], 2)
    result.financing_score  = round(cat_scores["FINANCING_PRESSURE"], 2)
    result.data_confidence  = round(cat_scores["DATA_CONFIDENCE"], 2)
    result.regulatory_score = round(cat_scores["REGULATORY_PROGRESS"], 2)
    result.partnership_score = round(cat_scores["PARTNERSHIP_SIGNAL"], 2)
    result.qa_tone_score    = round(cat_scores["EVASIVE_QA"] + cat_scores["POSITIVE_QA"], 2)

    # Speaker-specific scores
    if cmo_signals:
        result.cmo_score = round(sum(s["adjusted_weight"] for s in cmo_signals), 2)
    if ceo_signals:
        result.ceo_score = round(sum(s["adjusted_weight"] for s in ceo_signals), 2)
    if cfo_signals:
        result.cfo_score = round(sum(s["adjusted_weight"] for s in cfo_signals), 2)

    result.raw_score = round(total_adjusted, 2)
    result.flags     = " | ".join(flags_found[:8])

    # ── Normalise to 0–10 (5 = neutral) ──────────────────────────────────────
    # Raw score range: approx -15 to +15 based on pattern density
    # Map to 0–10: score = 5 + (raw / 15) * 5, clamped
    normalised = 5.0 + (total_adjusted / 15.0) * 5.0
    result.normalised_score = round(max(0.0, min(10.0, normalised)), 2)

    # ── Transcript data quality ───────────────────────────────────────────────
    if t.n_words_total >= 5000:
        result.data_quality = "RICH"
    elif t.n_words_total >= 1000:
        result.data_quality = "ADEQUATE"
    elif t.n_words_total >= 200:
        result.data_quality = "THIN"
    else:
        result.data_quality = "NONE"

    # ── Tone shift vs historical baseline ────────────────────────────────────
    if prior_scores and len(prior_scores) >= 2:
        baseline = sum(prior_scores[-3:]) / len(prior_scores[-3:])
        result.prior_avg_score = round(baseline, 2)
        result.tone_shift      = round(result.normalised_score - baseline, 2)

        if result.tone_shift >= 2.0:
            result.tone_shift_signal = "POSITIVE_SHIFT"
        elif result.tone_shift >= 0.5:
            result.tone_shift_signal = "MILD_POSITIVE"
        elif result.tone_shift >= -0.5:
            result.tone_shift_signal = "NO_SHIFT"
        elif result.tone_shift >= -1.5:
            result.tone_shift_signal = "CAUTION_SHIFT"
        else:
            result.tone_shift_signal = "NEGATIVE_SHIFT"
    else:
        result.tone_shift_signal = "NO_BASELINE"

    # ── Overall signal ────────────────────────────────────────────────────────
    score = result.normalised_score
    shift = result.tone_shift_signal

    if score >= 7.5 or shift == "POSITIVE_SHIFT":
        result.sentiment_signal = "STRONG_POSITIVE"
    elif score >= 6.0 or shift == "MILD_POSITIVE":
        result.sentiment_signal = "POSITIVE"
    elif score >= 4.0 and shift not in ("CAUTION_SHIFT","NEGATIVE_SHIFT"):
        result.sentiment_signal = "NEUTRAL"
    elif score < 4.0 or shift == "CAUTION_SHIFT":
        result.sentiment_signal = "CAUTION"
    else:
        result.sentiment_signal = "NEGATIVE"

    # FDA concern is an immediate override
    if result.fda_score < -2.0:
        result.sentiment_signal = "NEGATIVE"

    # Timeline slip with no positive offset
    if result.timeline_score < -2.0 and result.data_confidence < 1.0:
        if result.sentiment_signal not in ("NEGATIVE",):
            result.sentiment_signal = "CAUTION"

    # ── Rationale ─────────────────────────────────────────────────────────────
    parts = [f"Sentiment {result.normalised_score:.1f}/10"]
    if result.tone_shift_signal not in ("NO_BASELINE","NO_SHIFT"):
        parts.append(f"Tone {result.tone_shift_signal} ({result.tone_shift:+.1f} vs baseline)")
    if result.fda_score < -2.0:
        parts.append("FDA CONCERN DETECTED")
    if result.data_confidence > 2.0:
        parts.append(f"Data confidence: {result.data_confidence:+.1f}")
    if result.hedging_score < -2.0:
        parts.append(f"Hedging language: {result.hedging_score:.1f}")
    if result.regulatory_score > 2.0:
        parts.append(f"Regulatory progress: {result.regulatory_score:+.1f}")
    if flags_found:
        parts.append(f"{len(flags_found)} signal(s): {', '.join(f.split('(')[0] for f in flags_found[:3])}")
    if not math.isnan(result.cmo_score):
        parts.append(f"CMO tone: {result.cmo_score:+.1f}")

    result.signal_rationale = " | ".join(parts)

    log.info(
        f"Sentiment {t.ticker}: {result.normalised_score:.1f}/10 "
        f"[{result.sentiment_signal}] | {result.tone_shift_signal} | "
        f"{result.signal_count} signals | {result.data_quality}"
    )
    return result


# ── Historical tone shift tracker ────────────────────────────────────────────
def get_prior_scores(ticker: str) -> list[float]:
    """Load historical sentiment scores for a ticker."""
    if not HISTORY_FILE.exists():
        return []
    try:
        df = pd.read_csv(HISTORY_FILE)
        t_df = df[df["ticker"] == ticker].sort_values("call_date")
        return list(t_df["normalised_score"].dropna().tail(5))
    except Exception:
        return []


def save_sentiment_history(result: SentimentResult):
    """Append a sentiment result to the historical log."""
    row = {
        "ticker":           result.ticker,
        "call_date":        result.call_date,
        "call_type":        result.call_type,
        "normalised_score": result.normalised_score,
        "sentiment_signal": result.sentiment_signal,
        "tone_shift_signal":result.tone_shift_signal,
        "scan_date":        result.scan_date,
    }
    df_new = pd.DataFrame([row])
    if HISTORY_FILE.exists():
        df_existing = pd.read_csv(HISTORY_FILE)
        # Avoid duplicates
        df_existing = df_existing[
            ~((df_existing["ticker"] == result.ticker) &
              (df_existing["call_date"] == result.call_date))
        ]
        df_new = pd.concat([df_existing, df_new], ignore_index=True)
    DATA_DIR.mkdir(exist_ok=True)
    df_new.to_csv(HISTORY_FILE, index=False)
