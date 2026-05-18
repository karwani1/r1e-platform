"""R¹E Platform v2 — Flask API Server"""
import json, math, sys
from datetime import datetime
from pathlib import Path
import pandas as pd
from flask import Flask, jsonify, render_template, request

sys.path.insert(0, str(Path(__file__).parent.parent))

app = Flask(__name__, template_folder="templates", static_folder="static")
DATA_DIR   = Path(__file__).parent.parent / "data"
CONFIG_DIR = Path(__file__).parent.parent / "config"

def _csv(f):
    p=DATA_DIR/f
    if not p.exists(): return []
    try:
        df=pd.read_csv(p); df=df.where(pd.notnull(df),None)
        return df.to_dict(orient="records")
    except: return []

def _jf(f):
    p=DATA_DIR/f
    if not p.exists(): return {}
    try: return json.loads(p.read_text())
    except: return {}

def _clean(obj):
    if isinstance(obj,float) and (math.isnan(obj) or math.isinf(obj)): return None
    if isinstance(obj,dict): return {k:_clean(v) for k,v in obj.items()}
    if isinstance(obj,list): return [_clean(v) for v in obj]
    return obj

def _ok(**kw): return jsonify(_clean({"ok":True,**kw}))
def _err(m,c=400): return jsonify({"ok":False,"error":m}),c

WL_FILE = DATA_DIR/"watchlist.json"
MS_FILE = DATA_DIR/"manual_scores.json"
NT_FILE = DATA_DIR/"company_notes.json"

def _wl():
    if WL_FILE.exists():
        try: return json.loads(WL_FILE.read_text())
        except: pass
    return {}

def _swl(d): DATA_DIR.mkdir(exist_ok=True); WL_FILE.write_text(json.dumps(d,indent=2,default=str))

def _ms():
    if MS_FILE.exists():
        try: return json.loads(MS_FILE.read_text())
        except: pass
    return {}

def _sms(d): DATA_DIR.mkdir(exist_ok=True); MS_FILE.write_text(json.dumps(d,indent=2,default=str))

# GSheet bridge singleton
_bridge=None
def _b():
    global _bridge
    if _bridge is None:
        try:
            from dashboard.gsheet_bridge import get_bridge
            _bridge=get_bridge()
        except Exception as e:
            app.logger.warning(f"Bridge init: {e}")
    return _bridge

def _gs(tab_name, force=False):
    try:
        b=_b()
        if b: return b.fetch_tab(tab_name, force_refresh=force)
    except: pass
    return {"rows":[],"columns":[],"source":"unavailable"}

@app.route("/")
def index(): return render_template("index.html")

@app.route("/api/summary")
def api_summary():
    scores=_csv("scores.csv"); portfolio=_jf("portfolio_state.json")
    outcomes=_csv("outcomes.csv"); manual=_ms()
    return _ok(
        n_universe=len(scores),
        n_watchlist=sum(1 for s in scores if (s.get("r1e_composite") or 0)>=7.0),
        n_ic_trigger=sum(1 for s in scores if (s.get("r1e_composite") or 0)>=8.5),
        n_outcomes=len(outcomes), n_manual=len(manual),
        portfolio_heat=portfolio.get("total_heat_pct"),
        drawdown=portfolio.get("current_drawdown"),
        drawdown_regime=portfolio.get("drawdown_regime","NORMAL"),
        as_of=datetime.today().strftime("%Y-%m-%d %H:%M"),
    )

@app.route("/api/screener")
def api_screener():
    scores=      {r.get("ticker",""):r for r in _csv("scores.csv")}
    forensics=   {r.get("ticker",""):r for r in _csv("trial_forensics.csv")}
    lit=         {r.get("ticker",""):r for r in _csv("literature_scores.csv")}
    ma=          {r.get("ticker",""):r for r in _csv("ma_precursor_scores.csv")}
    insider=     {r.get("ticker",""):r for r in _csv("insider_signals.csv")}
    sim=         {r.get("ticker",""):r for r in _csv("simulation_results.csv")}
    sentiment=   {r.get("ticker",""):r for r in _csv("sentiment_scores.csv")}
    competitive= {r.get("ticker",""):r for r in _csv("competitive_landscape.csv")}
    kol=         {r.get("ticker",""):r for r in _csv("kol_scores.csv")}
    sites=       {r.get("ticker",""):r for r in _csv("site_analytics.csv")}
    reg_lm=      {r.get("ticker",""):r for r in _csv("regulatory_language_scores.csv")}
    wl=_wl(); mn=_ms()

    gs_cat={}; gs_sq={}; gs_dil={}; gs_ma2={}; gs_opts={}
    try:
        for rows, key in [
            (gs_cat,"Catalyst Analysis"),(gs_sq,"Squeeze Scores"),
            (gs_dil,"Dilution Risk"),(gs_ma2,"M&A Probability"),(gs_opts,"Options Flow")
        ]:
            for r in _gs(key).get("rows",[]):
                t=str(r.get("Ticker",""))
                if t: rows[t]=r
    except: pass

    # Only use tickers we actually have analytical data for
    # GSheet enriches existing tickers but doesn't add new ones to universe
    all_tickers=set(scores.keys())|set(mn.keys())
    all_tickers.discard("")

    rows=[]
    for t in sorted(all_tickers):
        if not t: continue
        s=scores.get(t,{}); f=forensics.get(t,{}); l=lit.get(t,{})
        m=ma.get(t,{}); ins=insider.get(t,{}); si=sim.get(t,{})
        sent=sentiment.get(t,{}); comp=competitive.get(t,{})
        k=kol.get(t,{}); st=sites.get(t,{}); rl=reg_lm.get(t,{})
        w=wl.get(t,{}); mn2=mn.get(t,{})
        gc=gs_cat.get(t,{}); gsq=gs_sq.get(t,{})
        gsd=gs_dil.get(t,{}); gsm=gs_ma2.get(t,{}); gso=gs_opts.get(t,{})
        r1e=s.get("r1e_composite"); madj=float(mn2.get("manual_score_adjustment") or 0)
        combined=round(float(r1e or 0)+madj,2) if r1e else None
        rows.append({
            "ticker":t,"company":str(s.get("sponsor","") or mn2.get("company_name","") or ""),
            "phase":s.get("phase",""),"conditions":str(s.get("conditions","") or "")[:55],
            "catalyst_date":s.get("primary_completion_date",""),
            "days_to_catalyst":s.get("days_to_catalyst"),
            "r1e_composite":r1e,"combined_score":combined,
            "r1e_pos":s.get("r1e_pos_estimate"),"market_pos":s.get("implied_pos_no_ma"),
            "pos_gap":s.get("pos_gap"),"stock_price":s.get("stock_price"),"cash_m":s.get("cash_m"),
            "forensic_tier":f.get("composite_tier",""),"forensic_score":f.get("composite_forensic_score"),
            "n_critical_flags":f.get("n_critical_flags"),
            "sim_signal":si.get("simulation_signal",""),"sim_pos_median":si.get("pos_median"),
            "sim_uncertainty":si.get("sensitivity_label",""),
            "lit_signal":l.get("literature_signal",""),"lit_score":l.get("literature_score"),
            "ma_tier":m.get("tier",""),"ma_score":m.get("total_score"),
            "ma_probability":m.get("ma_probability"),"primary_acquirer":m.get("primary_acquirer",""),
            "insider_tier":ins.get("tier",""),
            "sentiment_signal":sent.get("sentiment_signal",""),"tone_shift":sent.get("tone_shift_signal",""),
            "competitive_tier":comp.get("competitive_tier",""),"timing_risk":comp.get("has_readout_timing_risk"),
            "kol_signal":k.get("kol_signal",""),"site_risk_tier":st.get("site_risk_tier",""),
            "approval_prob":rl.get("approval_probability"),"reg_lm_signal":rl.get("regulatory_lm_signal",""),
            "gs_catalyst_score":gc.get("Score"),"gs_catalyst_conf":gc.get("Confidence",""),
            "gs_kelly_pct":gc.get("Kelly %"),"gs_ev":gc.get("Expected Value"),
            "gs_sizing":gc.get("Sizing Recommendation",""),
            "gs_squeeze_score":gsq.get("Score"),"gs_short_float":gsq.get("Short Float %"),
            "gs_dilution_risk":gsd.get("Rating",""),"gs_runway":gsd.get("Runway (mo)"),
            "gs_options_score":gso.get("Score"),"gs_pc_ratio":gso.get("P/C Ratio"),
            "starred":w.get("starred",False),"hotlist":w.get("hotlist",False),
            "watchlist":w.get("watchlist",False),"notes":w.get("notes",""),
            "target_price":w.get("target_price"),"tracking_status":w.get("tracking_status",""),
            "manual_conviction":mn2.get("conviction",""),"manual_score_adj":madj,
        })
    rows.sort(key=lambda r:(r.get("combined_score") is None,-(r.get("combined_score") or 0)))
    return jsonify(_clean(rows))

