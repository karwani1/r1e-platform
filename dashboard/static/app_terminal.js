// ═══════════════════════════════════════════════════════════════
// TERMINAL — No xterm.js dependency. Pure JS terminal over WebSocket.
// Works completely offline, no CDN needed.
// ═══════════════════════════════════════════════════════════════

let _ws = null;
let _termLines = [];
let _termEl = null;

function toggleTerminal(){
  const panel = $('term-panel');
  if(!panel) return;
  const open = panel.style.height && panel.style.height !== '0px';
  if(open){
    panel.style.height = '0px';
    panel.style.opacity = '0';
    const btn = $('term-toggle');
    if(btn) btn.textContent = '>_ Terminal';
    if(_ws){ try{_ws.close();}catch(e){} _ws = null; }
  } else {
    panel.style.height = '320px';
    panel.style.opacity = '1';
    const btn = $('term-toggle');
    if(btn) btn.textContent = '✕ Close terminal';
    setTimeout(initTerminal, 80);
  }
}

function initTerminal(){
  const container = $('terminal-container');
  if(!container) return;

  // Build simple terminal UI
  container.innerHTML = `
    <div id="term-output" style="
      height: calc(100% - 36px);
      overflow-y: auto;
      padding: 10px 14px;
      font-family: 'JetBrains Mono', 'Courier New', monospace;
      font-size: 12px;
      line-height: 1.6;
      color: #c8d0e0;
      background: #09090e;
      white-space: pre-wrap;
      word-break: break-all;
    "></div>
    <div style="height:36px;display:flex;align-items:center;padding:0 10px;gap:8px;background:#0f0f18;border-top:1px solid #1e2030">
      <span style="color:#4f46e5;font-family:monospace;font-size:12px">$</span>
      <input id="term-input" placeholder="Type command and press Enter…" style="
        flex:1;background:transparent;border:none;outline:none;
        color:#eeeef8;font-family:'JetBrains Mono','Courier New',monospace;
        font-size:12px;caret-color:#4f46e5;
      ">
      <button onclick="termSend()" style="background:var(--ac);border:none;border-radius:4px;padding:3px 10px;color:#fff;font-size:11px;cursor:pointer">↵</button>
    </div>`;

  _termEl = $('term-output');

  // Enter key sends command
  const inp = $('term-input');
  if(inp) inp.addEventListener('keydown', e => {
    if(e.key === 'Enter') termSend();
    if(e.key === 'c' && e.ctrlKey && _ws && _ws.readyState === WebSocket.OPEN){
      _ws.send('\x03');
    }
  });

  termWrite('\x1b[32m R¹E Terminal ready\x1b[0m\n');
  termWrite('\x1b[90m Type a command below or click a module button above\x1b[0m\n\n');

  connectWS();
}

function connectWS(){
  if(_ws && _ws.readyState === WebSocket.OPEN) return;
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const url = `${proto}//${location.host}/ws/terminal`;

  try {
    _ws = new WebSocket(url);
    _ws.onopen = () => { termWrite('\x1b[32m[connected]\x1b[0m\n'); };
    _ws.onmessage = e => { termWrite(e.data); };
    _ws.onclose = () => { termWrite('\x1b[31m[connection closed]\x1b[0m\n'); _ws = null; };
    _ws.onerror = () => { termWrite('\x1b[31m[WebSocket error — is flask-sock installed?]\x1b[0m\n\x1b[90m Run: pip3.11 install flask-sock --break-system-packages\x1b[0m\n'); };
  } catch(e) {
    termWrite('\x1b[31m[Cannot connect: ' + e.message + ']\x1b[0m\n');
  }
}

