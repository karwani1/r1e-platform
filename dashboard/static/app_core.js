// R¹E Platform — Core: state, nav, utilities, refresh
const S={
  view:'home',all:[],rows:[],sort:{k:'combined_score',d:-1},
  fq:'',fph:'',fsi:'',fls:'',sel:null,co:{},gv:'catalyst'
};
const $=id=>document.getElementById(id);
const nn=v=>v===null||v===undefined||(typeof v==='number'&&isNaN(v));
const pct=(v,d=0)=>nn(v)?'—':(v*100).toFixed(d)+'%';
const spct=(v,d=0)=>nn(v)?'—':(v>0?'+':'')+pct(v,d);
const fix=(v,d=1)=>nn(v)?'—':parseFloat(v).toFixed(d);
const money=v=>nn(v)?'—':'$'+parseFloat(v).toLocaleString(undefined,{maximumFractionDigits:0});
const gc=v=>nn(v)?'':v>0?'g':v<0?'r':'';
const round1=v=>isNaN(v)?null:Math.round(v*10)/10;
const api=async u=>{const r=await fetch(u);return r.json()};
const post=async(u,b)=>(await fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)})).json();
const del2=async(u,b)=>(await fetch(u,{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)})).json();

// Badge system
const BM={
  STRONG_POSITIVE:'bg',POSITIVE:'bb',NEUTRAL_POSITIVE:'bdm',NEUTRAL:'bdm',
  NEUTRAL_NEGATIVE:'ba',NEGATIVE:'br',CAUTION:'ba',
  HIGH_CONVICTION:'bg',EXTREME_CONVICTION:'bp',CONVICTION:'bp',
  MODERATE:'bb',LOW:'bdm',SPECULATIVE:'bdm',NONE:'bdm',
  UNCONTESTED:'bc',LOW_COMPETITION:'bg',HIGH_COMPETITION:'ba',CRITICAL_RISK:'br',
  CLEAN:'bg',MINOR_CONCERNS:'bb',SIGNIFICANT_CONCERNS:'ba',MAJOR_CONCERNS:'br',SEVERELY_COMPROMISED:'br',
  STRONG_APPROVAL:'bg',APPROVAL_LIKELY:'bc',UNCERTAIN_POSITIVE:'bb',CRL_RISK:'ba',STRONG_CRL:'br',
  STRONG:'bg',WEAK:'bdm',VERY_HIGH:'bg',GOOD:'bb',ADEQUATE:'bdm',POOR:'br',
  POSITIVE_SHIFT:'bg',NO_SHIFT:'bdm',CAUTION_SHIFT:'ba',NEGATIVE_SHIFT:'br',
  BULLISH_UPDATE:'bg',BEARISH_UPDATE:'br',BULLISH:'bg',BEARISH:'br',MIXED:'ba',
  CRITICAL:'br',HIGH:'ba',MEDIUM:'bb',
  RECRUITING:'bg',COMPLETED:'bdm',TERMINATED:'br',ACTIVE:'bb',ACTIVE_NOT_RECRUITING:'bb',
  NOT_STARTED:'bdm',IN_PROGRESS:'bb',COMPLETE:'bg',
  ON_TRACK:'bg',SLOW:'ba',CRITICALLY_SLOW:'br',LOW_RISK:'bg',HIGH_RISK:'ba',
};
const badge=(l,t)=>{if(!l)return'<span class="d">—</span>';const c=BM[l]||'bdm';return`<span class="bd ${c}">${(t||l).replace(/_/g,' ')}</span>`;};

const sbar=(v,max=10)=>{
  if(nn(v))return'—';
  const p=Math.min(100,(v/max)*100);
  const c=v>=7?'var(--g)':v>=5?'var(--b)':'var(--r)';
  return`<div class="sbar"><div class="sbar-t"><div class="sbar-f" style="width:${p}%;background:${c}"></div></div><span class="mono" style="font-size:11px">${parseFloat(v).toFixed(1)}</span></div>`;
};
const s100=v=>{
  if(nn(v))return'—';
  const p=Math.min(100,parseFloat(v));
  const c=p>=70?'var(--g)':p>=40?'var(--b)':'var(--r)';
  return`<div class="sbar"><div class="sbar-t" style="width:54px"><div class="sbar-f" style="width:${p}%;background:${c}"></div></div><span class="mono" style="font-size:11px">${parseFloat(v).toFixed(0)}</span></div>`;
};
const dbar=(lo,med,hi)=>{
  if(nn(med))return'';
  const l=(lo||0)*100,h=(hi||1)*100,m=(med||0)*100;
  return`<div class="dist"><div class="dci" style="left:${l}%;width:${Math.max(0,h-l)}%"></div><div class="dmd" style="left:${m}%"></div></div>`;
};
const mini=(data,color)=>{
  if(!data||data.length<2)return'<span class="d">—</span>';
  const w=60,h=18,min=Math.min(...data),max=Math.max(...data),rng=max-min||1;
  const pts=data.map((v,i)=>`${(i/(data.length-1))*w},${h-((v-min)/rng)*h}`).join(' ');
  return`<svg width="${w}" height="${h}" style="display:block"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.5" stroke-linejoin="round"/></svg>`;
};

