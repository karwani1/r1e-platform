"""
R¹E Platform — Google Sheets Bridge

Connects to the 22-tab Google Sheet via gspread service account.
Caches every tab locally as JSON so the dashboard remains fast
even during network latency or rate limits.

Cache TTL: 15 minutes (matches auto-refresh interval)
Fallback: serves cached data if Google API is unavailable

Setup:
  1. Place credentials.json in r1e_scanner/config/credentials.json
  2. Share the Google Sheet with the service account email
  3. The bridge auto-detects and connects on first use

Sheet ID: 1U_CCKIcXLr7cFRIyQhRw4NunNd-v_qkrsbyQ6OjbP4g
"""

import json
import logging
import math
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

log = logging.getLogger("r1e.gsheet")

SHEET_ID      = "1U_CCKIcXLr7cFRIyQhRw4NunNd-v_qkrsbyQ6OjbP4g"
CREDS_PATH    = Path(__file__).parent.parent / "config" / "credentials.json"
CACHE_DIR     = Path(__file__).parent.parent / "data" / "gsheet_cache"
CACHE_TTL_MIN = 15   # minutes

# Tab name → friendly name mapping
TAB_NAMES = {
    "Catalyst Analysis":    "catalyst",
    "Squeeze Scores":       "squeeze",
    "Dilution Risk":        "dilution",
    "Institutional Ownership": "institutional",
    "Hedge Candidates":     "hedges",
    "Correlation Matrix":   "correlation_matrix",
    "Correlation Clusters": "correlation_clusters",
    "Expert Sentiment":     "expert_sentiment",
    "Options Flow":         "options_flow",
    "Fund Filings":         "fund_filings",
    "M&A Probability":      "ma_probability",
    "Data Leaks":           "data_leaks",
    "Patent Filings":       "patent_filings",
    "Supply Chain Alerts":  "supply_chain",
    "Competitor Impact":    "competitor_impact",
    "Policy Alerts":        "policy_alerts",
    "Policy Score":         "policy_score",
    "Pre-IPO Tracker":      "preipo",
    "Expert Network":       "expert_network",
    "Clinical Trials":      "clinical_trials",
    "Trial Alerts":         "trial_alerts",
}