function termWrite(text){
  if(!_termEl) return;
  // Simple ANSI colour stripping for display
  const clean = text
    .replace(/\x1b\[[\d;]*m/g, '')   // strip colours
    .replace(/\x1b\[\d*[ABCDK]/g, '') // strip cursor moves
    .replace(/\r\n/g, '\n')
    .replace(/\r/g, '\n');
  _termEl.textContent += clean;
  _termEl.scrollTop = _termEl.scrollHeight;
}

function termSend(){
  const inp = $('term-input');
  if(!inp) return;
  const cmd = inp.value.trim();
  if(!cmd) return;
  inp.value = '';
  termWrite('$ ' + cmd + '\n');
  if(_ws && _ws.readyState === WebSocket.OPEN){
    _ws.send(cmd + '\n');
  } else {
    // WebSocket not available — run via API
    termWrite('\x1b[90m[WebSocket unavailable — running via API...]\x1b[0m\n');
    runViaAPI(cmd);
  }
}

async function runViaAPI(cmd){
  // Parse module number from command
  const m = cmd.match(/--module\s+(\d+)/);
  if(m){
    try {
      const r = await post('/api/quick_run/' + m[1], {});
      termWrite((r.message || 'Started') + '\n');
      termWrite('[Module running in background — refresh dashboard in 2-5 minutes]\n');
    } catch(e) {
      termWrite('[Error: ' + e.message + ']\n');
    }
  } else if(cmd.includes('pipeline') || cmd.includes('for m in')){
    try {
      const r = await post('/api/pipeline/start', {});
      termWrite((r.message || 'Pipeline started') + '\n');
      termWrite('[All modules running in background — refresh in ~30 minutes]\n');
    } catch(e) {
      termWrite('[Error: ' + e.message + ']\n');
    }
  } else {
    termWrite('[Terminal WebSocket not connected. Install flask-sock or use the API buttons.]\n');
  }
}

function termRun(cmd){
  const panel = $('term-panel');
  const isOpen = panel && panel.style.height && panel.style.height !== '0px';
  if(!isOpen){
    toggleTerminal();
    setTimeout(() => termRun(cmd), 500);
    return;
  }
  if(!_termEl) { setTimeout(() => termRun(cmd), 500); return; }
  termWrite('$ ' + cmd + '\n');
  if(_ws && _ws.readyState === WebSocket.OPEN){
    _ws.send(cmd + '\n');
  } else {
    runViaAPI(cmd);
  }
}

// Pipeline control
async function renderPipelineControl(){
  const safe = async(url,fb) => { try{return await api(url);}catch(e){return fb;} };
  const health = await safe('/api/health', {modules:{}});
  const status = await safe('/api/pipeline/status', {running:false});
  const mods = health.modules || {};

  const modBtns = [
    [1,'Universe',15],[3,'Scorer',2],[9,'M&A',10],[10,'Insider',8],
    [11,'Forensics',15],[13,'Literature',20],[14,'Regulatory',5],
    [15,'Patents',15],[17,'Simulator',5],[18,'Sentiment',20],
    [19,'Competitive',15],[20,'FDA Language',10],[21,'KOL',20],[22,'Sites',15],
  ].map(([n,name,t]) => {
    const m = mods[n] || {};
    const cls = !m.last_run ? 'br' : m.stale ? 'ba' : m.fresh ? 'bg' : 'bdm';
    return `<div class="pipe-btn" onclick="runM(${n})" title="~${t} min">
      <span class="pipe-num">M${n}</span>
      <span class="pipe-name">${name}</span>
      <span class="bd ${cls} pipe-status" style="font-size:9px">${!m.last_run?'NEW':m.stale?'OLD':m.fresh?'OK':'—'}</span>
    </div>`;
  }).join('');

  return `<div class="pipe-panel">
    <div class="pipe-hd">
      <span style="font-size:13px;font-weight:600;color:var(--tx)">Pipeline Control</span>
      <div style="display:flex;gap:7px;align-items:center">
        <div class="pipe-ind ${status.running?'running':'idle'}"></div>
        <span style="font-size:11px;color:var(--t3)">${status.running?'Running…':'Idle'}</span>
        <button class="btn btn-primary btn-sm" onclick="startPipeline()">${status.running?'Running…':'▶▶ Full pipeline'}</button>
      </div>
    </div>
    <div class="pipe-grid">${modBtns}</div>
  </div>`;
}

async function startPipeline(){
  const r = await post('/api/pipeline/start', {}).catch(e=>({error:e.message}));
  if(r.error){ alert('Error: '+r.error); return; }
  toggleTerminal();
  termWrite('$ Full pipeline started (PID ' + (r.pid||'?') + ')\n');
  termWrite('[Running all 14 modules in background...]\n');
}
