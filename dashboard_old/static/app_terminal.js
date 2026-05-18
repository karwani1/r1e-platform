// ═══════════════════════════════════════════════════════════════
// APP_TERMINAL.JS — Embedded terminal + pipeline control
// Uses xterm.js (loaded via CDN in index.html)
// ═══════════════════════════════════════════════════════════════

let _term = null;
let _fitAddon = null;
let _ws = null;
let _termOpen = false;

// ── Open / close terminal panel ───────────────────────────────
function toggleTerminal() {
  const panel = $('term-panel');
  if (!panel) return;
  const open = panel.style.height && panel.style.height !== '0px';
  if (open) {
    panel.style.height = '0px';
    panel.style.opacity = '0';
    const btn = $('term-toggle');
    if(btn) btn.textContent = '>_ Terminal';
    if (_ws) { try{_ws.close();}catch(e){} _ws = null; }
  } else {
    panel.style.height = '320px';
    panel.style.opacity = '1';
    const btn = $('term-toggle');
    if(btn) btn.textContent = '✕ Close terminal';
    setTimeout(() => initTerminal(), 100);
  }
}

function initTerminal() {
  if (typeof Terminal === 'undefined') {
    console.warn('xterm.js not loaded');
    const el = $('terminal-container');
    if (el) el.innerHTML = '<div style="padding:16px;color:#ff3d5a;font-family:monospace;font-size:12px">xterm.js not loaded — check CDN connection</div>';
    return;
  }

  const container = $('terminal-container');
  if (!container) return;

  // Destroy existing terminal
  if (_term) { _term.dispose(); _term = null; }
  container.innerHTML = '';

  // Create terminal
  _term = new Terminal({
    theme: {
      background:  '#09090e',
      foreground:  '#eeeef8',
      cursor:      '#b8ff00',
      cursorAccent:'#09090e',
      black:       '#2d2d3a',
      red:         '#ff3d5a',
      green:       '#00e5a0',
      yellow:      '#ffaa00',
      blue:        '#3d8bff',
      magenta:     '#b48eff',
      cyan:        '#00d4ff',
      white:       '#eeeef8',
      brightBlack: '#555568',
      brightGreen: '#b8ff00',
    },
    fontFamily:  "'DM Mono', 'Fira Code', 'Consolas', monospace",
    fontSize:    13,
    lineHeight:  1.4,
    cursorBlink: true,
    scrollback:  2000,
    convertEol:  true,
  });

  if (typeof FitAddon !== 'undefined') {
    _fitAddon = new FitAddon.FitAddon();
    _term.loadAddon(_fitAddon);
  }

  _term.open(container);
  if (_fitAddon) _fitAddon.fit();

  // Connect WebSocket
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  _ws = new WebSocket(`${proto}//${location.host}/ws/terminal`);

  _ws.onopen = () => {
    _term.write('\r\n\x1b[1;32m R¹E Terminal\x1b[0m — type \x1b[33mpython3.11 run_scanner.py --module 1\x1b[0m to run\r\n\r\n');
    sendResize();
  };

  _ws.onmessage = e => {
    _term.write(typeof e.data === 'string' ? e.data : new Uint8Array(e.data));
  };

  _ws.onclose = () => {
    _term.write('\r\n\x1b[31m[connection closed]\x1b[0m\r\n');
    _ws = null;
  };

  _ws.onerror = () => {
    _term.write('\r\n\x1b[31m[WebSocket error — is the server running?]\x1b[0m\r\n');
  };

  // Keyboard input → WebSocket
  _term.onData(data => {
    if (_ws && _ws.readyState === WebSocket.OPEN) {
      _ws.send(data);
    }
  });

  // Resize handler
  const ro = new ResizeObserver(() => {
    if (_fitAddon) _fitAddon.fit();
    sendResize();
  });
  ro.observe(container);

  _termOpen = true;
}

function sendResize() {
  if (!_term || !_ws || _ws.readyState !== WebSocket.OPEN) return;
  _ws.send(JSON.stringify({
    type: 'resize',
    cols: _term.cols,
    rows: _term.rows
  }));
}

// Send a command to the terminal
function termRun(cmd) {
  const panel = $('term-panel');
  const isOpen = panel && panel.style.height && panel.style.height !== '0px';
  if (!isOpen) {
    toggleTerminal();
    setTimeout(() => termRun(cmd), 900);
    return;
  }
  if (_ws && _ws.readyState === WebSocket.OPEN) {
    _ws.send(cmd + '\n');
  } else {
    // Try to reconnect then send
    initTerminal();
    setTimeout(() => {
      if (_ws && _ws.readyState === WebSocket.OPEN) _ws.send(cmd + '\n');
    }, 1200);
  }
}

