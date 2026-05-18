// ═══════════════════════════════════════════════════════════════
// ADVANCED VIEWS — price charts, calculators, comparison, FAERS
// ═══════════════════════════════════════════════════════════════

// ── SCORE HISTORY ─────────────────────────────────────────────
async function renderScoreHistory(){
  const hist = await api('/api/score_history');
  const tickers = Object.keys(hist).sort((a,b)=>(hist[b].delta||0)-(hist[a].delta||0));
  
  const rows = tickers.map(t=>{
    const h = hist[t];
    const delta = h.delta;
    const entries = (h.entries||[]);
    const sparkData = entries.map(e=>e.r1e_composite||0);
    return`<tr onclick="openCo('${t}')">
      <td><strong style="font-family:var(--head)">${t}</strong></td>
      <td class="mono">${fix(h.current)}</td>
      <td class="mono ${delta>0?'g':delta<0?'r':'d'}">${delta!=null?(delta>0?'+':'')+delta:'—'}</td>
      <td style="min-width:80px">${miniSparkline(sparkData,'var(--b)')}</td>
      <td class="d" style="font-size:10px">${entries.length} days</td>
      <td class="d" style="font-size:10px">${entries.length>0?entries[entries.length-1].date:'—'}</td>
    </tr>`;
  }).join('');

  $('view').innerHTML=`
  <div style="margin-bottom:13px;font-size:12px;color:var(--t2)">Score delta vs previous run. Updated automatically after each Module 3 run.</div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Ticker</th><th>Current score</th><th>Δ vs prev</th><th>30-day trend</th><th>Data points</th><th>Last update</th></tr></thead>
    <tbody>${rows||'<tr><td colspan="6" class="ld">Run Module 3 to start tracking score history</td></tr>'}</tbody>
  </table></div></div>`;
}

function miniSparkline(data, color){
  if(!data||data.length<2) return'<span class="d">—</span>';
  const w=70,h=20,min=Math.min(...data),max=Math.max(...data),range=max-min||1;
  const pts=data.map((v,i)=>`${(i/(data.length-1))*w},${h-((v-min)/range)*h}`).join(' ');
  return`<svg width="${w}" height="${h}" style="display:block"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.5" stroke-linejoin="round"/></svg>`;
}

// ── INTERACTIVE rNPV CALCULATOR ───────────────────────────────
async function renderRNPVCalc(){
  const tickers = S.all.filter(r=>r.r1e_pos&&r.stock_price).slice(0,20);
  const opts = tickers.map(r=>`<option value="${r.ticker}" ${S.sel===r.ticker?'selected':''}>${r.ticker} — ${r.company||''}</option>`).join('');
  
  $('view').innerHTML=`
  <div class="pg2">
    <div class="pn">
      <div class="ph">rNPV Interactive Calculator</div>
      <div style="margin-bottom:11px"><label class="fl">Select company</label>
        <select class="fs" id="rnpv-t" onchange="updateRNPV()">${opts}</select>
      </div>
      <div style="margin-bottom:11px">
        <label class="fl">PoS estimate: <span id="rnpv-pos-v" class="em mono">—</span></label>
        <input type="range" class="sr" id="rnpv-pos" min="5" max="95" step="1" value="50" oninput="$('rnpv-pos-v').textContent=this.value+'%';calcRNPV()">
      </div>
      <div style="margin-bottom:11px">
        <label class="fl">Peak revenue $M: <span id="rnpv-rev-v" class="em mono">500</span></label>
        <input type="range" class="sr" id="rnpv-rev" min="50" max="5000" step="50" value="500" oninput="$('rnpv-rev-v').textContent='$'+this.value+'M';calcRNPV()">
      </div>
      <div style="margin-bottom:11px">
        <label class="fl">Revenue multiple: <span id="rnpv-mult-v" class="em mono">4×</span></label>
        <input type="range" class="sr" id="rnpv-mult" min="1" max="10" step="0.5" value="4" oninput="$('rnpv-mult-v').textContent=this.value+'×';calcRNPV()">
      </div>
      <div style="margin-bottom:11px">
        <label class="fl">Market penetration %: <span id="rnpv-pen-v" class="em mono">15%</span></label>
        <input type="range" class="sr" id="rnpv-pen" min="1" max="50" step="1" value="15" oninput="$('rnpv-pen-v').textContent=this.value+'%';calcRNPV()">
      </div>
      <div style="margin-bottom:11px">
        <label class="fl">Discount rate %: <span id="rnpv-disc-v" class="em mono">12%</span></label>
        <input type="range" class="sr" id="rnpv-disc" min="5" max="30" step="1" value="12" oninput="$('rnpv-disc-v').textContent=this.value+'%';calcRNPV()">
      </div>
    </div>
    <div class="pn" id="rnpv-result">
      <div class="ph">Output</div>
      <div class="ld">Select a company to calculate</div>
    </div>
  </div>`;
  
  if(tickers.length) updateRNPV();
}

function updateRNPV(){
  const t = ($('rnpv-t')?.value||'').toUpperCase();
  const r = S.all.find(x=>x.ticker===t);
  if(!r) return;
  const pos = r.r1e_pos||0.5;
  const posEl = $('rnpv-pos'); if(posEl) posEl.value = Math.round(pos*100);
  const posV = $('rnpv-pos-v'); if(posV) posV.textContent = Math.round(pos*100)+'%';
  calcRNPV();
}