# Column configs per tab (for type coercion)
TAB_CONFIGS = {
    "catalyst": {
        "sort_col": "Score", "sort_desc": True,
        "numeric":  ["Score", "Kelly %", "Expected Value", "Win Rate", "Days Out"],
        "badge_col": "Confidence",
        "badge_map": {"HIGH":"green","MEDIUM":"amber","LOW":"red"},
    },
    "squeeze": {
        "sort_col": "Score", "sort_desc": True,
        "numeric":  ["Score","Short Float %","Days to Cover","Recent Move"],
    },
    "dilution": {
        "sort_col": "Score", "sort_desc": True,
        "numeric":  ["Score","Market Cap","Cash ($M)","Runway (mo)"],
        "badge_col": "Rating",
        "badge_map": {"CRITICAL":"red","HIGH":"amber","MEDIUM":"yellow","LOW":"green"},
        "highlight": ["CRITICAL","HIGH"],
    },
    "institutional": {
        "sort_col": "Filing Date", "sort_desc": True,
    },
    "expert_sentiment": {
        "sort_col": "Score", "sort_desc": True,
        "numeric":  ["Score","Mentions"],
    },
    "options_flow": {
        "sort_col": "Score", "sort_desc": True,
        "numeric":  ["Score","Calls","Puts","P/C Ratio"],
    },
    "ma_probability": {
        "sort_col": "Score", "sort_desc": True,
        "numeric":  ["Score","Market Cap"],
    },
    "data_leaks": {
        "sort_col": "Date", "sort_desc": True,
        "badge_col": "Severity",
        "badge_map": {"CRITICAL":"red","HIGH":"amber","MEDIUM":"yellow","LOW":"green"},
    },
    "supply_chain": {
        "sort_col": "Date", "sort_desc": True,
        "badge_col": "Severity",
        "badge_map": {"CRITICAL":"red","HIGH":"amber","MEDIUM":"yellow","LOW":"green"},
    },
    "trial_alerts": {
        "sort_col": "Date", "sort_desc": True,
        "badge_col": "Severity",
        "badge_map": {"CRITICAL":"red","HIGH":"amber","MEDIUM":"yellow","LOW":"green"},
    },
    "clinical_trials": {
        "badge_col": "Status",
        "badge_map": {"RECRUITING":"green","COMPLETED":"dim","TERMINATED":"red","ACTIVE":"blue"},
        "numeric":   ["Enrollment Target","Sites","Days Since Update"],
    },
    "policy_score": {
        "numeric": ["Score"],
    },
    "expert_network": {
        "sort_col": "Date Found", "sort_desc": True,
        "numeric":  ["Score"],
        "badge_col": "Severity",
        "badge_map": {"CRITICAL":"red","HIGH":"amber","MEDIUM":"yellow","LOW":"green"},
    },
    "competitor_impact": {
        "sort_col": "Impact Score", "sort_desc": True,
        "numeric":  ["Impact Score"],
        "badge_col": "Sentiment",
        "badge_map": {"POSITIVE":"green","NEGATIVE":"red","NEUTRAL":"dim"},
    },
    "fund_filings": {
        "sort_col": "Detected Date", "sort_desc": True,
    },
    "patent_filings": {
        "sort_col": "Date", "sort_desc": True,
    },
    "policy_alerts": {
        "sort_col": "Date", "sort_desc": True,
        "badge_col": "Impact",
        "badge_map": {"NEGATIVE":"red","POSITIVE":"green","NEUTRAL":"dim"},
    },
    "preipo": {
        "sort_col": "Date", "sort_desc": True,
    },
    "hedges": {
        "numeric": ["Correlation"],
    },
}