// ── Pipeline control panel ────────────────────────────────────
async function renderPipelineControl() {
  const status = await api('/api/pipeline/status').catch(() => ({running:false}));
  const health = await api('/api/health').catch(() => ({modules:{}}));
  const mods = health.modules || {};

  const modBtns = [
    [1,'Universe',15],[3,'Scorer',2],[9,'M&A',10],[10,'Insider',8],
    [11,'Forensics',15],[13,'Literature',20],[14,'Regulatory',5],
    [15,'Patents',15],[17,'Simulator',5],[18,'Sentiment',20],
    [19,'Competitive',15],[20,'FDA Language',10],[21,'KOL',20],[22,'Sites',15],
  ].map(([n,name,t]) => {
    const m = mods[n] || {};
    const cls = !m.last_run?'br':m.stale?'ba':m.fresh?'bg':'bdm';
    return `<div class="pipe-btn" onclick="runAndWatch(${n})" title="M${n}: ${name} (~${t}min)">
      <span class="pipe-num">M${n}</span>
      <span class="pipe-name">${name}</span>
      <span class="bd ${cls} pipe-status">${!m.last_run?'NEW':m.stale?'OLD':m.fresh?'OK':'—'}</span>
    </div>`;
  }).join('');

  const isRunning = status.running;
  return `
  <div class="pipe-panel">
    <div class="pipe-header">
      <span style="font-family:var(--head);font-size:13px;font-weight:600">Pipeline Control</span>
      <div style="display:flex;gap:7px;align-items:center">
        <div class="pipe-indicator ${isRunning?'running':'idle'}"></div>
        <span class="d" style="font-size:11px">${isRunning?'Running…':'Idle'}</span>
        <button class="btn btn-em xs" onclick="startPipeline()">${isRunning?'Running…':'▶▶ Full pipeline'}</button>
      </div>
    </div>
    <div class="pipe-grid">${modBtns}</div>
  </div>`;
}

async function startPipeline() {
  const r = await post('/api/pipeline/start', {});
  alert(r.message || 'Pipeline started');
  // Open terminal to watch
  const panel = $('term-panel');
  if (panel && (panel.style.height === '0px' || panel.style.height === '')) {
    toggleTerminal();
  }
}

async function runAndWatch(n) {
  const r = await post('/api/quick_run/'+n, {});
  // Open terminal
  const panel = $('term-panel');
  if (panel && (panel.style.height === '0px' || panel.style.height === '')) {
    toggleTerminal();
    setTimeout(() => termRun(`python3.11 run_scanner.py --module ${n}`), 1000);
  } else {
    termRun(`python3.11 run_scanner.py --module ${n}`);
  }
}

// Quick commands palette
const QUICK_CMDS = [
  ['Universe',    'python3.11 run_scanner.py --module 1'],
  ['Score all',   'python3.11 run_scanner.py --module 3'],
  ['Full pipeline','for m in 1 3 9 10 11 13 14 15 17 18 19 20 21 22; do python3.11 run_scanner.py --module $m; done'],
  ['Health',      'python3.11 run_scanner.py --module 7 --backtest'],
  ['Log outcome', 'python3.11 run_scanner.py --module 7 --log'],
  ['IC memo AVIR','python3.11 run_scanner.py --module 16 --ticker AVIR'],
  ['List data',   'ls -lh data/*.csv'],
  ['Tail log',    'tail -f logs/cron.log 2>/dev/null || echo "no log yet"'],
  ['Git status',  'git status 2>/dev/null || echo "not a git repo"'],
];

function renderQuickCmds() {
  return QUICK_CMDS.map(([label, cmd]) =>
    `<button class="qcmd" onclick="termRun('${cmd.replace(/'/g,"\\'")}')"><span>${label}</span></button>`
  ).join('');
}

// ── HOOK into render ──────────────────────────────────────────
const _prevRenderTerm = window.render;
window.render = async function() {
  _prevRenderTerm();
  // After render, refresh pipeline control panel if it exists
  const pp = $('pipeline-control');
  if (pp) {
    const html = await renderPipelineControl();
    pp.innerHTML = html;
  }
};