function calcRNPV(){
  const t = ($('rnpv-t')?.value||'').toUpperCase();
  const r = S.all.find(x=>x.ticker===t);
  if(!r) return;
  
  const pos   = parseFloat($('rnpv-pos')?.value||50)/100;
  const rev   = parseFloat($('rnpv-rev')?.value||500);
  const mult  = parseFloat($('rnpv-mult')?.value||4);
  const pen   = parseFloat($('rnpv-pen')?.value||15)/100;
  const disc  = parseFloat($('rnpv-disc')?.value||12)/100;
  const price = r.stock_price||5;
  const shares = r.shares_m||80;
  
  const peakRevAdj  = rev * pen;
  const successVal  = peakRevAdj * mult * (1/(1+disc)**3);
  const rNPV_base   = pos * successVal;
  const rNPV_bull   = pos*1.2 * successVal*1.3;
  const rNPV_bear   = pos*0.7 * successVal*0.65;
  const mktcap      = price * shares;
  const upside      = ((rNPV_base - mktcap) / mktcap * 100).toFixed(0);
  const priceTarget = (rNPV_base / shares).toFixed(2);
  const impliedPos  = mktcap / successVal;

  const el = $('rnpv-result');
  if(!el) return;
  el.innerHTML=`
  <div class="ph">rNPV — ${t} at ${Math.round(pos*100)}% PoS</div>
  <div class="kvr"><span class="kk">rNPV bull</span><span class="kvv g">$${(rNPV_bull/1000).toFixed(1)}B</span></div>
  <div class="kvr"><span class="kk">rNPV base</span><span class="kvv">$${(rNPV_base/1000).toFixed(1)}B</span></div>
  <div class="kvr"><span class="kk">rNPV bear</span><span class="kvv r">$${(rNPV_bear/1000).toFixed(1)}B</span></div>
  <div class="kvr"><span class="kk">Market cap</span><span class="kvv">$${(mktcap/1000).toFixed(1)}B</span></div>
  <div class="kvr"><span class="kk">Base case upside</span><span class="kvv ${parseFloat(upside)>0?'g':'r'}">${upside}%</span></div>
  <div class="kvr"><span class="kk">Price target</span><span class="kvv em">$${priceTarget}</span></div>
  <div class="kvr"><span class="kk">Current price</span><span class="kvv">$${price.toFixed(2)}</span></div>
  <div class="kvr"><span class="kk">Implied PoS (market)</span><span class="kvv">${(impliedPos*100).toFixed(0)}%</span></div>
  <div class="kvr"><span class="kk">Your PoS estimate</span><span class="kvv em">${Math.round(pos*100)}%</span></div>
  <div class="kvr"><span class="kk">PoS gap</span><span class="kvv ${pos>impliedPos?'g':'r'}">${((pos-impliedPos)*100).toFixed(0)}pp</span></div>
  <div style="margin-top:13px;padding:11px;background:var(--ink3);border-radius:var(--rad);font-size:11px;color:var(--t2);line-height:1.7">
    <strong>Assumptions:</strong> Peak revenue $${rev}M × ${pen*100}% penetration × ${mult}× multiple, discounted ${disc*100}% over 3 years
  </div>`;
}

// ── INTERACTIVE BIOSTAT SIMULATOR ────────────────────────────
async function renderBiostatCalc(){
  $('view').innerHTML=`
  <div class="pg2">
    <div class="pn">
      <div class="ph">Bayesian Trial Simulator</div>
      <p style="font-size:12px;color:var(--t2);margin-bottom:14px;line-height:1.7">
        Interactive version of Module 17. Adjust trial parameters and see the PoS distribution update instantly.
      </p>
      <div style="margin-bottom:11px">
        <label class="fl">Endpoint type</label>
        <select class="fs" id="bs-ep" onchange="calcBiostat()">
          <option value="binary">Binary (response rate)</option>
          <option value="survival">Survival (OS/PFS)</option>
          <option value="continuous">Continuous (biomarker)</option>
        </select>
      </div>
      <div style="margin-bottom:11px">
        <label class="fl">Sample size (n): <span id="bs-n-v" class="em mono">200</span></label>
        <input type="range" class="sr" id="bs-n" min="30" max="1200" step="10" value="200" oninput="$('bs-n-v').textContent=this.value;calcBiostat()">
      </div>
      <div style="margin-bottom:11px">
        <label class="fl">Observed effect size: <span id="bs-eff-v" class="em mono">0.60</span></label>
        <input type="range" class="sr" id="bs-eff" min="0.10" max="0.95" step="0.01" value="0.60" oninput="$('bs-eff-v').textContent=parseFloat(this.value).toFixed(2);calcBiostat()">
      </div>
      <div style="margin-bottom:11px">
        <label class="fl">Historical PoS prior: <span id="bs-prior-v" class="em mono">35%</span></label>
        <input type="range" class="sr" id="bs-prior" min="10" max="80" step="1" value="35" oninput="$('bs-prior-v').textContent=this.value+'%';calcBiostat()">
      </div>
      <div style="margin-bottom:11px">
        <label class="fl">Success threshold: <span id="bs-thr-v" class="em mono">0.40</span></label>
        <input type="range" class="sr" id="bs-thr" min="0.10" max="0.90" step="0.01" value="0.40" oninput="$('bs-thr-v').textContent=parseFloat(this.value).toFixed(2);calcBiostat()">
      </div>
      <div>
        <label class="fl">Alpha (one-sided): <span id="bs-alpha-v" class="em mono">0.025</span></label>
        <input type="range" class="sr" id="bs-alpha" min="0.005" max="0.10" step="0.005" value="0.025" oninput="$('bs-alpha-v').textContent=parseFloat(this.value).toFixed(3);calcBiostat()">
      </div>
    </div>
    <div class="pn" id="bs-result">
      <div class="ph">Simulation output</div>
      <div class="ld">Adjust parameters to simulate</div>
    </div>
  </div>
  <div class="cw" id="bs-chart-wrap" style="display:none">
    <div class="ph">Posterior PoS distribution (Monte Carlo)</div>
    <canvas id="bs-chart" height="160"></canvas>
  </div>`;
  calcBiostat();
}

function calcBiostat(){
  const n     = parseInt($('bs-n')?.value||200);
  const eff   = parseFloat($('bs-eff')?.value||0.60);
  const prior = parseFloat($('bs-prior')?.value||35)/100;
  const thr   = parseFloat($('bs-thr')?.value||0.40);
  const alpha = parseFloat($('bs-alpha')?.value||0.025);
  const ep    = $('bs-ep')?.value||'binary';

  // Bayesian posterior update (Beta-Binomial for binary)
  // Prior: Beta(a0, b0) where a0/b0 reflects prior belief
  const a0 = prior * 20, b0 = (1-prior) * 20;  // equivalent sample size = 20
  const successes = Math.round(n * eff);
  const failures  = n - successes;
  const a1 = a0 + successes;
  const b1 = b0 + failures;
  
  // Posterior mean and CI
  const postMean = a1 / (a1 + b1);
  const postVar  = (a1 * b1) / ((a1+b1)**2 * (a1+b1+1));
  const postSD   = Math.sqrt(postVar);
  const ci90lo   = Math.max(0, postMean - 1.645*postSD);
  const ci90hi   = Math.min(1, postMean + 1.645*postSD);
  
  // PoS = P(true_eff > threshold) — approximate via normal
  const z = (postMean - thr) / postSD;
  const pos_est = Math.min(0.99, Math.max(0.01, normalCDF(z)));
  
  // Statistical power (frequentist for reference)
  const se = Math.sqrt(eff*(1-eff)/n);
  const z_power = (eff - thr) / se - 1.645;
  const power = normalCDF(z_power);
  
  // Min n for 80% power
  const n_needed = Math.ceil(((1.645 + 0.842)**2 * eff*(1-eff)) / ((eff-thr)**2));
  
  const posColor = pos_est>=0.7?'var(--g)':pos_est>=0.5?'var(--b)':'var(--r)';
  const el = $('bs-result');
  if(el) el.innerHTML=`
  <div class="ph">Results</div>
  <div style="text-align:center;margin-bottom:14px">
    <div style="font-family:var(--head);font-size:42px;font-weight:800;color:${posColor};line-height:1">${(pos_est*100).toFixed(1)}%</div>
    <div class="d" style="font-size:10px;margin-top:4px">Bayesian PoS</div>
  </div>
  ${dbar(ci90lo, postMean, ci90hi)}
  <div class="d" style="font-size:10px;margin-bottom:11px">${(ci90lo*100).toFixed(0)}% — ${(postMean*100).toFixed(0)}% — ${(ci90hi*100).toFixed(0)}% (90% CI)</div>
  <div class="kvr"><span class="kk">Posterior mean</span><span class="kvv" style="color:${posColor}">${(postMean*100).toFixed(1)}%</span></div>
  <div class="kvr"><span class="kk">vs threshold</span><span class="kvv">${thr*100}%</span></div>
  <div class="kvr"><span class="kk">90% CI</span><span class="kvv">[${(ci90lo*100).toFixed(0)}% – ${(ci90hi*100).toFixed(0)}%]</span></div>
  <div class="kvr"><span class="kk">Statistical power</span><span class="kvv ${power<0.8?'r':'g'}">${(power*100).toFixed(0)}%</span></div>
  <div class="kvr"><span class="kk">Min n (80% power)</span><span class="kvv ${n<n_needed?'r':'g'}">${n_needed} ${n<n_needed?'⚠ UNDERPOWERED':''}</span></div>
  <div class="kvr"><span class="kk">Current n</span><span class="kvv">${n}</span></div>
  <div class="kvr"><span class="kk">Observed effect</span><span class="kvv">${(eff*100).toFixed(0)}%</span></div>
  <div class="kvr"><span class="kk">Prior</span><span class="kvv">${(prior*100).toFixed(0)}%</span></div>`;
  
  drawBsDist(postMean, postSD, thr);
}

