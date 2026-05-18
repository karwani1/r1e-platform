// ═══ SCREENER ═════════════════════════════════════════════
function renderScreener(){
  const d=S.rows;
  if(!d.length && S.all.length===0){
    $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading universe…</div>';
    refresh().then(()=>{filter();renderScreener();});
    return;
  }
  if(!d.length && S.all.length>0){
    $('view').innerHTML=`<div style="padding:20px">
      <div style="margin-bottom:12px;font-size:13px;color:var(--t2)">No names match your current filters.</div>
      <button class="btn btn-primary" onclick="S.fq='';S.fph='';S.fsi='';S.fls='';filter();renderScreener()">Clear filters</button>
    </div>`;
    return;
  }
  const th=(k,l)=>`<th class="${si(k)}" onclick="sortBy('${k}')">${l}</th>`;
  const rows=d.map(r=>{
    const gc2=(r.pos_gap||0)>.08?'g':(r.pos_gap||0)<-.03?'r':'d';
    const dc=(r.days_to_catalyst||999)<=30?'r':(r.days_to_catalyst||999)<=90?'a':'';
    const dilC=r.gs_dilution_risk==='CRITICAL'?'r':r.gs_dilution_risk==='HIGH'?'a':'';
    const cls=r.starred?'row-s':r.hotlist?'row-h':'';
    return`<tr class="${cls}" onclick="openCo('${r.ticker}')">
      <td onclick="event.stopPropagation()" style="white-space:nowrap;padding:6px 8px">
        <button class="ib${r.starred?' on':''}" style="${r.starred?'color:#d97706':''}opacity:${r.starred?1:.25}"
          onclick="tog('${r.ticker}','starred',${!r.starred})" title="Star / watchlist">★</button>
        <button class="ib${r.hotlist?' on':''}" style="${r.hotlist?'color:var(--r);opacity:1':'opacity:.25'}"
          onclick="tog('${r.ticker}','hotlist',${!r.hotlist})" title="Hotlist">●</button>
      </td>
      <td class="tx"><strong style="font-size:13px;font-weight:600;letter-spacing:-.01em">${r.ticker}</strong>
          <div style="font-size:9px;color:var(--t3);margin-top:1px">${(r.company||'').substring(0,16)}</div></td>
      <td>${sbar(r.combined_score)}</td>
      <td class="mono ${(r.r1e_pos||0)>.55?'g':'r'}" style="font-size:11px">${pct(r.r1e_pos)}</td>
      <td class="mono d" style="font-size:11px">${pct(r.market_pos)}</td>
      <td class="mono ${gc2}" style="font-size:11px;font-weight:600">${spct(r.pos_gap)}</td>
      <td class="mono ${dc}" style="font-size:11px">${r.days_to_catalyst??'—'}d</td>
      <td style="font-size:10px;color:var(--t3)">${(r.phase||'—').replace('PHASE','P')}</td>
      <td>${badge(r.sim_signal)}</td>
      <td>${badge(r.lit_signal)}</td>
      <td>${badge(r.ma_tier)}</td>
      <td>${badge(r.insider_tier)}</td>
      <td>${badge(r.kol_signal)}</td>
      <td>${s100(r.gs_catalyst_score)}</td>
      <td><span class="${dilC}" style="font-size:11px;font-family:var(--mono)">${r.gs_dilution_risk||'—'}</span></td>
      <td class="mono d" style="font-size:11px">${r.gs_runway??'—'}mo</td>
      <td class="mono d" style="font-size:11px">${r.stock_price?'$'+r.stock_price.toFixed(2):'—'}</td>
    </tr>`;
  }).join('');

  $('view').innerHTML=`
  <div class="cbar">
    <div style="position:relative">
      <span style="position:absolute;left:9px;top:50%;transform:translateY(-50%);color:var(--t4);font-size:13px;pointer-events:none">⌕</span>
      <input class="inp" style="padding-left:28px;width:230px" placeholder="Search ticker, company, indication…"
        value="${S.fq}" oninput="S.fq=this.value;filter();renderScreener()">
    </div>
    <select class="inp" style="width:auto" onchange="S.fph=this.value;filter();renderScreener()">
      <option value="">All phases</option>
      <option value="PHASE3" ${S.fph==='PHASE3'?'selected':''}>Phase 3</option>
      <option value="PHASE2" ${S.fph==='PHASE2'?'selected':''}>Phase 2</option>
    </select>
    <select class="inp" style="width:auto" onchange="S.fsi=this.value;filter();renderScreener()">
      <option value="">All signals</option>
      <option value="pos">R¹E PoS ≥ 60%</option>
      <option value="gap">PoS gap ≥ 10pp</option>
      <option value="ic">IC trigger ≥ 8.5</option>
      <option value="tim">⚠ Timing risk</option>
      <option value="dil">⚠ Dilution risk</option>
      <option value="sq">Short squeeze</option>
    </select>
    <select class="inp" style="width:auto" onchange="S.fls=this.value;filter();renderScreener()">
      <option value="">All names</option>
      <option value="star">★ Starred</option>
      <option value="wl">Watchlist</option>
      <option value="hot">● Hotlist</option>
    </select>
    <span class="ctag">${d.length} of ${S.all.length} names</span>
    <div style="margin-left:auto;display:flex;gap:6px">
      <button class="btn" onclick="S.fq='';S.fph='';S.fsi='';S.fls='';filter();renderScreener()">Clear</button>
      <button class="btn" onclick="toggleForm('add-form')">+ Add ticker</button>
      <button class="btn btn-primary btn-sm" onclick="doExport()">⬇ CSV</button>
    </div>
  </div>

  <div class="add-form" id="add-form">
    <div style="flex:0 0 90px"><label class="fl">Ticker</label>
      <input id="af-t" class="inp inp-sm" placeholder="e.g. RXRX" style="text-transform:uppercase"></div>
    <div style="flex:1"><label class="fl">Company name (optional)</label>
      <input id="af-c" class="inp inp-sm" placeholder="e.g. Recursion Pharmaceuticals"></div>
    <button class="btn btn-primary btn-sm" onclick="addTicker()" style="align-self:flex-end">Add</button>
    <button class="btn btn-sm" onclick="toggleForm('add-form')" style="align-self:flex-end">Cancel</button>
    <div style="align-self:flex-end;font-size:10px;color:var(--t3);max-width:220px">
      Adds to your personal universe. Run M1 to discover new tickers automatically from ClinicalTrials.gov.
    </div>
  </div>

  <div class="to"><div class="tw"><table>
    <thead><tr>
      <th style="width:52px"></th>
      ${th('ticker','Ticker')}${th('combined_score','Score')}
      <th>R¹E PoS</th><th>Mkt PoS</th>${th('pos_gap','Gap')}${th('days_to_catalyst','Days')}
      <th>Phase</th>${th('sim_signal','Sim')}${th('lit_signal','Lit')}
      ${th('ma_tier','M&A')}${th('insider_tier','Insider')}${th('kol_signal','KOL')}
      ${th('gs_catalyst_score','Cat')}${th('gs_dilution_risk','Dil')}
      <th>Runway</th>${th('stock_price','Price')}
    </tr></thead>
    <tbody>${rows||'<tr><td colspan="17" class="ld">No data — run Module 1 to build the universe</td></tr>'}</tbody>
  </table></div></div>

  <div style="padding:8px 0;font-size:10px;color:var(--t3)">
    Click any row to open full company detail · ★ to watchlist · ● to hotlist · Sort by clicking column headers
  </div>`;
}