@app.route("/api/company/<ticker>")
def api_company(ticker):
    ticker=ticker.upper()
    def gr(f,k="ticker"):
        for r in _csv(f):
            if str(r.get(k,"")).upper()==ticker: return r
        return {}
    data={
        "ticker":ticker,"scores":gr("scores.csv"),
        "forensics":gr("trial_forensics.csv"),"literature":gr("literature_scores.csv"),
        "ma":gr("ma_precursor_scores.csv"),"insider":gr("insider_signals.csv"),
        "simulation":gr("simulation_results.csv"),"sentiment":gr("sentiment_scores.csv"),
        "competitive":gr("competitive_landscape.csv"),"pdufa":gr("pdufa_calendar.csv"),
        "ip":gr("ip_overlap_scores.csv","target_ticker"),
        "reg_language":gr("regulatory_language_scores.csv"),
        "kol":gr("kol_scores.csv"),"sites":gr("site_analytics.csv"),
        "outcomes":[r for r in _csv("outcomes.csv") if str(r.get("ticker","")).upper()==ticker],
        "watchlist":_wl().get(ticker,{}),"manual":_ms().get(ticker,{}),
    }
    gsheet={}
    for tab,key in [("Catalyst Analysis","cat"),("Dilution Risk","dilution"),
                    ("Options Flow","options"),("Data Leaks","leaks"),
                    ("Trial Alerts","trial_alerts"),("Expert Network","expert"),
                    ("Supply Chain Alerts","supply"),("Competitor Impact","competitor"),
                    ("Clinical Trials","clinical")]:
        rows=[r for r in _gs(tab).get("rows",[])
              if str(r.get("Ticker","") or r.get("Your Ticker","")).upper()==ticker]
        gsheet[key]=rows
    data["gsheet"]=gsheet
    notes_data={}
    if NT_FILE.exists():
        try: notes_data=json.loads(NT_FILE.read_text()).get(ticker,{})
        except: pass
    data["notes"]=notes_data
    return jsonify(_clean(data))

@app.route("/api/portfolio")
def api_portfolio():
    return jsonify(_clean({"state":_jf("portfolio_state.json"),
                            "positions":_csv("portfolio_positions.csv"),
                            "history":_csv("portfolio_history.csv")[-90:]}))

@app.route("/api/calendar")
def api_calendar():
    events=[]
    for p in _csv("pdufa_calendar.csv"):
        if (p.get("days_to_pdufa") or 999)<540:
            events.append({"type":"PDUFA","ticker":p.get("ticker",""),
                "drug":p.get("drug_name",""),"date":p.get("pdufa_date",""),
                "days":p.get("days_to_pdufa"),"signal":p.get("regulatory_signal",""),
                "is_breakthrough":p.get("is_breakthrough")})
    for s in _csv("scores.csv"):
        d=s.get("days_to_catalyst")
        if d and int(d or 999)<540:
            events.append({"type":"PHASE3","ticker":s.get("ticker",""),
                "drug":(s.get("drug_names","") or "")[:30],"date":s.get("primary_completion_date",""),
                "days":d,"phase":s.get("phase",""),"composite":s.get("r1e_composite"),"r1e_pos":s.get("r1e_pos_estimate")})
    for r in _gs("Trial Alerts").get("rows",[])[:20]:
        events.append({"type":"TRIAL_ALERT","ticker":r.get("Ticker",""),"drug":r.get("NCT ID",""),
            "date":r.get("Date",""),"days":0,"severity":r.get("Severity",""),
            "description":(r.get("Description","") or "")[:60]})
    events.sort(key=lambda e:int(e.get("days") or 0))
    return jsonify(_clean(events))

@app.route("/api/calibration")
def api_calibration():
    outcomes=_csv("outcomes.csv"); bss=None
    if len(outcomes)>=5:
        try:
            from module7.brier_engine import compute_all_metrics
            m=compute_all_metrics(pd.DataFrame(outcomes))
            bss={"bss":m.bss_r1e,"brier_score":m.brier_r1e,"base_rate":m.base_rate,
                 "n_outcomes":len(outcomes),"is_improving":m.is_improving}
        except: pass
    return jsonify(_clean({"outcomes":outcomes,"bss":bss,"n_outcomes":len(outcomes)}))

@app.route("/api/watchlist",methods=["GET","POST"])
def api_watchlist():
    if request.method=="GET": return jsonify(_wl())
    body=request.json or {}; ticker=str(body.get("ticker","")).upper()
    if not ticker: return _err("ticker required")
    wl=_wl()
    if ticker not in wl: wl[ticker]={}
    for f in ["starred","watchlist","hotlist","notes","target_price","tracking_status","category"]:
        if f in body: wl[ticker][f]=body[f]
    wl[ticker]["updated"]=datetime.today().strftime("%Y-%m-%d %H:%M")
    _swl(wl); return _ok(ticker=ticker)