function normalCDF(z){
  const t=1/(1+0.2316419*Math.abs(z));
  const poly=t*(0.319381530+t*(-0.356563782+t*(1.781477937+t*(-1.821255978+t*1.330274429))));
  const p=1-0.3989422803*Math.exp(-z*z/2)*poly;
  return z>=0?p:1-p;
}

function drawBsDist(mean, sd, thr){
  const wrap = $('bs-chart-wrap'); if(wrap) wrap.style.display='';
  const ctx = document.getElementById('bs-chart'); if(!ctx) return;
  if(window._bsChart) window._bsChart.destroy();
  const xs=[], success=[], fail=[];
  for(let i=0;i<=100;i++){
    const x=i/100; xs.push((x*100).toFixed(0)+'%');
    const y=Math.exp(-((x-mean)**2)/(2*sd**2))/(sd*Math.sqrt(2*Math.PI));
    if(x>=thr){success.push(y);fail.push(0);}
    else{success.push(0);fail.push(y);}
  }
  window._bsChart=new Chart(ctx,{type:'bar',
    data:{labels:xs,datasets:[
      {data:success,backgroundColor:'rgba(22,163,74,.35)',borderWidth:0,label:'Above threshold'},
      {data:fail,backgroundColor:'rgba(220,38,38,.2)',borderWidth:0,label:'Below threshold'},
    ]},
    options:{responsive:true,plugins:{legend:{display:false}},
      scales:{x:{ticks:{maxTicksLimit:10,color:'#9898a0',font:{size:9}},grid:{display:false}},
               y:{display:false}}}});
}

// ── COMPARISON VIEW ───────────────────────────────────────────
async function renderComparison(){
  $('view').innerHTML=`
  <div class="cbar" style="margin-bottom:16px">
    <input class="si" id="cmp-a" placeholder="First ticker (e.g. AVIR)" style="width:160px">
    <input class="si" id="cmp-b" placeholder="Second ticker (e.g. NGNE)" style="width:160px">
    <button class="btn btn-em" onclick="doCompare()">Compare →</button>
  </div>
  <div id="cmp-result"><div class="ld">Enter two tickers to compare side-by-side</div></div>`;
}

async function doCompare(){
  const a=($('cmp-a')?.value||'').trim().toUpperCase();
  const b=($('cmp-b')?.value||'').trim().toUpperCase();
  if(!a||!b){alert('Enter both tickers');return;}
  const el=$('cmp-result');
  el.innerHTML='<div class="ld"><span class="spin"></span>Loading…</div>';
  const d=await api(`/api/compare?tickers=${a},${b}`);
  
  const dims=[
    ['r1e_composite','Score','scores',null,10],
    ['r1e_pos_estimate','R¹E PoS','scores',true,1,'pct'],
    ['implied_pos_no_ma','Mkt PoS','scores',null,1,'pct'],
    ['pos_gap','PoS Gap','scores',true,1,'pct'],
    ['days_to_catalyst','Days to cat','scores',false,null],
    ['stock_price','Price','scores',null,2,'$'],
    ['cash_m','Cash $M','scores',true,0],
    ['composite_forensic_score','Forensics score','forensics',true,10],
    ['pos_median','Sim PoS','simulation',true,1,'pct'],
    ['literature_score','Literature score','literature',true,10],
    ['total_score','M&A score','ma',true,120],
    ['kol_signal','KOL signal','kol',null,null,'badge'],
    ['site_quality_score','Site quality','sites',true,10],
    ['approval_probability','Approval prob','reg_language',true,1,'pct'],
  ];

  const dA=d[a]||{}, dB=d[b]||{};
  function getVal(data, src, key){
    return (data[src]||{})[key];
  }
  function fmt(v, fmt_type, precision, max){
    if(v===null||v===undefined||isNaN(v)) return'<span class="d">—</span>';
    if(fmt_type==='pct') return`<span class="mono">${(v*100).toFixed(0)}%</span>`;
    if(fmt_type==='$') return`<span class="mono">$${parseFloat(v).toFixed(precision)}</span>`;
    if(fmt_type==='badge') return badge(v);
    return`<span class="mono">${parseFloat(v).toFixed(precision||1)}${max?'/'+max:''}</span>`;
  }
  function winner(va,vb,higher_is_better){
    if(va===null||vb===null||higher_is_better===null) return['',''];
    const av=parseFloat(va), bv=parseFloat(vb);
    if(isNaN(av)||isNaN(bv)) return['',''];
    if(higher_is_better) return av>bv?['em','']:['','em'];
    return av<bv?['em','']:['','em'];
  }

  const rows=dims.map(([key,label,src,hib,max,ft])=>{
    const va=getVal(dA,src,key), vb=getVal(dB,src,key);
    const [wa,wb]=winner(va,vb,hib);
    return`<tr>
      <td class="d" style="font-size:11px">${label}</td>
      <td class="${wa}">${fmt(va,ft,key==='stock_price'?2:1,max)}</td>
      <td class="${wb}">${fmt(vb,ft,key==='stock_price'?2:1,max)}</td>
    </tr>`;
  }).join('');

  const mA=dA.manual||{}, mB=dB.manual||{};
  el.innerHTML=`
  <div class="to"><div class="tw"><table>
    <thead><tr>
      <th style="width:180px">Dimension</th>
      <th style="width:180px;font-size:13px;font-family:var(--head);color:var(--tx)">${a}</th>
      <th style="width:180px;font-size:13px;font-family:var(--head);color:var(--tx)">${b}</th>
    </tr></thead>
    <tbody>
      ${rows}
      <tr><td class="d" style="font-size:11px">Thesis</td>
        <td class="d" style="font-size:10px;white-space:normal">${mA.thesis_summary||'—'}</td>
        <td class="d" style="font-size:10px;white-space:normal">${mB.thesis_summary||'—'}</td>
      </tr>
      <tr><td class="d" style="font-size:11px">Conviction</td>
        <td>${badge(mA.conviction)}</td>
        <td>${badge(mB.conviction)}</td>
      </tr>
    </tbody>
  </table></div></div>
  <div style="display:flex;gap:10px;margin-top:12px">
    <button class="btn" onclick="openCo('${a}')">→ Full detail: ${a}</button>
    <button class="btn" onclick="openCo('${b}')">→ Full detail: ${b}</button>
  </div>`;
}