async function addTicker(){
  const t=($('af-t')?.value||'').trim().toUpperCase(),c=($('af-c')?.value||'').trim();
  if(!t){alert('Ticker required');return;}
  await post('/api/universe/add',{ticker:t,company_name:c});
  await refresh();toggleForm('add-form');
}
// ═══ WATCHLIST / HOTLIST ══════════════════════════════════
async function renderList(type){
  const items=type==='hotlist'?S.all.filter(r=>r.hotlist):S.all.filter(r=>r.starred||r.watchlist);
  if(!items.length){$('view').innerHTML='<div class="ld">Nothing here — star (★) or hotlist (●) names from the screener.</div>';return;}
  const rows=items.map(r=>`<tr onclick="openCo('${r.ticker}')">
    <td><strong style="font-family:var(--head)">${r.ticker}</strong><div class="d" style="font-size:9px">${(r.company||'').substring(0,18)}</div></td>
    <td>${sbar(r.combined_score)}</td>
    <td class="mono ${(r.r1e_pos||0)>.55?'g':'r'}">${pct(r.r1e_pos)}</td>
    <td class="mono ${gc(r.pos_gap)}">${spct(r.pos_gap)}</td>
    <td>${badge(r.sim_signal)}</td><td>${badge(r.ma_tier)}</td><td>${badge(r.insider_tier)}</td>
    <td class="mono ${(r.days_to_catalyst||999)<=30?'r':(r.days_to_catalyst||999)<=90?'a':''}">${r.days_to_catalyst??'—'}d</td>
    <td>${badge(r.manual_conviction)}</td>
    <td class="d tce" style="font-size:11px">${r.notes||'—'}</td>
    <td class="mono">${r.target_price?'$'+r.target_price:'—'}</td>
    <td onclick="event.stopPropagation()">
      <button class="ib${r.starred?' on':''}" style="${r.starred?'color:#fbbf24':''}" onclick="tog('${r.ticker}','starred',${!r.starred})">★</button>
      <button class="ib${r.hotlist?' on':''}" style="${r.hotlist?'color:var(--r)':''}" onclick="tog('${r.ticker}','hotlist',${!r.hotlist})">●</button>
    </td>
  </tr>`).join('');
  $('view').innerHTML=`<div class="to"><div class="tw"><table>
    <thead><tr><th>Name</th><th>Score</th><th>PoS</th><th>Gap</th><th>Sim</th><th>M&A</th><th>Insider</th><th>Days</th><th>Conv</th><th>Notes</th><th>Target</th><th></th></tr></thead>
    <tbody>${rows}</tbody>
  </table></div></div>`;
}
// ═══ SCORING STUDIO ═══════════════════════════════════════
async function renderScoring(){
  const d=S.all.slice().sort((a,b)=>(b.combined_score||0)-(a.combined_score||0));
  const rows=d.map(r=>`<tr onclick="openCo('${r.ticker}')">
    <td><strong style="font-family:var(--head)">${r.ticker}</strong></td>
    <td>${sbar(r.r1e_composite)}</td><td>${sbar(r.combined_score)}</td>
    <td class="mono ${gc(r.manual_score_adj||0)}">${r.manual_score_adj>0?'+':''}${r.manual_score_adj||0}</td>
    <td>${badge(r.manual_conviction)}</td>
    <td><span class="d" style="font-size:11px">${r.tracking_status||'—'}</span></td>
    <td class="mono ${(r.r1e_pos||0)>.55?'g':'r'}">${pct(r.r1e_pos)}</td>
    <td>${badge(r.sim_signal)}</td><td>${badge(r.kol_signal)}</td>
    <td class="d tce" style="font-size:11px">${r.notes||'—'}</td>
    <td class="mono">${r.target_price?'$'+r.target_price:'—'}</td>
  </tr>`).join('');
  $('view').innerHTML=`
  <div style="margin-bottom:13px;font-size:12px;color:var(--t2);line-height:1.7">Combined score = R¹E + your manual adjustment. Open any company → Scoring tab to set conviction and thesis.</div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Ticker</th><th>R¹E</th><th>Combined</th><th>Adj</th><th>Conviction</th><th>Status</th><th>PoS</th><th>Sim</th><th>KOL</th><th>Notes</th><th>Target</th></tr></thead>
    <tbody>${rows||'<tr><td colspan="11" class="ld">Run Module 3</td></tr>'}</tbody>
  </table></div></div>`;
}
// ═══ PORTFOLIO ════════════════════════════════════════════
async function renderPortfolio(){
  const d=await api('/api/portfolio');
  const st=d.state||{},pos=d.positions||[],hist=d.history||[];
  const open=pos.filter(p=>p.status==='OPEN');
  const heat=((st.total_heat_pct||0)*100).toFixed(0);
  $('view').innerHTML=`
  <div class="kpi-row">
    <div class="kpi ${(st.total_pnl_pct||0)>0?'kp-g':'kp-r'}"><div class="kv">${spct(st.total_pnl_pct)}</div><div class="kl">Total return</div></div>
    <div class="kpi kp-b"><div class="kv">${money(st.current_nav)}</div><div class="kl">NAV</div><div class="ks">Peak: ${money(st.peak_nav)}</div></div>
    <div class="kpi ${parseInt(heat)>20?'kp-a':'kp-g'}"><div class="kv">${heat}%</div><div class="kl">Heat</div>
      <div class="hb"><div class="hbf" style="width:${heat}%;background:${parseInt(heat)>20?'var(--a)':'var(--g)'}"></div></div>
    </div>
    <div class="kpi ${(st.current_drawdown||0)<-.05?'kp-r':''}"><div class="kv">${spct(st.current_drawdown)}</div><div class="kl">Drawdown</div></div>
    <div class="kpi"><div class="kv">${st.drawdown_regime||'NORMAL'}</div><div class="kl">Regime</div></div>
    <div class="kpi"><div class="kv">${open.length}</div><div class="kl">Positions</div></div>
  </div>
  <div class="cw"><div class="ph">NAV · 90 days</div><canvas id="nvc" height="160"></canvas></div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Ticker</th><th>Strategy</th><th>Type</th><th>Size</th><th>Value</th><th>P&L</th><th>Entry</th><th>Catalyst</th><th>TA</th></tr></thead>
    <tbody>${open.map(p=>`<tr onclick="openCo('${p.ticker}')">
      <td><strong style="font-family:var(--head)">${p.ticker}</strong></td>
      <td class="d" style="font-size:10px">${p.strategy||'—'}</td>
      <td class="d" style="font-size:10px">${p.position_type||'—'}</td>
      <td class="mono">${pct(p.size_pct,1)}</td><td class="mono">${money(p.dollar_size)}</td>
      <td class="mono ${gc(p.current_pnl_pct)}">${spct(p.current_pnl_pct)}</td>
      <td class="mono d">${p.entry_price?'$'+parseFloat(p.entry_price).toFixed(2):'—'}</td>
      <td class="d" style="font-size:10px">${p.catalyst_date||'—'}</td>
      <td class="d" style="font-size:10px">${p.ta||'—'}</td>
    </tr>`).join('')||'<tr><td colspan="9" class="ld">No open positions</td></tr>'}
    </tbody>
  </table></div></div>`;
  if(hist.length>1){
    const ctx=document.getElementById('nvc');
    if(ctx){if(window._nvc)window._nvc.destroy();
      window._nvc=new Chart(ctx,{type:'line',
        data:{labels:hist.map(h=>h.date?.slice(5)),datasets:[{data:hist.map(h=>h.nav),borderColor:'#4f46e5',borderWidth:1.5,pointRadius:0,fill:true,backgroundColor:(c)=>{const g=c.chart.ctx.createLinearGradient(0,0,0,200);g.addColorStop(0,'rgba(79,70,229,.1)');g.addColorStop(1,'rgba(79,70,229,0)');return g;},tension:.35}]},
        options:{responsive:true,plugins:{legend:{display:false},tooltip:{callbacks:{label:c=>'NAV: $'+Number(c.raw).toLocaleString()}}},
          scales:{x:{ticks:{maxTicksLimit:8,color:'#9898a0',font:{size:10}},grid:{color:'rgba(0,0,0,.04)'}},
                   y:{ticks:{color:'#9898a0',font:{size:10},callback:v=>'$'+(v/1000).toFixed(0)+'K'},grid:{color:'rgba(0,0,0,.04)'}}}}});
    }
  }
}
// ═══ CALENDAR ════════════════════════════════════════════
async function renderCalendar(){
  const ev=await api('/api/calendar');
  const up=ev.filter(e=>(e.days||0)>=0&&(e.days||999)<=540);
  const tc={PDUFA:'bg',PHASE3:'bb',TRIAL_ALERT:'ba'};
  const by={};up.forEach(e=>{const m=(e.date||'').substring(0,7);(by[m]||(by[m]=[])).push(e);});
  let h=`<div class="cbar"><span class="ctag">${up.length} events · 18 months</span></div>`;
  Object.entries(by).slice(0,14).forEach(([m,evs])=>{
    h+=`<div class="ml">${m}</div>`;
    evs.forEach(e=>{
      const dc=(e.days||999)<=14?'r':(e.days||999)<=60?'a':'';
      h+=`<div class="cev" ${e.ticker?`onclick="openCo('${e.ticker}')"`:''}>
        <div class="cdb ${dc}" style="color:${(e.days||999)<=14?'var(--r)':(e.days||999)<=60?'var(--a)':'var(--tx)'}">${e.days}</div>
        <div style="flex:1">
          <div style="display:flex;align-items:center;gap:7px;margin-bottom:3px;flex-wrap:wrap">
            <span class="bd ${tc[e.type]||'bdm'}">${e.type}</span>
            ${e.ticker?`<strong style="font-family:var(--head)">${e.ticker}</strong>`:''}
            <span style="font-size:12px;color:var(--t2)">${e.drug||''}</span>
            ${e.is_breakthrough?'<span class="bd bp">BT</span>':''}
            ${e.severity?badge(e.severity.toUpperCase()):''}
          </div>
          <div class="d" style="font-size:10px;font-family:var(--mono)">
            ${e.date}${e.phase?' · '+e.phase:''}${e.composite?' · '+fix(e.composite)+'/10':''}${e.r1e_pos?' · PoS '+pct(e.r1e_pos):''}${e.description?' · '+e.description.substring(0,50):''}
          </div>
        </div>
        <div class="d" style="font-size:10px;font-family:var(--mono)">${e.days}d</div>
      </div>`;
    });
  });
  $('view').innerHTML=h||'<div class="ld">Run modules 1 and 14</div>';
}
// ═══ STRATEGY DESK ════════════════════════════════════════
async function renderStrategy(){
  $('view').innerHTML=`
  <div class="pg2" style="margin-bottom:16px">
    <div class="strat-card long">
      <div class="strat-label">Strategy A · Long-term</div>
      <div class="strat-title">Attractive Mkt Cap + Big Upside</div>
      <div class="strat-body">
        Target companies with <strong>R¹E composite ≥ 7.0</strong>, PoS gap ≥ 10pp, cash runway > 18 months, and market cap below intrinsic rNPV base case.<br><br>
        <strong>Entry criteria:</strong>
        <div class="entry-step"><div class="step-n">1. Screen</div>Filter screener: PoS gap ≥ 10pp + combined score ≥ 7.0 + runway ≥ 18mo + no critical dilution flag</div>
        <div class="entry-step"><div class="step-n">2. Size</div>Base position 2–4% NAV. Use Kelly formula from GSheet catalyst tab. Add on dips toward cash floor.</div>
        <div class="entry-step"><div class="step-n">3. Catalyst hedge</div>For Phase 3 names within 90 days: buy protective puts at 25–30% OTM, 1 put per 300 shares. Cost ≤ 0.8% NAV.</div>
        <div class="entry-step"><div class="step-n">4. Exit</div>Trim 50% on ≥40% gain. Full exit on thesis break (missed primary endpoint, enrollment halt, key KOL departure). Hard stop at −25%.</div>
      </div>
    </div>
    <div class="strat-card cat">
      <div class="strat-label">Strategy B · Catalyst</div>
      <div class="strat-title">High-EV Catalyst Positions</div>
      <div class="strat-body">
        Pure binary event plays targeting Phase 3 readouts, PDUFA decisions, AdComm votes within <strong>14–90 days</strong>. R¹E PoS gap ≥ 10pp vs market. High expected-value, time-limited.<br><br>
        <strong>Entry criteria:</strong>
        <div class="entry-step"><div class="step-n">1. Filter</div>Calendar view: Phase 3 or PDUFA within 30–90 days. GSheet catalyst score ≥ 60. R¹E PoS &gt; market PoS by ≥ 10pp.</div>
        <div class="entry-step"><div class="step-n">2. Position</div>Equity: 1–3% NAV. Options straddle overlay (see below). Never more than 3% NAV in any single binary event.</div>
        <div class="entry-step"><div class="step-n">3. Exit</div>Close ALL by 3 days before catalyst (avoid vol crush on options). Hold equity through if long-term thesis intact.</div>
      </div>
    </div>
  </div>

  <div class="pn" style="margin-bottom:14px">
    <div class="ph">Straddle / Options Framework — Catalyst Plays</div>
    <div class="strat-body" style="margin-bottom:14px">
      A straddle profits from a large move in either direction. Ideal for binary biotech events where you're uncertain about direction but confident the stock will move significantly.
    </div>
    <div class="pg2">
      <div>
        <div style="font-size:11px;font-weight:600;color:var(--em);margin-bottom:8px;text-transform:uppercase;letter-spacing:.06em">Position sizing formula</div>
        <div class="strad-formula">
          <span class="label">Target straddle cost as % of NAV</span>
          straddle_budget = min(1.5%, Kelly_pct × 0.5)<br>
          <span class="label">Number of contracts (1 contract = 100 shares)</span>
          n_contracts = (NAV × budget) / (call_premium + put_premium) / 100<br>
          <span class="label">Strike selection</span>
          call_strike = ATM or 1 strike OTM (nearest round $)<br>
          put_strike  = ATM or 1 strike OTM (symmetric)<br>
          <span class="label">Expiry</span>
          catalyst_date + 7–14 days (catch post-data move)
        </div>
      </div>
      <div>
        <div style="font-size:11px;font-weight:600;color:var(--em);margin-bottom:8px;text-transform:uppercase;letter-spacing:.06em">Entry / Exit rules</div>
        <div class="entry-step"><div class="step-n">Enter</div>15–30 days before catalyst. IV typically not yet elevated. Avoid entering &lt; 7 days — vol crush will hurt.</div>
        <div class="entry-step"><div class="step-n">Close calls if bullish</div>On positive data: close puts immediately, hold calls 24–48 hrs for full gap fill, then exit.</div>
        <div class="entry-step"><div class="step-n">Close puts if bearish</div>On negative data: close calls immediately, let puts ride 24–48 hrs as stock finds support, then exit.</div>
        <div class="entry-step"><div class="step-n">Stop loss</div>If straddle loses 50% of cost before catalyst (IV collapse, stock range-bound), close the full position.</div>
      </div>
    </div>
    <div style="margin-top:14px">
      <div style="font-size:11px;font-weight:600;color:var(--em);margin-bottom:8px;text-transform:uppercase;letter-spacing:.06em">Worked example — 60-day Phase 3 readout</div>
      <div class="strad-formula">
        Ticker: AVIR · Stock: $8.50 · NAV: $1,000,000<br>
        Kelly% from GSheet: 4.2% · Straddle budget: min(1.5%, 4.2%×0.5) = 1.5% → $15,000<br>
        Call ($8.50 strike, 75d expiry): $1.20 · Put ($8.50 strike, 75d expiry): $1.35<br>
        Cost per straddle: $2.55 × 100 = $255/contract<br>
        <strong>n_contracts = $15,000 / $255 = 58 contracts (29 calls + 29 puts)</strong><br>
        Breakeven up: $11.05 (+30%) · Breakeven down: $5.95 (−30%)<br>
        If stock moves ±40%: P&L ≈ +$15,000–$20,000 on $15,000 cost = 100%–133% return
      </div>
    </div>
  </div>

  <div class="pn">
    <div class="ph">Current Straddle Candidates — from screener</div>
    <div class="to" style="margin-top:4px"><div class="tw"><table>
      <thead><tr><th>Ticker</th><th>Days</th><th>R¹E PoS</th><th>Mkt PoS</th><th>Gap</th><th>Cat score</th><th>Phase</th><th>Conviction</th></tr></thead>
      <tbody>${S.all.filter(r=>(r.days_to_catalyst||999)<=90&&(r.pos_gap||0)>=0.08).sort((a,b)=>(a.days_to_catalyst||999)-(b.days_to_catalyst||999)).slice(0,12).map(r=>`<tr onclick="openCo('${r.ticker}')">
        <td><strong style="font-family:var(--head)">${r.ticker}</strong></td>
        <td class="mono ${(r.days_to_catalyst||999)<=30?'r':'a'}">${r.days_to_catalyst}d</td>
        <td class="mono g">${pct(r.r1e_pos)}</td>
        <td class="mono">${pct(r.market_pos)}</td>
        <td class="mono g">${spct(r.pos_gap)}</td>
        <td>${s100(r.gs_catalyst_score)}</td>
        <td class="d" style="font-size:10px">${r.phase||'—'}</td>
        <td>${badge(r.manual_conviction)}</td>
      </tr>`).join('')||'<tr><td colspan="8" class="ld">No catalyst names within 90 days with PoS gap ≥ 8pp</td></tr>'}
      </tbody>
    </table></div></div>
  </div>`;
}
// ═══ ALERTS ══════════════════════════════════════════════
async function renderAlerts(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading alerts…</div>';
  const alerts=await api('/api/gsheet/alerts');
  if(!alerts.length){$('view').innerHTML='<div class="ld">No alerts — connect Google Sheet or run modules</div>';return;}
  const h=alerts.map(a=>{
    const sev=(a.severity||'LOW').toUpperCase();
    return`<div class="ai ${sev==='CRITICAL'?'crit':sev==='HIGH'?'high':''}">
      <div class="asd sc-${sev}"></div>
      <div style="flex:1">
        <div style="display:flex;align-items:center;gap:9px;margin-bottom:4px;flex-wrap:wrap">
          ${a.ticker?`<strong style="font-family:var(--head)">${a.ticker}</strong>`:''}
          ${badge(sev)}<span class="d" style="font-size:10px">${a.source_tab||''}</span>
          <span class="d" style="font-size:10px;margin-left:auto;font-family:var(--mono)">${a.date||''}</span>
        </div>
        <div style="font-size:12px;color:var(--t2)">${(a.title||'').substring(0,120)}</div>
        ${a.details?`<div class="d" style="font-size:11px;margin-top:3px">${(a.details||'').substring(0,100)}</div>`:''}
      </div>
      ${a.url&&a.url!=='#'?`<a href="${a.url}" target="_blank" style="color:var(--b);font-size:10px;white-space:nowrap">→ Link</a>`:''}
    </div>`;
  }).join('');
  $('view').innerHTML=`<div class="cbar"><span class="ctag">${alerts.length} alerts · all sheets</span></div>${h}`;
}
// ═══ LIVE SHEETS ═════════════════════════════════════════
const GSTABS=[
  ['catalyst','Catalyst'],['squeeze','Squeeze'],['dilution','Dilution'],['institutional','Institutional'],
  ['hedges','Hedges'],['correlation_matrix','Correlation'],['correlation_clusters','Clusters'],
  ['expert_sentiment','Expert Sent'],['options_flow','Options Flow'],['fund_filings','Fund Filings'],
  ['ma_probability','M&A Prob'],['data_leaks','Data Leaks'],['patent_filings','Patents'],
  ['supply_chain','Supply Chain'],['competitor_impact','Competitor'],['policy_alerts','Policy Alerts'],
  ['policy_score','Policy Score'],['preipo','Pre-IPO'],['expert_network','Expert Net'],
  ['clinical_trials','Trials'],['trial_alerts','Trial Alerts'],
];
async function renderGSheet(){
  const pills=GSTABS.map(([k,n],i)=>`<div class="pill${k===S.gv?' on':''}" onclick="loadGsTab('${k}',this)">${n}</div>`).join('');
  $('view').innerHTML=`<div class="ptabs">${pills}</div><div id="gsc"><div class="ld"><span class="spin"></span>Loading…</div></div>`;
  loadGsTab(S.gv,null);
}
async function loadGsTab(key,btn){
  S.gv=key;
  if(btn){document.querySelectorAll('.pill').forEach(p=>p.classList.remove('on'));btn.classList.add('on');}
  const el=$('gsc');el.innerHTML='<div class="ld"><span class="spin"></span>Loading…</div>';
  const d=await api('/api/gsheet/'+key);
  const rows=d.rows||[];
  if(!rows.length){el.innerHTML=`<div class="ld">No data — ${d.error||'connect credentials.json'}</div>`;return;}
  if(key==='correlation_matrix'){el.innerHTML=renderCorrMatrix(rows);return;}
  if(key==='correlation_clusters'){el.innerHTML=renderClusters(rows);return;}
  if(key==='policy_score'){el.innerHTML=renderGauge(rows[0]||{});return;}
  const cols=d.columns||[],cfg=d.config||{};
  const bc=cfg.badge_col||'',bm=cfg.badge_map||{};
  const sevCols=['Severity','Impact','Rating','Confidence'];
  const ths=cols.map(c=>`<th>${c}</th>`).join('');
  const trs=rows.slice(0,100).map(r=>{
    const tds=cols.map(c=>{
      const v=r[c];
      if(sevCols.includes(c)&&v){const vm=String(v).toUpperCase().replace(/[🔥⚡📊] /,'');const cm={HIGH:'ba',CRITICAL:'br',MEDIUM:'bb',LOW:'bg',NEGATIVE:'br',POSITIVE:'bg',NEUTRAL:'bdm',HIGH_CONVICTION:'bem',BULLISH:'bg',BEARISH:'br'}[vm]||'bdm';return`<td><span class="bd ${cm}">${v}</span></td>`;}
      if(c===bc&&v){const cm={green:'bg',amber:'ba',red:'br',dim:'bdm',yellow:'ba',blue:'bb'}[bm[String(v)]||'']||'bdm';return`<td><span class="bd ${cm}">${v}</span></td>`;}
      if(typeof v==='number')return`<td class="mono">${v}</td>`;
      if(typeof v==='string'&&v.startsWith('http'))return`<td><a href="${v}" target="_blank" style="color:var(--b);font-size:10px">→ Link</a></td>`;
      const sv=(v==null?'—':String(v));return`<td class="d tce" style="font-size:11px" title="${sv.length>60?sv:''}">${sv.substring(0,80)}</td>`;
    }).join('');return`<tr>${tds}</tr>`;
  }).join('');
  el.innerHTML=`<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:9px"><span class="ctag">${rows.length} rows · ${d.source||'—'} · ${(d.last_updated||'—').substring(0,16)}</span><button class="btn btn-ghost" onclick="loadGsTab('${key}',null)">↻</button></div>
  <div class="to"><div class="tw"><table><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table></div></div>`;
}
function renderCorrMatrix(rows){
  if(!rows.length)return'<div class="ld">No matrix data</div>';
  const tickers=Object.keys(rows[0]).filter(k=>k!=='');
  let h='<div style="overflow-x:auto"><table style="border-collapse:collapse"><tr><th style="width:50px"></th>'+tickers.map(t=>`<th style="padding:3px;font-size:9px;text-align:center;font-family:var(--mono);color:var(--t3)">${t}</th>`).join('')+'</tr>';
  rows.forEach((r,i)=>{h+=`<tr><td style="font-size:9px;padding:2px 6px;font-family:var(--mono);color:var(--t3)">${tickers[i]||''}</td>`;tickers.forEach(t=>{const v=parseFloat(r[t]);const op=Math.abs(isNaN(v)?0:v);const cl=isNaN(v)?'transparent':v>0?`rgba(0,229,160,${op})`:`rgba(255,61,90,${Math.abs(op)})`;h+=`<div class="mc" style="background:${cl}" title="${t}: ${isNaN(v)?'—':v.toFixed(2)}">${isNaN(v)?'—':v.toFixed(2)}</div>`;});h+='</tr>';});h+='</table></div>';return h;
}
function renderClusters(rows){
  if(!rows.length)return'<div class="ld">No cluster data</div>';
  return rows.map(r=>`<div class="cc"><div style="display:flex;justify-content:space-between;align-items:center"><div style="font-family:var(--head);font-size:14px;font-weight:600">${r.Cluster||'Cluster'}</div><span class="bd bdm">${r.Count||0} tickers</span></div><div style="font-size:11px;color:var(--t2);margin-top:4px">${r.Strategy||''}</div><div class="ctt">${(r.Tickers||'').split(',').filter(Boolean).map(t=>`<div class="ctk">${t.trim()}</div>`).join('')}</div></div>`).join('');
}
function renderGauge(row){
  const score=parseFloat(row.Score||50);const pctP=Math.min(100,score);const col=score>=60?'var(--g)':score>=40?'var(--a)':'var(--r)';
  return`<div class="pn" style="max-width:380px"><div class="ph">Policy Environment Score</div><div class="gc"><div class="gn" style="color:${col}">${Math.round(score)}</div><div style="font-size:12px;color:var(--t2);margin-bottom:12px">${row.Rating||'—'}</div><div class="gbo"><div class="gnl" style="left:${pctP}%"></div></div><div class="d" style="font-size:11px;text-align:center;max-width:280px;line-height:1.7;margin-top:10px">${row.Details||'—'}</div><div class="d" style="font-size:10px;margin-top:7px;font-family:var(--mono)">${row.Date||'—'}</div></div></div>`;
}
// ═══ INTELLIGENCE HUB ════════════════════════════════════
async function renderIntelligence(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading…</div>';
  const d=await api('/api/gsheet/intelligence');
  const tabs=[['expert_network','Expert Network',['Date Found','Ticker','Source Type','Title','Key Quote','Score','Severity']],
              ['options_flow','Options Flow',['Date','Ticker','Signals','Calls','Puts','P/C Ratio','Score','Rating']],
              ['fund_filings','Fund Filings',['Detected Date','Fund','Filer Name','Form Type','Filing Date']],
              ['expert_sentiment','Expert Sentiment',['Date','Ticker','Mentions','Score','Rating']]];
  let pills='<div class="ptabs">'+tabs.map(([k,n],i)=>`<div class="pill${i===0?' on':''}" onclick="switchITab('${k}',this)">${n}</div>`).join('')+'</div>';
  let content=tabs.map(([k,name,cols],i)=>{
    const rows=(d[k]||[]).slice(0,30);
    const ths=cols.map(c=>`<th>${c}</th>`).join('');
    const trs=rows.map(r=>`<tr>${cols.map(c=>{const v=r[c];if(c==='Severity'||c==='Rating')return`<td>${badge((String(v||'')).toUpperCase())}</td>`;if(c==='Key Quote'||c==='Title')return`<td class="d tce" style="font-size:11px;font-style:${c==='Key Quote'?'italic':''}" title="${v||''}">${(v||'—').substring(0,80)}</td>`;if(typeof v==='number')return`<td class="mono">${v}</td>`;if(c==='Ticker')return`<td><strong style="font-family:var(--head)">${v||'—'}</strong></td>`;return`<td class="d" style="font-size:11px">${(v||'—').toString().substring(0,40)}</td>`;}).join('')}</tr>`).join('');
    return`<div id="itab-${k}" style="display:${i===0?'':'none'}"><div class="to"><div class="tw"><table><thead><tr>${ths}</tr></thead><tbody>${trs||'<tr><td colspan="7" class="ld">No data</td></tr>'}</tbody></table></div></div></div>`;
  }).join('');
  $('view').innerHTML=pills+content;
}
function switchITab(key,btn){
  ['expert_network','options_flow','fund_filings','expert_sentiment'].forEach(k=>{const el=$('itab-'+k);if(el)el.style.display=k===key?'':'none';});
  document.querySelectorAll('.pill').forEach(p=>p.classList.remove('on'));if(btn)btn.classList.add('on');
}
// ═══ BIOSTATISTICS ═══════════════════════════════════════
async function renderBiostat(){
  const d=S.all.slice().sort((a,b)=>(b.combined_score||0)-(a.combined_score||0));
  const rows=d.map(r=>`<tr onclick="openCo('${r.ticker}')">
    <td><strong style="font-family:var(--head)">${r.ticker}</strong></td>
    <td>${sbar(r.combined_score)}</td><td>${badge(r.sim_signal)}</td>
    <td class="mono">${pct(r.sim_pos_median)}</td>
    <td style="min-width:80px">${r.sim_pos_median?dbar(null,r.sim_pos_median,null):''}</td>
    <td>${badge(r.sim_uncertainty)}</td><td>${badge(r.forensic_tier)}</td>
    <td>${badge(r.kol_signal)}</td><td>${badge(r.site_risk_tier)}</td>
    <td class="d" style="font-size:10px">${r.conditions||'—'}</td>
  </tr>`).join('');
  $('view').innerHTML=`<div style="margin-bottom:13px;font-size:12px;color:var(--t2);line-height:1.7">Monte Carlo simulation (M17) · Trial forensics (M11) · KOL intelligence (M21) · Site analytics (M22).</div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Ticker</th><th>Score</th><th>Sim signal</th><th>PoS median</th><th>Distribution</th><th>Uncertainty</th><th>Forensics</th><th>KOL</th><th>Sites</th><th>Indication</th></tr></thead>
    <tbody>${rows||'<tr><td colspan="10" class="ld">Run modules 11, 17, 21, 22</td></tr>'}</tbody>
  </table></div></div>`;
}
// ═══ M&A RADAR ═══════════════════════════════════════════
async function renderMARadar(){
  const d=S.all.filter(r=>r.ma_tier&&r.ma_tier!=='SPECULATIVE').sort((a,b)=>(b.ma_score||0)-(a.ma_score||0));
  const rows=d.map(r=>`<tr onclick="openCo('${r.ticker}')">
    <td><strong style="font-family:var(--head)">${r.ticker}</strong></td>
    <td>${badge(r.ma_tier)}</td><td class="mono">${r.ma_score||'—'}/120</td>
    <td class="mono ${(r.ma_probability||0)>.35?'g':''}">${pct(r.ma_probability)}</td>
    <td class="d">${r.primary_acquirer||'—'}</td><td>${badge(r.insider_tier)}</td>
    <td class="mono">${r.gs_ma_score||'—'}</td><td>${sbar(r.combined_score)}</td>
    <td class="d" style="font-size:10px">${r.conditions||'—'}</td>
  </tr>`).join('');
  $('view').innerHTML=`<div style="margin-bottom:13px;font-size:12px;color:var(--t2);line-height:1.7">R¹E M9 (collaboration patterns) + GSheet M&A model. <span class="em">Arcellx 109/120 → Gilead · Tourmaline 105/120 → Novartis · Ventyx 92/120 → Eli Lilly</span></div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Ticker</th><th>M&A tier</th><th>M9 score</th><th>P(acq)</th><th>Acquirer</th><th>Insider</th><th>GSheet M&A</th><th>Score</th><th>Indication</th></tr></thead>
    <tbody>${rows||'<tr><td colspan="9" class="ld">Run modules 9 and 15</td></tr>'}</tbody>
  </table></div></div>`;
}
// ═══ CALIBRATION ═════════════════════════════════════════
async function renderCalibration(){
  const d=await api('/api/calibration');const bss=d.bss||{};const outs=d.outcomes||[];
  const bc=(bss.bss||0)>=.1?'g':(bss.bss||0)>=0?'a':'r';
  const orows=outs.slice().reverse().slice(0,30).map(o=>{const b=o.binary_outcome;const ic=(b==1||b=='1')?'g':(b==0||b=='0')?'r':'a';const il=(b==1||b=='1')?'✓':(b==0||b=='0')?'✗':'~';return`<tr><td><strong style="font-family:var(--head)">${o.ticker||'—'}</strong></td><td class="d" style="font-size:10px">${o.outcome_type||'—'}</td><td class="mono d">${o.outcome_date||'—'}</td><td class="mono">${pct(o.r1e_pos_estimate)}</td><td class="${ic}" style="font-size:16px;text-align:center">${il}</td><td class="mono d tce" style="font-size:10px">${(o.source_url||'').substring(0,45)}</td></tr>`;}).join('');
  $('view').innerHTML=`
  <div class="kpi-row">
    <div class="kpi kp-em"><div class="kv ${bc} mono">${nn(bss.bss)?'n/a':bss.bss.toFixed(4)}</div><div class="kl">Brier Skill Score</div></div>
    <div class="kpi"><div class="kv">${d.n_outcomes}</div><div class="kl">Outcomes</div></div>
    <div class="kpi"><div class="kv mono">${nn(bss.brier_score)?'—':bss.brier_score.toFixed(4)}</div><div class="kl">Brier score</div></div>
    <div class="kpi ${bss.is_improving?'kp-g':''}"><div class="kv">${bss.is_improving?'↑ Yes':'→ Flat'}</div><div class="kl">Improving</div></div>
  </div>
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:9px">
    <span class="ctag">Outcome log</span><button class="btn btn-em" onclick="showLogForm()">+ Log outcome</button>
  </div>
  <div id="lf" style="display:none;margin-bottom:13px">
    <div class="pn" style="max-width:440px"><div class="ph">Log binary outcome</div>
      <div style="display:flex;flex-direction:column;gap:8px">
        <div><label class="fl">Ticker</label><input id="lt" class="fi" placeholder="e.g. AVIR"></div>
        <div><label class="fl">Outcome</label><select id="lty" class="fs">
          <option value="CLINICAL_SUCCESS">Clinical success</option><option value="CLINICAL_FAILURE">Clinical failure</option>
          <option value="ACQUISITION">Acquisition</option><option value="FDA_APPROVAL">FDA approval</option>
          <option value="CRL_CMC">CRL (CMC)</option><option value="CRL_EFFICACY">CRL (efficacy)</option>
        </select></div>
        <div><label class="fl">Date</label><input id="ld2" type="date" class="fi" value="${new Date().toISOString().split('T')[0]}"></div>
        <div><label class="fl">Source URL</label><input id="lu" class="fi" placeholder="8-K or press release URL"></div>
        <button class="btn btn-em" onclick="submitLog()">Submit</button>
      </div>
    </div>
  </div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Ticker</th><th>Outcome</th><th>Date</th><th>R¹E PoS</th><th style="text-align:center">Result</th><th>Source</th></tr></thead>
    <tbody>${orows||'<tr><td colspan="6" class="ld">No outcomes yet</td></tr>'}</tbody>
  </table></div></div>`;
}
function showLogForm(){const f=$('lf');if(f)f.style.display=f.style.display==='none'?'':'none';}
async function submitLog(){
  const b={ticker:$('lt').value.trim().toUpperCase(),outcome_type:$('lty').value,outcome_date:$('ld2').value,source_url:$('lu').value.trim()};
  if(!b.ticker){alert('Ticker required');return;}const r=await post('/api/outcome',b);
  if(r.ok){alert('✓ Logged');renderCalibration();}else alert('Error: '+r.error);
}
function quickLog(t){S.view='calibration';$('vt').textContent='Calibration & BSS';document.querySelectorAll('.nb').forEach(x=>x.classList.remove('on'));renderCalibration();setTimeout(()=>{showLogForm();const el=$('lt');if(el)el.value=t;},300);}
// ═══ POLICY ══════════════════════════════════════════════
async function renderPolicy(){
  const d=await api('/api/gsheet/policy');const sc=d.score_row||{};const alerts=d.alerts||[];
  const score=parseFloat(sc.Score||50);const col=score>=60?'var(--g)':score>=40?'var(--a)':'var(--r)';
  $('view').innerHTML=`<div class="pg2"><div class="pn">${renderGauge(sc)}</div>
  <div class="pn"><div class="ph">Interpretation</div>
    <div class="kvr"><span class="kk">≥ 70</span><span class="kvv g">Strongly positive for biotech</span></div>
    <div class="kvr"><span class="kk">50–70</span><span class="kvv b">Neutral / mixed</span></div>
    <div class="kvr"><span class="kk">30–50</span><span class="kvv a">Policy headwinds</span></div>
    <div class="kvr"><span class="kk">&lt; 30</span><span class="kvv r">Adverse environment</span></div>
  </div></div>
  <div style="font-size:9px;font-weight:700;color:var(--t3);text-transform:uppercase;letter-spacing:.1em;margin-bottom:9px;font-family:var(--mono)">Policy Alerts</div>
  ${alerts.map(a=>`<div class="ai"><div class="asd sc-${(a.Impact||'NEUTRAL').toUpperCase()}"></div>
    <div style="flex:1"><div style="font-size:12px;font-weight:500;margin-bottom:2px">${(a.Title||'').substring(0,120)}</div>
      <div class="d" style="font-size:10px">${a.Source||''} · ${a.Published||a.Date||''}</div></div>
    ${badge((a.Impact||'NEUTRAL').toUpperCase())}
    ${a.URL&&a.URL!=='#'?`<a href="${a.URL}" target="_blank" style="color:var(--b);font-size:10px">→</a>`:''}
  </div>`).join('')||'<div class="ld">Connect Google Sheet for policy data</div>'}`;
}
// ═══ PRIVATE TRACKER ══════════════════════════════════════
async function renderPrivate(){
  const priv=JSON.parse(localStorage.getItem('r1e_private')||'[]');
  $('view').innerHTML=`
  <div style="margin-bottom:14px;display:flex;justify-content:space-between;align-items:center">
    <div style="font-size:12px;color:var(--t2);line-height:1.7">Track private biotechs pre-IPO or pre-deal. Star to flag for investment. Manually curated — add companies you discover from clinical trial analysis.</div>
    <button class="btn btn-em" onclick="addPrivate()">+ Add company</button>
  </div>
  <div id="priv-form" style="display:none;margin-bottom:14px">
    <div class="pn" style="max-width:520px"><div class="ph">Add private company</div>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px">
        <div><label class="fl">Company name</label><input id="pc-n" class="fi" placeholder="e.g. Remix Therapeutics"></div>
        <div><label class="fl">Indication</label><input id="pc-i" class="fi" placeholder="e.g. mRNA · Oncology"></div>
        <div><label class="fl">Stage</label><input id="pc-s" class="fi" placeholder="e.g. Series B · Phase 1"></div>
        <div><label class="fl">Lead investors</label><input id="pc-inv" class="fi" placeholder="e.g. A16Z, ARCH"></div>
        <div><label class="fl">Last valuation</label><input id="pc-v" class="fi" placeholder="e.g. $450M"></div>
        <div><label class="fl">IPO / deal timeline</label><input id="pc-t" class="fi" placeholder="e.g. H1 2026"></div>
      </div>
      <div style="margin-bottom:8px"><label class="fl">Why interesting</label><textarea class="na" id="pc-w" style="min-height:60px" placeholder="Clinical signal, mechanism, KOL involvement…"></textarea></div>
      <div style="display:flex;gap:8px">
        <button class="btn btn-em" onclick="savePrivate()">Save</button>
        <button class="btn btn-ghost" onclick="toggleForm('priv-form')">Cancel</button>
      </div>
    </div>
  </div>
  ${priv.length?priv.map((p,i)=>`<div class="priv-card">
    <button class="priv-star${p.starred?' on':''}" onclick="togglePrivateStar(${i})">${p.starred?'★':'☆'}</button>
    <div style="flex:1">
      <div style="display:flex;align-items:center;gap:10px;margin-bottom:3px">
        <strong style="font-family:var(--head);font-size:14px">${p.name||'—'}</strong>
        ${p.stage?`<span class="bd bdm">${p.stage}</span>`:''}
        ${p.value?`<span class="mono" style="font-size:11px;color:var(--t3)">${p.value}</span>`:''}
      </div>
      <div style="font-size:11px;color:var(--t2);margin-bottom:4px">${p.indication||'—'} · ${p.investors||'—'} · Timeline: ${p.timeline||'—'}</div>
      <div style="font-size:11px;color:var(--t3)">${p.why||''}</div>
    </div>
    <button class="btn" onclick="removePrivate(${i})" style="font-size:10px;padding:4px 8px">✕</button>
  </div>`).join(''):'<div class="ld">No private companies tracked yet — add them manually as you discover interesting names from clinical trial analysis.</div>'}`;
}
function addPrivate(){toggleForm('priv-form');}
function savePrivate(){
  const priv=JSON.parse(localStorage.getItem('r1e_private')||'[]');
  priv.unshift({name:$('pc-n').value.trim(),indication:$('pc-i').value.trim(),stage:$('pc-s').value.trim(),investors:$('pc-inv').value.trim(),value:$('pc-v').value.trim(),timeline:$('pc-t').value.trim(),why:$('pc-w').value.trim(),starred:false,added:new Date().toISOString().split('T')[0]});
  localStorage.setItem('r1e_private',JSON.stringify(priv));renderPrivate();toggleForm('priv-form');
}
function togglePrivateStar(i){const p=JSON.parse(localStorage.getItem('r1e_private')||'[]');p[i].starred=!p[i].starred;localStorage.setItem('r1e_private',JSON.stringify(p));renderPrivate();}
function removePrivate(i){const p=JSON.parse(localStorage.getItem('r1e_private')||'[]');p.splice(i,1);localStorage.setItem('r1e_private',JSON.stringify(p));renderPrivate();}
// ═══ RUNNER ══════════════════════════════════════════════
function renderRunner(){
  const mods=[{n:1,name:'Universe builder',d:'CT.gov + EDGAR',t:'~15 min'},{n:2,name:'Options engine',d:'IBKR IV (mkt hours)',t:'~20 min'},{n:3,name:'Composite scorer',d:'0–10 R¹E score',t:'~2 min'},{n:9,name:'M&A radar',d:'Collaboration patterns',t:'~10 min'},{n:10,name:'Insider forensics',d:'Form 4 clusters',t:'~8 min'},{n:11,name:'Trial forensics',d:'Protocol amendments',t:'~15 min'},{n:13,name:'Literature',d:'PubMed CI extraction',t:'~20 min'},{n:14,name:'Regulatory calendar',d:'PDUFA + AdComm',t:'~5 min'},{n:15,name:'Patent IP',d:'Lens.org overlap',t:'~15 min'},{n:17,name:'Trial simulator',d:'Bayesian Monte Carlo',t:'~5 min'},{n:18,name:'Sentiment engine',d:'Conference call NLP',t:'~20 min'},{n:19,name:'Competitive mapper',d:'CT.gov scan',t:'~15 min'},{n:20,name:'Regulatory language',d:'FDA text model',t:'~10 min'},{n:21,name:'KOL intelligence',d:'PubMed author network',t:'~20 min'},{n:22,name:'Site analytics',d:'Facility + geo risk',t:'~15 min'}];
  $('view').innerHTML=`<div style="margin-bottom:14px;font-size:12px;color:var(--t2)">Daily pipeline: <span class="em">1 → 3 → 9–11 → 13–15 → 17–22</span>. Module 2 requires IBKR during market hours.</div>
  <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px">
    <button class="btn btn-em" onclick="fullPipeline()">▶▶ Full pipeline</button>
    <button class="btn btn-g" onclick="post('/api/gsheet/refresh',{}).then(()=>alert('GSheet cache cleared'))">↻ Refresh GSheet</button>
  </div>
  <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:8px">
    ${mods.map(m=>`<div class="pn" style="display:flex;align-items:center;gap:10px;padding:10px 13px"><div style="flex:1"><div style="font-size:12px;font-weight:500;font-family:var(--head)">M${m.n} · ${m.name}</div><div class="d" style="font-size:10px;margin-top:2px">${m.d} · ${m.t}</div></div><button class="btn" onclick="runM(${m.n})">▶</button></div>`).join('')}
  </div>`;
}
// ═══ SETTINGS ════════════════════════════════════════════
function renderSettings(){
  $('view').innerHTML=`<div class="pg2">
    <div class="pn"><div class="ph">Platform</div>
      <div class="kvr"><span class="kk">Version</span><span class="kvv">R¹E v2 · 22 modules + 21 GSheet tabs</span></div>
      <div class="kvr"><span class="kk">Names tracked</span><span class="kvv">${S.all.length}</span></div>
      <div style="margin-top:13px;display:flex;gap:8px;flex-wrap:wrap">
        <button class="btn btn-em" onclick="refresh()">↻ Refresh all</button>
        <button class="btn" onclick="doExport()">⬇ Export CSV</button>
        <button class="btn" onclick="post('/api/gsheet/refresh',{}).then(()=>alert('Cleared'))">Clear GSheet cache</button>
      </div>
    </div>
    <div class="pn"><div class="ph">Google Sheet</div>
      <div class="kvr"><span class="kk">Sheet ID</span><span class="kvv mono d" style="font-size:10px">1U_CCK…P4g</span></div>
      <div class="kvr"><span class="kk">Credentials</span><span class="kvv">Place credentials.json in config/</span></div>
      <div class="kvr"><span class="kk">Cache TTL</span><span class="kvv">15 minutes</span></div>
      <div class="kvr"><span class="kk">Status</span><span id="gs-st" class="kvv d">Checking…</span></div>
    </div>
    <div class="pn" style="grid-column:1/-1"><div class="ph">About</div>
      <p style="font-size:12px;color:var(--t2);line-height:1.9">22-module biopharma intelligence platform + 21-tab Google Sheet integration. 39 analytical signal dimensions.</p>
      <p style="margin-top:12px;font-size:11px;color:var(--t3);font-style:italic">"The Lord created medicines out of the earth, and he that is wise shall not abhor them." — Sirach 38:4</p>
    </div>
  </div>`;
  api('/api/gsheet/status').then(gs=>{const el=$('gs-st');if(el)el.textContent=gs.connected?'Connected (live)':gs.creds_exist?'Credentials found — check permissions':'credentials.json not found — demo mode';}).catch(()=>{});
}

