(() => {
  const $ = (id) => document.getElementById(id);
  const STATUS_LABEL = { done: 'DONE', running: 'RUNNING', queued: 'QUEUED', skipped: 'OFF' };
  const ANALYST_NAMES = { market: 'Market', social: 'Social', news: 'News', fundamentals: 'Fundamentals' };

  const state = {
    reports: {},
    tab: 'market',
    quote: null,
    range: 63,
    running: false,
    timer: null,
    startedAt: 0,
    source: null,
    stages: null,
    debate: [],
    riskDebate: [],
    decision: null,
    view: 'terminal',
    roomDebate: 'research',
    expanded: new Set(),
    paper: null,
    plan: null,
    indicators: [],
    tutor: { messages: [], busy: false, key: '' },
  };

  // ---------- helpers ----------
  const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function renderMarkdown(text) {
    if (!text) return '';
    if (window.marked && window.DOMPurify) return DOMPurify.sanitize(marked.parse(text));
    return `<div style="white-space: pre-wrap">${escapeHtml(text)}</div>`;
  }

  function plainSummary(text, max = 280) {
    if (!text) return '';
    const clean = (p) => p.replace(/^\s*(#+|[-*+]\s|>)\s*/gm, '').replace(/[*_`|]+/g, '').replace(/\s+/g, ' ').trim();
    const paras = text.split(/\n\s*\n/).map(clean).filter(Boolean);
    const para = paras.find((p) => p.length > 60) || paras.join(' ');
    return para.length > max ? para.slice(0, max).replace(/\s+\S*$/, '') + '…' : para;
  }

  function lastWeekday() {
    const d = new Date();
    d.setDate(d.getDate() - 1);
    while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() - 1);
    return d.toISOString().slice(0, 10);
  }

  function showBanner(msg) {
    const b = $('banner');
    b.textContent = msg || '';
    b.hidden = !msg;
  }

  async function getJSON(url, opts) {
    const res = await fetch(url, opts);
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || `Request failed (${res.status})`);
    return body;
  }

  const fmtTime = (s) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

  // ---------- pipeline ----------
  function defaultStages(analysts) {
    const on = new Set(analysts);
    return [
      { group: '01 ANALYSTS', agents: Object.keys(ANALYST_NAMES).map((id) => ({ id, name: ANALYST_NAMES[id], status: on.has(id) ? 'queued' : 'skipped' })) },
      { group: '02 RESEARCH DEBATE', agents: [{ name: 'Bull researcher', status: 'queued' }, { name: 'Bear researcher', status: 'queued' }, { name: 'Research manager', status: 'queued' }] },
      { group: '03 TRADER', agents: [{ name: 'Trader', status: 'queued' }] },
      { group: '04 RISK DEBATE', agents: [{ name: 'Aggressive', status: 'queued' }, { name: 'Conservative', status: 'queued' }, { name: 'Neutral', status: 'queued' }] },
      { group: '05 DECISION', agents: [{ name: 'Portfolio manager', status: 'queued' }] },
    ];
  }

  function renderStages(stages, analysts) {
    // Keep unselected analysts visible but dimmed.
    if (analysts) {
      const shown = new Set(stages[0].agents.map((a) => a.id));
      Object.keys(ANALYST_NAMES).forEach((id) => {
        if (!shown.has(id)) stages[0].agents.push({ id, name: ANALYST_NAMES[id], status: 'skipped' });
      });
      const order = Object.keys(ANALYST_NAMES);
      stages[0].agents.sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
    }
    $('stages').innerHTML = stages.map((s) => `
      <div class="stage">
        <div class="stage-title">${escapeHtml(s.group)}</div>
        ${s.agents.map((a) => `
          <div class="agent ${a.status}">
            <span class="dot"></span>
            <span class="name">${escapeHtml(a.name)}</span>
            <span class="st">${STATUS_LABEL[a.status] || ''}</span>
          </div>`).join('')}
      </div>`).join('');
    state.stages = stages;
    renderRoom();
  }

  // ---------- reports ----------
  const TAB_KEYS = {
    market: ['market'], social: ['social'], news: ['news'], fundamentals: ['fundamentals'],
    debate: ['bull', 'bear', 'research_manager'], trader: ['trader'],
    risk: ['aggressive', 'conservative', 'neutral'], final: ['final'],
  };

  function sectioned(parts) {
    return parts.filter((p) => p.text).map((p) => `<div class="speaker ${p.cls}">${p.label}</div>${renderMarkdown(p.text)}`).join('');
  }

  function renderReport() {
    const r = state.reports;
    let html = '';
    switch (state.tab) {
      case 'debate':
        html = sectioned([
          { label: 'BULL RESEARCHER', cls: 'bull', text: r.bull },
          { label: 'BEAR RESEARCHER', cls: 'bear', text: r.bear },
          { label: 'RESEARCH MANAGER · VERDICT', cls: 'judge', text: r.research_manager },
        ]);
        break;
      case 'risk':
        html = sectioned([
          { label: 'AGGRESSIVE', cls: 'bull', text: r.aggressive },
          { label: 'CONSERVATIVE', cls: 'bear', text: r.conservative },
          { label: 'NEUTRAL', cls: 'judge', text: r.neutral },
        ]);
        break;
      default:
        html = renderMarkdown(r[state.tab]);
    }
    $('report').innerHTML = html || `<p class="placeholder">${state.running ? 'Waiting for this agent…' : 'No report yet. Run an analysis or open a past run.'}</p>`;
    $('indicators-box').hidden = state.tab !== 'market';

    document.querySelectorAll('#tabs button').forEach((b) => {
      b.classList.toggle('active', b.dataset.tab === state.tab);
      b.setAttribute('aria-selected', b.dataset.tab === state.tab);
      b.classList.toggle('has-content', TAB_KEYS[b.dataset.tab].some((k) => r[k]));
    });
    renderRoom();
    renderTutorContext();
  }

  // ---------- decision ----------
  function renderDecision(decision, finalText, chips) {
    const el = $('decision');
    el.className = 'decision-word';
    if (decision === 'pending') {
      el.textContent = 'RUNNING…';
      el.classList.add('pending');
      $('decision-summary').textContent = 'The agents are working. Reports fill in on the left as each agent finishes.';
    } else if (decision) {
      el.textContent = decision;
      el.classList.add(decision.toLowerCase());
      $('decision-summary').textContent = plainSummary(finalText) || '';
    } else {
      el.textContent = '—';
    }
    $('decision-chips').innerHTML = (chips || []).map((c) => `<span class="chip">${escapeHtml(c)}</span>`).join('');
    state.decision = decision;
    renderRoom();
  }

  // ---------- chart ----------
  function renderChart() {
    const svg = $('chart');
    const q = state.quote;
    if (!q || !q.close.length) { svg.innerHTML = ''; return; }
    const n = Math.min(state.range, q.close.length);
    const close = q.close.slice(-n);
    const sma = q.sma50.slice(-n);
    const vals = close.concat(sma.filter((v) => v != null));
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const pad = (hi - lo) * 0.08 || 1;
    const y = (v) => 175 - ((v - (lo - pad)) / (hi - lo + 2 * pad)) * 170;
    const x = (i) => (n === 1 ? 300 : (i / (n - 1)) * 600);
    const line = (arr) => arr.map((v, i) => (v == null ? null : `${x(i).toFixed(1)},${y(v).toFixed(1)}`)).filter(Boolean).join(' ');
    svg.innerHTML = `
      <line x1="0" y1="45" x2="600" y2="45" stroke="#1E252D"/><line x1="0" y1="90" x2="600" y2="90" stroke="#1E252D"/><line x1="0" y1="135" x2="600" y2="135" stroke="#1E252D"/>
      <polyline fill="none" stroke="#5B6672" stroke-width="1.5" stroke-dasharray="4 4" vector-effect="non-scaling-stroke" points="${line(sma)}"/>
      <polyline fill="none" stroke="#4C9AFF" stroke-width="2" vector-effect="non-scaling-stroke" points="${line(close)}"/>`;
    svg.setAttribute('aria-label', `${q.ticker} closing price, last ${n} trading days, from ${close[0]} to ${close[close.length - 1]}`);
  }

  function renderQuote() {
    const q = state.quote;
    $('q-ticker').textContent = q ? q.ticker : '—';
    $('q-last').textContent = q ? q.last.toFixed(2) : '';
    const ch = $('q-change');
    ch.textContent = q ? `${q.change_pct >= 0 ? '+' : ''}${q.change_pct.toFixed(2)}%` : '';
    ch.className = q ? (q.change_pct >= 0 ? 'up' : 'down') : '';
    $('q-asof').textContent = q ? `close ${q.as_of}` : '';
    renderChart();
  }

  // ---------- market data ----------
  async function loadMarket(ticker, date, withNews = true) {
    state.quote = null;
    state.indicators = [];
    renderQuote();
    $('indicators').innerHTML = `<tr><td colspan="3" class="loading">Loading…</td></tr>`;
    $('news-list').innerHTML = withNews ? `<div class="loading">Scoring headlines…</div>` : `<div class="loading">Headlines are scored when you run an analysis.</div>`;
    $('news-score').textContent = '—';
    $('news-bar').innerHTML = '';
    $('news-counts').innerHTML = '';
    const qs = `ticker=${encodeURIComponent(ticker)}&date=${date}`;

    getJSON(`/api/quote?${qs}`).then((q) => { state.quote = q; renderQuote(); })
      .catch((e) => { $('q-ticker').textContent = ticker; $('q-asof').textContent = e.message; });

    getJSON(`/api/indicators?${qs}`).then(({ rows }) => {
      state.indicators = rows;
      $('indicators').innerHTML = rows.length
        ? rows.map((r) => `<tr><td>${escapeHtml(r.name)}</td><td>${escapeHtml(r.value)}</td><td class="tone-${r.tone}">${escapeHtml(r.signal)}</td></tr>`).join('')
        : `<tr><td colspan="3" class="loading">Not enough price history.</td></tr>`;
    }).catch((e) => { $('indicators').innerHTML = `<tr><td colspan="3" class="loading">${escapeHtml(e.message)}</td></tr>`; });

    if (withNews) getJSON(`/api/news?${qs}`).then(renderNews)
      .catch((e) => { $('news-list').innerHTML = `<div class="loading">${escapeHtml(e.message)}</div>`; });
  }

  function renderNews(rep) {
    const arts = rep.articles || [];
    if (!arts.length) { $('news-list').innerHTML = `<div class="loading">No articles found for this window.</div>`; return; }
    const score = rep.overall_score;
    const sEl = $('news-score');
    sEl.textContent = `${score >= 0 ? '+' : ''}${score.toFixed(2)}`;
    sEl.className = `mono ${score >= 0.15 ? 'tone-bull' : score <= -0.15 ? 'tone-bear' : 'tone-neutral'}`;
    const b = rep.bullish_count, nt = rep.neutral_count, br = rep.bearish_count;
    $('news-bar').innerHTML = `<div style="flex:${b};background:var(--bull)"></div><div style="flex:${nt};background:var(--queued)"></div><div style="flex:${br};background:var(--bear)"></div>`;
    $('news-bar').setAttribute('role', 'img');
    $('news-bar').setAttribute('aria-label', `${b} bullish, ${nt} neutral, ${br} bearish articles`);
    $('news-counts').innerHTML = `<span>${b} bull</span><span>${nt} neutral</span><span>${br} bear</span>`;
    const tone = (s) => (s === 'bullish' ? 'tone-bull' : s === 'bearish' ? 'tone-bear' : 'tone-neutral');
    $('news-list').innerHTML = arts.slice().sort((a, c) => Math.abs(c.score) - Math.abs(a.score)).map((a) => `
      <article class="article">
        <div class="meta"><span>${escapeHtml(a.source || '—')} · ${escapeHtml(a.date || '')}</span><span class="${tone(a.sentiment)}">${a.score >= 0 ? '+' : ''}${Number(a.score).toFixed(2)}</span></div>
        <div class="title">${escapeHtml(a.title)}</div>
        ${a.reason ? `<div class="reason">${escapeHtml(a.reason)}</div>` : ''}
      </article>`).join('');
  }

  // ---------- runs ----------
  function setRunning(on) {
    state.running = on;
    $('run-btn').disabled = on;
    $('run-btn').textContent = on ? 'RUNNING…' : 'RUN ANALYSIS';
    clearInterval(state.timer);
    if (on) {
      state.startedAt = Date.now();
      state.timer = setInterval(() => { $('elapsed').textContent = `Elapsed ${fmtTime((Date.now() - state.startedAt) / 1000)}`; }, 1000);
    }
  }

  async function startRun(e) {
    e.preventDefault();
    if (state.running) return;
    showBanner('');
    const ticker = $('ticker').value.trim().toUpperCase();
    const date = $('date').value;
    const analysts = [...document.querySelectorAll('input[name=analyst]:checked')].map((i) => i.value);
    if (!analysts.length) { showBanner('Pick at least one analyst.'); return; }
    const presetLabel = $('preset').selectedOptions[0]?.textContent || '';
    const rounds = Number($('rounds').value);

    let run;
    try {
      run = await getJSON('/api/runs', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ticker, date, preset: $('preset').value, debate_rounds: rounds, analysts }),
      });
    } catch (err) { showBanner(err.message); return; }

    state.reports = {};
    state.debate = [];
    state.riskDebate = [];
    state.expanded.clear();
    state.tab = analysts[0];
    renderReport();
    renderStages(defaultStages(analysts));
    $('tool-calls').textContent = 'Tool calls 0';
    const chips = [ticker, date, presetLabel, `${rounds} round${rounds > 1 ? 's' : ''}`];
    renderDecision('pending', '', chips);
    state.plan = null;
    $('paper-trade').innerHTML = '';
    setRunning(true);
    loadMarket(ticker, date);

    const es = new EventSource(`/api/runs/${run.id}/events`);
    state.source = es;
    es.onmessage = (msg) => {
      const ev = JSON.parse(msg.data);
      if (ev.type === 'state') {
        renderStages(ev.stages, analysts);
        state.reports = ev.reports;
        state.debate = ev.debate || [];
        state.riskDebate = ev.risk_debate || [];
        $('tool-calls').textContent = `Tool calls ${ev.tool_calls}`;
        renderReport();
      } else if (ev.type === 'done') {
        es.close();
        setRunning(false);
        $('elapsed').textContent = `Elapsed ${fmtTime(ev.elapsed)}`;
        renderDecision(ev.decision || 'UNCLEAR', state.reports.final, chips);
        state.tab = 'final';
        renderReport();
        loadHistory();
        loadPlan(ticker, date);
        loadPaper();
      } else if (ev.type === 'error') {
        es.close();
        setRunning(false);
        renderDecision(null, '', chips);
        $('decision-summary').textContent = 'The run stopped with an error.';
        showBanner(ev.message);
      }
    };
    es.onerror = () => {
      if (es.readyState === EventSource.CLOSED && state.running) {
        setRunning(false);
        showBanner('Lost connection to the server.');
      }
    };
  }

  async function loadHistory() {
    let html;
    try {
      const { items } = await getJSON('/api/history');
      html = items.length
        ? items.map((i) => `<li><button type="button" data-ticker="${escapeHtml(i.ticker)}" data-date="${escapeHtml(i.date)}"><span>${escapeHtml(i.ticker)}</span><span>${escapeHtml(i.date)}</span></button></li>`).join('')
        : `<li class="empty">No saved runs yet.</li>`;
    } catch { html = `<li class="empty">Couldn't load history.</li>`; }
    $('history').innerHTML = html;
    $('room-history').innerHTML = html;
  }

  async function openHistory(ticker, date) {
    if (state.running) return;
    showBanner('');
    try {
      const data = await getJSON(`/api/history/${encodeURIComponent(ticker)}/${date}`);
      $('ticker').value = ticker;
      $('date').value = date;
      state.reports = data.reports;
      state.debate = data.debate || [];
      state.riskDebate = data.risk_debate || [];
      state.expanded.clear();
      state.tab = 'final';
      renderStages(data.stages, Object.keys(ANALYST_NAMES).filter((a) => data.reports[a]));
      renderReport();
      renderDecision(data.decision || 'UNCLEAR', data.reports.final, [ticker, date, 'Saved run']);
      $('elapsed').textContent = 'Elapsed —';
      $('tool-calls').textContent = 'Tool calls —';
      loadMarket(ticker, date, false);
      loadPlan(ticker, date);
    } catch (err) { showBanner(err.message); }
  }

  // ---------- paper trading ----------
  const usd = (n) => `${n < 0 ? '-' : ''}$${Math.abs(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const signed = (n) => `${n >= 0 ? '+' : '-'}${usd(Math.abs(n))}`;
  const plTone = (n) => (n > 0 ? 'up' : n < 0 ? 'down' : 'muted');

  async function loadPaper() {
    let p;
    try { p = await getJSON('/api/paper'); } catch (err) {
      $('paper-stats').innerHTML = `<div class="stat"><span>ALPACA</span><b class="small">${escapeHtml(err.message)}</b></div>`;
      return;
    }
    if (!p.configured) {
      $('paper-stats').innerHTML = `<div class="stat"><span>NOT CONNECTED</span><b class="small">Add ALPACA_API_KEY and ALPACA_SECRET_KEY to .env and restart.</b></div>`;
      $('paper-kill').hidden = true;
      return;
    }
    state.paper = p;
    const a = p.account;
    const mk = $('paper-market');
    mk.textContent = p.halted ? 'HALTED' : p.market_open ? 'MARKET OPEN' : 'MARKET CLOSED';
    mk.className = `chip ${p.halted ? 'halted' : p.market_open ? 'open' : 'closed'}`;
    const kill = $('paper-kill');
    kill.hidden = false;
    kill.textContent = p.halted ? 'RESUME TRADING' : 'KILL SWITCH';
    kill.classList.toggle('resume', p.halted);

    const lim = p.limits;
    $('paper-stats').innerHTML = [
      ['EQUITY', usd(a.equity), ''],
      ["TODAY'S P&L", `${signed(a.day_pl)} (${a.day_pl_pct >= 0 ? '+' : ''}${a.day_pl_pct.toFixed(2)}%)`, plTone(a.day_pl)],
      ['CASH', usd(a.cash), ''],
      ['ORDERS TODAY', `${p.orders_today} / ${lim.MAX_ORDERS_PER_DAY}`, ''],
      ['LIMITS', `${usd(lim.MAX_POSITION_USD).replace('.00', '')}/stock · stop ${lim.STOP_LOSS_PCT}%`, 'small'],
    ].map(([k, v, cls]) => `<div class="stat"><span>${k}</span><b class="${cls}">${escapeHtml(v)}</b></div>`).join('');

    $('paper-positions').innerHTML = p.positions.length
      ? p.positions.map((x) => `<tr><td>${escapeHtml(x.symbol)}</td><td>${x.qty}</td><td>${x.avg_entry.toFixed(2)}</td><td>${x.price.toFixed(2)}</td><td>${usd(x.market_value)}</td>
          <td class="${plTone(x.unrealized_pl)}">${signed(x.unrealized_pl)} (${x.unrealized_pl_pct.toFixed(1)}%)</td></tr>`).join('')
      : `<tr><td colspan="6" class="empty">No open positions.</td></tr>`;

    $('paper-orders').innerHTML = p.orders.length
      ? p.orders.map((o) => {
          const t = o.submitted_at ? new Date(o.submitted_at) : null;
          const when = t ? `${t.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })} ${t.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : '—';
          const px = o.filled_avg_price ? ` @ ${Number(o.filled_avg_price).toFixed(2)}` : o.stop_price ? ` stop ${Number(o.stop_price).toFixed(2)}` : o.limit_price ? ` lmt ${Number(o.limit_price).toFixed(2)}` : '';
          return `<tr><td>${when}</td><td class="l">${escapeHtml(o.symbol)}</td><td class="${o.side === 'buy' ? 'up' : 'down'}">${escapeHtml(o.side.toUpperCase())}</td>
            <td>${escapeHtml(o.qty || '')}</td><td>${escapeHtml(o.type)}${escapeHtml(px)}</td><td>${escapeHtml(o.status.replace(/_/g, ' '))}</td></tr>`;
        }).join('')
      : `<tr><td colspan="6" class="empty">No orders in the last 7 days.</td></tr>`;
  }

  async function loadPlan(ticker, date) {
    const box = $('paper-trade');
    box.innerHTML = `<div class="loading">Checking the paper order for ${escapeHtml(ticker)}…</div>`;
    let p;
    try {
      p = await getJSON('/api/paper/plan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ticker, date }) });
    } catch (err) { box.innerHTML = `<p class="trade-note">${escapeHtml(err.message)}</p>`; return; }
    state.plan = p;
    let what;
    if (p.action === 'buy') what = `BUY ${p.qty} ${p.ticker} ≈ ${usd(p.est_value)}`;
    else if (p.action === 'sell') what = `SELL ${p.qty} ${p.ticker} ≈ ${usd(p.est_value)}`;
    else what = `${p.decision} ${p.ticker} · no order`;
    const exits = p.action === 'buy' ? `<span class="muted small">stop ${p.stop_price.toFixed(2)} · target ${p.take_profit.toFixed(2)}</span>` : '';
    const button = p.action === 'none' ? '' : `<button type="button" class="place" id="paper-place" ${p.allowed ? '' : 'disabled'}>PLACE PAPER ORDER</button>`;
    box.innerHTML = `
      <div class="trade-line"><span class="eyebrow">AGENTS' ORDER · ${escapeHtml(p.trade_date)}</span><span class="what ${p.action === 'buy' ? 'up' : p.action === 'sell' ? 'down' : ''}">${escapeHtml(what)}</span>${exits}${button}</div>
      ${p.checks.length ? `<ul class="checks">${p.checks.map((c) => `<li class="${c.ok ? '' : 'fail'}"><b>${c.ok ? '✓' : '✗'}</b><span>${escapeHtml(c.name)} <small>${escapeHtml(c.detail)}</small></span></li>`).join('')}</ul>` : ''}
      ${p.reason ? `<p class="trade-note">${escapeHtml(p.reason)}</p>` : ''}`;
  }

  async function placeOrder() {
    const p = state.plan;
    if (!p || !p.allowed) return;
    const msg = p.action === 'buy'
      ? `Place a PAPER order to buy ${p.qty} ${p.ticker} at market (≈ ${usd(p.est_value)}), with a stop at ${p.stop_price.toFixed(2)} and a target at ${p.take_profit.toFixed(2)}?`
      : `Place a PAPER order to sell all ${p.qty} ${p.ticker} at market (≈ ${usd(p.est_value)})?`;
    if (!confirm(msg)) return;
    $('paper-place').disabled = true;
    try {
      const res = await getJSON('/api/paper/execute', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ticker: p.ticker, date: p.trade_date }) });
      showBanner('');
      $('paper-trade').innerHTML = `<p class="trade-note">Paper order sent: ${escapeHtml(res.order.side.toUpperCase())} ${escapeHtml(res.order.qty)} ${escapeHtml(res.order.symbol)} · status ${escapeHtml(res.order.status)}.</p>`;
    } catch (err) { showBanner(err.message); loadPlan(p.ticker, p.trade_date); }
    loadPaper();
  }

  async function toggleKill() {
    const halted = state.paper && state.paper.halted;
    if (!halted && !confirm('KILL SWITCH: halt trading, cancel every open order and close every position in the paper account?')) return;
    try {
      const res = await getJSON(halted ? '/api/paper/resume' : '/api/paper/kill', { method: 'POST' });
      showBanner(res.errors && res.errors.length ? `Kill switch: ${res.errors.join('; ')}` : '');
    } catch (err) { showBanner(err.message); }
    await loadPaper();
    if (state.plan) loadPlan(state.plan.ticker, state.plan.trade_date);
  }

  // ---------- agent room ----------
  const SPEAKER = {
    bull: { name: 'Bull researcher', tone: 'bull', color: '#1D4ED8', side: 'left', icon: '<polyline points="4 15 12 7 20 15"></polyline>' },
    bear: { name: 'Bear researcher', tone: 'bear', color: '#C2410C', side: 'right', icon: '<polyline points="4 9 12 17 20 9"></polyline>' },
    aggressive: { name: 'Aggressive analyst', tone: 'bull', color: '#1D4ED8', side: 'left', letter: 'A' },
    conservative: { name: 'Conservative analyst', tone: 'bear', color: '#C2410C', side: 'right', letter: 'C' },
    neutral: { name: 'Neutral analyst', tone: 'mid', color: '#4B5563', side: 'left', letter: 'N' },
  };
  const ROUND_SIZE = { research: 2, risk: 3 };
  const CLAMP_AT = 700;

  const allAgents = () => (state.stages || []).flatMap((s) => s.agents);

  function stageStatus(stage) {
    const agents = stage.agents.filter((a) => a.status !== 'skipped');
    if (agents.length && agents.every((a) => a.status === 'done')) return 'done';
    if (agents.some((a) => a.status === 'running' || a.status === 'done')) return 'running';
    return 'queued';
  }

  function extractDecision(text) {
    if (!text) return null;
    const explicit = text.match(/FINAL TRANSACTION PROPOSAL:\s*\**\s*(BUY|SELL|HOLD)/i);
    if (explicit) return explicit[1].toUpperCase();
    const all = text.match(/\b(BUY|SELL|HOLD)\b/g);
    return all ? all[all.length - 1] : null;
  }

  function stepDetail(i, status) {
    const r = state.reports;
    if (i === 0) {
      if (status === 'queued') return 'Waiting';
      const filed = Object.keys(ANALYST_NAMES).filter((a) => r[a]).length;
      const total = state.stages ? state.stages[0].agents.filter((a) => a.status !== 'skipped').length : 4;
      return `${filed} of ${total} reports filed`;
    }
    if (status === 'done') {
      if (i === 1) return 'Verdict ready';
      if (i === 2) return `Proposed ${extractDecision(r.trader) || 'a plan'}`;
      if (i === 3) return 'Risk reviewed';
      return state.decision && state.decision !== 'pending' ? `Final: ${state.decision}` : 'Done';
    }
    if (status === 'running') return i === 1 || i === 3 ? 'Debating…' : 'Working…';
    return 'Waiting';
  }

  function renderProgress() {
    const names = ['Analysts', 'Research debate', 'Trader', 'Risk debate', 'Decision'];
    const stages = state.stages || defaultStages(Object.keys(ANALYST_NAMES));
    $('room-progress').innerHTML = stages.map((stage, i) => {
      const st = stageStatus(stage);
      const num = st === 'done'
        ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true"><polyline points="5 12 10 17 19 7"></polyline></svg>'
        : i + 1;
      return `<div class="step ${st}">
        <div class="step-num">${num}</div>
        <div class="step-text"><b>${names[i]}</b><span>${escapeHtml(stepDetail(i, st))}</span></div>
        <div class="step-line"></div>
      </div>`;
    }).join('');
  }

  function avatar(sp) {
    const inner = sp.icon
      ? `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" stroke-width="2.5" aria-hidden="true">${sp.icon}</svg>`
      : sp.letter;
    return `<div class="avatar" style="background:${sp.color}" aria-hidden="true">${inner}</div>`;
  }

  function moreButton(key, text) {
    if (text.length <= CLAMP_AT) return '';
    return `<button type="button" class="more" data-expand="${key}">${state.expanded.has(key) ? 'Show less' : 'Show more'}</button>`;
  }

  const clampClass = (key, text) => (text.length > CLAMP_AT && !state.expanded.has(key) ? 'clamped' : '');

  function renderThread() {
    const research = state.roomDebate === 'research';
    const msgs = research ? state.debate : state.riskDebate;
    const verdictText = research ? state.reports.research_manager : state.reports.final;
    const perRound = ROUND_SIZE[state.roomDebate];
    const roundLabel = msgs.length ? `round ${Math.ceil(msgs.length / perRound)}` : 'not started';

    $('debate-title').textContent = research ? 'Research debate' : 'Risk debate';
    $('debate-sub').textContent = research
      ? `Bull vs Bear, judged by the Research Manager · ${roundLabel}`
      : `Aggressive, Conservative and Neutral, judged by the Portfolio Manager · ${roundLabel}`;
    document.querySelectorAll('.pills button').forEach((b) => {
      const on = b.dataset.debate === state.roomDebate;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on);
    });

    let html = msgs.map((m, i) => {
      const sp = SPEAKER[m.speaker];
      const key = `${state.roomDebate}-${i}`;
      return `<div class="msg ${sp.side === 'right' ? 'right' : ''}">
        ${avatar(sp)}
        <div class="msg-body">
          <div class="msg-meta"><b style="color:${sp.color}">${sp.name}</b> · Round ${Math.floor(i / perRound) + 1}</div>
          <div class="bubble tone-${sp.tone}-bg ${clampClass(key, m.text)}">${renderMarkdown(m.text)}</div>
          ${moreButton(key, m.text)}
        </div>
      </div>`;
    }).join('');

    if (verdictText) {
      const key = `${state.roomDebate}-verdict`;
      const done = state.decision && state.decision !== 'pending';
      const judge = research ? 'Research Manager verdict' : `Portfolio Manager decision${done ? ` — ${state.decision}` : ''}`;
      html += `<div class="verdict">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#15171A" stroke-width="2" aria-hidden="true"><path d="M12 3v18"></path><path d="M5 7h14"></path><path d="M5 7l-3 7h6z"></path><path d="M19 7l-3 7h6z"></path></svg>
        <div class="verdict-body"><b>${judge}</b>
          <div class="bubble ${clampClass(key, verdictText)}" style="padding:0">${renderMarkdown(verdictText)}</div>
          ${moreButton(key, verdictText)}
        </div>
      </div>`;
    }

    if (!html) {
      const msg = !state.running
        ? 'Run an analysis or open a past run to watch the agents debate.'
        : research
          ? 'The debate starts once the analysts have filed their reports.'
          : 'The risk team debates after the Trader makes a plan.';
      html = `<div class="empty">${msg}</div>`;
    }
    const thread = $('thread');
    const atBottom = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 40;
    thread.innerHTML = html;
    if (state.running && atBottom) thread.scrollTop = thread.scrollHeight;
  }

  function renderActivity() {
    const running = allAgents().filter((a) => a.status === 'running').map((a) => a.name);
    $('room-activity').innerHTML = state.running && running.length
      ? `<span class="pulse" aria-hidden="true"></span>${escapeHtml(running.join(', '))} ${running.length > 1 ? 'are' : 'is'} working…`
      : '';
  }

  function renderRoomDecision() {
    const r = state.reports;
    const d = state.decision;
    const ticker = escapeHtml($('ticker').value.toUpperCase());
    let html;
    if (d && d !== 'pending') {
      html = `<div class="label">Final decision · Portfolio Manager</div>
        <div class="big"><span class="word ${d.toLowerCase()}">${escapeHtml(d)}</span><span class="sub">${ticker}</span></div>
        <p>${escapeHtml(plainSummary(r.final))}</p>`;
    } else if (r.trader) {
      const t = extractDecision(r.trader) || 'PLAN';
      html = `<div class="label">Trader's proposal · awaiting risk sign-off</div>
        <div class="big"><span class="word ${t.toLowerCase()}">${escapeHtml(t)}</span><span class="sub">${ticker}</span></div>
        <p>${escapeHtml(plainSummary(r.trader))}</p>`;
    } else {
      html = `<div class="label">Decision</div>
        <div class="big"><span class="word">${d === 'pending' ? 'Working…' : '—'}</span></div>
        <p>${d === 'pending' ? 'The Trader proposes a plan after the research debate.' : 'Start an analysis to see what the team decides.'}</p>`;
    }
    $('room-decision').innerHTML = html;
  }

  function renderRoomReports() {
    const statusOf = Object.fromEntries((state.stages ? state.stages[0].agents : []).map((a) => [a.id, a.status]));
    const TAG = { done: 'Filed', running: 'Working', queued: 'Queued', skipped: 'Off' };
    $('room-reports').innerHTML = Object.keys(ANALYST_NAMES).map((id) => {
      const text = state.reports[id];
      const st = statusOf[id] || (text ? 'done' : 'queued');
      const body = text ? escapeHtml(plainSummary(text, 200)) : st === 'skipped' ? 'Not part of this run.' : 'No report yet.';
      return `<article class="rcard">
        <div class="rcard-head"><b>${ANALYST_NAMES[id]}</b><span class="tag ${st}">${TAG[st]}</span></div>
        <p>${body}</p>
        <button type="button" class="open" data-open="${id}" ${text ? '' : 'disabled'}>Read full report</button>
      </article>`;
    }).join('');
  }

  function renderRoom() {
    if (state.view !== 'room') return;
    renderProgress();
    renderThread();
    renderActivity();
    renderRoomDecision();
    renderRoomReports();
  }

  function setView(view) {
    state.view = view;
    document.body.classList.toggle('room-mode', view === 'room');
    $('room').hidden = view !== 'room';
    document.querySelectorAll('.view-toggle button').forEach((b) => {
      const on = b.dataset.view === view;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on);
    });
    try { localStorage.setItem('ta-view', view); } catch {}
    renderRoom();
    renderTutorContext();
  }

  // ---------- tutor chat ----------
  const TUTOR_SUGGEST = {
    market: ['What do RSI and MACD mean here?', 'Is the price trend up or down?', 'What is a moving average?'],
    social: ['What does sentiment mean?', 'Should social media move a stock price?'],
    news: ['Which news here matters most?', 'How does news affect a stock price?'],
    fundamentals: ['Explain the P/E ratio in this report', 'Is this company making money?', 'What is free cash flow?'],
    debate: ['What are the bull and bear arguing about?', 'Who made the stronger case?'],
    trader: ['What is the trader actually proposing?', 'What is a stop-loss?'],
    risk: ['What are the biggest risks here?', 'Why do the risk analysts disagree?'],
    final: ['Explain this decision like I am new to investing', 'What would change this decision?', 'How sure are the agents?'],
    room: ['What are the bull and bear arguing about?', 'Who made the stronger case?', 'What happens after the debate?'],
    empty: ['How does this app work?', 'What do BUY, SELL and HOLD mean?', 'What does each agent do?'],
  };
  const TAB_NAMES = { market: 'Market', social: 'Social', news: 'News', fundamentals: 'Fundamentals', debate: 'Bull / Bear', trader: 'Trader', risk: 'Risk', final: 'Final' };

  const hasReports = () => Object.values(state.reports || {}).some((t) => t && String(t).trim());
  const tutorKey = () => `${$('ticker').value.trim().toUpperCase()}|${$('date').value}`;

  function tutorContext() {
    const q = state.quote;
    return {
      ticker: $('ticker').value.trim().toUpperCase(),
      date: $('date').value,
      view: state.view,
      tab: state.tab,
      running: state.running,
      decision: state.decision,
      quote: q ? { last: q.last, change_pct: q.change_pct, as_of: q.as_of } : null,
      indicators: state.indicators,
      reports: state.reports,
    };
  }

  function renderTutorContext() {
    if ($('tutor').hidden) return;
    const [ticker, date] = tutorKey().split('|');
    const where = state.view === 'room' ? 'Agent Room' : `${TAB_NAMES[state.tab] || state.tab} tab`;
    $('tutor-context').textContent = hasReports() ? `Looking at ${ticker} · ${date} · ${where}` : 'No analysis open yet';
    const key = !hasReports() ? 'empty' : state.view === 'room' ? 'room' : state.tab;
    $('tutor-suggest').innerHTML = state.tutor.messages.length > 1 ? '' : (TUTOR_SUGGEST[key] || [])
      .map((s) => `<button type="button">${escapeHtml(s)}</button>`).join('');
  }

  function renderTutorLog(streamingText) {
    const log = $('tutor-log');
    const msgs = state.tutor.messages;
    let html = msgs.map((m) => m.role === 'user'
      ? `<div class="tutor-msg user">${escapeHtml(m.content)}</div>`
      : `<div class="tutor-msg assistant md">${renderMarkdown(m.content)}</div>`).join('');
    if (streamingText !== undefined) {
      html += streamingText
        ? `<div class="tutor-msg assistant md">${renderMarkdown(streamingText)}</div>`
        : `<div class="tutor-msg assistant thinking">Thinking…</div>`;
    }
    if (!html) html = `<div class="tutor-empty">Ask anything about what you're looking at: a word you don't know, a number in a report, or why the agents decided what they did. The tutor reads the same reports you see.</div>`;
    log.innerHTML = html;
    log.scrollTop = log.scrollHeight;
  }

  function setTutorOpen(open) {
    $('tutor').hidden = !open;
    $('tutor-open').setAttribute('aria-expanded', open);
    if (open) { renderTutorContext(); renderTutorLog(); $('tutor-input').focus(); }
  }

  async function askTutor(question) {
    question = question.trim();
    if (!question || state.tutor.busy) return;
    const key = tutorKey();
    if (state.tutor.key && state.tutor.key !== key) state.tutor.messages = [];  // new stock or date: start fresh
    state.tutor.key = key;
    state.tutor.messages.push({ role: 'user', content: question });
    state.tutor.busy = true;
    $('tutor-send').disabled = true;
    $('tutor-input').value = '';
    renderTutorContext();
    renderTutorLog('');

    let answer = '';
    try {
      const res = await fetch('/api/tutor', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ preset: $('preset').value, messages: state.tutor.messages, context: tutorContext() }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(typeof body.detail === 'string' ? body.detail : `Request failed (${res.status})`);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        answer += decoder.decode(value, { stream: true });
        renderTutorLog(answer);
      }
      answer += decoder.decode();
    } catch (err) {
      answer += `${answer ? '\n\n' : ''}*Couldn't reach the tutor: ${err.message}*`;
    }
    state.tutor.messages.push({ role: 'assistant', content: answer || '*No answer came back. Try again.*' });
    state.tutor.busy = false;
    $('tutor-send').disabled = false;
    renderTutorLog();
    renderTutorContext();
  }

  // ---------- init ----------
  async function init() {
    $('date').value = lastWeekday();
    $('date').max = new Date().toISOString().slice(0, 10);
    renderStages(defaultStages(Object.keys(ANALYST_NAMES)));
    renderReport();

    try {
      const cfg = await getJSON('/api/config');
      $('preset').innerHTML = cfg.presets.map((p) => `<option value="${p.id}" ${p.available ? '' : 'disabled'}>${escapeHtml(p.label)}${p.available ? '' : ' (no key)'}</option>`).join('');
      const first = cfg.presets.find((p) => p.available);
      if (first) $('preset').value = first.id;
      else showBanner('No API keys found. Add ANTHROPIC_API_KEY (or another provider key) to .env and restart.');
    } catch (err) { showBanner(`Can't reach the server: ${err.message}`); }

    $('run-form').addEventListener('submit', startRun);
    $('tabs').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-tab]');
      if (b) { state.tab = b.dataset.tab; renderReport(); }
    });
    document.querySelector('.range').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-range]');
      if (!b) return;
      state.range = Number(b.dataset.range);
      document.querySelectorAll('.range button').forEach((x) => x.classList.toggle('active', x === b));
      renderChart();
    });
    ['history', 'room-history'].forEach((id) => $(id).addEventListener('click', (e) => {
      const b = e.target.closest('button[data-ticker]');
      if (b) openHistory(b.dataset.ticker, b.dataset.date);
    }));
    document.querySelector('.view-toggle').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-view]');
      if (b) setView(b.dataset.view);
    });
    document.querySelector('.pills').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-debate]');
      if (b) { state.roomDebate = b.dataset.debate; renderThread(); }
    });
    $('thread').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-expand]');
      if (!b) return;
      const k = b.dataset.expand;
      if (state.expanded.has(k)) state.expanded.delete(k); else state.expanded.add(k);
      renderThread();
    });
    $('room-reports').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-open]');
      if (!b) return;
      state.tab = b.dataset.open;
      setView('terminal');
      renderReport();
      document.querySelector('.reports').scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    let saved = null;
    try { saved = localStorage.getItem('ta-view'); } catch {}
    setView(saved === 'room' ? 'room' : 'terminal');
    $('paper-refresh').addEventListener('click', () => { loadPaper(); if (state.plan) loadPlan(state.plan.ticker, state.plan.trade_date); });
    $('paper-kill').addEventListener('click', toggleKill);
    $('paper-trade').addEventListener('click', (e) => { if (e.target.closest('#paper-place')) placeOrder(); });
    $('tutor-open').addEventListener('click', () => setTutorOpen(true));
    $('tutor-close').addEventListener('click', () => { setTutorOpen(false); $('tutor-open').focus(); });
    $('tutor-clear').addEventListener('click', () => { if (!state.tutor.busy) { state.tutor.messages = []; renderTutorLog(); renderTutorContext(); } });
    $('tutor-form').addEventListener('submit', (e) => { e.preventDefault(); askTutor($('tutor-input').value); });
    $('tutor-input').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); askTutor($('tutor-input').value); }
    });
    $('tutor-suggest').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) askTutor(b.textContent); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('tutor').hidden) setTutorOpen(false); });
    loadHistory();
    loadMarket($('ticker').value.trim().toUpperCase(), $('date').value, false);
    loadPaper();
    setInterval(() => { if (!document.hidden) loadPaper(); }, 20000);
  }

  init();
})();