// ── COMPETITOR READOUT TRACKER ────────────────────────────────
async function renderCompetitorTracker(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Loading competitor readouts…</div>';
  const risks=await api('/api/competitor_readouts');
  
  const m19=risks.filter(r=>r.source!=='gsheet');
  const gs=risks.filter(r=>r.source==='gsheet');
  
  const rows=m19.map(r=>`<tr onclick="${r.our_ticker?`openCo('${r.our_ticker}')`:''}">
    <td><strong style="font-family:var(--head)">${r.our_ticker||'—'}</strong></td>
    <td class="mono ${(r.days_to_our_cat||999)<=30?'r':(r.days_to_our_cat||999)<=90?'a':''}">${r.days_to_our_cat||'—'}d</td>
    <td class="d">${r.competitor_drug||'—'}</td>
    <td class="mono r">${r.competitor_days_ahead||'—'}d earlier</td>
    <td>${badge(r.competitive_tier)}</td>
    <td class="d" style="font-size:10px">${r.indication||'—'}</td>
    <td>${sbar(r.our_composite)}</td>
  </tr>`).join('');

  const gsRows=gs.slice(0,20).map(r=>`<div class="ai">
    <div class="asd sc-${(r.sentiment||'NEUTRAL').toUpperCase()}"></div>
    <div style="flex:1">
      <div style="display:flex;gap:9px;align-items:center;margin-bottom:3px">
        ${r.our_ticker?`<strong style="font-family:var(--head)">${r.our_ticker}</strong>`:''}
        <span class="d" style="font-size:11px">vs ${r.competitor||'—'}</span>
        ${badge((r.sentiment||'NEUTRAL').toUpperCase())}
        ${r.impact_score?`<span class="mono" style="font-size:11px">Impact: ${r.impact_score}</span>`:''}
      </div>
      <div style="font-size:12px;color:var(--t2)">${(r.news||'').substring(0,100)}</div>
      ${r.expected?`<div class="d" style="font-size:11px;margin-top:2px">Expected: ${r.expected}</div>`:''}
    </div>
  </div>`).join('');

  $('view').innerHTML=`
  ${m19.length?`
  <div style="font-size:9px;font-weight:700;color:var(--t3);text-transform:uppercase;letter-spacing:.12em;margin-bottom:9px;font-family:var(--mono)">M19 Timing Risk Detection</div>
  <div class="to" style="margin-bottom:14px"><div class="tw"><table>
    <thead><tr><th>Our ticker</th><th>Our catalyst</th><th>Competitor drug</th><th>Reads out</th><th>Our tier</th><th>Indication</th><th>Our score</th></tr></thead>
    <tbody>${rows||'<tr><td colspan="7" class="ld">No timing risks detected</td></tr>'}</tbody>
  </table></div></div>`:''}
  ${gs.length?`
  <div style="font-size:9px;font-weight:700;color:var(--t3);text-transform:uppercase;letter-spacing:.12em;margin-bottom:9px;font-family:var(--mono)">GSheet Competitor Impact Feed</div>
  ${gsRows}`:''}
  ${!m19.length&&!gs.length?'<div class="ld">No competitor data — run Module 19 and check Google Sheet connection</div>':''}`;
}

// ── GLOBAL NOTES SEARCH ───────────────────────────────────────
async function renderNotesSearch(){
  $('view').innerHTML=`
  <div class="cbar" style="margin-bottom:16px">
    <input class="si" id="notes-q" placeholder="Search all diligence notes…" style="width:300px"
      oninput="searchNotes(this.value)">
  </div>
  <div id="notes-results"><div class="ld">Type to search across all company notes</div></div>`;
}

let _notesTimer;
function searchNotes(q){
  clearTimeout(_notesTimer);
  _notesTimer=setTimeout(async()=>{
    if(q.length<2){$('notes-results').innerHTML='<div class="ld">Type at least 2 characters</div>';return;}
    const results=await api('/api/notes/search?q='+encodeURIComponent(q));
    if(!results.length){$('notes-results').innerHTML='<div class="ld">No notes matching "'+q+'"</div>';return;}
    $('notes-results').innerHTML=results.map(r=>`<div class="ai" onclick="openCo('${r.ticker}')">
      <div style="flex:1">
        <div style="display:flex;gap:9px;align-items:center;margin-bottom:3px">
          <strong style="font-family:var(--head)">${r.ticker}</strong>
          ${badge(r.type)}
          <span class="d" style="font-size:10px;font-family:var(--mono)">${r.timestamp||''}</span>
        </div>
        <div style="font-size:12px;color:var(--t2);line-height:1.6">${highlightMatch(r.text,q)}</div>
      </div>
    </div>`).join('');
  },250);
}

function highlightMatch(text,q){
  const esc=q.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  return text.replace(new RegExp(`(${esc})`,'gi'),'<mark style="background:rgba(184,255,0,.25);color:var(--em);border-radius:2px">$1</mark>');
}

// ── FAERS ADVERSE EVENTS ──────────────────────────────────────
async function renderFAERS(){
  const tickers=S.all.map(r=>r.ticker);
  const opts=tickers.map(t=>`<option>${t}</option>`).join('');
  $('view').innerHTML=`
  <div style="margin-bottom:13px;font-size:12px;color:var(--t2);line-height:1.7">FDA FAERS adverse event database. Queries the free openFDA API for post-market safety signals on each drug. Relevant for predicting CRL risk on safety grounds.</div>
  <div class="cbar" style="margin-bottom:16px">
    <select class="flt" id="faers-t"><option value="">Select ticker</option>${opts}</select>
    <button class="btn btn-em" onclick="loadFAERS()">Load FAERS data</button>
  </div>
  <div id="faers-result"><div class="ld">Select a ticker to query FDA adverse event database</div></div>`;
}

