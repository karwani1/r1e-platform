// ═══════════════════════════════════════════════════════════════
// APP_FINAL.JS  — Remaining features for 100% completion
// ═══════════════════════════════════════════════════════════════

// ── UNIVERSE STATS BAR ────────────────────────────────────────
async function loadUniverseStats(){
  try {
    const d = await api('/api/universe_stats');
    const bar = $('stats-bar');
    if (!bar || !d.n_total) return;
    bar.innerHTML = `
      <span class="ustat"><span class="uv">${d.n_total}</span> universe</span>
      <span class="usep">·</span>
      <span class="ustat"><span class="uv g">${d.n_above_7}</span> score≥7</span>
      <span class="usep">·</span>
      <span class="ustat"><span class="uv em">${d.n_above_85}</span> IC triggers</span>
      <span class="usep">·</span>
      <span class="ustat"><span class="uv b">${d.n_pos_60}</span> PoS≥60%</span>
      <span class="usep">·</span>
      <span class="ustat"><span class="uv a">${d.n_within_90d}</span> cat≤90d</span>
      <span class="usep">·</span>
      <span class="ustat"><span class="uv r">${d.n_within_30d}</span> cat≤30d</span>
      <span class="usep">·</span>
      <span class="ustat">avg <span class="uv">${d.avg_composite||'—'}</span></span>
      <span class="usep">·</span>
      <span class="ustat">top <span class="uv em">${d.top_ticker||'—'}</span></span>`;
  } catch {}
}

// ── DARK/LIGHT MODE ───────────────────────────────────────────
let _darkMode = false;
function toggleTheme(){
  _darkMode = !_darkMode;
  const r = document.documentElement.style;
  if(_darkMode){
    // Dark mode overlay
    r.setProperty('--bg','#0f0f12');r.setProperty('--bg2','#1a1a1f');
    r.setProperty('--bg3','#242429');r.setProperty('--bg4','#2e2e35');
    r.setProperty('--bg5','#3a3a42');
    r.setProperty('--line','#2a2a32');r.setProperty('--line2','#3a3a45');
    r.setProperty('--tx','#eeeef8');r.setProperty('--t2','#9898b8');r.setProperty('--t3','#55556a');
    $('theme-btn').textContent = '☀';
  } else {
    // Back to light
    ['--bg','--bg2','--bg3','--bg4','--bg5','--line','--line2','--tx','--t2','--t3'].forEach(v=>r.removeProperty(v));
    $('theme-btn').textContent = '🌙';
  }
  localStorage.setItem('r1e_theme', _darkMode ? 'dark' : 'light');
}
function initTheme(){
  const saved = localStorage.getItem('r1e_theme');
  if(saved === 'dark'){ _darkMode = false; toggleTheme(); }
}