// NAV
const NAV_TITLES={
  home:'Dashboard',
  screener:'Universe — Screener',universe:'Universe — All Companies',watchlist:'Universe — Watchlist',hotlist:'Universe — Hotlist',scoring:'Scoring Studio',compare:'Compare',saved_filters:'Saved Filters',
  portfolio:'Portfolio',add_position:'Add Position',straddles:'Straddle Tracker',calendar:'Catalyst Calendar',strategy:'Strategy Desk',comp_tracker:'Competitor Radar',
  alerts:'Alert Feed',alert_rules:'Alert Rules',gsheet:'Live Sheets',intelligence:'Intelligence',news_feed:'SEC News',
  biostat:'Biostatistics',biostat_calc:'Biostat Simulator',rnpv_calc:'rNPV Calculator',maradar:'M&A Radar',calibration:'Calibration & BSS',policy:'Policy Monitor',faers:'FAERS',
  score_history:'Score History',momentum:'Momentum',kol_detail:'KOL Browser',site_geo:'Site Geography',ic_memo:'IC Memos',notes_search:'Search Notes',private:'Private Tracker',
  ipo_pipeline:'IPO Pipeline',hedges:'Hedge Candidates',institutional:'Institutional 13F',patents:'Patent Filings',
  health:'System Health',ibkr:'IBKR Status',email_config:'Email Config',backup:'Backup',runner:'Run Modules',shortcuts:'Shortcuts',settings:'Settings',
};

document.querySelectorAll('.nb').forEach(el=>{
  el.onclick=()=>{
    document.querySelectorAll('.nb').forEach(x=>x.classList.remove('on'));
    el.classList.add('on');
    S.view=el.dataset.v;
    $('vt').textContent=NAV_TITLES[S.view]||S.view;
    document.getElementById('sb').classList.remove('open');
    _kbIdx=-1;
    render();
  };
});

// Refresh
async function refresh(){
  const sum=await api('/api/summary');
  // regime shown in portfolio view
  S.all=await api('/api/screener');
  const ncs=$('nc-s'); if(ncs) ncs.textContent=S.all.length;
  const ncw=$('nc-w'); if(ncw) ncw.textContent=S.all.filter(r=>r.starred||r.watchlist).length;
  const nch=$('nc-h'); if(nch) nch.textContent=S.all.filter(r=>r.hotlist).length;
  filter();
  loadUniverseStats();
  pollPipeline();
  // GSheet status
  try{
    const gs=await api('/api/gsheet/status');
    const cached=Object.values(gs.tabs||{}).filter(t=>t.cached).length;
    const fresh=Object.values(gs.tabs||{}).filter(t=>t.fresh).length;
    const dot=$('cdot'),lbl=$('clbl');
    if(gs.connected){dot.className='cdot live';lbl.textContent=`Live · ${fresh}/${cached} tabs`;}
    else if(cached>0){dot.className='cdot demo';lbl.textContent=`Demo · ${cached} tabs`;}
    else{dot.className='cdot off';lbl.textContent='Offline';}
  }catch{}
  render();
}