async function loadFAERS(){
  const t=($('faers-t')?.value||'').toUpperCase();
  if(!t){alert('Select a ticker');return;}
  const el=$('faers-result');
  el.innerHTML='<div class="ld"><span class="spin"></span>Querying FDA FAERS database…</div>';
  const d=await api('/api/faers/'+t);
  if(d.error){el.innerHTML=`<div class="ld">Could not load FAERS data: ${d.error}</div>`;return;}
  
  const aes=d.top_adverse_events||[];
  const maxCount=Math.max(...aes.map(a=>a.count||0),1);
  
  el.innerHTML=`
  <div class="pn" style="max-width:600px">
    <div class="ph">FAERS data — ${t} (${d.drug||'—'})</div>
    <div class="kvr"><span class="kk">Total adverse event reports</span><span class="kvv">${(d.total_reports||0).toLocaleString()}</span></div>
    <div style="margin-top:12px;font-size:10px;font-weight:700;color:var(--t3);text-transform:uppercase;letter-spacing:.1em;margin-bottom:8px">Top reported adverse events</div>
    ${aes.map(ae=>{
      const pct_bar=Math.round((ae.count/maxCount)*100);
      const sev_col=ae.count>1000?'var(--r)':ae.count>200?'var(--a)':'var(--g)';
      return`<div style="margin-bottom:7px">
        <div style="display:flex;justify-content:space-between;font-size:11px;margin-bottom:3px">
          <span style="color:var(--t2)">${ae.reaction||'—'}</span>
          <span class="mono" style="color:${sev_col}">${(ae.count||0).toLocaleString()}</span>
        </div>
        <div class="hb"><div class="hbf" style="width:${pct_bar}%;background:${sev_col}"></div></div>
      </div>`;
    }).join('')}
    <div style="margin-top:12px;font-size:10px;color:var(--t3)">Source: openFDA drug/event.json — counts are spontaneous reports, not incidence rates. Higher counts in small-market drugs may indicate heightened post-market scrutiny.</div>
  </div>`;
}

// ── MOMENTUM / PRICE DATA ─────────────────────────────────────
function renderMomentum(){
  const d=S.all.sort((a,b)=>(b.combined_score||0)-(a.combined_score||0));
  const hist={}; // Will be populated from score_history
  api('/api/score_history').then(h=>{
    const rows=d.map(r=>{
      const h_data=(h[r.ticker]||{});
      const delta=h_data.delta;
      const entries=h_data.entries||[];
      const spark=entries.map(e=>e.r1e_composite||0);
      const r1eDelta=delta!=null?`<span class="mono ${delta>0?'g':delta<0?'r':'d'}">${delta>0?'+':''}${delta}</span>`:'<span class="d">—</span>';
      return`<tr onclick="openCo('${r.ticker}')">
        <td><strong style="font-family:var(--head)">${r.ticker}</strong></td>
        <td>${sbar(r.combined_score)}</td>
        <td>${r1eDelta}</td>
        <td style="min-width:70px">${miniSparkline(spark,'var(--b)')}</td>
        <td class="mono ${(r.r1e_pos||0)>.55?'g':'r'}">${pct(r.r1e_pos)}</td>
        <td class="mono ${gc(r.pos_gap)}">${spct(r.pos_gap)}</td>
        <td class="mono d">${r.stock_price?'$'+r.stock_price.toFixed(2):'—'}</td>
        <td class="mono ${(r.days_to_catalyst||999)<=30?'r':(r.days_to_catalyst||999)<=90?'a':''}">${r.days_to_catalyst??'—'}d</td>
        <td>${badge(r.gs_dilution_risk)}</td>
        <td class="mono d">${r.gs_short_float?r.gs_short_float.toFixed(0)+'%':'—'}</td>
      </tr>`;
    }).join('');
    const el=$('momentum-tbody'); if(el) el.innerHTML=rows;
  });
  $('view').innerHTML=`
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Ticker</th><th>Score</th><th>Score Δ</th><th>Trend</th><th>R¹E PoS</th><th>Gap</th><th>Price</th><th>Days</th><th>Dilution</th><th>Short%</th></tr></thead>
    <tbody id="momentum-tbody"><tr><td colspan="10" class="ld"><span class="spin"></span>Loading…</td></tr></tbody>
  </table></div></div>`;
}

// ── HOOK NEW VIEWS INTO ROUTER ────────────────────────────────
const _origRender = render;
window.render = function(){
  const v=S.view;
  if(v==='score_history') renderScoreHistory();
  else if(v==='rnpv_calc') renderRNPVCalc();
  else if(v==='biostat_calc') renderBiostatCalc();
  else if(v==='compare') renderComparison();
  else if(v==='comp_tracker') renderCompetitorTracker();
  else if(v==='notes_search') renderNotesSearch();
  else if(v==='faers') renderFAERS();
  else if(v==='momentum') renderMomentum();
  else _origRender();
};

