"""
R¹E Scanner — Module 18a: Transcript Fetcher
Fetches biotech earnings call transcripts from free public sources.

Three source strategies:
  1. SEC EDGAR 8-K full-text search — management prepared remarks
     and sometimes full transcripts filed as exhibits
  2. Motley Fool transcripts — free, same-day, structured by speaker
  3. EDGAR 8-K press releases — earnings releases with forward guidance

The most signal-rich section is always the Q&A. When a CMO
says "we remain cautious about the data" in response to a direct
analyst question, that is a different signal from the same words
in prepared remarks. The speaker parser extracts this distinction.

Output: data/transcripts/{ticker}_{date}.json
"""

import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Optional

import requests

log = logging.getLogger("r1e.sentiment.fetcher")

DATA_DIR       = Path("data")
TRANSCRIPTS_DIR = DATA_DIR / "transcripts"
HEADERS        = {
    "User-Agent": "R1E Research Scanner research@r1efund.com",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
REQUEST_DELAY = 1.0   # SEC EDGAR rate limit: 10 req/sec, we use 1/sec


# ── Transcript record ─────────────────────────────────────────────────────────
@dataclass
class TranscriptSegment:
    """One speaker's turn in the transcript."""
    speaker_name:  str
    speaker_role:  str   = ""     # CEO / CMO / CFO / Analyst / Operator
    speaker_firm:  str   = ""     # for analysts: their firm
    section:       str   = ""     # PREPARED_REMARKS / QA
    text:          str   = ""
    word_count:    int   = 0
    is_question:   bool  = False
    is_answer:     bool  = False


@dataclass
class Transcript:
    ticker:         str
    company_name:   str   = ""
    call_date:      str   = ""
    call_type:      str   = ""    # EARNINGS / RD_DAY / JPM_CONFERENCE / ANALYST_DAY
    fiscal_period:  str   = ""    # Q1 2025, FY2024, etc.
    source:         str   = ""    # EDGAR / MOTLEY_FOOL / SEEKING_ALPHA
    source_url:     str   = ""

    # Parsed segments
    segments:       list  = field(default_factory=list)
    n_segments:     int   = 0
    n_words_total:  int   = 0

    # Section counts
    n_prepared_words: int = 0
    n_qa_words:       int = 0
    n_analyst_questions: int = 0

    # Raw text (for fallback analysis)
    raw_text:       str   = ""

    fetch_date: str = field(default_factory=lambda: datetime.today().strftime("%Y-%m-%d"))


# ── EDGAR 8-K fetcher ─────────────────────────────────────────────────────────
EDGAR_FULL_TEXT = "https://efts.sec.gov/LATEST/search-index"
EDGAR_SUBMISSIONS = "https://data.sec.gov/submissions"


def get_cik_for_ticker(ticker: str) -> Optional[str]:
    """Get SEC CIK number for a ticker symbol."""
    try:
        url  = "https://efts.sec.gov/LATEST/search-index?q=%22{}%22&dateRange=custom&startdt=2020-01-01&forms=10-K".format(ticker)
        resp = requests.get(url, headers=HEADERS, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        hits = data.get("hits", {}).get("hits", [])
        for hit in hits:
            src = hit.get("_source", {})
            tickers = src.get("tickers", [])
            if ticker.upper() in [t.upper() for t in tickers]:
                return src.get("entity_id", "")
        time.sleep(REQUEST_DELAY)
    except Exception as e:
        log.debug(f"CIK lookup failed for {ticker}: {e}")
    return None


def fetch_edgar_8k_text(ticker: str, days_back: int = 90) -> list[dict]:
    """
    Fetch recent 8-K filings for a ticker.
    Returns list of {date, url, text, filing_type} dicts.
    """
    results = []
    cutoff  = (date.today() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    try:
        # EDGAR full-text search for earnings releases
        url = (
            "https://efts.sec.gov/LATEST/search-index?"
            f"q=%22{ticker}%22+%22earnings%22&forms=8-K"
            f"&dateRange=custom&startdt={cutoff}"
        )
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        time.sleep(REQUEST_DELAY)

        hits = data.get("hits", {}).get("hits", [])
        for hit in hits[:5]:   # top 5 most recent
            src      = hit.get("_source", {})
            file_url = "https://www.sec.gov" + src.get("file_date", "")
            period   = str(src.get("period_of_report", ""))
            text_url = src.get("file_urls", [""])[0] if src.get("file_urls") else ""

            if not text_url:
                continue

            # Fetch the actual text
            try:
                txt_resp = requests.get(
                    "https://www.sec.gov" + text_url
                    if not text_url.startswith("http") else text_url,
                    headers=HEADERS, timeout=15
                )
                txt_resp.raise_for_status()
                raw_text = txt_resp.text
                # Strip HTML
                clean = re.sub(r"<[^>]+>", " ", raw_text)
                clean = re.sub(r"\s+", " ", clean).strip()
                results.append({
                    "date":    period,
                    "url":     text_url,
                    "text":    clean[:20000],
                    "source":  "EDGAR_8K",
                })
                time.sleep(REQUEST_DELAY)
            except Exception as e:
                log.debug(f"8-K text fetch failed: {e}")

    except Exception as e:
        log.debug(f"EDGAR 8-K search failed for {ticker}: {e}")

    return results


# ── Motley Fool transcript fetcher ────────────────────────────────────────────
def fetch_motley_fool_transcript(ticker: str) -> Optional[Transcript]:
    """
    Fetch the most recent earnings call transcript from Motley Fool.
    Free, structured, includes speaker names.
    """
    # Motley Fool transcript search
    search_url = f"https://www.fool.com/earnings-call-transcripts/?ticker={ticker}"

    try:
        resp = requests.get(search_url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        html = resp.text
        time.sleep(REQUEST_DELAY)

        # Extract transcript links
        links = re.findall(
            r'href="(/earnings/call-transcripts/[^"]+)"',
            html
        )
        if not links:
            return None

        # Fetch the most recent transcript
        transcript_url = "https://www.fool.com" + links[0]
        t_resp = requests.get(transcript_url, headers=HEADERS, timeout=15)
        t_resp.raise_for_status()
        t_html = t_resp.text
        time.sleep(REQUEST_DELAY)

        return _parse_motley_fool_html(t_html, ticker, transcript_url)

    except Exception as e:
        log.debug(f"Motley Fool fetch failed for {ticker}: {e}")
        return None


def _parse_motley_fool_html(html: str, ticker: str, url: str) -> Transcript:
    """Parse Motley Fool transcript HTML into structured segments."""
    # Extract title
    title_match = re.search(r"<title>([^<]+)</title>", html)
    title = title_match.group(1) if title_match else ""

    # Extract date
    date_match = re.search(
        r"(\w+ \d{1,2}, \d{4})",
        title + " " + html[:2000]
    )
    call_date = date_match.group(1) if date_match else ""
    try:
        call_date = datetime.strptime(call_date, "%B %d, %Y").strftime("%Y-%m-%d")
    except Exception:
        call_date = datetime.today().strftime("%Y-%m-%d")

    # Strip HTML
    text = re.sub(r"<[^>]+>", "\n", html)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    # Parse into segments by speaker
    segments = _parse_transcript_text(text)

    t = Transcript(
        ticker=ticker,
        call_date=call_date,
        call_type=_infer_call_type(title),
        source="MOTLEY_FOOL",
        source_url=url,
        segments=segments,
        n_segments=len(segments),
        raw_text=text[:10000],
    )
    _compute_transcript_stats(t)
    return t


def _infer_call_type(title: str) -> str:
    title_lower = title.lower()
    if "earnings" in title_lower or "q1" in title_lower or "q2" in title_lower:
        return "EARNINGS"
    if "r&d" in title_lower or "research and development" in title_lower:
        return "RD_DAY"
    if "jpm" in title_lower or "jpmorgan" in title_lower or "j.p. morgan" in title_lower:
        return "JPM_CONFERENCE"
    if "analyst" in title_lower or "investor day" in title_lower:
        return "ANALYST_DAY"
    return "EARNINGS"


# ── Transcript text parser ────────────────────────────────────────────────────
SPEAKER_ROLE_PATTERNS = {
    "CEO":              r"(?:chief executive|ceo|president and ceo)",
    "CMO":              r"(?:chief medical|cmo|chief scientific|cso|medical director|head of clinical)",
    "CFO":              r"(?:chief financial|cfo|treasurer)",
    "COO":              r"(?:chief operating|coo)",
    "CSO":              r"(?:chief scientific|cso|chief science)",
    "IR":               r"(?:investor relations|ir |communications)",
    "Analyst":          r"(?:analyst|research|equity|capital|partners|securities|llc|inc\.)",
    "Operator":         r"(?:operator|conference operator|moderator)",
}


def _classify_speaker_role(speaker_name: str, speaker_context: str = "") -> str:
    combined = (speaker_name + " " + speaker_context).lower()
    for role, pattern in SPEAKER_ROLE_PATTERNS.items():
        if re.search(pattern, combined):
            return role
    return "UNKNOWN"


def _parse_transcript_text(text: str) -> list[TranscriptSegment]:
    """
    Parse raw transcript text into speaker segments.
    Handles common transcript formats.
    """
    segments = []
    lines    = text.split("\n")

    current_speaker = ""
    current_role    = ""
    current_section = "PREPARED_REMARKS"
    current_text    = []

    def flush_segment():
        if current_speaker and current_text:
            joined = " ".join(current_text).strip()
            if len(joined) < 20:
                return
            seg = TranscriptSegment(
                speaker_name = current_speaker,
                speaker_role = current_role,
                section      = current_section,
                text         = joined,
                word_count   = len(joined.split()),
                is_question  = current_role == "Analyst",
                is_answer    = current_role not in ("Analyst", "Operator", ""),
            )
            segments.append(seg)

    for line in lines:
        line = line.strip()
        if not line:
            continue

        # Detect Q&A section header
        if re.search(r"question.and.answer|q&a session|analyst questions", line, re.IGNORECASE):
            flush_segment()
            current_section = "QA"
            current_text    = []
            continue

        # Detect prepared remarks header
        if re.search(r"prepared remarks|opening remarks|executive comment", line, re.IGNORECASE):
            flush_segment()
            current_section = "PREPARED_REMARKS"
            current_text    = []
            continue

        # Detect speaker change: "Name -- Company -- Role"
        # Pattern: "John Smith -- Atea Pharmaceuticals -- CEO"
        speaker_match = re.match(
            r"^([A-Z][a-z]+ [A-Z][a-zA-Z\-'\.]+(?:\s+[A-Z][a-zA-Z\-'\.]+)?)"
            r"(?:\s+--?\s+|\s*\|\s*|\s*:\s*)(.{0,80})$",
            line
        )
        if speaker_match and len(line) < 120:
            flush_segment()
            current_speaker = speaker_match.group(1).strip()
            context         = speaker_match.group(2).strip()
            current_role    = _classify_speaker_role(current_speaker, context)
            current_text    = []
            continue

        # Add to current segment
        if current_speaker:
            current_text.append(line)

    flush_segment()
    return segments


def _compute_transcript_stats(t: Transcript):
    """Compute aggregate stats on a transcript."""
    t.n_segments = len(t.segments)
    total_words  = 0
    prep_words   = 0
    qa_words     = 0
    n_questions  = 0

    for seg in t.segments:
        total_words += seg.word_count
        if seg.section == "PREPARED_REMARKS":
            prep_words += seg.word_count
        else:
            qa_words   += seg.word_count
        if seg.is_question:
            n_questions += 1

    t.n_words_total      = total_words
    t.n_prepared_words   = prep_words
    t.n_qa_words         = qa_words
    t.n_analyst_questions = n_questions


# ── Save / load ───────────────────────────────────────────────────────────────
def save_transcript(t: Transcript) -> Path:
    TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
    filename = TRANSCRIPTS_DIR / f"{t.ticker}_{t.call_date}_{t.call_type}.json"
    data     = {
        "ticker":        t.ticker,
        "company_name":  t.company_name,
        "call_date":     t.call_date,
        "call_type":     t.call_type,
        "source":        t.source,
        "source_url":    t.source_url,
        "n_segments":    t.n_segments,
        "n_words_total": t.n_words_total,
        "n_qa_words":    t.n_qa_words,
        "n_analyst_questions": t.n_analyst_questions,
        "raw_text":      t.raw_text,
        "segments":      [
            {
                "speaker_name": s.speaker_name,
                "speaker_role": s.speaker_role,
                "section":      s.section,
                "text":         s.text,
                "word_count":   s.word_count,
                "is_question":  s.is_question,
            }
            for s in t.segments
        ],
    }
    filename.write_text(json.dumps(data, indent=2))
    return filename


def load_transcript(path: Path) -> Transcript:
    data = json.loads(path.read_text())
    t    = Transcript(
        ticker=data["ticker"],
        company_name=data.get("company_name",""),
        call_date=data.get("call_date",""),
        call_type=data.get("call_type",""),
        source=data.get("source",""),
        source_url=data.get("source_url",""),
        raw_text=data.get("raw_text",""),
    )
    t.n_segments         = data.get("n_segments", 0)
    t.n_words_total      = data.get("n_words_total", 0)
    t.n_qa_words         = data.get("n_qa_words", 0)
    t.n_analyst_questions = data.get("n_analyst_questions", 0)
    t.segments = [
        TranscriptSegment(
            speaker_name = s["speaker_name"],
            speaker_role = s.get("speaker_role",""),
            section      = s.get("section",""),
            text         = s.get("text",""),
            word_count   = s.get("word_count", 0),
            is_question  = s.get("is_question", False),
        )
        for s in data.get("segments", [])
    ]
    return t


def fetch_transcript_for_ticker(
    ticker:    str,
    days_back: int = 90,
) -> Optional[Transcript]:
    """
    Fetch the most recent earnings call transcript for a ticker.
    Tries Motley Fool first (best structured), falls back to EDGAR 8-K text.
    """
    # Try Motley Fool
    t = fetch_motley_fool_transcript(ticker)
    if t and t.n_words_total > 500:
        log.info(f"  {ticker}: transcript from Motley Fool ({t.n_words_total:,} words)")
        return t

    # Fall back to EDGAR 8-K text
    filings = fetch_edgar_8k_text(ticker, days_back)
    if filings:
        filing = filings[0]
        t = Transcript(
            ticker    = ticker,
            call_date = filing["date"],
            call_type = "EARNINGS",
            source    = "EDGAR_8K",
            source_url = filing["url"],
            raw_text  = filing["text"],
        )
        # Parse segments from raw text
        t.segments = _parse_transcript_text(filing["text"])
        _compute_transcript_stats(t)
        if t.n_words_total > 100:
            log.info(f"  {ticker}: transcript from EDGAR 8-K ({t.n_words_total:,} words)")
            return t

    log.debug(f"  {ticker}: no transcript found")
    return None