// Filter/sort
function filter(){
  let d=[...S.all];
  const q=S.fq.toLowerCase();
  if(q)d=d.filter(r=>['ticker','company','conditions'].some(k=>(r[k]||'').toLowerCase().includes(q)));
  if(S.fph)d=d.filter(r=>(r.phase||'').includes(S.fph));
  if(S.fls==='star')d=d.filter(r=>r.starred);
  else if(S.fls==='wl')d=d.filter(r=>r.watchlist);
  else if(S.fls==='hot')d=d.filter(r=>r.hotlist);
  if(S.fsi==='ic')d=d.filter(r=>(r.combined_score||0)>=8.5);
  else if(S.fsi==='pos')d=d.filter(r=>(r.r1e_pos||0)>=0.6);
  else if(S.fsi==='gap')d=d.filter(r=>(r.pos_gap||0)>=0.10);
  else if(S.fsi==='tim')d=d.filter(r=>r.timing_risk);
  else if(S.fsi==='dil')d=d.filter(r=>['CRITICAL','HIGH'].includes(r.gs_dilution_risk));
  else if(S.fsi==='sq')d=d.filter(r=>(r.gs_squeeze_score||0)>=70);
  const{k,d:dir}=S.sort;
  d.sort((a,b)=>{let av=a[k],bv=b[k];if(nn(av))av=dir>0?Infinity:-Infinity;if(nn(bv))bv=dir>0?Infinity:-Infinity;return(av<bv?-1:av>bv?1:0)*dir;});
  S.rows=d;
}
function sortBy(k){S.sort.k===k?S.sort.d*=-1:(S.sort={k,d:-1});filter();renderScreener();}
const si=k=>S.sort.k===k?(S.sort.d>0?'sa':'sd'):'';

// Render router
function render(){
  const v=S.view;
  if(v==='home')renderHome();
  else if(v==='screener')renderScreener();
  else if(v==='universe')renderUniverse();
  else if(v==='watchlist')renderList('watchlist');
  else if(v==='hotlist')renderList('hotlist');
  else if(v==='scoring')renderScoring();
  else if(v==='compare')renderComparison();
  else if(v==='saved_filters')renderSavedFilters();
  else if(v==='portfolio')renderPortfolio();
  else if(v==='add_position')renderAddPosition();
  else if(v==='straddles')renderStraddleTracker();
  else if(v==='calendar')renderCalendar();
  else if(v==='strategy')renderStrategy();
  else if(v==='comp_tracker')renderCompetitorTracker();
  else if(v==='alerts')renderAlerts();
  else if(v==='alert_rules')renderAlertRules();
  else if(v==='gsheet')renderGSheet();
  else if(v==='intelligence')renderIntelligence();
  else if(v==='news_feed')renderNewsFeed(null);
  else if(v==='biostat')renderBiostat();
  else if(v==='biostat_calc')renderBiostatCalc();
  else if(v==='rnpv_calc')renderRNPVCalc();
  else if(v==='maradar')renderMARadar();
  else if(v==='calibration')renderCalibration();
  else if(v==='policy')renderPolicy();
  else if(v==='faers')renderFAERS();
  else if(v==='score_history')renderScoreHistory();
  else if(v==='momentum')renderMomentum();
  else if(v==='kol_detail')renderKOLDetail(null);
  else if(v==='site_geo')renderSiteGeo(null);
  else if(v==='ic_memo')renderICMemo(null);
  else if(v==='notes_search')renderNotesSearch();
  else if(v==='private')renderPrivate();
  else if(v==='ipo_pipeline')renderIPOPipeline();
  else if(v==='hedges')renderHedgeCandidates();
  else if(v==='institutional')renderInstitutional();
  else if(v==='patents')renderPatentFilings();
  else if(v==='health')renderHealth();
  else if(v==='ibkr')renderIBKR();
  else if(v==='email_config')renderEmailConfig();
  else if(v==='backup')renderBackup();
  else if(v==='runner')renderRunner();
  else if(v==='shortcuts')showKeyboardHelp();
  else if(v==='settings')renderSettings();
  else if(v==='company')renderCo(S.sel);
}