// ═══ UNIVERSE — full list of all tracked companies ═══════════
async function renderUniverse(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading full universe…</div>';
  const all = await api('/api/universe/all').catch(()=>[]);

  const scored   = all.filter(r=>r.scored);
  const unscored = all.filter(r=>!r.scored);
  const manual   = all.filter(r=>r.manual);

  const rows = all.map(r=>`<tr onclick="${r.scored?`openCo('${r.ticker}')`:''}" style="${!r.scored?'opacity:.7':''}">
    <td onclick="event.stopPropagation()" style="white-space:nowrap;padding:6px 8px">
      <button class="ib${r.starred?' on':''}" style="${r.starred?'color:#d97706;opacity:1':'opacity:.25'}"
        onclick="tog('${r.ticker}','starred',${!r.starred})">★</button>
      <button class="ib${r.hotlist?' on':''}" style="${r.hotlist?'color:var(--r);opacity:1':'opacity:.25'}"
        onclick="tog('${r.ticker}','hotlist',${!r.hotlist})">●</button>
    </td>
    <td><strong style="font-size:13px;font-weight:600">${r.ticker}</strong>
        ${r.manual?'<span class="bd bdm" style="font-size:9px;margin-left:4px">manual</span>':''}</td>
    <td style="font-size:11px;color:var(--t2);max-width:200px;overflow:hidden;text-overflow:ellipsis">${r.company||'—'}</td>
    <td style="font-size:10px;color:var(--t3)">${(r.phase||'—').replace('PHASE','P')}</td>
    <td style="font-size:10px;color:var(--t3);max-width:160px;overflow:hidden;text-overflow:ellipsis">${(r.conditions||'—').substring(0,40)}</td>
    <td>${r.scored?sbar(r.r1e_composite):'<span class="bd bdm">not scored</span>'}</td>
    <td class="mono" style="font-size:11px;color:var(--t3)">${r.days_to_catalyst??'—'}${r.days_to_catalyst!=null?'d':''}</td>
    <td>
      ${r.starred?'<span class="bd bg">★ starred</span>':''}
      ${r.hotlist?'<span class="bd br">● hotlist</span>':''}
    </td>
  </tr>`).join('');

  $('view').innerHTML=`
  <div class="cbar">
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
      <span class="ctag">${scored.length} scored · ${unscored.length} unscored · ${manual.length} manual</span>
      <span class="bd bg">${scored.length} with R¹E scores</span>
      <span class="bd bdm">${unscored.length} tracked, not yet scored</span>
    </div>
    <div style="margin-left:auto;display:flex;gap:6px">
      <button class="btn" onclick="toggleForm('uni-add-form')">+ Add company</button>
      <button class="btn btn-primary btn-sm" onclick="runM(1)">▶ Run M1 to discover more</button>
    </div>
  </div>

  <div class="add-form" id="uni-add-form">
    <div style="flex:0 0 90px"><label class="fl">Ticker</label>
      <input id="uni-t" class="inp inp-sm" placeholder="RXRX" style="text-transform:uppercase"></div>
    <div style="flex:1"><label class="fl">Company name</label>
      <input id="uni-c" class="inp inp-sm" placeholder="Recursion Pharmaceuticals"></div>
    <div style="flex:1"><label class="fl">Indication (optional)</label>
      <input id="uni-i" class="inp inp-sm" placeholder="e.g. Oncology, Rare disease"></div>
    <button class="btn btn-primary btn-sm" onclick="addCompany()" style="align-self:flex-end">Add</button>
    <button class="btn btn-sm" onclick="toggleForm('uni-add-form')" style="align-self:flex-end">Cancel</button>
  </div>

  <div style="background:var(--acl);border:1px solid rgba(79,70,229,.15);border-radius:var(--rad2);padding:10px 14px;margin-bottom:12px;font-size:12px;color:var(--ac)">
    <strong>How the universe grows:</strong> Run Module 1 (M1) to automatically discover all Phase 2/3 biotech companies from ClinicalTrials.gov. Currently tracking ${all.length} companies. M1 typically finds 200–800+ names.
  </div>

  <div class="to"><div class="tw"><table>
    <thead><tr>
      <th style="width:52px"></th>
      <th>Ticker</th><th>Company</th><th>Phase</th><th>Indication</th>
      <th>R¹E Score</th><th>Days</th><th>Lists</th>
    </tr></thead>
    <tbody>${rows||'<tr><td colspan="8" class="ld">No companies — run Module 1</td></tr>'}</tbody>
  </table></div></div>`;
}

async function addCompany(){
  const t=($('uni-t')?.value||'').trim().toUpperCase();
  const c=($('uni-c')?.value||'').trim();
  const i=($('uni-i')?.value||'').trim();
  if(!t){alert('Ticker required');return;}
  await post('/api/universe/add',{ticker:t,company_name:c,indication_detail:i});
  await refresh();
  toggleForm('uni-add-form');
  renderUniverse();
}