@app.route("/api/manual_score",methods=["GET","POST","DELETE"])
def api_manual_score():
    if request.method=="GET":
        ticker=request.args.get("ticker","").upper(); data=_ms()
        return jsonify(data.get(ticker,{}) if ticker else data)
    if request.method=="DELETE":
        ticker=request.args.get("ticker","").upper(); data=_ms()
        data.pop(ticker,None); _sms(data); return _ok(ticker=ticker)
    body=request.json or {}; ticker=str(body.get("ticker","")).upper()
    if not ticker: return _err("ticker required")
    data=_ms()
    if ticker not in data: data[ticker]={}
    for f in ["manual_score_adjustment","conviction","thesis_summary","risk_factors",
              "catalyst_notes","diligence_status","diligence_notes","company_name",
              "management_quality","data_quality_score","custom_pos","last_reviewed",
              "review_priority","regulatory_strategy","competitive_moat"]:
        if f in body: data[ticker][f]=body[f]
    data[ticker]["updated"]=datetime.today().strftime("%Y-%m-%d %H:%M")
    _sms(data); return _ok(ticker=ticker)

@app.route("/api/notes/<ticker>",methods=["GET","POST"])
def api_notes(ticker):
    ticker=ticker.upper()
    notes={}
    if NT_FILE.exists():
        try: notes=json.loads(NT_FILE.read_text())
        except: pass
    if request.method=="GET": return jsonify(notes.get(ticker,{"entries":[]}))
    body=request.json or {}
    if ticker not in notes: notes[ticker]={"entries":[]}
    notes[ticker]["entries"].append({"text":body.get("text",""),
        "timestamp":datetime.today().strftime("%Y-%m-%d %H:%M"),
        "type":body.get("type","note")})
    DATA_DIR.mkdir(exist_ok=True); NT_FILE.write_text(json.dumps(notes,indent=2))
    return _ok(ticker=ticker)

@app.route("/api/gsheet/status")
def api_gsheet_status():
    try:
        from dashboard.gsheet_bridge import TAB_NAMES, CACHE_DIR, CACHE_TTL_MIN
        from datetime import timedelta
        status={"connected":False,"creds_exist":(CONFIG_DIR/"credentials.json").exists(),"tabs":{}}
        for name,key in TAB_NAMES.items():
            p=CACHE_DIR/f"{key}.json"
            fresh=False
            if p.exists():
                from datetime import datetime as dt2
                age=dt2.now()-dt2.fromtimestamp(p.stat().st_mtime)
                fresh=age<timedelta(minutes=CACHE_TTL_MIN)
            status["tabs"][key]={"name":name,"cached":p.exists(),"fresh":fresh}
        return jsonify(status)
    except Exception as e: return jsonify({"connected":False,"error":str(e)})

@app.route("/api/gsheet/<tab_key>")
def api_gsheet_tab(tab_key):
    force=request.args.get("refresh","0")=="1"
    try:
        from dashboard.gsheet_bridge import TAB_NAMES
        tab_name=next((n for n,k in TAB_NAMES.items() if k==tab_key),None)
        if not tab_name: return _err(f"Unknown tab: {tab_key}",404)
        return jsonify(_clean(_gs(tab_name,force)))
    except Exception as e: return _err(str(e))

@app.route("/api/gsheet/alerts")
def api_gsheet_alerts():
    alerts=[]
    for tab in ["Trial Alerts","Data Leaks","Supply Chain Alerts","Policy Alerts"]:
        for r in _gs(tab).get("rows",[])[:20]:
            alerts.append({"source_tab":tab,
                "ticker":r.get("Ticker","") or r.get("Your Ticker",""),
                "date":r.get("Date","") or r.get("Date Found","") or r.get("Detected Date",""),
                "severity":r.get("Severity","") or r.get("Impact",""),
                "title":r.get("Title","") or r.get("Description",""),
                "details":r.get("Full Details","") or r.get("Risk Factors",""),
                "url":r.get("URL","") or r.get("Link","") or "#"})
    alerts.sort(key=lambda a:({"CRITICAL":0,"HIGH":1,"MEDIUM":2,"LOW":3}.get(str(a.get("severity","")).upper(),4)))
    return jsonify(_clean(alerts))

@app.route("/api/gsheet/intelligence")
def api_gsheet_intelligence():
    result={}
    for key,tab in [("expert_network","Expert Network"),("options_flow","Options Flow"),
                    ("fund_filings","Fund Filings"),("expert_sentiment","Expert Sentiment")]:
        result[key]=_gs(tab).get("rows",[])[:30]
    return jsonify(_clean(result))

@app.route("/api/gsheet/policy")
def api_gsheet_policy():
    ps=_gs("Policy Score"); pa=_gs("Policy Alerts")
    return jsonify(_clean({"score_row":ps.get("rows",[{}])[0] if ps.get("rows") else {},
                            "alerts":pa.get("rows",[])[:20]}))

@app.route("/api/gsheet/portfolio_signals")
def api_gsheet_portfolio_signals():
    result={}
    for key,tab in [("catalyst","Catalyst Analysis"),("squeeze","Squeeze Scores"),
                    ("dilution","Dilution Risk"),("hedges","Hedge Candidates"),
                    ("correlation_clusters","Correlation Clusters"),
                    ("correlation_matrix","Correlation Matrix")]:
        result[key]=_gs(tab).get("rows",[])
    return jsonify(_clean(result))

@app.route("/api/gsheet/refresh",methods=["POST"])
def api_gsheet_refresh():
    try:
        b=_b()
        if b:
            b.invalidate_cache()
            if not (CONFIG_DIR/"credentials.json").exists():
                b.generate_demo_data()
        return _ok(message="Refreshed")
    except Exception as e: return _err(str(e))

@app.route("/api/run/<int:module>",methods=["POST"])
def api_run_module(module):
    import subprocess
    scanner=Path(__file__).parent.parent/"run_scanner.py"
    body=request.json or {}
    args=["python3.11",str(scanner),"--module",str(module)]
    if body.get("ticker"): args+=["--ticker",body["ticker"]]
    try:
        subprocess.Popen(args,cwd=str(Path(__file__).parent.parent))
        return _ok(message=f"Module {module} started")
    except Exception as e: return _err(str(e))

@app.route("/api/outcome",methods=["POST"])
def api_log_outcome():
    body=request.json or {}
    for f in ["ticker","outcome_type","outcome_date"]:
        if f not in body: return _err(f"{f} required")
    try:
        from module7.outcome_logger import log_outcome_from_dict
        log_outcome_from_dict(body); return _ok()
    except Exception as e: return _err(str(e))

@app.route("/api/universe/add",methods=["POST"])
def api_universe_add():
    body=request.json or {}; ticker=str(body.get("ticker","")).upper().strip()
    if not ticker: return _err("ticker required")
    mn=_ms()
    if ticker not in mn: mn[ticker]={}
    mn[ticker].update({"company_name":body.get("company_name",""),
        "added_date":datetime.today().strftime("%Y-%m-%d"),"added_manually":True,
        "diligence_status":"NOT_STARTED"})
    _sms(mn)
    wl=_wl()
    if ticker not in wl: wl[ticker]={"watchlist":True,"added":datetime.today().strftime("%Y-%m-%d")}
    _swl(wl)
    return _ok(ticker=ticker,message=f"{ticker} added")