// ═══════════════════════════════════════════════════════════════
// SYSTEM HEALTH CHECK
// ═══════════════════════════════════════════════════════════════
async function renderHealth(){
  $('view').innerHTML='<div class="ld"><span class="spin"></span>Checking system status…</div>';
  const d = await api('/api/health');
  const mods = d.modules||{};
  const gs   = d.gsheet||{};

  const modRows = Object.entries(mods).sort((a,b)=>parseInt(a[0])-parseInt(b[0])).map(([n,m])=>{
    const fresh = m.fresh;
    const stale = m.stale;
    const col   = !m.last_run?'r':stale?'a':fresh?'g':'dim';
    return`<tr>
      <td class="mono" style="width:40px">${n}</td>
      <td>${m.name||'—'}</td>
      <td class="mono d" style="font-size:10px">${m.file||'—'}</td>
      <td class="mono ${col}">${m.last_run||'Never'}</td>
      <td class="mono ${col}">${m.age_hours!=null?m.age_hours+'h':'—'}</td>
      <td class="mono">${m.rows||0}</td>
      <td><span class="bd ${!m.last_run?'br':stale?'ba':fresh?'bg':'bdm'}">${!m.last_run?'NOT RUN':stale?'STALE':fresh?'FRESH':'OK'}</span></td>
    </tr>`;
  }).join('');

  const freshGS = Object.values(gs).filter(t=>t.fresh).length;
  const totalGS = Object.keys(gs).length;
  const gsPct = totalGS ? Math.round(freshGS/totalGS*100) : 0;

  $('view').innerHTML=`
  <div class="kpi-row">
    <div class="kpi ${d.ibkr_port_open?'kp-g':'kp-r'}">
      <div class="kv">${d.ibkr_port_open?'✓ Open':'✗ Closed'}</div>
      <div class="kl">IBKR port 7496</div>
    </div>
    <div class="kpi ${gsPct>80?'kp-g':gsPct>40?'kp-a':'kp-r'}">
      <div class="kv">${freshGS}/${totalGS}</div>
      <div class="kl">GSheet tabs fresh</div>
    </div>
    <div class="kpi">
      <div class="kv">${Object.values(mods).filter(m=>m.fresh).length}/${Object.keys(mods).length}</div>
      <div class="kl">Modules fresh (&lt;25h)</div>
    </div>
    <div class="kpi">
      <div class="kv mono" style="font-size:13px">${d.as_of?.substring(0,16)||'—'}</div>
      <div class="kl">System time</div>
    </div>
  </div>

  ${!d.ibkr_port_open?`<div class="ai crit" style="margin-bottom:12px">
    <div class="asd sc-HIGH"></div>
    <div>IBKR TWS not running on port 7496 — Module 2 (options engine) will fail. Launch TWS and enable API on port 7496.</div>
  </div>`:''}

  <div style="font-size:9px;font-weight:700;color:var(--t3);text-transform:uppercase;letter-spacing:.12em;margin-bottom:9px;font-family:var(--mono)">Module data freshness</div>
  <div class="to" style="margin-bottom:14px"><div class="tw"><table>
    <thead><tr><th>M#</th><th>Module</th><th>Output file</th><th>Last run</th><th>Age</th><th>Rows</th><th>Status</th></tr></thead>
    <tbody>${modRows}</tbody>
  </table></div></div>

  <div style="font-size:9px;font-weight:700;color:var(--t3);text-transform:uppercase;letter-spacing:.12em;margin-bottom:9px;font-family:var(--mono)">Google Sheet cache (${freshGS}/${totalGS} tabs fresh)</div>
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Tab</th><th>Name</th><th>Age (min)</th><th>Status</th></tr></thead>
    <tbody>${Object.entries(gs).map(([k,t])=>`<tr>
      <td class="mono d" style="font-size:10px">${k}</td>
      <td class="d" style="font-size:11px">${t.name||k}</td>
      <td class="mono">${t.age_min??'—'}</td>
      <td><span class="bd ${t.fresh?'bg':'ba'}">${t.fresh?'FRESH':'STALE'}</span></td>
    </tr>`).join('')}
    </tbody>
  </table></div></div>`;
}

// ═══════════════════════════════════════════════════════════════
// EMAIL CONFIG
// ═══════════════════════════════════════════════════════════════
async function renderEmailConfig(){
  const cfg = await api('/api/email_config');
  $('view').innerHTML=`
  <div class="pg2">
    <div class="pn">
      <div class="ph">Alert Email Configuration</div>
      <div style="margin-bottom:10px"><label class="fl">Recipients (comma-separated)</label>
        <textarea class="na" id="em-recip" style="min-height:60px">${(cfg.recipients||[]).join(', ')}</textarea>
      </div>
      <div style="margin-bottom:10px"><label class="fl">SMTP host</label>
        <input id="em-host" class="fi" value="${cfg.smtp_host||'smtp.gmail.com'}">
      </div>
      <div style="margin-bottom:10px"><label class="fl">SMTP port</label>
        <input id="em-port" class="fi" type="number" value="${cfg.smtp_port||587}">
      </div>
      <div style="margin-bottom:10px"><label class="fl">From address</label>
        <input id="em-from" class="fi" value="${cfg.from_email||''}" placeholder="alerts@yourdomain.com">
      </div>
      <div style="margin-bottom:10px"><label class="fl">App password (Gmail)</label>
        <input id="em-pass" class="fi" type="password" value="${cfg.password||''}" placeholder="Gmail app password">
      </div>
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px">
        <input type="checkbox" id="em-enabled" ${cfg.enabled?'checked':''} style="width:16px;height:16px">
        <label for="em-enabled" style="font-size:12px;color:var(--t2)">Enable daily digest emails</label>
      </div>
      <div style="display:flex;gap:8px">
        <button class="btn btn-em" onclick="saveEmailCfg()">Save config</button>
        <button class="btn" onclick="testEmail()">Send test</button>
      </div>
    </div>
    <div class="pn">
      <div class="ph">Digest schedule</div>
      <div class="kvr"><span class="kk">Daily digest</span><span class="kvv">06:30 Dubai (UTC+4)</span></div>
      <div class="kvr"><span class="kk">Intraday alerts</span><span class="kvv">On signal fire</span></div>
      <div class="kvr"><span class="kk">IC trigger</span><span class="kvv">Score ≥ 8.5 + new</span></div>
      <div style="margin-top:13px;font-size:11px;color:var(--t2);line-height:1.7">
        Gmail setup: <strong>myaccount.google.com → Security → App passwords</strong>. Create one for "R¹E Scanner". Use that 16-char password here, not your regular Gmail password.
      </div>
    </div>
  </div>`;
}

async function saveEmailCfg(){
  const recips = ($('em-recip')?.value||'').split(',').map(s=>s.trim()).filter(Boolean);
  const r = await post('/api/email_config',{
    recipients: recips,
    smtp_host: $('em-host')?.value||'smtp.gmail.com',
    smtp_port: parseInt($('em-port')?.value||587),
    from_email: $('em-from')?.value||'',
    password: $('em-pass')?.value||'',
    enabled: $('em-enabled')?.checked||false,
  });
  alert(r.message||'Saved');
}
async function testEmail(){ alert('Test email queued — run Module 4 manually to trigger: python3.11 run_scanner.py --module 4 --once'); }

// ═══════════════════════════════════════════════════════════════
// BACKUP / RESTORE
// ═══════════════════════════════════════════════════════════════
async function renderBackup(){
  $('view').innerHTML=`
  <div class="pg2">
    <div class="pn">
      <div class="ph">Backup user data</div>
      <p style="font-size:12px;color:var(--t2);line-height:1.7;margin-bottom:13px">
        Exports watchlist, manual scores, diligence notes, outcome log, and score history as one JSON file. Does not include market data CSVs (those regenerate from APIs).
      </p>
      <button class="btn btn-em" onclick="doBackup()">⬇ Download backup</button>
    </div>
    <div class="pn">
      <div class="ph">Restore from backup</div>
      <p style="font-size:12px;color:var(--t2);line-height:1.7;margin-bottom:13px">
        Upload a previously downloaded backup JSON. Will overwrite current watchlist, manual scores and notes.
      </p>
      <input type="file" id="restore-file" accept=".json" style="display:none" onchange="doRestore(this)">
      <button class="btn" onclick="$('restore-file').click()">⬆ Upload backup file</button>
    </div>
    <div class="pn">
      <div class="ph">Export all theses</div>
      <p style="font-size:12px;color:var(--t2);line-height:1.7;margin-bottom:13px">
        Exports investment theses, conviction levels, risk factors and diligence notes as a Markdown document sorted by conviction.
      </p>
      <button class="btn btn-em" onclick="doThesisExport()">⬇ Export theses.md</button>
    </div>
    <div class="pn">
      <div class="ph">Download cron script</div>
      <p style="font-size:12px;color:var(--t2);line-height:1.7;margin-bottom:13px">
        Generates a shell script for automated daily pipeline. Set it up once with crontab and the platform runs itself every morning at 1am Dubai time.
      </p>
      <button class="btn" onclick="doCron()">⬇ cron_daily.sh</button>
      <div style="margin-top:10px;font-size:11px;color:var(--t3)">Then run: <span class="mono" style="font-size:10px">crontab -e</span> and add:<br><span class="mono" style="font-size:10px">0 1 * * * /path/to/r1e_scanner/cron_daily.sh</span></div>
    </div>
  </div>`;
}