// Home page
async function renderHome(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading dashboard…</div>';

  const safe=async(url,fb)=>{try{return await api(url);}catch(e){return fb;}};
  const sum   =await safe('/api/summary',{});
  const stats =await safe('/api/universe_stats',{});
  // Use S.all for catalysts — already loaded, no extra API call needed
  const cal   = S.all.filter(r=>r.days_to_catalyst!=null).map(r=>({
    ticker: r.ticker, days: parseInt(r.days_to_catalyst)||0,
    date: r.catalyst_date||'', type: r.phase||'PHASE3',
    drug: r.drug_names||'', r1e_pos: r.r1e_pos,
  })).sort((a,b)=>a.days-b.days);
  const alts  =await safe('/api/gsheet/alerts',[]);
  const hist  =await safe('/api/score_history',{});
  const health=await safe('/api/health',{modules:{}});

  const rows   = S.all||[];
  const top5   = [...rows].sort((a,b)=>(b.combined_score||0)-(a.combined_score||0)).slice(0,8);
  const wl     = rows.filter(r=>r.starred||r.watchlist);
  const hl     = rows.filter(r=>r.hotlist);
  const upcoming=(Array.isArray(cal)?cal:[]).filter(e=>(e.days||0)>=0&&(e.days||999)<=90).slice(0,6);
  const critAlts=(Array.isArray(alts)?alts:[]).filter(a=>['CRITICAL','HIGH'].includes((a.severity||'').toUpperCase())).slice(0,5);
  const mods   =health.modules||{};
  const stale  =Object.values(mods).filter(m=>!m.fresh&&m.last_run).length;
  const norun  =Object.values(mods).filter(m=>!m.last_run).length;

  // Score movers
  const movers=Object.entries(hist)
    .filter(([,h])=>h.delta!=null&&Math.abs(h.delta)>=0.1)
    .sort((a,b)=>Math.abs(b[1].delta)-Math.abs(a[1].delta)).slice(0,6);

  $('view').innerHTML=`
  <!-- TOP STRIP: key numbers -->
  <div style="display:grid;grid-template-columns:repeat(6,1fr);gap:10px;margin-bottom:16px">
    ${[
      ['Universe',stats.n_total||rows.length||0,'','Total biopharma names tracked'],
      ['IC Triggers',stats.n_above_85||sum.n_ic_trigger||0,'color:var(--ac)','Score ≥ 8.5 (buy-ready)'],
      ['PoS ≥ 60%',stats.n_pos_60||0,'color:var(--g)','R¹E probability of success'],
      ['Cat ≤ 90d',stats.n_within_90d||0,'color:var(--a)','Catalysts within 90 days'],
      ['Cat ≤ 30d',stats.n_within_30d||0,'color:var(--r)','Urgent catalysts ≤ 30 days'],
      ['Avg score',stats.avg_composite?parseFloat(stats.avg_composite).toFixed(1):'—','','Universe average composite score'],
    ].map(([l,v,c,tip])=>`<div class="kpi kp-em" title="${tip}" style="cursor:default">
      <div class="kv" style="${c}">${v}</div>
      <div class="kl">${l}</div>
    </div>`).join('')}
  </div>

  <!-- MAIN 2-COL GRID -->
  <div style="display:grid;grid-template-columns:1.2fr 1fr;gap:14px;margin-bottom:14px">

    <!-- TOP NAMES TABLE -->
    <div class="pn">
      <div class="ph" style="display:flex;justify-content:space-between;align-items:center">
        Top scored names
        <div style="display:flex;gap:5px">
          <span class="d" style="font-size:10px;font-family:var(--mono)">${rows.length} total</span>
          <button class="btn btn-xs" onclick="navTo('screener')">View all →</button>
        </div>
      </div>
      ${top5.length?`<div class="tw"><table>
        <thead><tr><th>Ticker</th><th>Score</th><th>R¹E PoS</th><th>Gap</th><th>Days</th><th>M&A</th><th>Insider</th></tr></thead>
        <tbody>${top5.map(r=>{
          const cls=r.starred?'row-s':r.hotlist?'row-h':'';
          return`<tr class="${cls}" onclick="openCo('${r.ticker}')">
            <td><strong style="font-size:13px;font-weight:600">${r.ticker}</strong>
                <span class="d" style="font-size:9px;margin-left:4px">${(r.phase||'').replace('PHASE','P')}</span></td>
            <td>${sbar(r.combined_score)}</td>
            <td class="mono ${(r.r1e_pos||0)>.55?'g':'r'}" style="font-size:11px">${pct(r.r1e_pos)}</td>
            <td class="mono ${gc(r.pos_gap)}" style="font-size:11px;font-weight:600">${spct(r.pos_gap)}</td>
            <td class="mono ${(r.days_to_catalyst||999)<=30?'r':(r.days_to_catalyst||999)<=90?'a':''}" style="font-size:11px">${r.days_to_catalyst??'—'}d</td>
            <td>${badge(r.ma_tier)}</td>
            <td>${badge(r.insider_tier)}</td>
          </tr>`;
        }).join('')}</tbody>
      </table></div>`:`<div class="ld" style="padding:20px">Run Module 1 to populate universe — click M1 below</div>`}
    </div>

    <!-- RIGHT COLUMN -->
    <div style="display:flex;flex-direction:column;gap:12px">

      <!-- WATCHLIST QUICK VIEW -->
      <div class="pn">
        <div class="ph" style="display:flex;justify-content:space-between;align-items:center">
          Watchlist <span class="d" style="font-size:10px;font-family:var(--mono)">${wl.length} names</span>
          <button class="btn btn-xs" onclick="navTo('watchlist')">Open →</button>
        </div>
        ${wl.length?`<div style="padding:6px 0">${wl.slice(0,4).map(r=>`
          <div style="display:flex;align-items:center;gap:8px;padding:5px 13px;border-bottom:1px solid rgba(0,0,0,.04);cursor:pointer" onclick="openCo('${r.ticker}')">
            <strong style="font-size:12px;min-width:44px">${r.ticker}</strong>
            ${sbar(r.combined_score)}
            <span class="mono ${gc(r.pos_gap)}" style="font-size:10px;margin-left:auto">${spct(r.pos_gap)}</span>
            ${badge(r.manual_conviction)}
          </div>`).join('')}
        </div>`:`<div class="d" style="padding:12px 13px;font-size:12px">Star (★) names in the screener to add them here</div>`}
      </div>

      <!-- HOTLIST QUICK VIEW -->
      <div class="pn">
        <div class="ph" style="display:flex;justify-content:space-between;align-items:center">
          Hotlist <span class="d" style="font-size:10px;font-family:var(--mono)">${hl.length} names</span>
          <button class="btn btn-xs" onclick="navTo('hotlist')">Open →</button>
        </div>
        ${hl.length?`<div style="padding:6px 0">${hl.slice(0,3).map(r=>`
          <div style="display:flex;align-items:center;gap:8px;padding:5px 13px;border-bottom:1px solid rgba(0,0,0,.04);cursor:pointer" onclick="openCo('${r.ticker}')">
            <span style="color:var(--r);font-size:12px">●</span>
            <strong style="font-size:12px;min-width:40px">${r.ticker}</strong>
            ${sbar(r.combined_score)}
            <span class="mono" style="font-size:10px;margin-left:auto">${r.days_to_catalyst??'—'}d</span>
          </div>`).join('')}
        </div>`:`<div class="d" style="padding:12px 13px;font-size:12px">Hotlist (●) names for highest conviction plays</div>`}
      </div>
    </div>
  </div>

  <!-- SECOND ROW: Catalysts + Alerts + Score movers -->
  <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:14px;margin-bottom:14px">

    <!-- UPCOMING CATALYSTS -->
    <div class="pn">
      <div class="ph" style="display:flex;justify-content:space-between;align-items:center">
        Upcoming catalysts ≤90d
        <button class="btn btn-xs" onclick="navTo('calendar')">All →</button>
      </div>
      ${upcoming.length?upcoming.map(e=>{
        const dc=(e.days||999)<=14?'r':(e.days||999)<=60?'a':'g';
        return`<div style="display:flex;align-items:center;gap:10px;padding:7px 13px;border-bottom:1px solid rgba(0,0,0,.04);cursor:pointer" onclick="${e.ticker?`openCo('${e.ticker}')`:''}" >
          <div class="mono ${dc}" style="font-size:16px;font-weight:600;min-width:32px;text-align:center">${e.days}</div>
          <div style="flex:1;min-width:0">
            <div style="display:flex;gap:5px;align-items:center">
              <span class="bd ${e.type==='PDUFA'?'bg':e.type==='PHASE3'?'bb':'ba'}" style="font-size:9px">${e.type}</span>
              ${e.ticker?`<strong style="font-size:11px">${e.ticker}</strong>`:''}
            </div>
            <div class="d" style="font-size:9px;margin-top:1px">${e.date||''}</div>
          </div>
        </div>`;
      }).join(''):`<div class="ld" style="padding:20px">No catalysts within 90 days</div>`}
    </div>

    <!-- CRITICAL ALERTS -->
    <div class="pn">
      <div class="ph" style="display:flex;justify-content:space-between;align-items:center">
        Critical &amp; high alerts
        <button class="btn btn-xs" onclick="navTo('alerts')">All →</button>
      </div>
      ${critAlts.length?critAlts.map(a=>{
        const sev=(a.severity||'LOW').toUpperCase();
        return`<div style="display:flex;align-items:flex-start;gap:8px;padding:7px 13px;border-bottom:1px solid rgba(0,0,0,.04);cursor:pointer" onclick="navTo('alerts')">
          <div class="asd sc-${sev}" style="margin-top:4px;flex-shrink:0"></div>
          <div style="flex:1;min-width:0">
            <div style="display:flex;gap:5px;align-items:center;margin-bottom:2px">
              ${a.ticker?`<strong style="font-size:11px">${a.ticker}</strong>`:''}
              ${badge(sev)}
            </div>
            <div style="font-size:10px;color:var(--t2)" class="tce">${(a.title||'').substring(0,70)}</div>
          </div>
        </div>`;
      }).join(''):`<div class="d" style="padding:12px 13px;font-size:12px">No critical alerts — connect Google Sheet</div>`}
    </div>

    <!-- SCORE MOVERS -->
    <div class="pn">
      <div class="ph" style="display:flex;justify-content:space-between;align-items:center">
        Score movers (last run)
        <button class="btn btn-xs" onclick="navTo('score_history')">All →</button>
      </div>
      ${movers.length?`<table style="width:100%"><thead><tr><th>Ticker</th><th>Score</th><th style="text-align:right">Δ</th><th>Trend</th></tr></thead><tbody>
        ${movers.map(([t,h])=>`<tr onclick="openCo('${t}')">
          <td><strong style="font-size:12px">${t}</strong></td>
          <td class="mono" style="font-size:11px">${fix(h.current)}</td>
          <td class="mono ${h.delta>0?'g':'r'}" style="font-size:11px;font-weight:600;text-align:right">${h.delta>0?'+':''}${h.delta}</td>
          <td>${mini((h.entries||[]).map(e=>e.r1e_composite||0),'var(--b)')}</td>
        </tr>`).join('')}
      </tbody></table>`:`<div class="d" style="padding:12px 13px;font-size:12px">Run Module 3 daily to build score history</div>`}
    </div>
  </div>

  <!-- MODULE STATUS SUMMARY -->
  <div class="pn" style="margin-bottom:14px">
    <div class="ph" style="display:flex;justify-content:space-between;align-items:center">
      System status
      <div style="display:flex;gap:8px;align-items:center">
        ${stale>0?`<span class="bd ba">${stale} stale</span>`:''}
        ${norun>0?`<span class="bd bdm">${norun} not run</span>`:''}
        <button class="btn btn-xs" onclick="navTo('health')">Details →</button>
      </div>
    </div>
    <div style="padding:10px 13px;display:flex;flex-wrap:wrap;gap:6px">
      ${Object.entries(mods).sort((a,b)=>parseInt(a[0])-parseInt(b[0])).map(([n,m])=>{
        const cls=!m.last_run?'bdm':m.stale?'ba':m.fresh?'bg':'bb';
        const dot=!m.last_run?'⚫':m.stale?'🟡':m.fresh?'🟢':'🔵';
        return`<div class="bd ${cls}" style="cursor:pointer;gap:4px" title="${m.name} — ${m.last_run||'never'} — ${m.rows||0} rows" onclick="runM(${n})">
          ${dot} M${n}
        </div>`;
      }).join('')}
    </div>
    <div style="padding:4px 13px 10px;display:flex;flex-wrap:wrap;gap:6px">
      <button class="btn btn-sm btn-primary" onclick="startPipeline()">▶▶ Run full pipeline</button>
      <button class="btn btn-sm" onclick="runM(1)">M1 Universe</button>
      <button class="btn btn-sm" onclick="runM(3)">M3 Score</button>
      <button class="btn btn-sm" onclick="navTo('runner')">All modules →</button>
    </div>
  </div>`;
}