// ── KEYBOARD SHORTCUTS ────────────────────────────────────────
// _kbIdx declared in app_core.js
let _kbRows = [];
document.addEventListener('keydown', e => {
  // Don't intercept when typing in inputs
  if(['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName)) return;

  if(e.key === 'Escape'){
    if(S.view === 'company'){ S.view='screener'; render(); }
    return;
  }
  if(e.key === '/' || e.key === 'f'){
    e.preventDefault();
    const si = document.querySelector('.si');
    if(si){ si.focus(); si.select(); }
    return;
  }
  if(e.key === 'r'){ refresh(); return; }
  if(e.key === '1'){ navTo('screener'); return; }
  if(e.key === '2'){ navTo('watchlist'); return; }
  if(e.key === '3'){ navTo('portfolio'); return; }
  if(e.key === '4'){ navTo('calendar'); return; }
  if(e.key === '5'){ navTo('strategy'); return; }
  if(e.key === 'h'){ navTo('health'); return; }

  // Row navigation in screener
  if(S.view === 'screener'){
    const rows = document.querySelectorAll('tbody tr');
    if(!rows.length) return;
    if(e.key === 'j' || e.key === 'ArrowDown'){
      e.preventDefault();
      _kbIdx = Math.min(_kbIdx+1, rows.length-1);
      rows.forEach((r,i)=>r.style.outline=i===_kbIdx?'2px solid var(--em)':'');
      rows[_kbIdx]?.scrollIntoView({block:'nearest'});
    } else if(e.key === 'k' || e.key === 'ArrowUp'){
      e.preventDefault();
      _kbIdx = Math.max(_kbIdx-1, 0);
      rows.forEach((r,i)=>r.style.outline=i===_kbIdx?'2px solid var(--em)':'');
      rows[_kbIdx]?.scrollIntoView({block:'nearest'});
    } else if(e.key === 'Enter' && _kbIdx >= 0){
      rows[_kbIdx]?.click();
    }
  }
});

function navTo(v){
  document.querySelectorAll('.nb').forEach(x=>x.classList.remove('on'));
  document.querySelector(`[data-v="${v}"]`)?.classList.add('on');
  S.view=v;
  const TITLES2={screener:'Screener',watchlist:'Watchlist',portfolio:'Portfolio',
                 calendar:'Catalyst Calendar',strategy:'Strategy Desk',health:'System Health'};
  $('vt').textContent=TITLES2[v]||v;
  render();
}

// Show keyboard shortcuts
function showKeyboardHelp(){
  $('view').innerHTML=`
  <div class="pn" style="max-width:500px">
    <div class="ph">Keyboard shortcuts</div>
    <div class="kvr"><span class="kk mono">j / ↓</span><span class="kvv">Next row in screener</span></div>
    <div class="kvr"><span class="kk mono">k / ↑</span><span class="kvv">Previous row in screener</span></div>
    <div class="kvr"><span class="kk mono">Enter</span><span class="kvv">Open selected company</span></div>
    <div class="kvr"><span class="kk mono">Esc</span><span class="kvv">Back to screener</span></div>
    <div class="kvr"><span class="kk mono">/ or f</span><span class="kvv">Focus search box</span></div>
    <div class="kvr"><span class="kk mono">r</span><span class="kvv">Refresh data</span></div>
    <div class="kvr"><span class="kk mono">1</span><span class="kvv">Go to Screener</span></div>
    <div class="kvr"><span class="kk mono">2</span><span class="kvv">Go to Watchlist</span></div>
    <div class="kvr"><span class="kk mono">3</span><span class="kvv">Go to Portfolio</span></div>
    <div class="kvr"><span class="kk mono">4</span><span class="kvv">Go to Calendar</span></div>
    <div class="kvr"><span class="kk mono">5</span><span class="kvv">Go to Strategy Desk</span></div>
    <div class="kvr"><span class="kk mono">h</span><span class="kvv">Go to Health Check</span></div>
  </div>`;
}

// ── SAVED FILTERS ─────────────────────────────────────────────
let _savedFilters = {};

async function loadSavedFilters(){
  try { _savedFilters = await api('/api/saved_filters'); } catch {}
}

async function saveCurrentFilter(){
  const name = prompt('Save this filter as:');
  if(!name) return;
  await post('/api/saved_filters',{name,fq:S.fq,fph:S.fph,fsi:S.fsi,fls:S.fls,sort_k:S.sort.k});
  await loadSavedFilters();
  alert(`✓ Filter "${name}" saved`);
}

async function applyFilter(name){
  const f = _savedFilters[name];
  if(!f) return;
  S.fq=f.fq||''; S.fph=f.fph||''; S.fsi=f.fsi||''; S.fls=f.fls||'';
  if(f.sort_k) S.sort={k:f.sort_k,d:-1};
  filter(); renderScreener();
}

async function deleteFilter(name){
  await fetch('/api/saved_filters',{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});
  await loadSavedFilters();
  renderSavedFilters();
}

function renderSavedFilters(){
  const names = Object.keys(_savedFilters);
  if(!names.length){
    $('view').innerHTML='<div class="ld">No saved filters yet. Set filters in the screener then click "Save filter".</div>';return;
  }
  $('view').innerHTML=`
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Name</th><th>Query</th><th>Phase</th><th>Signal</th><th>List</th><th>Sort</th><th>Saved</th><th></th></tr></thead>
    <tbody>${names.map(n=>{const f=_savedFilters[n];return`<tr>
      <td><strong>${n}</strong></td>
      <td class="mono d">${f.fq||'—'}</td><td class="d">${f.fph||'All'}</td>
      <td class="d">${f.fsi||'All'}</td><td class="d">${f.fls||'All'}</td>
      <td class="mono d" style="font-size:10px">${f.sort_k||'—'}</td>
      <td class="d" style="font-size:10px">${f.saved||'—'}</td>
      <td><button class="btn" onclick="applyFilter('${n}');navTo('screener')">Apply</button>
          <button class="btn" onclick="deleteFilter('${n}')" style="margin-left:5px">✕</button></td>
    </tr>`;}).join('')}
    </tbody>
  </table></div></div>`;
}

// ── STRADDLE TRACKER ──────────────────────────────────────────
async function renderStraddleTracker(){
  const straddles = await api('/api/straddles');
  const addForm = `
  <div class="pn" id="strad-form" style="display:none;margin-bottom:14px">
    <div class="ph">Add straddle position</div>
    <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;margin-bottom:8px">
      <div><label class="fl">Ticker</label><input id="st-t" class="fi" placeholder="AVIR"></div>
      <div><label class="fl">Catalyst date</label><input id="st-cd" type="date" class="fi"></div>
      <div><label class="fl">Option expiry</label><input id="st-exp" type="date" class="fi"></div>
      <div><label class="fl">N contracts</label><input id="st-n" type="number" class="fi" placeholder="20"></div>
      <div><label class="fl">Call strike $</label><input id="st-ck" type="number" class="fi" placeholder="8.50"></div>
      <div><label class="fl">Put strike $</label><input id="st-pk" type="number" class="fi" placeholder="8.50"></div>
      <div><label class="fl">Call premium $</label><input id="st-cp" type="number" step="0.01" class="fi" placeholder="1.20"></div>
      <div><label class="fl">Put premium $</label><input id="st-pp" type="number" step="0.01" class="fi" placeholder="1.35"></div>
      <div><label class="fl">Notes</label><input id="st-nt" class="fi" placeholder="Phase 3 readout play"></div>
    </div>
    <div style="display:flex;gap:8px">
      <button class="btn btn-em" onclick="saveStraddle()">Save position</button>
      <button class="btn btn-ghost" onclick="toggleForm('strad-form')">Cancel</button>
    </div>
  </div>`;

  const rows = straddles.map(s => {
    const cost = (s.call_premium||0 + s.put_premium||0) * (s.n_contracts||0) * 100;
    const be_up = ((s.call_strike||0) + (s.call_premium||0) + (s.put_premium||0)).toFixed(2);
    const be_dn = ((s.put_strike||0) - (s.call_premium||0) - (s.put_premium||0)).toFixed(2);
    return `<tr>
      <td><strong style="font-family:var(--head)">${s.ticker||'—'}</strong></td>
      <td class="d" style="font-size:10px">${s.entered||'—'}</td>
      <td class="d" style="font-size:10px">${s.catalyst_date||'—'}</td>
      <td class="mono">${s.n_contracts||'—'}</td>
      <td class="mono">$${s.call_strike||'—'} / $${s.put_strike||'—'}</td>
      <td class="mono">${s.call_premium||'—'} / ${s.put_premium||'—'}</td>
      <td class="mono">${cost?money(cost):'—'}</td>
      <td class="mono g">$${be_up}</td>
      <td class="mono r">$${be_dn}</td>
      <td class="d" style="font-size:10px">${s.expiry||'—'}</td>
      <td class="d tce" style="font-size:10px">${s.notes||'—'}</td>
      <td><button class="btn" onclick="closeStraddle('${s.id}')" style="font-size:10px">Close</button></td>
    </tr>`;
  }).join('');

  $('view').innerHTML=`
  <div style="margin-bottom:12px;display:flex;gap:8px;align-items:center">
    <div style="font-size:12px;color:var(--t2)">Track open straddle positions. Breakeven calculated from strikes + premiums.</div>
    <button class="btn btn-em" onclick="toggleForm('strad-form')" style="margin-left:auto">+ Add straddle</button>
  </div>
  ${addForm}
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Ticker</th><th>Entered</th><th>Catalyst</th><th>Contracts</th><th>Strikes C/P</th><th>Premiums C/P</th><th>Total cost</th><th>BE up</th><th>BE down</th><th>Expiry</th><th>Notes</th><th></th></tr></thead>
    <tbody>${rows||'<tr><td colspan="12" class="ld">No straddle positions — add one from the Strategy Desk candidates</td></tr>'}</tbody>
  </table></div></div>`;
}

async function saveStraddle(){
  const r=await post('/api/straddles',{
    ticker:$('st-t')?.value.toUpperCase(),
    catalyst_date:$('st-cd')?.value,expiry:$('st-exp')?.value,
    n_contracts:parseInt($('st-n')?.value),
    call_strike:parseFloat($('st-ck')?.value),put_strike:parseFloat($('st-pk')?.value),
    call_premium:parseFloat($('st-cp')?.value),put_premium:parseFloat($('st-pp')?.value),
    notes:$('st-nt')?.value,
  });
  if(r.ok){renderStraddleTracker();}else alert('Error: '+r.error);
}

async function closeStraddle(id){
  const r=await fetch('/api/straddles',{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify({id})});
  renderStraddleTracker();
}

// ── POSITION ADD UI ───────────────────────────────────────────
async function renderAddPosition(){
  const tickers=S.all.map(r=>`<option value="${r.ticker}">${r.ticker} — ${r.company||''}</option>`).join('');
  $('view').innerHTML=`
  <div class="pn" style="max-width:600px">
    <div class="ph">Add position to portfolio</div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:9px;margin-bottom:12px">
      <div><label class="fl">Ticker</label><select id="ap-t" class="fs"><option value="">Select</option>${tickers}</select></div>
      <div><label class="fl">Strategy</label><select id="ap-s" class="fs">
        <option value="MANUAL">Manual</option>
        <option value="M3_COMPOSITE">M3 Composite</option>
        <option value="M9_MA">M9 M&A</option>
        <option value="M5_VEGA">M5 Vega</option>
        <option value="M10_INSIDER">M10 Insider</option>
      </select></div>
      <div><label class="fl">Position type</label><select id="ap-pt" class="fs">
        <option value="equity">Equity</option>
        <option value="straddle">Straddle</option>
        <option value="call">Calls only</option>
        <option value="put">Puts only</option>
      </select></div>
      <div><label class="fl">Entry price $</label><input id="ap-ep" type="number" step="0.01" class="fi"></div>
      <div><label class="fl">Size % NAV</label><input id="ap-sz" type="number" step="0.1" class="fi" placeholder="3.0"></div>
      <div><label class="fl">Dollar size</label><input id="ap-ds" type="number" class="fi" placeholder="30000"></div>
      <div><label class="fl">Stop loss %</label><input id="ap-sl" type="number" step="1" class="fi" value="-25"></div>
      <div><label class="fl">Take profit %</label><input id="ap-tp2" type="number" step="1" class="fi" value="50"></div>
      <div><label class="fl">Catalyst date</label><input id="ap-cd" type="date" class="fi"></div>
      <div><label class="fl">Entry date</label><input id="ap-ed" type="date" class="fi" value="${new Date().toISOString().split('T')[0]}"></div>
    </div>
    <div style="margin-bottom:9px"><label class="fl">Notes</label><input id="ap-nt" class="fi" placeholder="Thesis summary for this position"></div>
    <div style="display:flex;gap:8px">
      <button class="btn btn-em" onclick="submitPosition()">Add position</button>
      <button class="btn btn-ghost" onclick="renderPortfolio()">Cancel</button>
    </div>
    ${S.all.length?`<div style="margin-top:14px"><div style="font-size:10px;color:var(--t3);margin-bottom:7px">KELLY SIZING GUIDE</div>
    <div class="to"><div class="tw"><table><thead><tr><th>Ticker</th><th>Kelly %</th><th>Cat score</th><th>Days</th></tr></thead>
    <tbody>${S.all.filter(r=>r.gs_kelly_pct).sort((a,b)=>(b.gs_kelly_pct||0)-(a.gs_kelly_pct||0)).slice(0,8).map(r=>`<tr onclick="$('ap-t').value='${r.ticker}';$('ap-sz').value=${((r.gs_kelly_pct||0)*100).toFixed(1)};$('ap-cd').value='${r.catalyst_date||''}'">
      <td><strong style="font-family:var(--head)">${r.ticker}</strong></td>
      <td class="mono em">${((r.gs_kelly_pct||0)*100).toFixed(1)}%</td>
      <td>${s100(r.gs_catalyst_score)}</td>
      <td class="mono d">${r.days_to_catalyst||'—'}d</td>
    </tr>`).join('')}</tbody></table></div></div></div>`:''}
  </div>`;
}

async function submitPosition(){
  const ticker = $('ap-t')?.value;
  if(!ticker){alert('Select a ticker');return;}
  const r=await post('/api/position',{
    ticker,strategy:$('ap-s')?.value,position_type:$('ap-pt')?.value,
    entry_price:parseFloat($('ap-ep')?.value),
    size_pct:parseFloat($('ap-sz')?.value)/100,
    dollar_size:parseFloat($('ap-ds')?.value),
    stop_loss_pct:parseFloat($('ap-sl')?.value)/100,
    take_profit_pct:parseFloat($('ap-tp2')?.value)/100,
    catalyst_date:$('ap-cd')?.value,
    entry_date:$('ap-ed')?.value,
    notes:$('ap-nt')?.value,
  });
  if(r.ok){alert(`✓ Position added for ${ticker}`);await renderPortfolio();}
  else alert('Error: '+r.error);
}

// ── ALERT RULES EDITOR ────────────────────────────────────────
async function renderAlertRules(){
  const rules=await api('/api/alert_rules');
  const tickers=S.all.map(r=>`<option value="${r.ticker}">${r.ticker}</option>`).join('');

  const rows=Object.entries(rules).map(([t,r])=>`<tr>
    <td><strong style="font-family:var(--head)">${t}</strong></td>
    <td class="mono">${r.score_above||'—'}</td>
    <td class="mono">${r.pos_above?pct(r.pos_above):'—'}</td>
    <td class="mono">${r.days_below||'—'}</td>
    <td><span class="bd ${r.dilution_alert?'br':'bdm'}">${r.dilution_alert?'YES':'—'}</span></td>
    <td><span class="bd ${r.ma_alert?'bg':'bdm'}">${r.ma_alert?'YES':'—'}</span></td>
    <td class="d" style="font-size:10px">${r.updated||'—'}</td>
    <td><button class="btn" onclick="deleteAlertRule('${t}')" style="font-size:10px">✕</button></td>
  </tr>`).join('');

  $('view').innerHTML=`
  <div style="margin-bottom:12px;font-size:12px;color:var(--t2);line-height:1.7">
    Set custom alert thresholds per ticker. When the daily pipeline detects a breach, it fires an email alert (requires Module 4 email config).
  </div>
  <div class="pn" style="max-width:540px;margin-bottom:14px">
    <div class="ph">Add alert rule</div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px">
      <div><label class="fl">Ticker</label><select id="ar-t" class="fs"><option value="">Select</option>${tickers}</select></div>
      <div><label class="fl">Alert when score above</label><input id="ar-sa" type="number" step="0.5" class="fi" placeholder="8.0"></div>
      <div><label class="fl">Alert when PoS above</label><input id="ar-pa" type="number" step="0.01" class="fi" placeholder="0.70"></div>
      <div><label class="fl">Alert when days below</label><input id="ar-db" type="number" class="fi" placeholder="30"></div>
      <div style="display:flex;align-items:center;gap:8px;grid-column:1/-1">
        <label style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--t2);cursor:pointer">
          <input type="checkbox" id="ar-dil" style="width:14px;height:14px"> Alert on CRITICAL dilution risk
        </label>
        <label style="display:flex;align-items:center;gap:6px;font-size:12px;color:var(--t2);cursor:pointer;margin-left:14px">
          <input type="checkbox" id="ar-ma" style="width:14px;height:14px"> Alert on HIGH_CONVICTION M&A signal
        </label>
      </div>
    </div>
    <button class="btn btn-em" onclick="saveAlertRule()">Save rule</button>
  </div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Ticker</th><th>Score ></th><th>PoS ></th><th>Days <</th><th>Dilution</th><th>M&A</th><th>Updated</th><th></th></tr></thead>
    <tbody>${rows||'<tr><td colspan="8" class="ld">No alert rules set</td></tr>'}</tbody>
  </table></div></div>`;
}

async function saveAlertRule(){
  const t=$('ar-t')?.value;if(!t){alert('Select ticker');return;}
  await post('/api/alert_rules',{ticker:t,
    score_above:parseFloat($('ar-sa')?.value)||null,
    pos_above:parseFloat($('ar-pa')?.value)||null,
    days_below:parseInt($('ar-db')?.value)||null,
    dilution_alert:$('ar-dil')?.checked||false,
    ma_alert:$('ar-ma')?.checked||false});
  renderAlertRules();
}

async function deleteAlertRule(t){
  await fetch('/api/alert_rules',{method:'DELETE',headers:{'Content-Type':'application/json'},body:JSON.stringify({ticker:t})});
  renderAlertRules();
}

// ── SEC NEWS FEED ─────────────────────────────────────────────
async function renderNewsFeed(ticker){
  if(!ticker){
    const opts=S.all.map(r=>`<option value="${r.ticker}">${r.ticker}</option>`).join('');
    $('view').innerHTML=`<div class="cbar" style="margin-bottom:16px">
      <select class="flt" id="news-t"><option value="">Select ticker</option>${opts}</select>
      <button class="btn btn-em" onclick="renderNewsFeed($('news-t').value)">Load news →</button>
    </div><div class="ld">Select a ticker to see recent SEC filings</div>`;
    return;
  }
  $('view').innerHTML=`<div class="ld"><span class="spin"></span>Fetching SEC filings for ${ticker}…</div>`;
  const d=await api('/api/news/'+ticker);
  const filings=d.filings||[];
  $('view').innerHTML=`
  <div class="cbar" style="margin-bottom:14px">
    <button class="btn btn-ghost" onclick="renderNewsFeed('')">← Back</button>
    <strong style="font-family:var(--head)">${ticker} — Recent SEC Filings (8-K)</strong>
  </div>
  ${d.error?`<div class="ld">Error: ${d.error} (requires internet access)</div>`:''}
  ${filings.map(f=>`<div class="ai">
    <div style="flex:1">
      <div style="display:flex;gap:9px;align-items:center;margin-bottom:3px">
        <span class="bd bdm mono">${f.form_type||'8-K'}</span>
        <span class="d" style="font-size:11px">${f.company||''}</span>
        <span class="d" style="font-size:10px;margin-left:auto;font-family:var(--mono)">${f.filed_at||''}</span>
      </div>
      <div style="font-size:12px;color:var(--t2)">${f.description||'SEC filing'}</div>
    </div>
    ${f.url?`<a href="${f.url}" target="_blank" style="color:var(--b);font-size:10px;white-space:nowrap">→ EDGAR</a>`:''}
  </div>`).join('')||'<div class="ld">No recent 8-K filings found</div>'}`;
}

// ── DEDICATED GSHEET VIEWS ────────────────────────────────────
async function renderIPOPipeline(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading…</div>';
  const d=await api('/api/gsheet/preipo');
  const rows=(d.rows||[]);
  $('view').innerHTML=`
  <div style="margin-bottom:12px;font-size:12px;color:var(--t2)">Private biotechs monitoring S-1 filings, Crunchbase rounds, and FierceBiotech for upcoming IPOs. Updated every 6 hours via GitHub Actions.</div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Date</th><th>Company</th><th>Source</th><th>Stage</th><th>Event date</th><th>Title</th><th></th></tr></thead>
    <tbody>${rows.map(r=>`<tr>
      <td class="d mono" style="font-size:10px">${r.Date||'—'}</td>
      <td><strong>${r.Company||'—'}</strong></td>
      <td class="d" style="font-size:10px">${r.Source||'—'}</td>
      <td>${badge((r.Stage||'').toUpperCase())}</td>
      <td class="d mono" style="font-size:10px">${r['Event Date']||'—'}</td>
      <td class="d tce" style="font-size:11px">${(r.Title||'—').substring(0,70)}</td>
      <td>${r.URL&&r.URL!=='#'?`<a href="${r.URL}" target="_blank" style="color:var(--b);font-size:10px">→</a>`:''}</td>
    </tr>`).join('')||'<tr><td colspan="7" class="ld">No IPO pipeline data — connect Google Sheet</td></tr>'}
    </tbody>
  </table></div></div>`;
}

async function renderHedgeCandidates(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading…</div>';
  const d=await api('/api/gsheet/hedges');
  const rows=d.rows||[];
  // Group by core ticker
  const byTicker={};
  rows.forEach(r=>{const t=r['Core Ticker']||'';if(!byTicker[t])byTicker[t]=[];byTicker[t].push(r);});

  let h=`<div style="margin-bottom:12px;font-size:12px;color:var(--t2)">Top 5 correlated peers from NASDAQ biotech universe (600+ tickers). Use for pair trades and catalyst hedges.</div>`;
  Object.entries(byTicker).forEach(([t,peers])=>{
    h+=`<div class="pn" style="margin-bottom:11px">
      <div class="ph">${t} — hedge candidates</div>
      <div class="to"><div class="tw"><table>
        <thead><tr><th>Rank</th><th>Peer</th><th>Correlation</th><th>Strategy</th><th>Strength</th><th>Note</th></tr></thead>
        <tbody>${peers.map(p=>{
          const c=parseFloat(p.Correlation||0);
          const cc=c>.7?'g':c>.4?'b':c<-.4?'r':'d';
          return`<tr>
            <td class="mono d">${p.Rank||'—'}</td>
            <td><strong>${p['Peer Ticker']||'—'}</strong></td>
            <td class="mono ${cc}">${c.toFixed(2)}</td>
            <td class="d" style="font-size:11px">${p['Hedge Strategy']||'—'}</td>
            <td>${badge((p.Strength||'').toUpperCase())}</td>
            <td class="d" style="font-size:10px">${p.Note||'—'}</td>
          </tr>`;}).join('')}
        </tbody>
      </table></div></div>
    </div>`;
  });
  $('view').innerHTML=h||'<div class="ld">No hedge data — connect Google Sheet</div>';
}

async function renderInstitutional(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading…</div>';
  const d=await api('/api/gsheet/institutional');
  const rows=d.rows||[];
  $('view').innerHTML=`
  <div style="margin-bottom:12px;font-size:12px;color:var(--t2)">13F filings from 274 elite biotech funds. Updated when new filings detected.</div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Date</th><th>Fund</th><th>Filer</th><th>Filing date</th><th></th></tr></thead>
    <tbody>${rows.map(r=>`<tr>
      <td class="d mono" style="font-size:10px">${r.Date||'—'}</td>
      <td><strong>${r.Fund||'—'}</strong></td>
      <td class="d" style="font-size:11px">${r.Filer||'—'}</td>
      <td class="d mono" style="font-size:10px">${r['Filing Date']||'—'}</td>
      <td>${r['SEC URL']?`<a href="${r['SEC URL']}" target="_blank" style="color:var(--b);font-size:10px">→ SEC</a>`:''}</td>
    </tr>`).join('')||'<tr><td colspan="5" class="ld">No institutional data — connect Google Sheet</td></tr>'}
    </tbody>
  </table></div></div>`;
}

async function renderPatentFilings(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading…</div>';
  const d=await api('/api/gsheet/patent_filings');
  const rows=d.rows||[];
  $('view').innerHTML=`
  <div style="margin-bottom:12px;font-size:12px;color:var(--t2)">USPTO and Google Patents — new filings from tracked tickers and competitors. Early signal of new drug candidates.</div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Date</th><th>Ticker</th><th>Company</th><th>Patent title</th><th>Categories</th><th>Filing date</th><th></th></tr></thead>
    <tbody>${rows.map(r=>`<tr>
      <td class="d mono" style="font-size:10px">${r.Date||'—'}</td>
      <td><strong style="font-family:var(--head)">${r.Ticker||'—'}</strong></td>
      <td class="d" style="font-size:10px">${r.Company||'—'}</td>
      <td class="d tce" style="font-size:11px">${(r['Patent Title']||'—').substring(0,60)}</td>
      <td class="d" style="font-size:10px">${r.Categories||'—'}</td>
      <td class="d mono" style="font-size:10px">${r['Filing Date']||'—'}</td>
      <td>${r.URL?`<a href="${r.URL}" target="_blank" style="color:var(--b);font-size:10px">→</a>`:''}</td>
    </tr>`).join('')||'<tr><td colspan="7" class="ld">No patent data — connect Google Sheet</td></tr>'}
    </tbody>
  </table></div></div>`;
}

// ── IBKR CONNECTION TEST ──────────────────────────────────────
async function renderIBKR(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Checking IBKR connection…</div>';
  const h=await api('/api/health');
  const open=h.ibkr_port_open;
  $('view').innerHTML=`
  <div class="pg2">
    <div class="pn">
      <div class="ph">IBKR Connection Status</div>
      <div style="text-align:center;padding:24px 0">
        <div style="font-size:48px;margin-bottom:10px">${open?'✓':'✗'}</div>
        <div style="font-family:var(--head);font-size:20px;font-weight:700;color:${open?'var(--g)':'var(--r)'}">${open?'Connected':'Not connected'}</div>
        <div class="d" style="margin-top:6px;font-size:12px">Port 7496 (TWS API)</div>
      </div>
      ${!open?`<div class="ai crit">
        <div class="asd sc-CRITICAL"></div>
        <div style="font-size:12px;color:var(--t2);line-height:1.7">
          TWS is not running or API is not enabled.<br>
          1. Launch IBKR Trader Workstation<br>
          2. File → Global Configuration → API → Settings<br>
          3. Enable ActiveX and Socket Clients<br>
          4. Set Socket port to 7496<br>
          5. Restart TWS
        </div>
      </div>`:'<div style="font-size:12px;color:var(--g);padding:10px 0">Module 2 (options engine) is ready to run during market hours.</div>'}
    </div>
    <div class="pn">
      <div class="ph">Test live quote (requires IBKR connection)</div>
      <div style="margin-bottom:10px">
        <label class="fl">Ticker to test</label>
        <input id="ibkr-t" class="fi" value="PFE" placeholder="PFE">
      </div>
      <button class="btn btn-em" onclick="testIBKRQuote()">Request live quote</button>
      <div id="ibkr-result" style="margin-top:13px"></div>
    </div>
  </div>
  <div class="pn" style="margin-top:12px">
    <div class="ph">Subscriptions required</div>
    <div class="kvr"><span class="kk">US Securities Snapshot Bundle</span><span class="kvv g">$10/mo — subscribed</span></div>
    <div class="kvr"><span class="kk">OPRA (options data)</span><span class="kvv g">$1.50/mo — subscribed</span></div>
    <div class="kvr"><span class="kk">Port 7496</span><span class="kvv ${open?'g':'r'}">${open?'Open':'Closed'}</span></div>
  </div>`;
}

async function testIBKRQuote(){
  const t=($('ibkr-t')?.value||'PFE').toUpperCase();
  const el=$('ibkr-result');
  el.innerHTML='<div class="ld"><span class="spin"></span>Requesting quote…</div>';
  try {
    // Run a Python snippet via the runner
    const r=await post('/api/run/2',{ticker:t,test:true});
    el.innerHTML=`<div style="font-size:12px;color:var(--t2)">${r.message||'Module 2 started — check terminal for quote output'}</div>`;
  } catch(e) {
    el.innerHTML=`<div class="d" style="font-size:12px">Error: ${e.message}</div>`;
  }
}

// ── HOOK ALL NEW VIEWS ────────────────────────────────────────
const _prevRender3=window.render;
window.render=function(){
  const v=S.view;
  if(v==='straddles')        renderStraddleTracker();
  else if(v==='add_position')renderAddPosition();
  else if(v==='alert_rules') renderAlertRules();
  else if(v==='saved_filters')renderSavedFilters();
  else if(v==='news_feed')   renderNewsFeed(null);
  else if(v==='ipo_pipeline')renderIPOPipeline();
  else if(v==='hedges')      renderHedgeCandidates();
  else if(v==='institutional')renderInstitutional();
  else if(v==='patents')     renderPatentFilings();
  else if(v==='ibkr')        renderIBKR();
  else if(v==='shortcuts')   showKeyboardHelp();
  else _prevRender3();
};

// ── INIT ──────────────────────────────────────────────────────
loadSavedFilters();
loadUniverseStats();
initTheme();
