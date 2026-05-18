// ═══ COMPANY DETAIL ═══════════════════════════════════════
async function openCo(t){
  S.sel=t;S.view='company';
  document.querySelectorAll('.nb').forEach(x=>x.classList.remove('on'));
  $('vt').textContent=t;
  $('view').innerHTML=`<div class="ld"><span class="spin"></span>Loading ${t}…</div>`;
  const d=await api('/api/company/'+t);
  S.co[t]=d;renderCo(t);
}
function rnpvHTML(s){
  if(!s.r1e_pos_estimate)return'<div class="d" style="font-size:12px">No PoS data</div>';
  const pos=s.r1e_pos_estimate,price=s.stock_price||5,shares=s.shares_m||80;
  const mc=(price*shares/1000).toFixed(2),base=(pos*price*3.5).toFixed(1),bull=(pos*1.2*price*4.5).toFixed(1),bear=(pos*.7*price*2.2).toFixed(1);
  const up=(((parseFloat(base)/parseFloat(mc))-1)*100).toFixed(0);
  return`<div><div class="kvr"><span class="kk">Market cap</span><span class="kvv">$${mc}B</span></div>
    <div class="kvr"><span class="kk">rNPV bull</span><span class="kvv g">$${bull}B</span></div>
    <div class="kvr"><span class="kk">rNPV base</span><span class="kvv">$${base}B</span></div>
    <div class="kvr"><span class="kk">rNPV bear</span><span class="kvv r">$${bear}B</span></div>
  </div><div>
    <div class="kvr"><span class="kk">Base upside</span><span class="kvv g">+${up}%</span></div>
    <div class="kvr"><span class="kk">PoS used</span><span class="kvv">${pct(s.r1e_pos_estimate)}</span></div>
    <div class="kvr"><span class="kk">Cash floor</span><span class="kvv">${s.floor?'$'+s.floor:'—'}</span></div>
  </div>`;
}
function buildLiveSignals(gs){
  const secs=[['leaks','Data Leaks','Date','Source','Title','Severity'],['trial_alerts','Trial Alerts','Date','Alert Type','Description','Severity'],['expert','Expert Network','Date Found','Source Type','Title','Severity'],['supply','Supply Chain','Date','Alert Type','Title','Severity']];
  let h='';
  for(const[k,name,d1,d2,d3,sev]of secs){
    const rows=gs[k]||[];if(!rows.length)continue;
    h+=`<div class="pn" style="margin-bottom:11px"><div class="ph">${name} — ${rows.length} items</div>
      ${rows.slice(0,5).map(r=>`<div class="ai"><div class="asd sc-${(r[sev]||'LOW').toUpperCase()}"></div>
        <div style="flex:1"><div style="font-size:12px;font-weight:500;margin-bottom:2px">${(r[d3]||'—').substring(0,90)}</div>
          <div class="d" style="font-size:10px">${r[d2]||''} · ${r[d1]||''}</div>
          ${r['Key Quote']?`<div style="font-size:11px;color:var(--t2);margin-top:2px;font-style:italic">"${(r['Key Quote']).substring(0,120)}"</div>`:''}
        </div>${badge((r[sev]||'').toUpperCase())}</div>`).join('')}
    </div>`;
  }
  return h||'<div class="ld">Connect Google Sheet to see live intelligence signals</div>';
}
function renderCo(t){
  const d=S.co[t];if(!d){$('view').innerHTML='<div class="ld">No data</div>';return;}
  const s=d.scores||{},f=d.forensics||{},l=d.literature||{},m=d.ma||{};
  const ins=d.insider||{},sim=d.simulation||{},sent=d.sentiment||{};
  const comp=d.competitive||{},pdufa=d.pdufa||{},ip=d.ip||{},rl=d.reg_language||{};
  const k=d.kol||{},st=d.sites||{};
  const wl=d.watchlist||{},mn=d.manual||{};
  const gs=d.gsheet||{};
  const r1e=s.r1e_composite,madj=parseFloat(mn.manual_score_adjustment||0);
  const combined=r1e?round1(r1e+madj):null;
  $('view').innerHTML=`
  <button class="btn btn-ghost" onclick="S.view='screener';render()" style="margin-bottom:13px">← Back</button>
  <div class="dh">
    <div>
      <div class="dt">${t}</div>
      <div class="ds">${s.sponsor||mn.company_name||''} · ${s.phase||''} · ${(s.conditions||'').substring(0,60)}</div>
    </div>
    <div style="margin-left:auto;display:flex;gap:8px;align-items:center;flex-wrap:wrap">
      <button class="ib${wl.starred?' on':''}" style="font-size:18px;${wl.starred?'color:#fbbf24':'opacity:.28'}" onclick="tog('${t}','starred',${!wl.starred})">★</button>
      <button class="ib${wl.hotlist?' on':''}" style="font-size:18px;${wl.hotlist?'color:var(--r)':'opacity:.28'}" onclick="tog('${t}','hotlist',${!wl.hotlist})">●</button>
      <button class="btn btn-em" onclick="runM(16,'${t}')">IC Memo</button>
      <button class="btn" onclick="quickLog('${t}')">Log outcome</button>
    </div>
  </div>
  <div class="kpi-row">
    <div class="kpi ${combined&&combined>=7?'kp-em':combined&&combined>=5?'kp-b':'kp-r'}">
      <div class="kv">${fix(combined)}<span style="font-size:13px;opacity:.5">/10</span></div>
      <div class="kl">Combined score</div><div class="ks">R¹E ${fix(r1e)} ${madj?'+ adj '+madj:''}</div>
    </div>
    <div class="kpi ${(s.r1e_pos_estimate||0)>.55?'kp-g':'kp-r'}"><div class="kv">${pct(s.r1e_pos_estimate)}</div><div class="kl">R¹E PoS</div></div>
    <div class="kpi"><div class="kv">${pct(s.implied_pos_no_ma)}</div><div class="kl">Market PoS</div></div>
    <div class="kpi ${(s.pos_gap||0)>0?'kp-g':'kp-r'}"><div class="kv">${spct(s.pos_gap)}</div><div class="kl">PoS Gap</div></div>
    <div class="kpi ${(s.days_to_catalyst||999)<=30?'kp-r':(s.days_to_catalyst||999)<=90?'kp-a':''}">
      <div class="kv">${s.days_to_catalyst??'—'}</div><div class="kl">Days to cat.</div><div class="ks">${s.primary_completion_date||''}</div>
    </div>
    <div class="kpi"><div class="kv">${s.stock_price?'$'+s.stock_price.toFixed(2):'—'}</div><div class="kl">Price</div></div>
    <div class="kpi kp-b"><div class="kv">${s.cash_m?'$'+s.cash_m+'M':'—'}</div><div class="kl">Cash</div><div class="ks">${s.burn_rate_m?s.burn_rate_m+'M/mo':''}</div></div>
  </div>
  <div class="tbar">
    <button class="tb on" onclick="coTab(0,this)">Overview</button>
    <button class="tb" onclick="coTab(1,this)">Biostatistics</button>
    <button class="tb" onclick="coTab(2,this)">M&amp;A / IP</button>
    <button class="tb" onclick="coTab(3,this)">Regulatory</button>
    <button class="tb" onclick="coTab(4,this)">Competitive</button>
    <button class="tb" onclick="coTab(5,this)">Live Signals</button>
    <button class="tb" onclick="coTab(6,this)">Notes</button>
    <button class="tb" onclick="coTab(7,this)">Scoring</button>
  </div>
  <!-- Overview -->
  <div id="ct0">
    <div class="pg2">
      <div class="pn">
        <div class="ph">Bayesian Simulator · M17</div>
        ${dbar(sim.pos_ci_lo,sim.pos_median,sim.pos_ci_hi)}
        <div class="d" style="font-size:10px;margin-bottom:9px">${pct(sim.pos_ci_lo)} — <strong class="mono">${pct(sim.pos_median)}</strong> — ${pct(sim.pos_ci_hi)} (95% CI)</div>
        <div class="kvr"><span class="kk">Signal</span>${badge(sim.simulation_signal)}</div>
        <div class="kvr"><span class="kk">Pessimistic</span><span class="kvv r">${pct(sim.pos_pessimistic)}</span></div>
        <div class="kvr"><span class="kk">Uncertainty</span>${badge(sim.sensitivity_label)}</div>
        <div class="kvr"><span class="kk">Optimal n (80%)</span><span class="kvv ${(sim.optimal_n_for_80pct||0)>(f.current_enrollment||9999)?'r':''}">${sim.optimal_n_for_80pct||'—'}</span></div>
      </div>
      <div class="pn">
        <div class="ph">Trial Forensics · M11</div>
        <div class="kvr"><span class="kk">Score</span><span class="kvv">${fix(f.composite_forensic_score)}/10</span></div>
        <div class="kvr"><span class="kk">Tier</span>${badge(f.composite_tier)}</div>
        <div class="kvr"><span class="kk">Critical flags</span><span class="kvv ${(f.n_critical_flags||0)>0?'r':''}">${f.n_critical_flags??'—'}</span></div>
        <div class="kvr"><span class="kk">Power</span><span class="kvv ${(f.reconstructed_power||0)<.8?'r':'g'}">${pct(f.reconstructed_power)}</span></div>
        <div class="kvr"><span class="kk">PoS adj</span><span class="kvv r">${spct(f.pos_adjustment_delta)}</span></div>
      </div>
      <div class="pn">
        <div class="ph">Literature · M13</div>
        <div class="kvr"><span class="kk">Signal</span>${badge(l.literature_signal)}</div>
        <div class="kvr"><span class="kk">RR / HR</span><span class="kvv">${pct(l.response_rate)} / ${fix(l.hazard_ratio,2)}</span></div>
        <div class="kvr"><span class="kk">p-value</span><span class="kvv ${(l.p_value||1)<.05?'g':''}">${fix(l.p_value,4)}</span></div>
        <div class="kvr"><span class="kk">Threshold</span>${badge(l.threshold_signal)}</div>
        <div class="kvr"><span class="kk">PoS contribution</span><span class="kvv ${gc(l.pos_adjustment)}">${spct(l.pos_adjustment)}</span></div>
      </div>
      <div class="pn">
        <div class="ph">Sentiment · M18</div>
        <div class="kvr"><span class="kk">Signal</span>${badge(sent.sentiment_signal)}</div>
        <div class="kvr"><span class="kk">Score</span><span class="kvv">${fix(sent.normalised_score)}/10</span></div>
        <div class="kvr"><span class="kk">Tone shift</span>${badge(sent.tone_shift_signal)}</div>
        <div class="kvr"><span class="kk">CMO score</span><span class="kvv ${gc(sent.cmo_score)}">${fix(sent.cmo_score,1)}</span></div>
        <div class="kvr"><span class="kk">Call date</span><span class="kvv d">${sent.call_date||'—'}</span></div>
      </div>
    </div>
    <div class="pn"><div class="ph">rNPV Model</div><div style="display:flex;gap:24px;flex-wrap:wrap">${rnpvHTML(s)}</div></div>
    ${gs.cat&&gs.cat.length?`<div class="pn" style="margin-top:11px"><div class="ph">Catalyst Analysis (GSheet)</div>
      ${gs.cat.map(r=>`<div class="kvr"><span class="kk">${r['Event Type']||'—'} · ${r['Days Out']||'?'}d · ${r['Win Rate']?Math.round(r['Win Rate']*100)+'% WR':''}</span>
        <span style="display:flex;gap:8px;align-items:center">${badge(r.Confidence)}<span class="mono" style="font-size:11px">EV: <span class="${gc(r['Expected Value'])}">${r['Expected Value']||'—'}</span></span><span class="mono" style="font-size:11px">Kelly: ${r['Kelly %']||'—'}</span><span class="d" style="font-size:11px">${r['Sizing Recommendation']||''}</span></span>
      </div>`).join('')}
    </div>`:''}
  </div>
  <!-- Biostatistics -->
  <div id="ct1" style="display:none">
    <div class="pg2">
      <div class="pn"><div class="ph">Trial Design</div>
        <div class="kvr"><span class="kk">NCT ID</span><span class="kvv mono d">${s.nct_id||'—'}</span></div>
        <div class="kvr"><span class="kk">Enrollment</span><span class="kvv">${f.current_enrollment||'—'}</span></div>
        <div class="kvr"><span class="kk">Endpoint type</span><span class="kvv">${sim.endpoint_type||'—'}</span></div>
        <div class="kvr"><span class="kk">Protocol versions</span><span class="kvv">${f.n_protocol_versions||'—'}</span></div>
      </div>
      <div class="pn"><div class="ph">Power Analysis</div>
        <div class="kvr"><span class="kk">Reconstructed power</span><span class="kvv ${(f.reconstructed_power||0)<.8?'r':'g'}">${pct(f.reconstructed_power)}</span></div>
        <div class="kvr"><span class="kk">Power flag</span>${badge(f.power_flag)}</div>
        <div class="kvr"><span class="kk">Optimal n (80%)</span><span class="kvv ${(sim.optimal_n_for_80pct||0)>(f.current_enrollment||9999)?'r':''}">${sim.optimal_n_for_80pct||'—'}</span></div>
        <div class="kvr"><span class="kk">95% CI</span><span class="kvv">[${pct(sim.pos_ci_lo)} – ${pct(sim.pos_ci_hi)}]</span></div>
      </div>
      <div class="pn"><div class="ph">Site Analytics · M22</div>
        <div class="kvr"><span class="kk">Score</span><span class="kvv">${fix(st.site_quality_score)}/10</span></div>
        <div class="kvr"><span class="kk">Tier</span>${badge(st.site_risk_tier)}</div>
        <div class="kvr"><span class="kk">Sites / Countries</span><span class="kvv">${st.n_sites_total||'—'} / ${st.n_countries||'—'}</span></div>
        <div class="kvr"><span class="kk">Tier 1 %</span><span class="kvv g">${pct(st.pct_tier1_countries)}</span></div>
        <div class="kvr"><span class="kk">Geo risk</span>${badge(st.geographic_risk_flag)}</div>
        <div class="kvr"><span class="kk">Velocity</span>${badge(st.velocity_flag)}</div>
      </div>
      <div class="pn"><div class="ph">KOL Intelligence · M21</div>
        <div class="kvr"><span class="kk">Signal</span>${badge(k.kol_signal)}</div>
        <div class="kvr"><span class="kk">KOLs found</span><span class="kvv">${k.n_kols_found||'—'} (${k.n_tier1||0} T1)</span></div>
        <div class="kvr"><span class="kk">Consensus</span>${badge(k.kol_consensus)}</div>
        <div class="kvr"><span class="kk">Bull / Bear</span><span class="kvv"><span class="g">${k.n_bullish||0}</span> / <span class="r">${k.n_bearish||0}</span></span></div>
        <div class="kvr"><span class="kk">Top KOL</span><span class="kvv d" style="font-size:10px">${(k.top_kol_name||'—').substring(0,22)}</span></div>
      </div>
    </div>
    <div class="pn"><div class="ph">Amendment Summary</div><p style="font-size:12px;color:var(--t2);line-height:1.7">${f.amendment_summary||'No amendment data.'}</p></div>
  </div>
  <!-- M&A / IP -->
  <div id="ct2" style="display:none">
    <div class="pg2">
      <div class="pn"><div class="ph">M&A Precursor · M9</div>
        <div class="kvr"><span class="kk">Score</span><span class="kvv">${m.total_score||'—'}/120</span></div>
        <div class="kvr"><span class="kk">Tier</span>${badge(m.tier)}</div>
        <div class="kvr"><span class="kk">P(acquisition)</span><span class="kvv ${(m.ma_probability||0)>.35?'g':''}">${pct(m.ma_probability)}</span></div>
        <div class="kvr"><span class="kk">Primary acquirer</span><span class="kvv">${m.primary_acquirer||'—'}</span></div>
        <div class="kvr"><span class="kk">Option clause</span><span class="kvv ${m.has_option_clause?'g':''}">${m.has_option_clause?'✓ Yes':'—'}</span></div>
      </div>
      <div class="pn"><div class="ph">Insider · M10</div>
        <div class="kvr"><span class="kk">Tier</span>${badge(ins.tier)}</div>
        <div class="kvr"><span class="kk">Purchasers</span><span class="kvv">${ins.n_purchasers||'—'}</span></div>
        <div class="kvr"><span class="kk">Total value</span><span class="kvv">${money(ins.total_value_usd)}</span></div>
        <div class="kvr"><span class="kk">Roles buying</span><span class="kvv d" style="font-size:11px">${ins.roles_buying||'—'}</span></div>
        <div class="kvr"><span class="kk">Zero insider sales</span><span class="kvv ${ins.zero_sales_since_ipo?'g':''}">${ins.zero_sales_since_ipo?'✓ Yes':'—'}</span></div>
      </div>
      <div class="pn"><div class="ph">Patent IP · M15</div>
        <div class="kvr"><span class="kk">Combined score</span><span class="kvv">${ip.combined_score||'—'}/210</span></div>
        <div class="kvr"><span class="kk">Tier</span>${badge(ip.combined_tier)}</div>
        <div class="kvr"><span class="kk">Mechanism overlap</span><span class="kvv">${ip.n_mechanism_overlap||'—'}</span></div>
        <div class="kvr"><span class="kk">IP signal</span>${badge(ip.ip_signal)}</div>
      </div>
      <div class="pn"><div class="ph">rNPV</div>${rnpvHTML(s)}</div>
    </div>
  </div>
  <!-- Regulatory -->
  <div id="ct3" style="display:none">
    <div class="pg2">
      <div class="pn"><div class="ph">PDUFA · M14</div>
        <div class="kvr"><span class="kk">PDUFA date</span><span class="kvv ${(pdufa.days_to_pdufa||999)<=30?'r':''}">${pdufa.pdufa_date||'—'}</span></div>
        <div class="kvr"><span class="kk">Signal</span>${badge(pdufa.regulatory_signal)}</div>
        <div class="kvr"><span class="kk">Breakthrough</span><span class="kvv ${pdufa.is_breakthrough?'g':''}">${pdufa.is_breakthrough?'✓ Yes':'—'}</span></div>
        <div class="kvr"><span class="kk">Priority review</span><span class="kvv">${pdufa.is_priority?'✓ Yes':'—'}</span></div>
      </div>
      <div class="pn"><div class="ph">FDA Language Model · M20</div>
        <div class="kvr"><span class="kk">Approval probability</span><span class="kvv ${(rl.approval_probability||0)>.7?'g':(rl.approval_probability||1)<.35?'r':'a'}">${pct(rl.approval_probability)}</span></div>
        <div class="kvr"><span class="kk">Signal</span>${badge(rl.regulatory_lm_signal)}</div>
        <div class="kvr"><span class="kk">CRL type</span><span class="kvv">${rl.crl_type||'—'}</span></div>
        <div class="kvr"><span class="kk">Re-approval rate</span><span class="kvv">${rl.crl_reapproval_prob?pct(rl.crl_reapproval_prob):'—'}</span></div>
        <div class="kvr"><span class="kk">+/− signals</span><span class="kvv"><span class="g">${rl.n_positive_signals??'—'}</span> / <span class="r">${rl.n_negative_signals??'—'}</span></span></div>
      </div>
    </div>
  </div>
  <!-- Competitive -->
  <div id="ct4" style="display:none">
    <div class="pg2">
      <div class="pn"><div class="ph">Competitive · M19</div>
        <div class="kvr"><span class="kk">Score</span><span class="kvv">${fix(comp.competitive_score)}/10</span></div>
        <div class="kvr"><span class="kk">Tier</span>${badge(comp.competitive_tier)}</div>
        <div class="kvr"><span class="kk">Direct competitors</span><span class="kvv ${(comp.n_direct_competitors||0)>2?'r':''}">${comp.n_direct_competitors??'—'}</span></div>
        <div class="kvr"><span class="kk">Timing risk</span><span class="kvv ${comp.has_readout_timing_risk?'r':''}">${comp.has_readout_timing_risk?'⚠ YES':'—'}</span></div>
      </div>
      ${comp.has_readout_timing_risk?`<div class="pn" style="border-color:rgba(255,61,90,.3)"><div class="ph" style="color:var(--r)">⚠ Timing Risk</div><p style="font-size:12px;color:var(--r)">${comp.critical_competitor_drug||'Competitor'} reads out ${comp.critical_competitor_days}d before your catalyst</p></div>`:''}
    </div>
  </div>
  <!-- Live Signals -->
  <div id="ct5" style="display:none">${buildLiveSignals(gs)}</div>
  <!-- Notes -->
  <div id="ct6" style="display:none">
    <div class="pg2">
      <div class="pn" style="grid-column:1/-1"><div class="ph">Diligence Log</div>
        <div id="notes-list" style="margin-bottom:13px">
          ${(d.notes?.entries||[]).slice().reverse().map(n=>`<div style="padding:8px 0;border-bottom:1px solid rgba(255,255,255,.04)">
            <div style="display:flex;gap:8px;align-items:center;margin-bottom:3px">${badge(n.type)}<span class="d" style="font-size:10px;font-family:var(--mono)">${n.timestamp||''}</span></div>
            <div style="font-size:12px;color:var(--t2);line-height:1.7">${n.text||''}</div>
          </div>`).join('')||'<div class="d" style="font-size:12px">No notes yet</div>'}
        </div>
        <textarea class="na" id="note-text" placeholder="Add diligence note, thesis update, risk factor…"></textarea>
        <div style="display:flex;gap:8px;margin-top:8px">
          <select id="note-type" class="fs" style="width:140px"><option value="note">Note</option><option value="diligence">Diligence</option><option value="thesis">Thesis</option><option value="risk">Risk</option></select>
          <button class="btn btn-em" onclick="addNote('${t}')">Add</button>
        </div>
      </div>
      <div class="pn"><div class="ph">Watchlist Settings</div>
        <div style="display:flex;flex-direction:column;gap:9px">
          <div><label class="fl">Target price</label><input type="number" step="0.01" id="co-tp" value="${wl.target_price||''}" class="fi"></div>
          <div><label class="fl">Status</label><select id="co-st" class="fs">${['','TRACKING','POSITIONED','PASS'].map(v=>`<option ${wl.tracking_status===v?'selected':''} value="${v}">${v||'—'}</option>`).join('')}</select></div>
          <button class="btn btn-em" onclick="saveWL('${t}')">Save</button>
        </div>
      </div>
    </div>
  </div>
  <!-- Scoring -->
  <div id="ct7" style="display:none">
    <div class="pg2">
      <div class="pn"><div class="ph">Manual Score Overlay</div>
        <div style="margin-bottom:15px">
          <label class="fl">Adjustment (−5 to +5)</label>
          <input type="range" class="sr" id="ms-adj" min="-5" max="5" step="0.5" value="${mn.manual_score_adjustment||0}" oninput="$('ms-adj-v').textContent=this.value">
          <div style="display:flex;justify-content:space-between;margin-top:6px"><span class="d" style="font-size:10px">−5</span><span class="em" style="font-family:var(--mono);font-size:14px" id="ms-adj-v">${mn.manual_score_adjustment||0}</span><span class="d" style="font-size:10px">+5</span></div>
          <div class="d" style="font-size:10px;margin-top:4px">Combined = R¹E ${fix(r1e)} + adjustment</div>
        </div>
        <div style="margin-bottom:9px"><label class="fl">Conviction</label><select id="ms-conv" class="fs">${['','VERY_HIGH','HIGH','MEDIUM','LOW','NONE'].map(v=>`<option ${mn.conviction===v?'selected':''} value="${v}">${v||'—'}</option>`).join('')}</select></div>
        <div style="margin-bottom:9px"><label class="fl">Diligence status</label><select id="ms-dil" class="fs">${['NOT_STARTED','IN_PROGRESS','COMPLETE'].map(v=>`<option ${mn.diligence_status===v?'selected':''} value="${v}">${v.replace('_',' ')}</option>`).join('')}</select></div>
        <div style="margin-bottom:9px"><label class="fl">Management quality</label><select id="ms-mgmt" class="fs">${['','EXCELLENT','GOOD','ADEQUATE','POOR'].map(v=>`<option ${mn.management_quality===v?'selected':''} value="${v}">${v||'—'}</option>`).join('')}</select></div>
        <button class="btn btn-em" onclick="saveManual('${t}')">Save scores</button>
      </div>
      <div class="pn"><div class="ph">Thesis Builder</div>
        <div style="margin-bottom:9px"><label class="fl">One-line thesis</label><textarea class="na" id="ms-thesis" style="min-height:60px">${mn.thesis_summary||''}</textarea></div>
        <div style="margin-bottom:9px"><label class="fl">Risk factors</label><textarea class="na" id="ms-risk" style="min-height:60px">${mn.risk_factors||''}</textarea></div>
        <div style="margin-bottom:9px"><label class="fl">Custom PoS override</label><input type="number" step="0.01" min="0" max="1" id="ms-pos" value="${mn.custom_pos||''}" class="fi" placeholder="e.g. 0.65"></div>
        <div><label class="fl">Review priority (1=urgent)</label><input type="number" min="1" max="5" id="ms-pri" value="${mn.review_priority||''}" class="fi"></div>
      </div>
    </div>
  </div>`;
}
function coTab(n,btn){for(let i=0;i<8;i++){const el=$('ct'+i);if(el)el.style.display=i===n?'':'none';}document.querySelectorAll('.tb').forEach(b=>b.classList.remove('on'));btn.classList.add('on');}
async function addNote(t){const text=$('note-text')?.value||'';const type=$('note-type')?.value||'note';if(!text.trim())return;await post(`/api/notes/${t}`,{text,type});const d=await api('/api/company/'+t);S.co[t]=d;renderCo(t);setTimeout(()=>coTab(6,document.querySelectorAll('.tb')[6]),100);}
async function saveWL(t){await post('/api/watchlist',{ticker:t,target_price:parseFloat($('co-tp')?.value)||null,tracking_status:$('co-st')?.value||''});alert('✓ Saved');}
async function saveManual(t){await post('/api/manual_score',{ticker:t,manual_score_adjustment:parseFloat($('ms-adj')?.value)||0,conviction:$('ms-conv')?.value||'',diligence_status:$('ms-dil')?.value||'',management_quality:$('ms-mgmt')?.value||'',thesis_summary:$('ms-thesis')?.value||'',risk_factors:$('ms-risk')?.value||'',custom_pos:parseFloat($('ms-pos')?.value)||null,review_priority:parseInt($('ms-pri')?.value)||null});alert('✓ Saved');await refresh();}