function navTo(v){
  document.querySelectorAll('.nb').forEach(x=>x.classList.remove('on'));
  document.querySelector(`[data-v="${v}"]`)?.classList.add('on');
  S.view=v;$('vt').textContent=NAV_TITLES[v]||v;render();
}

// Actions
async function tog(t,f,v){
  await post('/api/watchlist',{ticker:t,[f]:v});
  const r=S.all.find(x=>x.ticker===t);if(r)r[f]=v;
  const ncw=$('nc-w'); if(ncw) ncw.textContent=S.all.filter(r=>r.starred||r.watchlist).length;
  const nch=$('nc-h'); if(nch) nch.textContent=S.all.filter(r=>r.hotlist).length;
  render();
}
async function runM(n,t){
  // Start via API (works even without terminal)
  const b=t?{ticker:t}:{};
  try{ await post('/api/quick_run/'+n,b); }catch(e){}
  // Also open terminal and run there for visibility
  if(typeof toggleTerminal==='function'){
    const panel=$('term-panel');
    const isOpen=panel&&panel.style.height&&panel.style.height!=='0px';
    if(!isOpen&&typeof toggleTerminal==='function') toggleTerminal();
    setTimeout(()=>{
      if(typeof termRun==='function')
        termRun('python3.11 run_scanner.py --module '+n+(t?' --ticker '+t:''));
    },900);
  }
}
function doExport(){
  const h=['ticker','combined_score','r1e_composite','r1e_pos','pos_gap','days_to_catalyst','phase','ma_tier','insider_tier','sim_signal','gs_catalyst_score','gs_dilution_risk','stock_price'];
  const rows=[h.join(','),...S.rows.map(r=>h.map(k=>r[k]??'').join(','))];
  const a=document.createElement('a');a.href='data:text/csv;charset=utf-8,'+encodeURIComponent(rows.join('\n'));a.download='r1e.csv';a.click();
}
function toggleForm(id){const f=$(id);if(f)f.classList.toggle('open');}