# ═══ SCORE HISTORY ════════════════════════════════════════
@app.route("/api/score_history")
def api_score_history():
    """Return score history for all or one ticker."""
    ticker = request.args.get("ticker","").upper()
    p = DATA_DIR / "score_history.json"
    if not p.exists():
        return jsonify({})
    hist = json.loads(p.read_text())
    if ticker:
        return jsonify(hist.get(ticker, []))
    # Return last entry + delta for screener view
    result = {}
    for t, entries in hist.items():
        if len(entries) >= 2:
            latest = entries[-1]
            prev   = entries[-2]
            result[t] = {
                "current": latest.get("r1e_composite"),
                "prev":    prev.get("r1e_composite"),
                "delta":   round((latest.get("r1e_composite",0) - prev.get("r1e_composite",0)), 2),
                "entries": entries[-30:],
            }
        elif entries:
            result[t] = {"current": entries[-1].get("r1e_composite"), "delta": None, "entries": entries}
    return jsonify(_clean(result))


# ═══ FAERS (FDA adverse event) ════════════════════════════
@app.route("/api/faers/<ticker>")
def api_faers(ticker):
    """Query openFDA FAERS for adverse event signals."""
    ticker = ticker.upper()
    scores = {r.get("ticker",""): r for r in _csv("scores.csv")}
    row = scores.get(ticker, {})
    drug_name = str(row.get("drug_names","") or "").split(";")[0].strip()
    if not drug_name:
        return jsonify({"error": "No drug name found", "ticker": ticker})
    
    import urllib.request, urllib.parse
    try:
        q = urllib.parse.quote(drug_name[:30])
        url = f"https://api.fda.gov/drug/event.json?search=patient.drug.medicinalproduct:{q}&count=patient.reaction.reactionmeddrapt.exact&limit=10"
        req = urllib.request.Request(url, headers={"User-Agent": "R1E Research"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read())
        results = data.get("results", [])
        top_aes = [{"reaction": r.get("term",""), "count": r.get("count",0)} for r in results[:10]]
        return jsonify({"ticker": ticker, "drug": drug_name, "top_adverse_events": top_aes, "total_reports": sum(r.get("count",0) for r in results)})
    except Exception as e:
        return jsonify({"error": str(e), "ticker": ticker, "drug": drug_name})


# ═══ COMPETITOR READOUTS ══════════════════════════════════
@app.route("/api/competitor_readouts")
def api_competitor_readouts():
    """All competitor readout risks from M19 + GSheet competitor impact tab."""
    comp_data = _csv("competitive_landscape.csv")
    scores    = {r.get("ticker",""): r for r in _csv("scores.csv")}
    
    risks = []
    for c in comp_data:
        t = c.get("ticker","")
        if c.get("has_readout_timing_risk"):
            s = scores.get(t, {})
            risks.append({
                "our_ticker":        t,
                "days_to_our_cat":   s.get("days_to_catalyst"),
                "our_composite":     s.get("r1e_composite"),
                "competitor_drug":   c.get("critical_competitor_drug",""),
                "competitor_days_ahead": c.get("critical_competitor_days"),
                "competitive_tier":  c.get("competitive_tier",""),
                "indication":        s.get("conditions",""),
            })
    
    # Enrich with GSheet competitor impact
    try:
        b = bridge()
        ci_data = b.fetch_tab("Competitor Impact")
        for r in ci_data.get("rows", []):
            risks.append({
                "our_ticker":   r.get("Your Ticker",""),
                "competitor":   r.get("Competitor",""),
                "news":         r.get("News",""),
                "sentiment":    r.get("Sentiment",""),
                "impact_score": r.get("Impact Score"),
                "expected":     r.get("Expected Impact",""),
                "source":       "gsheet",
            })
    except Exception:
        pass
    
    risks.sort(key=lambda r: (r.get("days_to_our_cat") or 999))
    return jsonify(_clean(risks))


# ═══ NOTES GLOBAL SEARCH ══════════════════════════════════
@app.route("/api/notes/search")
def api_notes_search():
    q = request.args.get("q","").lower().strip()
    notes_path = DATA_DIR / "company_notes.json"
    if not notes_path.exists() or not q:
        return jsonify([])
    try:
        all_notes = json.loads(notes_path.read_text())
    except Exception:
        return jsonify([])
    
    results = []
    for ticker, data in all_notes.items():
        for entry in data.get("entries", []):
            if q in (entry.get("text","") or "").lower():
                results.append({
                    "ticker":    ticker,
                    "text":      entry.get("text","")[:200],
                    "type":      entry.get("type","note"),
                    "timestamp": entry.get("timestamp",""),
                })
    results.sort(key=lambda x: x.get("timestamp",""), reverse=True)
    return jsonify(results[:50])


# ═══ SIDE-BY-SIDE COMPARISON ══════════════════════════════
@app.route("/api/compare")
def api_compare():
    """Return full data for 2 tickers for side-by-side view."""
    tickers = request.args.get("tickers","").upper().split(",")[:2]
    result = {}
    for t in tickers:
        if not t: continue
        def gr(f, k="ticker"):
            for r in _csv(f):
                if str(r.get(k,"")).upper() == t: return r
            return {}
        result[t] = {
            "scores":     gr("scores.csv"),
            "forensics":  gr("trial_forensics.csv"),
            "simulation": gr("simulation_results.csv"),
            "ma":         gr("ma_precursor_scores.csv"),
            "literature": gr("literature_scores.csv"),
            "kol":        gr("kol_scores.csv"),
            "sites":      gr("site_analytics.csv"),
            "reg_language": gr("regulatory_language_scores.csv"),
            "manual":     _ms().get(t, {}),
        }
    return jsonify(_clean(result))


# ═══ SYSTEM HEALTH CHECK ══════════════════════════════════════
@app.route("/api/health")
def api_health():
    """System health — module last run times, data freshness, IBKR status."""
    import os, time
    from datetime import datetime, timedelta
    
    modules = {
        1:  ("scores.csv",           "Universe builder"),
        3:  ("scores.csv",           "Composite scorer"),
        9:  ("ma_precursor_scores.csv", "M&A radar"),
        10: ("insider_signals.csv",  "Insider forensics"),
        11: ("trial_forensics.csv",  "Trial forensics"),
        13: ("literature_scores.csv","Literature"),
        14: ("pdufa_calendar.csv",   "Regulatory calendar"),
        15: ("ip_overlap_scores.csv","Patent IP"),
        17: ("simulation_results.csv","Trial simulator"),
        18: ("sentiment_scores.csv", "Sentiment engine"),
        19: ("competitive_landscape.csv","Competitive mapper"),
        20: ("regulatory_language_scores.csv","Reg language"),
        21: ("kol_scores.csv",       "KOL intelligence"),
        22: ("site_analytics.csv",   "Site analytics"),
    }
    
    status = {}
    now = datetime.now()
    for num, (csv_file, name) in modules.items():
        p = DATA_DIR / csv_file
        if p.exists():
            mtime = datetime.fromtimestamp(p.stat().st_mtime)
            age_h = (now - mtime).total_seconds() / 3600
            rows = sum(1 for _ in open(p)) - 1 if p.exists() else 0
            status[num] = {
                "name":       name,
                "file":       csv_file,
                "last_run":   mtime.strftime("%Y-%m-%d %H:%M"),
                "age_hours":  round(age_h, 1),
                "rows":       rows,
                "fresh":      age_h < 25,
                "stale":      age_h > 48,
            }
        else:
            status[num] = {"name": name, "file": csv_file, "last_run": None, "rows": 0, "fresh": False, "stale": True}
    
    # GSheet cache freshness
    try:
        from dashboard.gsheet_bridge import CACHE_DIR, TAB_NAMES, CACHE_TTL_MIN
        from datetime import timedelta
        gs_status = {}
        for tab_name, tab_key in TAB_NAMES.items():
            p2 = CACHE_DIR / f"{tab_key}.json"
            if p2.exists():
                age_m = (now - datetime.fromtimestamp(p2.stat().st_mtime)).total_seconds() / 60
                gs_status[tab_key] = {"name": tab_name, "age_min": round(age_m, 0), "fresh": age_m < CACHE_TTL_MIN}
            else:
                gs_status[tab_key] = {"name": tab_name, "age_min": None, "fresh": False}
    except Exception:
        gs_status = {}
    
    # IBKR test (quick, non-blocking)
    ibkr_ok = False
    try:
        import socket
        s = socket.socket()
        s.settimeout(2)
        ibkr_ok = s.connect_ex(("127.0.0.1", 7496)) == 0
        s.close()
    except Exception:
        pass
    
    return jsonify({
        "modules": status,
        "gsheet":  gs_status,
        "ibkr_port_open": ibkr_ok,
        "data_dir": str(DATA_DIR),
        "as_of": now.strftime("%Y-%m-%d %H:%M:%S"),
    })


# ═══ BACKUP / RESTORE ═════════════════════════════════════════
@app.route("/api/backup")
def api_backup():
    """Export all user data as one JSON blob."""
    backup = {
        "watchlist":     _wl(),
        "manual_scores": _ms(),
        "notes":         json.loads((DATA_DIR/"company_notes.json").read_text()) if (DATA_DIR/"company_notes.json").exists() else {},
        "private":       [],  # stored in localStorage, not server
        "score_history": json.loads((DATA_DIR/"score_history.json").read_text()) if (DATA_DIR/"score_history.json").exists() else {},
        "outcomes":      _csv("outcomes.csv"),
        "exported_at":   datetime.today().isoformat(),
        "version":       "r1e_v8",
    }
    from flask import Response
    return Response(json.dumps(backup, indent=2, default=str),
                    mimetype="application/json",
                    headers={"Content-Disposition": f'attachment; filename="r1e_backup_{datetime.today().strftime("%Y%m%d")}.json"'})


@app.route("/api/restore", methods=["POST"])
def api_restore():
    """Restore from backup JSON."""
    data = request.json or {}
    if data.get("version","") != "r1e_v8":
        return _err("Invalid backup file or wrong version")
    try:
        if "watchlist" in data:
            _swl(data["watchlist"])
        if "manual_scores" in data:
            _sms(data["manual_scores"])
        if "notes" in data:
            (DATA_DIR/"company_notes.json").write_text(json.dumps(data["notes"], indent=2))
        return _ok(message="Restore complete")
    except Exception as e:
        return _err(str(e))


# ═══ EMAIL CONFIG ═════════════════════════════════════════════
EMAIL_CONFIG_FILE = CONFIG_DIR / "email_config.json"

@app.route("/api/email_config", methods=["GET","POST"])
def api_email_config():
    CONFIG_DIR.mkdir(exist_ok=True)
    if request.method == "GET":
        if EMAIL_CONFIG_FILE.exists():
            return jsonify(json.loads(EMAIL_CONFIG_FILE.read_text()))
        return jsonify({"recipients":[], "smtp_host":"smtp.gmail.com", "smtp_port":587, "enabled":False})
    data = request.json or {}
    EMAIL_CONFIG_FILE.write_text(json.dumps(data, indent=2))
    # Also update module4 config if it exists
    try:
        cfg_path = Path("module4/config.py")
        if cfg_path.exists() and data.get("recipients"):
            txt = cfg_path.read_text()
            # Simple replacement
            import re
            txt = re.sub(r"digest_recipients\s*=\s*\[.*?\]",
                         f"digest_recipients = {data['recipients']}", txt, flags=re.DOTALL)
            cfg_path.write_text(txt)
    except Exception:
        pass
    return _ok(message="Email config saved")


# ═══ IC MEMO HTML PREVIEW ═════════════════════════════════════
@app.route("/api/ic_memo/<ticker>")
def api_ic_memo(ticker):
    """Return the last generated IC memo HTML for a ticker."""
    ticker = ticker.upper()
    memo_dir = DATA_DIR / "ic_memos"
    if not memo_dir.exists():
        return _err("No IC memos generated yet. Click IC Memo button in company detail.")
    
    # Find most recent memo for this ticker
    memos = sorted(memo_dir.glob(f"{ticker}_*_IC.html"), reverse=True)
    if not memos:
        return _err(f"No IC memo found for {ticker}")
    
    from flask import send_file
    return send_file(str(memos[0]), mimetype="text/html")


# ═══ KOL DETAIL ═══════════════════════════════════════════════
@app.route("/api/kol_detail/<ticker>")
def api_kol_detail(ticker):
    """Return detailed KOL list for a ticker from kol_scores."""
    ticker = ticker.upper()
    p = DATA_DIR / "kol_scores.csv"
    if not p.exists():
        return jsonify({"kols": [], "landscape": {}})
    
    import csv as csv_mod
    landscape = {}
    kols = []
    with open(p) as f:
        reader = csv_mod.DictReader(f)
        for row in reader:
            if str(row.get("ticker","")).upper() == ticker:
                landscape = row
                # Parse embedded kols if stored
                break
    
    # Try to load from kol_cache if exists
    kol_cache = DATA_DIR / f"kol_cache_{ticker.lower()}.json"
    if kol_cache.exists():
        try:
            kols = json.loads(kol_cache.read_text())
        except Exception:
            pass
    
    return jsonify(_clean({"landscape": landscape, "kols": kols}))


# ═══ SITE GEO SUMMARY ═════════════════════════════════════════
@app.route("/api/site_geo/<ticker>")
def api_site_geo(ticker):
    """Return country breakdown for a ticker's trial sites."""
    ticker = ticker.upper()
    site_cache = DATA_DIR / f"site_cache_{ticker.lower()}.json"
    if site_cache.exists():
        try:
            return jsonify(json.loads(site_cache.read_text()))
        except Exception:
            pass
    
    # Fall back to site_analytics summary
    for row in _csv("site_analytics.csv"):
        if str(row.get("ticker","")).upper() == ticker:
            return jsonify(_clean(row))
    return jsonify({})


# ═══ CRON SETUP ═══════════════════════════════════════════════
@app.route("/api/cron_script")
def api_cron_script():
    """Generate and return a cron setup script for the daily pipeline."""
    import os
    python = "python3.11"
    scanner = str(Path(__file__).parent.parent / "run_scanner.py")
    logdir  = str(Path(__file__).parent.parent / "logs")
    
    script = f"""#!/bin/bash
# R¹E Daily Pipeline — generated by dashboard
# Add to crontab with: crontab -e
# Then paste:
# 0 1 * * * /path/to/r1e_scanner/cron_daily.sh >> /path/to/r1e_scanner/logs/cron.log 2>&1

mkdir -p {logdir}
cd {Path(__file__).parent.parent}

echo "=== R¹E Daily Pipeline $(date) ==="
{python} {scanner} --module 1    # Universe builder (~15 min)
{python} {scanner} --module 3    # Composite scorer (~2 min)
{python} {scanner} --module 9    # M&A radar (~10 min)
{python} {scanner} --module 10   # Insider forensics (~8 min)
{python} {scanner} --module 11   # Trial forensics (~15 min)
{python} {scanner} --module 13   # Literature (~20 min)
{python} {scanner} --module 14   # Regulatory calendar (~5 min)
{python} {scanner} --module 15   # Patent IP (~15 min)
{python} {scanner} --module 17   # Trial simulator (~5 min)
{python} {scanner} --module 18   # Sentiment engine (~20 min)
{python} {scanner} --module 19   # Competitive mapper (~15 min)
{python} {scanner} --module 20   # Regulatory language (~10 min)
{python} {scanner} --module 21   # KOL intelligence (~20 min)
{python} {scanner} --module 22   # Site analytics (~15 min)
{python} {scanner} --module 4 --once  # Send morning digest

echo "=== Pipeline complete $(date) ==="
"""
    from flask import Response
    return Response(script, mimetype="text/plain",
                    headers={"Content-Disposition": "attachment; filename=cron_daily.sh"})


# ═══ THESIS EXPORT ════════════════════════════════════════════
@app.route("/api/thesis_export")
def api_thesis_export():
    """Export all theses + notes as a clean Markdown document."""
    manual = _ms()
    wl = _wl()
    notes_data = {}
    notes_path = DATA_DIR / "company_notes.json"
    if notes_path.exists():
        try: notes_data = json.loads(notes_path.read_text())
        except: pass
    
    lines = ["# R¹E Investment Theses & Diligence Notes", f"Generated: {datetime.today().strftime('%Y-%m-%d %H:%M')}", ""]
    
    # Sort by conviction
    order = {"VERY_HIGH":0,"HIGH":1,"MEDIUM":2,"LOW":3,"NONE":4,"":5}
    tickers = sorted(manual.keys(), key=lambda t: order.get(manual[t].get("conviction",""),5))
    
    for t in tickers:
        m = manual[t]
        w = wl.get(t, {})
        n = notes_data.get(t, {})
        if not any([m.get("thesis_summary"), m.get("conviction"), n.get("entries")]):
            continue
        
        lines += [f"## {t}", ""]
        if m.get("conviction"):      lines += [f"**Conviction:** {m['conviction']}"]
        if m.get("diligence_status"):lines += [f"**Diligence:** {m['diligence_status']}"]
        if w.get("target_price"):    lines += [f"**Target price:** ${w['target_price']}"]
        if m.get("thesis_summary"):  lines += ["", "**Thesis:**", m["thesis_summary"]]
        if m.get("risk_factors"):    lines += ["", "**Risk factors:**", m["risk_factors"]]
        
        entries = n.get("entries", [])
        if entries:
            lines += ["", "**Diligence log:**"]
            for e in entries[-5:]:
                lines += [f"- [{e.get('type','note')} · {e.get('timestamp','')}] {e.get('text','')}"]
        lines += ["", "---", ""]
    
    from flask import Response
    md = "\n".join(lines)
    return Response(md, mimetype="text/markdown",
                    headers={"Content-Disposition": f'attachment; filename="r1e_theses_{datetime.today().strftime("%Y%m%d")}.md"'})

@app.route("/api/universe_stats")
def api_universe_stats():
    scores = _csv("scores.csv")
    if not scores:
        return jsonify({})
    import statistics
    composites = [float(r.get("r1e_composite") or 0) for r in scores if r.get("r1e_composite")]
    pos_vals   = [float(r.get("r1e_pos_estimate") or 0) for r in scores if r.get("r1e_pos_estimate")]
    days_vals  = [int(r.get("days_to_catalyst") or 999) for r in scores if r.get("days_to_catalyst")]
    return jsonify(_clean({
        "n_total":        len(scores),
        "n_above_7":      sum(1 for v in composites if v >= 7.0),
        "n_above_85":     sum(1 for v in composites if v >= 8.5),
        "n_pos_60":       sum(1 for v in pos_vals if v >= 0.6),
        "n_within_90d":   sum(1 for d in days_vals if d <= 90),
        "n_within_30d":   sum(1 for d in days_vals if d <= 30),
        "avg_composite":  round(statistics.mean(composites), 2) if composites else None,
        "avg_pos":        round(statistics.mean(pos_vals), 3) if pos_vals else None,
        "median_days":    int(statistics.median(days_vals)) if days_vals else None,
        "top_ticker":     max(scores, key=lambda r: float(r.get("r1e_composite") or 0)).get("ticker","") if scores else "",
    }))


# ═══ POSITION ADD / EDIT ══════════════════════════════════════
@app.route("/api/position", methods=["POST","DELETE"])
def api_position():
    body = request.json or {}
    pos_file = DATA_DIR / "portfolio_positions.csv"
    import pandas as _pd

    if request.method == "DELETE":
        ticker = str(body.get("ticker","")).upper()
        if pos_file.exists():
            df = pd.read_csv(pos_file)
            df = df[df["ticker"] != ticker]
            df.to_csv(pos_file, index=False)
        return _ok(ticker=ticker)

    ticker = str(body.get("ticker","")).upper()
    if not ticker:
        return _err("ticker required")

    new_row = {
        "ticker":           ticker,
        "strategy":         body.get("strategy","MANUAL"),
        "position_type":    body.get("position_type","equity"),
        "entry_date":       body.get("entry_date", datetime.today().strftime("%Y-%m-%d")),
        "entry_price":      body.get("entry_price"),
        "size_pct":         body.get("size_pct"),
        "dollar_size":      body.get("dollar_size"),
        "current_price":    body.get("entry_price"),
        "current_pnl_pct":  0.0,
        "current_pnl_usd":  0.0,
        "catalyst_date":    body.get("catalyst_date",""),
        "ta":               body.get("ta",""),
        "phase":            body.get("phase",""),
        "stop_loss_pct":    body.get("stop_loss_pct", -0.25),
        "take_profit_pct":  body.get("take_profit_pct", 0.50),
        "status":           "OPEN",
        "notes":            body.get("notes",""),
    }

    if pos_file.exists():
        df = pd.read_csv(pos_file)
        # Remove existing open position for same ticker if any
        df = df[~((df["ticker"]==ticker) & (df["status"]=="OPEN"))]
    else:
        df = pd.DataFrame()

    DATA_DIR.mkdir(exist_ok=True)
    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
    df.to_csv(pos_file, index=False)
    return _ok(ticker=ticker, message=f"Position added for {ticker}")


# ═══ ALERT RULES ══════════════════════════════════════════════
ALERT_RULES_FILE = DATA_DIR / "alert_rules.json"

@app.route("/api/alert_rules", methods=["GET","POST","DELETE"])
def api_alert_rules():
    if request.method == "GET":
        if ALERT_RULES_FILE.exists():
            return jsonify(json.loads(ALERT_RULES_FILE.read_text()))
        return jsonify({})

    body = request.json or {}

    if request.method == "DELETE":
        ticker = str(body.get("ticker","")).upper()
        rules = json.loads(ALERT_RULES_FILE.read_text()) if ALERT_RULES_FILE.exists() else {}
        rules.pop(ticker, None)
        ALERT_RULES_FILE.write_text(json.dumps(rules, indent=2))
        return _ok(ticker=ticker)

    ticker = str(body.get("ticker","")).upper()
    if not ticker:
        return _err("ticker required")
    rules = json.loads(ALERT_RULES_FILE.read_text()) if ALERT_RULES_FILE.exists() else {}
    rules[ticker] = {
        "score_above":      body.get("score_above"),
        "pos_above":        body.get("pos_above"),
        "days_below":       body.get("days_below"),
        "dilution_alert":   body.get("dilution_alert", False),
        "ma_alert":         body.get("ma_alert", False),
        "updated":          datetime.today().strftime("%Y-%m-%d %H:%M"),
    }
    ALERT_RULES_FILE.write_text(json.dumps(rules, indent=2))
    return _ok(ticker=ticker)


# ═══ SAVED FILTERS ════════════════════════════════════════════
SAVED_FILTERS_FILE = CONFIG_DIR / "saved_filters.json"

@app.route("/api/saved_filters", methods=["GET","POST","DELETE"])
def api_saved_filters():
    CONFIG_DIR.mkdir(exist_ok=True)
    if request.method == "GET":
        if SAVED_FILTERS_FILE.exists():
            return jsonify(json.loads(SAVED_FILTERS_FILE.read_text()))
        return jsonify({})

    body = request.json or {}

    if request.method == "DELETE":
        name = body.get("name","")
        sf = json.loads(SAVED_FILTERS_FILE.read_text()) if SAVED_FILTERS_FILE.exists() else {}
        sf.pop(name, None)
        SAVED_FILTERS_FILE.write_text(json.dumps(sf, indent=2))
        return _ok(name=name)

    name = body.get("name","")
    if not name:
        return _err("name required")
    sf = json.loads(SAVED_FILTERS_FILE.read_text()) if SAVED_FILTERS_FILE.exists() else {}
    sf[name] = {
        "fq":  body.get("fq",""),
        "fph": body.get("fph",""),
        "fsi": body.get("fsi",""),
        "fls": body.get("fls",""),
        "sort_k": body.get("sort_k","combined_score"),
        "saved": datetime.today().strftime("%Y-%m-%d %H:%M"),
    }
    SAVED_FILTERS_FILE.write_text(json.dumps(sf, indent=2))
    return _ok(name=name)


# ═══ SEC 8-K FEED ═════════════════════════════════════════════
@app.route("/api/news/<ticker>")
def api_news(ticker):
    """Fetch recent SEC 8-K filings for a ticker via EDGAR full-text search."""
    ticker = ticker.upper()
    import urllib.request, urllib.parse
    try:
        # EDGAR company search first
        url = f"https://efts.sec.gov/LATEST/search-index?q=%22{urllib.parse.quote(ticker)}%22&dateRange=custom&startdt={datetime.today().strftime('%Y-%m-%d')[:7]}-01&forms=8-K&hits.hits.total.value=true&hits.hits._source.period_of_report=true"
        req = urllib.request.Request(url, headers={"User-Agent": "R1E Research research@r1e.io"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read())
        hits = data.get("hits",{}).get("hits",[])
        filings = []
        for h in hits[:10]:
            s = h.get("_source",{})
            filings.append({
                "ticker":      ticker,
                "form_type":   s.get("form_type","8-K"),
                "filed_at":    s.get("file_date",""),
                "company":     s.get("display_names",""),
                "description": s.get("period_of_report",""),
                "url":         f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={s.get('entity_id','')}&type=8-K&dateb=&owner=include&count=10",
            })
        return jsonify({"ticker": ticker, "filings": filings, "count": len(filings)})
    except Exception as e:
        return jsonify({"ticker": ticker, "filings": [], "error": str(e)})


# ═══ CLINICALTRIALS HISTORY ═══════════════════════════════════
@app.route("/api/ct_history/<nct_id>")
def api_ct_history(nct_id):
    """Fetch CT.gov study history (protocol versions) for an NCT ID."""
    import urllib.request
    try:
        url = f"https://clinicaltrials.gov/api/v2/studies/{nct_id}?fields=NCTId,BriefTitle,OverallStatus,StatusVerifiedDate,LastUpdateSubmitDate,ProtocolSection"
        req = urllib.request.Request(url, headers={"User-Agent": "R1E Research"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
        proto = data.get("protocolSection",{})
        status_mod = proto.get("statusModule",{})
        return jsonify(_clean({
            "nct_id":        nct_id,
            "title":         proto.get("identificationModule",{}).get("briefTitle",""),
            "status":        status_mod.get("overallStatus",""),
            "last_update":   status_mod.get("lastUpdateSubmitDate",""),
            "status_verified": status_mod.get("statusVerifiedDate",""),
            "start_date":    status_mod.get("startDateStruct",{}).get("date",""),
            "primary_completion": status_mod.get("primaryCompletionDateStruct",{}).get("date",""),
            "why_stopped":   status_mod.get("whyStopped",""),
        }))
    except Exception as e:
        return jsonify({"error": str(e), "nct_id": nct_id})

# ═══ UNIVERSE STATS ═══════════════════════════════════════════
@app.route("/api/straddles", methods=["GET","POST","DELETE"])
def api_straddles():
    STRADDLES_FILE = DATA_DIR / "straddles.json"
    if request.method=="GET":
        return jsonify(json.loads(STRADDLES_FILE.read_text()) if STRADDLES_FILE.exists() else [])
    body=request.json or {}
    if request.method=="DELETE":
        sid=body.get("id")
        straddles=json.loads(STRADDLES_FILE.read_text()) if STRADDLES_FILE.exists() else []
        straddles=[s for s in straddles if s.get("id")!=sid]
        STRADDLES_FILE.write_text(json.dumps(straddles,indent=2));return _ok()
    straddles=json.loads(STRADDLES_FILE.read_text()) if STRADDLES_FILE.exists() else []
    import random as _r
    straddles.append({
        "id":str(_r.randint(100000,999999)),
        "ticker":str(body.get("ticker","")).upper(),
        "entered":body.get("entered",datetime.today().strftime("%Y-%m-%d")),
        "catalyst_date":body.get("catalyst_date",""),
        "n_contracts":body.get("n_contracts"),
        "call_strike":body.get("call_strike"),
        "put_strike":body.get("put_strike"),
        "call_premium":body.get("call_premium"),
        "put_premium":body.get("put_premium"),
        "total_cost":body.get("total_cost"),
        "expiry":body.get("expiry",""),
        "status":"OPEN",
        "notes":body.get("notes",""),
    })
    STRADDLES_FILE.write_text(json.dumps(straddles,indent=2));return _ok()

# ═══ FULL UNIVERSE (scored + unscored) ════════════════════════
@app.route("/api/universe/all")
def api_universe_all():
    """Return every ticker — scored + manual + NASDAQ biopharma CSV."""
    scored = {r.get("ticker",""): r for r in _csv("scores.csv")}
    manual = _ms()
    wl     = _wl()

    # Load NASDAQ biopharma CSV if present
    biopharma_names = {}
    import os
    for fname in ["NASDAQ - Biopharma.csv","nasdaq_biopharma.csv","biopharma.csv"]:
        fpath = DATA_DIR.parent / fname
        if not fpath.exists():
            fpath = Path(os.path.expanduser("~/Downloads")) / fname
        if fpath.exists():
            try:
                import csv as _csv2
                with open(fpath,encoding='utf-8-sig') as f:
                    reader = _csv2.DictReader(f)
                    for row in reader:
                        # Try common column names for ticker
                        t = (row.get("Symbol") or row.get("Ticker") or 
                             row.get("symbol") or row.get("ticker") or "").strip().upper()
                        name = (row.get("Name") or row.get("Company") or 
                                row.get("name") or row.get("company") or "").strip()
                        if t:
                            biopharma_names[t] = name
            except Exception as e:
                pass
            break

    all_tickers = set(scored.keys()) | set(manual.keys()) | set(wl.keys()) | set(biopharma_names.keys())
    all_tickers.discard("")
    
    rows = []
    for t in sorted(all_tickers):
        s  = scored.get(t, {})
        mn = manual.get(t, {})
        w  = wl.get(t, {})
        rows.append({
            "ticker":         t,
            "company":        s.get("sponsor","") or mn.get("company_name","") or biopharma_names.get(t,""),
            "phase":          s.get("phase",""),
            "conditions":     (s.get("conditions","") or "")[:60],
            "r1e_composite":  s.get("r1e_composite"),
            "days_to_catalyst": s.get("days_to_catalyst"),
            "scored":         t in scored,
            "manual":         bool(mn.get("added_manually")),
            "starred":        w.get("starred",False),
            "watchlist":      w.get("watchlist",False),
            "hotlist":        w.get("hotlist",False),
            "added_date":     mn.get("added_date",""),
        })
    
    # Sort: scored first, then by composite
    rows.sort(key=lambda r: (
        not r["scored"],
        -(r.get("r1e_composite") or 0)
    ))
    return jsonify(_clean(rows))

if __name__=="__main__":
    print("\nR¹E Platform v2 — http://localhost:5000\n")
    try:
        from dashboard.gsheet_bridge import get_bridge
        get_bridge()
    except Exception as e: print(f"GSheet: {e}")
    app.run(host="0.0.0.0",port=5002,debug=False,threaded=True)

# ═══════════════════════════════════════════════════════════════
# TERMINAL WEBSOCKET  — live terminal in the browser
# ═══════════════════════════════════════════════════════════════
from flask_sock import Sock
import subprocess, threading, os, pty, select, signal, termios, struct, fcntl

sock = Sock(app)

@sock.route("/ws/terminal")
def ws_terminal(ws):
    """
    Full PTY-backed terminal over WebSocket.
    The browser sends keystrokes; we relay to a bash shell.
    The shell output streams back to the browser in real time.
    Uses xterm.js on the frontend for rendering.
    """
    # Create a pseudo-terminal
    pid, fd = pty.fork()

    if pid == 0:
        # Child process — become a bash shell in the scanner directory
        os.chdir(str(Path(__file__).parent.parent))
        os.execvpe("bash", ["bash", "--login"], {
            **os.environ,
            "TERM":         "xterm-256color",
            "PYTHONPATH":   str(Path(__file__).parent.parent),
            "PS1":          "\\[\\033[1;32m\\]r1e\\[\\033[0m\\]:\\[\\033[1;34m\\]\\w\\[\\033[0m\\]$ ",
            "HOME":         os.environ.get("HOME", "/root"),
        })
    else:
        # Parent — relay between WebSocket and PTY
        def read_from_pty():
            try:
                while True:
                    r, _, _ = select.select([fd], [], [], 0.04)
                    if r:
                        try:
                            data = os.read(fd, 4096)
                            if data:
                                ws.send(data.decode("utf-8", errors="replace"))
                        except OSError:
                            break
            except Exception:
                pass

        reader = threading.Thread(target=read_from_pty, daemon=True)
        reader.start()

        try:
            while True:
                msg = ws.receive(timeout=60)
                if msg is None:
                    break
                # Handle resize message: {"type":"resize","cols":80,"rows":24}
                if isinstance(msg, str) and msg.startswith('{"type":"resize"'):
                    try:
                        import json as _j
                        d = _j.loads(msg)
                        cols, rows = int(d.get("cols",80)), int(d.get("rows",24))
                        fcntl.ioctl(fd, termios.TIOCSWINSZ,
                                    struct.pack("HHHH", rows, cols, 0, 0))
                    except Exception:
                        pass
                else:
                    try:
                        os.write(fd, msg.encode() if isinstance(msg, str) else msg)
                    except OSError:
                        break
        except Exception:
            pass
        finally:
            try:
                os.kill(pid, signal.SIGTERM)
                os.waitpid(pid, os.WNOHANG)
                os.close(fd)
            except Exception:
                pass


# ═══ QUICK RUN ENDPOINT — trigger module + stream status ══════
@app.route("/api/quick_run/<int:module>", methods=["POST"])
def api_quick_run(module):
    """Trigger a module run and return immediately — status via /api/health."""
    body = request.json or {}
    scanner = Path(__file__).parent.parent / "run_scanner.py"
    args = ["python3.11", str(scanner), "--module", str(module)]
    if body.get("ticker"):
        args += ["--ticker", body["ticker"]]
    try:
        proc = subprocess.Popen(
            args,
            cwd=str(Path(__file__).parent.parent),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        return _ok(message=f"M{module} started (PID {proc.pid})", pid=proc.pid)
    except Exception as e:
        return _err(str(e))


# ═══ PIPELINE STATUS ══════════════════════════════════════════
_pipeline_proc = None

@app.route("/api/pipeline/start", methods=["POST"])
def api_pipeline_start():
    """Start the full daily pipeline in background."""
    global _pipeline_proc
    if _pipeline_proc and _pipeline_proc.poll() is None:
        return _ok(message="Pipeline already running", pid=_pipeline_proc.pid)
    scanner = Path(__file__).parent.parent / "run_scanner.py"
    script = f"""
cd {Path(__file__).parent.parent}
for m in 1 3 9 10 11 13 14 15 17 18 19 20 21 22; do
    echo "=== Module $m ===" && python3.11 {scanner} --module $m
done
echo "=== Pipeline complete ==="
"""
    _pipeline_proc = subprocess.Popen(
        ["bash", "-c", script],
        cwd=str(Path(__file__).parent.parent),
    )
    return _ok(message="Full pipeline started", pid=_pipeline_proc.pid)


@app.route("/api/pipeline/status")
def api_pipeline_status():
    global _pipeline_proc
    if _pipeline_proc is None:
        return jsonify({"running": False, "pid": None})
    running = _pipeline_proc.poll() is None
    return jsonify({"running": running, "pid": _pipeline_proc.pid,
                    "returncode": _pipeline_proc.returncode})