function doBackup(){ window.location.href='/api/backup'; }
function doThesisExport(){ window.location.href='/api/thesis_export'; }
function doCron(){ window.location.href='/api/cron_script'; }

async function doRestore(input){
  const file = input.files[0]; if(!file) return;
  const text = await file.text();
  let data;
  try { data = JSON.parse(text); } catch(e){ alert('Invalid JSON file'); return; }
  if(data.version !== 'r1e_v8'){ alert('Wrong file format or version'); return; }
  const r = await post('/api/restore', data);
  if(r.ok){ alert('✓ Restore complete'); await refresh(); }
  else alert('Error: '+r.error);
}

// ═══════════════════════════════════════════════════════════════
// KOL DETAIL BROWSER
// ═══════════════════════════════════════════════════════════════
async function renderKOLDetail(ticker){
  if(!ticker){
    // Show picker
    const opts = S.all.map(r=>`<option value="${r.ticker}">${r.ticker} — ${r.company||''}</option>`).join('');
    $('view').innerHTML=`
    <div class="cbar" style="margin-bottom:16px">
      <select class="flt" id="kol-t"><option value="">Select ticker</option>${opts}</select>
      <button class="btn btn-em" onclick="renderKOLDetail($('kol-t').value)">Load KOLs →</button>
    </div>
    <div class="ld">Select a ticker to browse KOL network</div>`;
    return;
  }
  $('view').innerHTML=`<div class="ld"><span class="spin"></span>Loading KOL data for ${ticker}…</div>`;
  const d = await api('/api/kol_detail/'+ticker);
  const ls = d.landscape||{}, kols = d.kols||[];

  $('view').innerHTML=`
  <div class="cbar" style="margin-bottom:14px">
    <button class="btn btn-ghost" onclick="renderKOLDetail('')">← Back</button>
    <strong style="font-family:var(--head);font-size:14px">${ticker} — KOL Landscape</strong>
    <button class="btn" onclick="runM(21,'${ticker}')">↻ Re-run M21</button>
  </div>
  <div class="pg2" style="margin-bottom:14px">
    <div class="pn"><div class="ph">Landscape summary</div>
      <div class="kvr"><span class="kk">Signal</span>${badge(ls.kol_signal)}</div>
      <div class="kvr"><span class="kk">KOLs identified</span><span class="kvv">${ls.n_kols_found||'—'} (${ls.n_tier1||0} Tier 1)</span></div>
      <div class="kvr"><span class="kk">Consensus</span>${badge(ls.kol_consensus)}</div>
      <div class="kvr"><span class="kk">Bullish / Bearish</span><span class="kvv"><span class="g">${ls.n_bullish||0}</span> / <span class="r">${ls.n_bearish||0}</span></span></div>
      <div class="kvr"><span class="kk">PoS adjustment</span><span class="kvv ${parseFloat(ls.pos_adjustment||0)>0?'g':'r'}">${ls.pos_adjustment?spct(ls.pos_adjustment):'—'}</span></div>
      <div style="margin-top:10px;font-size:11px;color:var(--t2)">${ls.signal_rationale||''}</div>
    </div>
    <div class="pn"><div class="ph">Top KOL</div>
      <div class="kvr"><span class="kk">Name</span><span class="kvv">${ls.top_kol_name||'—'}</span></div>
      <div class="kvr"><span class="kk">Institution</span><span class="kvv d" style="font-size:11px">${ls.top_kol_affil||'—'}</span></div>
      <div class="kvr"><span class="kk">Signal</span>${badge(ls.top_kol_signal)}</div>
      <div class="kvr"><span class="kk">PI also advisor</span><span class="kvv ${ls.has_pi_as_advisor?'g':''}">${ls.has_pi_as_advisor?'✓ Yes (positive signal)':'No'}</span></div>
    </div>
  </div>
  ${kols.length?`
  <div class="to"><div class="tw"><table>
    <thead><tr><th>Name</th><th>Tier</th><th>Score</th><th>Papers in TA</th><th>Phase 2/3</th><th>CT.gov trials</th><th>Institution</th><th>Country</th><th>Sentiment</th><th>Signal</th></tr></thead>
    <tbody>${kols.map(k=>`<tr>
      <td><strong>${k.name||'—'}</strong></td>
      <td><span class="bd ${k.kol_tier==='TIER1'?'bem':k.kol_tier==='TIER2'?'bb':'bdm'}">${k.kol_tier||'—'}</span></td>
      <td class="mono">${k.influence_score?.toFixed(0)||'—'}</td>
      <td class="mono">${k.n_papers_in_ta||0}</td>
      <td class="mono">${k.n_phase23_papers||0}</td>
      <td class="mono">${k.n_trials_as_inv||0}</td>
      <td class="d tce" style="font-size:10px">${(k.institution||'—').substring(0,30)}</td>
      <td class="d" style="font-size:10px">${k.country||'—'}</td>
      <td>${badge(k.sentiment_label)}</td>
      <td>${badge(k.signal_for_thesis)}</td>
    </tr>`).join('')}
    </tbody>
  </table></div></div>`
  :'<div class="ld">No KOL detail available — click Re-run M21 to generate</div>'}`;
}