// Universe stats bar
async function loadUniverseStats(){
  try{
    const d=await api('/api/universe_stats');
    const bar=$('stats-bar');
    if(!bar||!d.n_total)return;
    bar.innerHTML=`
      <span class="ustat"><span class="uv">${d.n_total}</span> names</span><span class="usep">·</span>
      <span class="ustat"><span class="uv" style="color:var(--ac)">${d.n_above_85}</span> IC triggers</span><span class="usep">·</span>
      <span class="ustat"><span class="uv" style="color:var(--g)">${d.n_pos_60}</span> PoS≥60%</span><span class="usep">·</span>
      <span class="ustat"><span class="uv" style="color:var(--a)">${d.n_within_90d}</span> cat≤90d</span><span class="usep">·</span>
      <span class="ustat"><span class="uv" style="color:var(--r)">${d.n_within_30d}</span> cat≤30d</span><span class="usep">·</span>
      <span class="ustat">top <span class="uv" style="color:var(--ac)">${d.top_ticker||'—'}</span></span>`;
  }catch{}
}

// Bottom bar
async function updateBottomBar(){
  try{
    const cal=await api('/api/calibration');
    const v=(cal.bss||{}).bss;
    const bb=$('bb-bss');
    if(bb){bb.textContent=v!=null?v.toFixed(3):'—';bb.style.color=v>.05?'var(--g)':v>0?'var(--a)':'var(--r)';}
  }catch{}
  try{
    const po=await api('/api/portfolio');
    const st=po.state||{};
    const bh=$('bb-heat');
    if(bh){const h=((st.total_heat_pct||0)*100).toFixed(0);bh.textContent=h+'%';bh.style.color=parseInt(h)>20?'var(--a)':'var(--g)';}
    const bu=$('bb-uni');if(bu)bu.textContent=S.all.length||'—';
  }catch{}
}