class GSheetBridge:
    """Thread-safe Google Sheet data bridge with local caching."""

    def __init__(self):
        self._client      = None
        self._sheet       = None
        self._connected   = False
        self._last_error  = ""
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> bool:
        """Attempt to connect to Google Sheets."""
        if not CREDS_PATH.exists():
            self._last_error = f"credentials.json not found at {CREDS_PATH}"
            return False
        try:
            import gspread
            from google.oauth2.service_account import Credentials
            scopes = [
                "https://spreadsheets.google.com/feeds",
                "https://www.googleapis.com/auth/spreadsheets.readonly",
                "https://www.googleapis.com/auth/drive.readonly",
            ]
            creds         = Credentials.from_service_account_file(str(CREDS_PATH), scopes=scopes)
            self._client  = gspread.authorize(creds)
            self._sheet   = self._client.open_by_key(SHEET_ID)
            self._connected = True
            log.info("Google Sheets connected")
            return True
        except Exception as e:
            self._last_error = str(e)[:100]
            log.warning(f"Google Sheets connection failed: {e}")
            return False

    def _cache_path(self, tab_key: str) -> Path:
        return CACHE_DIR / f"{tab_key}.json"

    def _is_cache_fresh(self, tab_key: str) -> bool:
        p = self._cache_path(tab_key)
        if not p.exists():
            return False
        mtime = datetime.fromtimestamp(p.stat().st_mtime)
        return datetime.now() - mtime < timedelta(minutes=CACHE_TTL_MIN)

    def _save_cache(self, tab_key: str, data: dict):
        self._cache_path(tab_key).write_text(json.dumps(data, default=str))

    def _load_cache(self, tab_key: str) -> Optional[dict]:
        p = self._cache_path(tab_key)
        if p.exists():
            try:
                return json.loads(p.read_text())
            except Exception:
                pass
        return None

    def _coerce_types(self, rows: list[dict], tab_key: str) -> list[dict]:
        """Coerce numeric columns and sort."""
        cfg = TAB_CONFIGS.get(tab_key, {})
        numeric_cols = cfg.get("numeric", [])
        sort_col     = cfg.get("sort_col")
        sort_desc    = cfg.get("sort_desc", True)

        for row in rows:
            for col in numeric_cols:
                if col in row:
                    try:
                        v = str(row[col]).replace("%","").replace("$","").replace(",","").strip()
                        row[col] = float(v) if v else None
                    except (ValueError, TypeError):
                        row[col] = None

        if sort_col and rows and sort_col in rows[0]:
            try:
                rows.sort(
                    key=lambda r: (r.get(sort_col) is None, r.get(sort_col) or 0),
                    reverse=sort_desc
                )
            except Exception:
                pass
        return rows

    def fetch_tab(self, tab_name: str, force_refresh: bool = False) -> dict:
        """
        Fetch one tab's data.
        Returns {rows, columns, last_updated, source, tab_name, config}
        """
        tab_key = TAB_NAMES.get(tab_name, tab_name.lower().replace(" ","_"))

        # Return cache if fresh
        if not force_refresh and self._is_cache_fresh(tab_key):
            cached = self._load_cache(tab_key)
            if cached:
                cached["source"] = "cache"
                return cached

        # Try to fetch from Google Sheets
        if not self._connected:
            self._connect()

        if self._connected and self._sheet:
            try:
                worksheet = self._sheet.worksheet(tab_name)
                records   = worksheet.get_all_records(
                    expected_headers=[],
                    value_render_option="FORMATTED_VALUE"
                )
                rows    = self._coerce_types(records, tab_key)
                columns = list(rows[0].keys()) if rows else []
                data = {
                    "tab_name":    tab_name,
                    "tab_key":     tab_key,
                    "rows":        rows,
                    "columns":     columns,
                    "n_rows":      len(rows),
                    "last_updated": datetime.now().isoformat(),
                    "source":      "live",
                    "config":      TAB_CONFIGS.get(tab_key, {}),
                }
                self._save_cache(tab_key, data)
                log.info(f"GSheet tab '{tab_name}': {len(rows)} rows (live)")
                return data
            except Exception as e:
                log.warning(f"GSheet fetch failed for '{tab_name}': {e}")
                self._connected = False

        # Fall back to cache
        cached = self._load_cache(tab_key)
        if cached:
            cached["source"] = "cache_fallback"
            log.info(f"GSheet tab '{tab_name}': serving cached data")
            return cached

        # No data available
        return {
            "tab_name":    tab_name,
            "tab_key":     tab_key,
            "rows":        [],
            "columns":     [],
            "n_rows":      0,
            "last_updated": None,
            "source":      "unavailable",
            "config":      TAB_CONFIGS.get(tab_key, {}),
            "error":       self._last_error or "No credentials or no cached data",
        }

    def fetch_all_tabs(self, force_refresh: bool = False) -> dict:
        """Fetch all 21 tabs. Returns {tab_key: data}."""
        result = {}
        for tab_name, tab_key in TAB_NAMES.items():
            result[tab_key] = self.fetch_tab(tab_name, force_refresh)
            time.sleep(0.2)   # gentle rate limiting
        return result

    def get_status(self) -> dict:
        """Return connection status and cache freshness."""
        status = {
            "connected":   self._connected,
            "sheet_id":    SHEET_ID,
            "creds_exist": CREDS_PATH.exists(),
            "last_error":  self._last_error,
            "tabs":        {},
        }
        for tab_name, tab_key in TAB_NAMES.items():
            p = self._cache_path(tab_key)
            status["tabs"][tab_key] = {
                "name":         tab_name,
                "cached":       p.exists(),
                "fresh":        self._is_cache_fresh(tab_key),
                "last_updated": datetime.fromtimestamp(p.stat().st_mtime).isoformat()
                                if p.exists() else None,
            }
        return status

    def invalidate_cache(self, tab_key: str = None):
        """Invalidate cache for one tab or all tabs."""
        if tab_key:
            p = self._cache_path(tab_key)
            if p.exists():
                p.unlink()
        else:
            for p in CACHE_DIR.glob("*.json"):
                p.unlink()

    def generate_demo_data(self):
        """
        Generate realistic demo data for all tabs when credentials
        are not yet available. This populates the dashboard immediately
        so you can see the full UI before connecting to Google Sheets.
        """
        import random
        random.seed(99)

        tickers = ["AURA","AUTL","AVIR","CABA","FULC","IMUX","KYTX","LRMR",
                   "MGTX","NGNE","OCS","RGNX","SGMO","SPRB"]
        today   = datetime.today().strftime("%Y-%m-%d")

        # Tab: catalyst
        cat_rows = []
        for t in tickers:
            ev = round(random.uniform(-0.12, 0.38), 3)
            cat_rows.append({
                "Date": today, "Ticker": t,
                "Event Type": random.choice(["Phase 3 Readout","PDUFA","AdComm","Data Release"]),
                "Days Out": random.randint(14, 280),
                "Win Rate": round(random.uniform(0.35, 0.78), 2),
                "Avg Move Up": round(random.uniform(0.20, 0.95), 2),
                "Avg Move Down": round(random.uniform(-0.55, -0.10), 2),
                "Expected Value": ev,
                "Kelly %": round(max(0, ev * random.uniform(0.5, 1.5)), 3),
                "Score": round(random.uniform(30, 95), 1),
                "Confidence": random.choices(["HIGH","MEDIUM","LOW"],[2,4,3])[0],
                "Sizing Recommendation": random.choice(["4%","3%","2%","1%","PASS"]),
                "Notes": "",
            })
        self._save_demo("catalyst", cat_rows)

        # Tab: squeeze
        sq_rows = []
        for t in tickers:
            sq_rows.append({
                "Date": today, "Ticker": t,
                "Short Float %": round(random.uniform(5, 45), 1),
                "Days to Cover": round(random.uniform(0.5, 8), 1),
                "Catalyst Days": random.randint(14, 180),
                "Recent Move": round(random.uniform(-0.25, 0.35), 2),
                "Score": round(random.uniform(10, 95), 1),
                "Rating": random.choice(["🔥 HIGH","⚡ MEDIUM","📊 LOW"]),
            })
        self._save_demo("squeeze", sq_rows)

        # Tab: dilution
        dil_rows = []
        for t in tickers:
            runway = random.randint(3, 30)
            risk = "CRITICAL" if runway < 6 else "HIGH" if runway < 10 else "MEDIUM" if runway < 18 else "LOW"
            dil_rows.append({
                "Date": today, "Ticker": t,
                "Market Cap": round(random.uniform(50, 900), 0),
                "Cash ($M)": round(random.uniform(30, 450), 1),
                "Runway (mo)": runway,
                "Has Shelf": random.choice(["Yes","No","Yes"]),
                "Score": round(random.uniform(10, 90), 1),
                "Rating": risk,
                "Risk Factors": "Low cash runway; Shelf registration active" if risk in ("CRITICAL","HIGH") else "Adequate runway",
            })
        self._save_demo("dilution", dil_rows)

        # Tab: ma_probability
        ma_rows = []
        for t in tickers:
            ma_rows.append({
                "Date": today, "Ticker": t,
                "Market Cap": round(random.uniform(80, 900), 0),
                "Therapeutic Areas": random.choice(["Oncology","Gene therapy","Autoimmune","Antiviral","CNS"]),
                "Score": round(random.uniform(20, 88), 1),
                "Rating": random.choice(["HIGH","MEDIUM","LOW"]),
                "Key Reasons": "Small cap; Option clause; Acquirer track record",
            })
        self._save_demo("ma_probability", ma_rows)

        # Tab: options_flow
        opts_rows = []
        for t in tickers:
            calls = random.randint(500, 15000)
            puts  = random.randint(200, 8000)
            opts_rows.append({
                "Date": today, "Ticker": t,
                "Signals": random.randint(1, 8),
                "Calls": calls, "Puts": puts,
                "P/C Ratio": round(puts/calls, 2),
                "Score": round(random.uniform(15, 92), 1),
                "Rating": random.choice(["BULLISH","NEUTRAL","BEARISH"]),
            })
        self._save_demo("options_flow", opts_rows)

        # Tab: data_leaks
        leaks = []
        sources = ["PubMed","NEJM","ASH Abstract","ASCO Abstract","ClinicalTrials.gov","bioRxiv"]
        for i in range(12):
            t = random.choice(tickers)
            leaks.append({
                "Date": today, "Ticker": t,
                "Source": random.choice(sources),
                "Title": f"Early data signal detected for {t} Phase 2/3 program",
                "Signals": random.randint(1,5),
                "Severity": random.choices(["CRITICAL","HIGH","MEDIUM","LOW"],[1,2,3,4])[0],
                "Published": today, "Link": f"https://pubmed.ncbi.nlm.nih.gov/{random.randint(10000000,99999999)}"
            })
        self._save_demo("data_leaks", leaks)

        # Tab: trial_alerts
        alerts = []
        alert_types = ["STATUS_CHANGE","DATE_PUSHBACK","RESULTS_POSTED","PROTOCOL_AMENDMENT","ENROLLMENT_CHANGE"]
        for i in range(15):
            t = random.choice(tickers)
            sev = random.choices(["CRITICAL","HIGH","MEDIUM","LOW"],[1,2,4,6])[0]
            alerts.append({
                "Date": today, "Ticker": t,
                "NCT ID": f"NCT0{random.randint(1000000,9999999)}",
                "Alert Type": random.choice(alert_types),
                "Severity": sev,
                "Score": round(random.uniform(20, 95), 1),
                "Description": f"{random.choice(alert_types).replace('_',' ').title()} detected",
                "Full Details": "Monitoring change vs prior 6hr snapshot",
                "CT.gov Link": "https://clinicaltrials.gov",
            })
        self._save_demo("trial_alerts", alerts)

        # Tab: expert_network
        en_rows = []
        sev_choices = ["CRITICAL","HIGH","MEDIUM","LOW"]
        source_types = ["Earnings Call","KOL Conference","PubMed","LinkedIn","FDA Advisory"]
        for i in range(20):
            t = random.choice(tickers)
            en_rows.append({
                "Date Found": today, "Ticker": t,
                "Source Type": random.choice(source_types),
                "Title": f"Expert commentary on {t} mechanism and efficacy data",
                "Key Quote": "Very encouraged by the robust results and durable response rates.",
                "Score": round(random.uniform(20, 95), 1),
                "Severity": random.choices(sev_choices,[1,2,4,6])[0],
                "URL": "#",
            })
        self._save_demo("expert_network", en_rows)

        # Tab: supply_chain
        sc_rows = []
        for i in range(8):
            t = random.choice(tickers)
            sc_rows.append({
                "Date": today, "Ticker": t,
                "Company": t + " Therapeutics",
                "Alert Type": random.choice(["FDA Form 483","Warning Letter","Manufacturing Delay","CMO Issue"]),
                "Title": f"Manufacturing quality issue flagged for {t}",
                "Severity": random.choices(["CRITICAL","HIGH","MEDIUM","LOW"],[1,2,4,6])[0],
                "URL": "#",
            })
        self._save_demo("supply_chain", sc_rows)

        # Tab: policy_score
        self._save_demo("policy_score", [{
            "Date": today,
            "Score": round(random.uniform(35, 72), 0),
            "Rating": "NEUTRAL",
            "Details": "IRA negotiations ongoing. FDA PDUFA dates on track. Positive biosimilar guidance.",
        }])

        # Tab: fund_filings
        ff_rows = []
        funds = ["RTW Investments","Perceptive Advisors","RA Capital","Citadel","Baker Bros","OrbiMed"]
        for i in range(20):
            t = random.choice(tickers)
            ff_rows.append({
                "Detected Date": today,
                "Fund": random.choice(funds),
                "Filer Name": random.choice(funds),
                "Form Type": random.choice(["13F","13D","13G"]),
                "Filing Date": today,
                "CIK": str(random.randint(800000, 1800000)),
            })
        self._save_demo("fund_filings", ff_rows)

        # Tab: clinical_trials
        ct_rows = []
        statuses = ["RECRUITING","ACTIVE_NOT_RECRUITING","COMPLETED","NOT_YET_RECRUITING"]
        phases   = ["PHASE2","PHASE3","PHASE2/3"]
        for t in tickers:
            for _ in range(random.randint(1, 3)):
                ct_rows.append({
                    "Ticker": t,
                    "NCT ID": f"NCT0{random.randint(1000000,9999999)}",
                    "Phase": random.choice(phases),
                    "Brief Title": f"{t} Phase study in primary indication",
                    "Conditions": random.choice(["Hepatitis C","Rett Syndrome","Multiple Sclerosis","Oncology","Gene Therapy"]),
                    "Drug/Intervention": t.lower()+"-001",
                    "Status": random.choices(statuses,[4,2,2,1])[0],
                    "Enrollment Target": random.randint(60, 800),
                    "Enrollment Type": "Actual",
                    "Sites": random.randint(8, 120),
                    "Start Date": "2022-01-01",
                    "Primary Completion": f"2025-{random.randint(3,12):02d}-01",
                    "Study Completion": f"2026-{random.randint(1,6):02d}-01",
                    "Last Update": today,
                    "Days Since Update": random.randint(1, 45),
                    "Has Results": random.choice(["Yes","No","No"]),
                    "Why Stopped": "",
                    "CT.gov Link": "https://clinicaltrials.gov",
                })
        self._save_demo("clinical_trials", ct_rows)

        # Tab: competitor_impact
        ci_rows = []
        for i in range(12):
            t = random.choice(tickers)
            ci_rows.append({
                "Date": today, "Your Ticker": t,
                "Competitor": random.choice(["Gilead","Novartis","AstraZeneca","Pfizer"]),
                "News": "Competitor Phase 3 readout reported",
                "Sentiment": random.choice(["POSITIVE","NEGATIVE","NEUTRAL"]),
                "Impact Score": round(random.uniform(20, 85), 1),
                "Expected Impact": random.choice(["+5-10% sympathy","Neutral","Negative pressure"]),
                "URL": "#",
            })
        self._save_demo("competitor_impact", ci_rows)

        # Tab: policy_alerts
        pa_rows = []
        for i in range(8):
            pa_rows.append({
                "Date": today,
                "Source": random.choice(["CMS","FDA","Congress","IRA"]),
                "Title": "Policy development affecting biotech sector",
                "Topics": "Drug pricing; Biosimilars; PDUFA",
                "Impact": random.choice(["NEGATIVE","POSITIVE","NEUTRAL"]),
                "Published": today, "URL": "#",
            })
        self._save_demo("policy_alerts", pa_rows)

        # Simple tabs
        for tab_key in ["institutional","hedges","correlation_matrix","correlation_clusters",
                        "expert_sentiment","patent_filings","preipo"]:
            self._save_demo(tab_key, [{"Note":"Connect credentials.json to load live data","Date":today}])

        log.info("Demo data generated for all GSheet tabs")

    def _save_demo(self, tab_key: str, rows: list):
        cols = list(rows[0].keys()) if rows else []
        data = {
            "tab_name":    tab_key.replace("_"," ").title(),
            "tab_key":     tab_key,
            "rows":        rows,
            "columns":     cols,
            "n_rows":      len(rows),
            "last_updated": datetime.now().isoformat(),
            "source":      "demo",
            "config":      TAB_CONFIGS.get(tab_key, {}),
        }
        self._save_cache(tab_key, data)


# Singleton
_bridge = None
def get_bridge() -> GSheetBridge:
    global _bridge
    if _bridge is None:
        _bridge = GSheetBridge()
        # Auto-generate demo data if no credentials
        if not CREDS_PATH.exists():
            log.info("No credentials.json — generating demo data")
            _bridge.generate_demo_data()
    return _bridge