// ═══════════════════════════════════════════════════════════════
// SITE GEO VIEW
// ═══════════════════════════════════════════════════════════════
async function renderSiteGeo(ticker){
  if(!ticker){
    const opts = S.all.map(r=>`<option value="${r.ticker}">${r.ticker}</option>`).join('');
    $('view').innerHTML=`<div class="cbar" style="margin-bottom:16px">
      <select class="flt" id="geo-t"><option value="">Select ticker</option>${opts}</select>
      <button class="btn btn-em" onclick="renderSiteGeo($('geo-t').value)">Load site data →</button>
    </div><div class="ld">Select a ticker to view trial site geography</div>`;
    return;
  }
  const d = await api('/api/site_geo/'+ticker);
  const tierColors = {'1':'var(--g)','2':'var(--b)','3':'var(--r)'};
  
  $('view').innerHTML=`
  <div class="cbar" style="margin-bottom:14px">
    <button class="btn btn-ghost" onclick="renderSiteGeo('')">← Back</button>
    <strong style="font-family:var(--head);font-size:14px">${ticker} — Trial Site Analytics</strong>
    <button class="btn" onclick="runM(22,'${ticker}')">↻ Re-run M22</button>
  </div>
  <div class="pg3" style="margin-bottom:14px">
    <div class="pn"><div class="ph">Quality score</div>
      <div style="font-family:var(--head);font-size:42px;font-weight:800;text-align:center;padding:16px 0;color:${parseFloat(d.site_quality_score||0)>=7?'var(--g)':parseFloat(d.site_quality_score||0)>=5?'var(--b)':'var(--r)'}">
        ${fix(d.site_quality_score)}<span style="font-size:20px">/10</span>
      </div>
      ${badge(d.site_risk_tier)}
      <div style="margin-top:10px;font-size:11px;color:var(--t2);line-height:1.6">${d.signal_rationale||'—'}</div>
    </div>
    <div class="pn"><div class="ph">Site breakdown</div>
      <div class="kvr"><span class="kk">Total sites</span><span class="kvv">${d.n_sites_total||'—'}</span></div>
      <div class="kvr"><span class="kk">Countries</span><span class="kvv">${d.n_countries||'—'}</span></div>
      <div class="kvr"><span class="kk">Recruiting</span><span class="kvv g">${d.n_sites_recruiting||'—'}</span></div>
      <div class="kvr"><span class="kk">Withdrawn</span><span class="kvv ${(d.n_sites_withdrawn||0)>0?'r':''}">${d.n_sites_withdrawn||0}</span></div>
      <div class="kvr"><span class="kk">Top country</span><span class="kvv">${d.top_country||'—'} (${pct(d.top_country_pct)})</span></div>
    </div>
    <div class="pn"><div class="ph">Quality flags</div>
      <div class="kvr"><span class="kk">Tier 1 sites</span><span class="kvv g">${pct(d.pct_tier1_countries)}</span></div>
      <div class="kvr"><span class="kk">Tier 3 sites</span><span class="kvv ${parseFloat(d.pct_tier3_countries||0)>.4?'r':''}">${pct(d.pct_tier3_countries)}</span></div>
      <div class="kvr"><span class="kk">Academic %</span><span class="kvv">${pct(d.pct_academic)}</span></div>
      <div class="kvr"><span class="kk">Geo risk</span>${badge(d.geographic_risk_flag)}</div>
      <div class="kvr"><span class="kk">Late additions</span><span class="kvv ${(d.n_late_additions||0)>0?'a':''}">${d.n_late_additions||0} sites</span></div>
      <div class="kvr"><span class="kk">Velocity</span>${badge(d.velocity_flag)}</div>
    </div>
  </div>
  ${d.countries_added_late?`<div class="ai high"><div class="asd sc-HIGH"></div><div><div style="font-size:12px;font-weight:500;margin-bottom:2px">Late site additions detected</div><div class="d" style="font-size:11px">Countries: ${d.countries_added_late}</div></div></div>`:''}
  <div style="margin-top:12px">
    <div style="font-size:9px;font-weight:700;color:var(--t3);text-transform:uppercase;letter-spacing:.12em;margin-bottom:8px;font-family:var(--mono)">Country tier legend</div>
    <div style="display:flex;gap:14px;flex-wrap:wrap">
      <div style="display:flex;align-items:center;gap:6px"><div style="width:12px;height:12px;border-radius:2px;background:var(--g)"></div><span style="font-size:11px;color:var(--t2)">Tier 1 — US, EU, Australia, Japan, Israel</span></div>
      <div style="display:flex;align-items:center;gap:6px"><div style="width:12px;height:12px;border-radius:2px;background:var(--b)"></div><span style="font-size:11px;color:var(--t2)">Tier 2 — Spain, Italy, Poland, South Korea</span></div>
      <div style="display:flex;align-items:center;gap:6px"><div style="width:12px;height:12px;border-radius:2px;background:var(--r)"></div><span style="font-size:11px;color:var(--t2)">Tier 3 — Russia, Ukraine, India, Brazil, Eastern Europe</span></div>
    </div>
  </div>`;
}

// ═══════════════════════════════════════════════════════════════
// IC MEMO VIEWER
// ═══════════════════════════════════════════════════════════════
async function renderICMemo(ticker){
  if(!ticker){
    const opts=S.all.map(r=>`<option value="${r.ticker}">${r.ticker}</option>`).join('');
    $('view').innerHTML=`<div class="cbar" style="margin-bottom:16px">
      <select class="flt" id="memo-t"><option value="">Select ticker</option>${opts}</select>
      <button class="btn btn-em" onclick="loadICMemo($('memo-t').value)">View memo →</button>
      <span class="ctag">Generate memo from company detail → IC Memo button</span>
    </div><div class="ld">Select a ticker to view its most recent IC memo</div>`;
    return;
  }
  loadICMemo(ticker);
}

async function loadICMemo(ticker){
  if(!ticker){alert('Select a ticker');return;}
  ticker=ticker.toUpperCase();
  $('view').innerHTML=`<div class="ld"><span class="spin"></span>Loading IC memo for ${ticker}…</div>`;
  const r=await fetch('/api/ic_memo/'+ticker);
  if(!r.ok){const d=await r.json();$('view').innerHTML=`<div class="ld">${d.error||'No memo found'} — click IC Memo in company detail to generate one.</div>`;return;}
  const html=await r.text();
  $('view').innerHTML=`
  <div class="cbar" style="margin-bottom:14px">
    <button class="btn btn-ghost" onclick="renderICMemo('')">← Back</button>
    <strong style="font-family:var(--head)">${ticker} — IC Memo</strong>
    <button class="btn btn-em" onclick="runM(16,'${ticker}')">Regenerate</button>
    <button class="btn" onclick="window.open('/api/ic_memo/${ticker}','_blank')">Open in tab</button>
  </div>
  <div style="background:#fff;border-radius:var(--rad2);overflow:auto;max-height:calc(100vh - 200px)">
    <iframe srcdoc="${html.replace(/"/g,'&quot;').replace(/'/g,'&#39;')}" style="width:100%;height:800px;border:none"></iframe>
  </div>`;
}

// ═══════════════════════════════════════════════════════════════
// HOOK ALL NEW VIEWS INTO ROUTER
// ═══════════════════════════════════════════════════════════════
const _prevRender2 = window.render;
window.render = function(){
  const v = S.view;
  if      (v==='health')        renderHealth();
  else if (v==='email_config')  renderEmailConfig();
  else if (v==='backup')        renderBackup();
  else if (v==='kol_detail')    renderKOLDetail(null);
  else if (v==='site_geo')      renderSiteGeo(null);
  else if (v==='ic_memo')       renderICMemo(null);
  else _prevRender2();
};