// Pipeline polling
async function pollPipeline(){
  try{
    const s=await api('/api/pipeline/status');
    const dot=$('pipe-status-dot'),lbl=$('bb-pipeline');
    if(s.running){if(dot)dot.className='pipe-ind running';if(lbl)lbl.textContent=`Pipeline running (PID ${s.pid})`;}
    else{if(dot)dot.className='pipe-ind idle';if(lbl)lbl.textContent='Pipeline idle';}
  }catch{}
}
async function startPipeline(){
  const r=await post('/api/pipeline/start',{});
  alert(r.message||'Pipeline started');
  if(typeof toggleTerminal==='function'){const p=$('term-panel');if(p&&(p.style.height==='0px'||!p.style.height))toggleTerminal();}
}

// Keyboard shortcuts
let _kbIdx=-1;
document.addEventListener('keydown',e=>{
  if(['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName))return;
  if(e.key==='Escape'){if(S.view==='company'){S.view='screener';render();}return;}
  if(e.key==='/'||e.key==='f'){e.preventDefault();const si=document.querySelector('.si');if(si){si.focus();si.select();}return;}
  if(e.key==='r'){refresh();return;}
  if(e.key==='h'){navTo('home');return;}
  if(e.key==='1'){navTo('screener');return;}
  if(e.key==='2'){navTo('watchlist');return;}
  if(e.key==='3'){navTo('hotlist');return;}
  if(e.key==='4'){navTo('portfolio');return;}
  if(e.key==='5'){navTo('calendar');return;}
  if(S.view==='screener'){
    const rows=document.querySelectorAll('tbody tr');
    if(!rows.length)return;
    if(e.key==='j'||e.key==='ArrowDown'){e.preventDefault();_kbIdx=Math.min(_kbIdx+1,rows.length-1);rows.forEach((r,i)=>r.style.outline=i===_kbIdx?'2px solid var(--ac)':'');rows[_kbIdx]?.scrollIntoView({block:'nearest'});}
    else if(e.key==='k'||e.key==='ArrowUp'){e.preventDefault();_kbIdx=Math.max(_kbIdx-1,0);rows.forEach((r,i)=>r.style.outline=i===_kbIdx?'2px solid var(--ac)':'');rows[_kbIdx]?.scrollIntoView({block:'nearest'});}
    else if(e.key==='Enter'&&_kbIdx>=0)rows[_kbIdx]?.click();
  }
});
function showKeyboardHelp(){
  $('view').innerHTML=`<div class="pn" style="max-width:480px"><div class="ph">Keyboard shortcuts</div><div class="pn-body">
    ${[['h','Dashboard'],['1','Screener'],['2','Watchlist'],['3','Hotlist'],['4','Portfolio'],['5','Calendar'],['/ or f','Focus search'],['j / ↓','Next screener row'],['k / ↑','Previous row'],['Enter','Open company'],['Esc','Back to screener'],['r','Refresh']].map(([k,d])=>`<div class="kvr"><span class="kk mono" style="font-size:12px">${k}</span><span class="kvv d">${d}</span></div>`).join('')}
  </div></div>`;
}

// Dark mode
let _dark=false;
function toggleTheme(){
  _dark=!_dark;
  const r=document.documentElement.style;
  if(_dark){
    r.setProperty('--bg','#0e0f14');r.setProperty('--s0','#151820');r.setProperty('--s1','#1a1d26');
    r.setProperty('--s2','#1e222e');r.setProperty('--s3','#262b3a');r.setProperty('--s4','#343b50');r.setProperty('--s5','#424d65');
    r.setProperty('--tx','#eeeef8');r.setProperty('--t2','#9898b8');r.setProperty('--t3','#55556a');r.setProperty('--t4','#40405a');
    $('theme-btn').textContent='☀';
  }else{
    ['--bg','--s0','--s1','--s2','--s3','--s4','--s5','--tx','--t2','--t3','--t4'].forEach(v=>r.removeProperty(v));
    $('theme-btn').textContent='🌙';
  }
  localStorage.setItem('r1e_theme',_dark?'dark':'light');
}
function initTheme(){if(localStorage.getItem('r1e_theme')==='dark'){_dark=false;toggleTheme();}}

// Saved filters
let _sf={};
async function loadSavedFilters(){try{_sf=await api('/api/saved_filters');}catch{}}
async function saveCurrentFilter(){const n=prompt('Save filter as:');if(!n)return;await post('/api/saved_filters',{name:n,fq:S.fq,fph:S.fph,fsi:S.fsi,fls:S.fls,sort_k:S.sort.k});await loadSavedFilters();alert(`✓ "${n}" saved`);}
async function applyFilter(n){const f=_sf[n];if(!f)return;S.fq=f.fq||'';S.fph=f.fph||'';S.fsi=f.fsi||'';S.fls=f.fls||'';if(f.sort_k)S.sort={k:f.sort_k,d:-1};filter();navTo('screener');}
async function deleteFilter(n){await del2('/api/saved_filters',{name:n});await loadSavedFilters();renderSavedFilters();}
function renderSavedFilters(){
  const names=Object.keys(_sf);
  if(!names.length){$('view').innerHTML='<div class="ld">No saved filters — set filters in the screener then save.</div>';return;}
  $('view').innerHTML=`<div class="to"><div class="tw"><table>
    <thead><tr><th>Name</th><th>Query</th><th>Phase</th><th>Signal</th><th>Sort</th><th>Saved</th><th></th></tr></thead>
    <tbody>${names.map(n=>{const f=_sf[n];return`<tr>
      <td><strong>${n}</strong></td><td class="mono d">${f.fq||'—'}</td><td class="d">${f.fph||'All'}</td>
      <td class="d">${f.fsi||'All'}</td><td class="mono d" style="font-size:10px">${f.sort_k||'—'}</td>
      <td class="d" style="font-size:10px">${f.saved||'—'}</td>
      <td><button class="btn btn-sm" onclick="applyFilter('${n}')">Apply</button>
          <button class="btn btn-sm" onclick="deleteFilter('${n}')" style="margin-left:4px">✕</button></td>
    </tr>`;}).join('')}</tbody>
  </table></div></div>`;
}

// Clock
setInterval(()=>{const n=new Date();const cd=$('clock');if(cd)cd.textContent=n.toLocaleString('en-GB',{hour:'2-digit',minute:'2-digit',second:'2-digit',day:'2-digit',month:'short'});},1000);
