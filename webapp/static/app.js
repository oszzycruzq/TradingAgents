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
    strat: { loaded: false, builtin: [], mine: [], categories: [], selected: null, editing: null, error: '' },
    pat: { mode: 'lessons', loaded: false, families: [], items: [], selected: null, query: '', bias: '', open: new Set(), scan: null, scanning: false, error: '', focus: null, ticker: '', date: '' },
    score: { data: null, loading: false, error: '' },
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
    if (res.status === 401) location.replace('/login');  // signed out, or the app was restarted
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
        renderDecision(ev.decision || 'UNCLEAR', state.reports.final, ev.rating ? [...chips, `Rating: ${ev.rating}`] : chips);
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
      renderDecision(data.decision || 'UNCLEAR', data.reports.final,
        [ticker, date, 'Saved run', ...(data.rating ? [`Rating: ${data.rating}`] : [])]);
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

  // ---------- account risk ----------
  async function loadRisk() {
    let r;
    try { r = await getJSON('/api/paper/risk'); } catch (err) {
      $('risk').hidden = false;
      $('risk-body').innerHTML = `<p class="trade-note">Couldn't work out the account's risk: ${escapeHtml(err.message)}</p>`;
      return;
    }
    $('risk').hidden = !r.configured;
    if (r.configured) $('risk-body').innerHTML = riskView(r);
  }

  function riskView(r) {
    const d = r.drawdown, m = r.moves, s = r.stops;
    const stat = (label, value, sub, cls = '') => `<div class="stat"><span>${label}</span><b class="${cls}">${escapeHtml(value)}</b><small>${escapeHtml(sub)}</small></div>`;
    const held = r.positions > 0;
    const covered = s.rows.some((x) => x.loss !== null);
    const noMoves = held ? 'Not enough price history' : 'Nothing held';
    const tiles = [
      d ? stat('BELOW PEAK NOW', `${d.now_pct.toFixed(2)}%`, `${usd(d.now_usd)} from ${usd(d.peak)}`, d.now_pct < 0 ? 'down' : '') : stat('BELOW PEAK NOW', '—', 'No account history'),
      d ? stat('WORST DROP', `${d.worst.pct.toFixed(2)}%`, d.worst.from ? `${d.worst.from} to ${d.worst.to}` : `None since ${d.since}`, d.worst.pct < 0 ? 'down' : '') : stat('WORST DROP', '—', 'No account history'),
      m ? stat('NORMAL DAY', `± ${usd(m.normal_day_usd)}`, `${m.yearly_pct}% volatility a year`) : stat('NORMAL DAY', '—', noMoves),
      m ? stat('BAD DAY, 1 IN 20', `-${usd(m.bad_day_usd)}`, `or worse; worst was -${usd(m.worst_day_usd)}`, 'down') : stat('BAD DAY, 1 IN 20', '—', noMoves),
      stat('IF EVERY STOP HITS', covered ? `-${usd(s.total)}` : '—', !held ? 'Nothing held' : covered ? `${r.equity ? ((s.total / r.equity) * 100).toFixed(2) : '0.00'}% of the account` : 'No stops are open', covered ? 'down' : ''),
    ].join('');
    if (!held) return `<div class="paper-stats">${tiles}</div><p class="trade-note">Nothing is held, so nothing is at risk right now. The rest fills in once you own shares.</p>`;

    const warn = [];
    if (s.unprotected_value > 0) warn.push(`${usd(s.unprotected_value)} of shares have no stop-loss, so the loss on them has no limit in place.`);
    if (s.rows.some((x) => x.expires_today)) warn.push('Stops marked "ends at close" are day orders. After the close those shares have no stop-loss.');
    if (s.total > r.daily_loss_limit) warn.push(`If every stop hit today you would lose more than your ${usd(r.daily_loss_limit)} daily limit. That limit only blocks new buys.`);
    const rows = s.rows.map((x) => {
      const h = m && m.holdings.find((y) => y.symbol === x.symbol);
      const stop = x.stops.length ? x.stops.map((v) => v.toFixed(2)).join(', ') + (x.expires_today ? ' <small>ends at close</small>' : '') : '<span class="down">NONE</span>';
      const part = x.stops.length && x.unprotected_qty > 0 ? ` <small>${x.unprotected_qty} without</small>` : '';
      return `<tr><td>${escapeHtml(x.symbol)}</td><td>${stop}${part}</td><td>${x.loss === null ? '—' : `-${usd(x.loss)}`}</td><td>${h ? `${h.yearly_pct}%` : '—'}</td><td>${h ? `${h.weight_pct}%` : '—'}</td><td>${h && h.risk_pct !== null ? `${h.risk_pct}%` : '—'}</td></tr>`;
    }).join('');

    let together = `<p class="trade-note">${m ? 'Needs at least two holdings to compare.' : noMoves + '.'}</p>`;
    if (m && m.closest_pair) {
      const avg = m.average_correlation;
      const verdict = avg >= 0.6 ? 'Your holdings mostly move together, so they can all fall at once.' : avg >= 0.3 ? 'Your holdings partly move together.' : 'Your holdings move fairly independently.';
      const cell = (v, same) => `<td class="${same ? 'same' : ''}" style="${same || v === null ? '' : `background: rgba(${v >= 0 ? '255, 138, 61' : '76, 154, 255'}, ${(Math.abs(v) * 0.45).toFixed(2)})`}">${v === null ? '—' : v.toFixed(2)}</td>`;
      together = `<p class="trade-note">${verdict} Average ${avg.toFixed(2)}; closest are ${escapeHtml(m.closest_pair.a)} and ${escapeHtml(m.closest_pair.b)} at ${m.closest_pair.value.toFixed(2)}.</p>
        <table class="risk-corr"><thead><tr><th></th>${m.symbols.map((x) => `<th>${escapeHtml(x)}</th>`).join('')}</tr></thead><tbody>${m.correlation.map((row, i) => `<tr><th scope="row">${escapeHtml(m.symbols[i])}</th>${row.map((v, j) => cell(v, i === j)).join('')}</tr>`).join('')}</tbody></table>
        <p class="risk-foot">1 means they rise and fall together, 0 means no link, -1 means opposite.</p>`;
    }
    return `<div class="paper-stats">${tiles}</div>
      ${warn.length ? `<ul class="risk-warn">${warn.map((w) => `<li>${escapeHtml(w)}</li>`).join('')}</ul>` : ''}
      <div class="paper-cols">
        <div class="paper-table"><div class="eyebrow">RISK BY HOLDING</div>
          <table><thead><tr><th>Symbol</th><th>Stop</th><th>Loss if hit</th><th>Volatility</th><th>Of money</th><th>Of risk</th></tr></thead><tbody>${rows}</tbody></table></div>
        <div class="paper-table"><div class="eyebrow">HOW HOLDINGS MOVE TOGETHER</div>${together}</div>
      </div>
      <p class="risk-foot">${m ? `Normal and bad days show what today's holdings would have done over the last ${m.days} trading days. The future can be worse. ` : ''}${r.left_out.length ? `Left out of those figures for lack of price history: ${escapeHtml(r.left_out.join(', '))}. ` : ''}Stop losses are measured from the current price. A stop can fill lower if the price jumps past it, for example overnight.</p>`;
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
      ? `Place a PAPER order to buy ${p.qty} ${p.ticker} at market (≈ ${usd(p.est_value)}), with a stop at ${p.stop_price.toFixed(2)} and a target at ${p.take_profit.toFixed(2)}? Both stay active until they trigger or are cancelled.`
      : `Place a PAPER order to sell all ${p.qty} ${p.ticker} at market (≈ ${usd(p.est_value)})?`;
    if (!confirm(msg)) return;
    $('paper-place').disabled = true;
    try {
      const res = await getJSON('/api/paper/execute', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ticker: p.ticker, date: p.trade_date }) });
      showBanner('');
      $('paper-trade').innerHTML = `<p class="trade-note">Paper order sent: ${escapeHtml(res.order.side.toUpperCase())} ${escapeHtml(res.order.qty)} ${escapeHtml(res.order.symbol)} · status ${escapeHtml(res.order.status)}.</p>`;
    } catch (err) { showBanner(err.message); loadPlan(p.ticker, p.trade_date); }
    loadPaper();
    loadRisk();
  }

  async function toggleKill() {
    const halted = state.paper && state.paper.halted;
    if (!halted && !confirm('KILL SWITCH: halt trading, cancel every open order and close every position in the paper account?')) return;
    try {
      const res = await getJSON(halted ? '/api/paper/resume' : '/api/paper/kill', { method: 'POST' });
      showBanner(res.errors && res.errors.length ? `Kill switch: ${res.errors.join('; ')}` : '');
    } catch (err) { showBanner(err.message); }
    loadRisk();
    await loadPaper();
    if (state.plan) loadPlan(state.plan.ticker, state.plan.trade_date);
  }

  // ---------- price watches ----------
  const WATCH_WHEN = { cross: 'crosses', above: 'rises to', below: 'falls to' };
  const WATCH_RESULT = {
    submitted: 'Paper order sent', logged_only: 'Went off, no order (ordering is off)', blocked: 'Went off, blocked',
    error: 'Went off, order failed', sending: 'Went off, sending…',
  };

  async function loadWatches() {
    let d;
    try { d = await getJSON('/api/watches'); } catch (err) { $('watch-note').textContent = err.message; return; }
    const chip = $('watch-state');
    chip.textContent = d.running ? 'WATCHER RUNNING' : 'WATCHER NOT RUNNING';
    chip.className = `chip ${d.running ? 'open' : 'halted'}`;
    $('watch-note').textContent = !d.running
      ? 'Nothing is being watched. Start it with: python -m webapp.tradingview'
      : d.autotrade ? 'Ordering is ON: a watch that goes off places a paper order if every risk check passes.'
        : 'Ordering is OFF: a watch that goes off is only logged.';
    push.oldListener = d.running && !d.notifies;
    renderPush();
    $('watch-list').innerHTML = d.watches.length
      ? d.watches.map((w) => {
          const status = w.status === 'active'
            ? (d.running ? 'Waiting' : 'Not being watched')
            : `${WATCH_RESULT[w.result] || w.result} at ${Number(w.fired_price).toFixed(2)}, ${new Date(w.fired).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })}${w.reason ? `. ${w.reason}` : ''}`;
          return `<tr><td>${escapeHtml(w.ticker)}</td><td class="l"><span class="${w.action === 'buy' ? 'up' : 'down'}">${escapeHtml(w.action.toUpperCase())}</span> when it ${WATCH_WHEN[w.direction]} ${usd(w.price)}</td>
            <td class="l why">${escapeHtml(status)}</td><td><button type="button" data-watch="${escapeHtml(w.id)}" aria-label="Remove the ${escapeHtml(w.ticker)} watch">REMOVE</button></td></tr>`;
        }).join('')
      : '<tr><td colspan="4" class="empty">No price watches yet.</td></tr>';
  }

  async function addWatch(ev) {
    ev.preventDefault();
    const body = { ticker: $('watch-ticker').value, action: $('watch-action').value, direction: $('watch-direction').value, price: Number($('watch-price').value) };
    try {
      await getJSON('/api/watches', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      $('watch-ticker').value = ''; $('watch-price').value = '';
      showBanner('');
    } catch (err) { showBanner(err.message); }
    loadWatches();
  }

  async function removeWatch(ev) {
    const btn = ev.target.closest('[data-watch]');
    if (!btn) return;
    try { await getJSON(`/api/watches/${encodeURIComponent(btn.dataset.watch)}`, { method: 'DELETE' }); } catch (err) { showBanner(err.message); }
    loadWatches();
  }

  // ---------- phone notifications ----------
  const push = { key: null, reg: null, sub: null, busy: false, problem: '', said: '', oldListener: false };

  function renderPush() {
    const on = !!push.sub;
    $('push-note').textContent = push.problem || (on && push.oldListener
      ? 'Notifications are on for this device, but the listener is an older version. Restart it: python -m webapp.tradingview'
      : push.said || (on ? 'Notifications are on for this device.' : 'Get a notification on this device when a watch goes off.'));
    $('push-toggle').hidden = !!push.problem || !push.reg;
    $('push-toggle').textContent = on ? 'TURN OFF' : 'TURN ON';
    $('push-test').hidden = !!push.problem || !on;
    $('push-toggle').disabled = $('push-test').disabled = push.busy;
  }

  const postJSON = (url, body) => getJSON(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

  const sameKey = (sub) => {
    const a = sub.options.applicationServerKey && new Uint8Array(sub.options.applicationServerKey);
    return !!a && a.length === push.key.length && a.every((v, i) => v === push.key[i]);
  };

  async function loadPush() {
    if (!('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window)) {
      const apple = /iPhone|iPad/.test(navigator.userAgent) || (/Mac/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
      push.problem = !window.isSecureContext ? 'Notifications need the https:// address.'
        : apple ? 'For notifications, open the app from its Home Screen icon. iPhones don\'t allow them in the browser.'
          : 'This browser can\'t show notifications.';
      renderPush();
      return;
    }
    if (Notification.permission === 'denied') {
      push.problem = 'Notifications are blocked for this app. Allow them in your device\'s settings, then reopen the app.';
      renderPush();
      return;
    }
    try {
      const { key } = await getJSON('/api/push');
      push.key = Uint8Array.from(atob(key.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
      await navigator.serviceWorker.register('/sw.js');
      push.reg = await navigator.serviceWorker.ready;
      const sub = await push.reg.pushManager.getSubscription();
      if (sub && !sameKey(sub)) await sub.unsubscribe();  // made for a key this app no longer has
      else if (sub) { await postJSON('/api/push', sub.toJSON()); push.sub = sub; }
    } catch (err) { push.said = `Notifications aren't ready: ${err.message}`; }
    renderPush();
  }

  async function pushAction(work) {
    if (push.busy) return;
    push.busy = true; push.said = 'One moment…'; renderPush();
    try { push.said = await work(); } catch (err) { push.said = `That didn't work: ${err.message}`; }
    push.busy = false; renderPush();
  }

  const togglePush = () => pushAction(async () => {
    if (push.sub) {
      await postJSON('/api/push/off', { endpoint: push.sub.endpoint });
      await push.sub.unsubscribe();
      push.sub = null;
      return 'Notifications are off for this device.';
    }
    // Ask first: iPhones only show the question straight after a tap.
    if (await Notification.requestPermission() !== 'granted') return 'Notifications weren\'t allowed. You can change that in your device\'s settings.';
    const sub = await push.reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: push.key });
    try { await postJSON('/api/push', sub.toJSON()); } catch (err) { await sub.unsubscribe(); throw err; }
    push.sub = sub;
    return 'Notifications are on for this device. Send a test to check.';
  });

  const testPush = () => pushAction(async () => {
    await postJSON('/api/push/test', { endpoint: push.sub.endpoint });
    return 'Test sent. It should arrive within a few seconds.';
  });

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
    document.body.classList.toggle('strategies-mode', view === 'strategies');
    document.body.classList.toggle('scorecard-mode', view === 'scorecard');
    $('room').hidden = view !== 'room';
    $('strategies').hidden = view !== 'strategies';
    $('scorecard').hidden = view !== 'scorecard';
    if (view === 'strategies' && !state.strat.loaded) loadStrategies();
    if (view === 'strategies' && state.pat.mode === 'patterns' && !state.pat.loaded) loadPatterns();
    if (view === 'scorecard' && !state.score.data && !state.score.loading) loadScorecard();
    document.querySelectorAll('.view-toggle button').forEach((b) => {
      const on = b.dataset.view === view;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on);
    });
    try { localStorage.setItem('ta-view', view); } catch {}
    renderRoom();
    renderTutorContext();
  }

  // ---------- strategies ----------
  const selectedStrategy = () => {
    const id = state.strat.selected;
    return id ? [...state.strat.builtin, ...state.strat.mine].find((s) => s.id === id) || null : null;
  };

  async function loadStrategies() {
    try {
      const data = await getJSON('/api/strategies');
      Object.assign(state.strat, { builtin: data.builtin, mine: data.mine, categories: data.categories, loaded: true, error: data.error || '' });
      if (!selectedStrategy()) state.strat.selected = null;
    } catch (err) { state.strat.error = `Couldn't load strategies: ${err.message}`; }
    renderStrategies();
  }

  function stratItem(s) {
    const meta = s.builtin ? `${s.category} · ${s.difficulty}` : `${s.category}${s.timeframe ? ` · ${s.timeframe}` : ''}`;
    const on = s.id === state.strat.selected && !state.strat.editing;
    return `<li><button type="button" data-strategy="${escapeHtml(s.id)}" class="${on ? 'active' : ''}" aria-current="${on}"><span class="s-name">${escapeHtml(s.name)}</span><span class="s-meta">${escapeHtml(meta)}</span></button></li>`;
  }

  const ruleList = (items) => (items && items.length ? `<ul>${items.map((r) => `<li>${escapeHtml(r)}</li>`).join('')}</ul>` : '<p>None written yet.</p>');

  function strategyDoc(s) {
    const text = (label, value, cls = '') => (value ? `<section class="${cls}"><h2>${label}</h2><p>${escapeHtml(value)}</p></section>` : '');
    const tags = s.builtin
      ? [s.category, s.timeframe].map((t) => `<span class="chip">${escapeHtml(t)}</span>`).join('') + `<span class="chip lvl-${escapeHtml(s.difficulty)}">${escapeHtml(s.difficulty)}</span>`
      : [s.category, s.timeframe, 'My strategy'].filter(Boolean).map((t) => `<span class="chip">${escapeHtml(t)}</span>`).join('');
    const actions = s.builtin
      ? `<button type="button" class="primary" data-act="ask">ASK THE TUTOR ABOUT THIS</button>
         <button type="button" class="ghost" data-act="copy">START MY OWN FROM THIS</button>`
      : `<button type="button" class="primary" data-act="ask">ASK THE TUTOR TO REVIEW IT</button>
         <button type="button" class="ghost" data-act="edit">EDIT</button>
         <button type="button" class="danger" data-act="delete">DELETE</button>`;
    return `<article class="strat-doc">
      <div class="strat-tags">${tags}</div>
      <h1>${escapeHtml(s.name)}</h1>
      ${s.summary ? `<p class="lead">${escapeHtml(s.summary)}</p>` : ''}
      ${text('HOW IT WORKS', s.how)}
      <section><div class="strat-rules">
        <div class="panel entry"><h2>WHEN TO BUY</h2>${ruleList(s.entry)}</div>
        <div class="panel exit"><h2>WHEN TO SELL</h2>${ruleList(s.exit)}</div>
        <div class="panel risk"><h2>MANAGING RISK</h2>${ruleList(s.risk)}</div>
      </div></section>
      ${s.good_when || s.bad_when ? `<section><div class="strat-when">
        <div class="panel"><h2>WORKS WELL WHEN</h2><p>${escapeHtml(s.good_when || '')}</p></div>
        <div class="panel"><h2>STRUGGLES WHEN</h2><p>${escapeHtml(s.bad_when || '')}</p></div>
      </div></section>` : ''}
      ${s.indicators && s.indicators.length ? text('WHAT IT LOOKS AT', s.indicators.join(' · ')) : ''}
      ${s.example ? `<section><h2>EXAMPLE</h2><p class="strat-callout">${escapeHtml(s.example)}</p></section>` : ''}
      ${text('IN TRADINGAGENTS', s.agents)}
      ${text('MY NOTES', s.notes)}
      <div class="strat-actions">${actions}</div>
    </article>`;
  }

  function strategyForm(s) {
    const isNew = !s.id;
    const cats = state.strat.categories.map((c) => `<option ${c === (s.category || 'Other') ? 'selected' : ''}>${escapeHtml(c)}</option>`).join('');
    const lines = (items) => escapeHtml((items || []).join('\n'));
    return `<form id="strat-form" class="strat-form" novalidate>
      <h1>${isNew ? 'New strategy' : `Edit: ${escapeHtml(s.name)}`}</h1>
      <label>NAME<input name="name" maxlength="80" required value="${escapeHtml(s.name || '')}" placeholder="e.g. Buy the dip in strong stocks"></label>
      <div class="row2">
        <label>TYPE<select name="category">${cats}</select></label>
        <label>HOLDING PERIOD<input name="timeframe" maxlength="60" value="${escapeHtml(s.timeframe || '')}" placeholder="e.g. Days to weeks"></label>
      </div>
      <label>THE IDEA IN ONE OR TWO SENTENCES<textarea name="summary" maxlength="600" rows="2" placeholder="What are you betting on, and why should it work?">${escapeHtml(s.summary || '')}</textarea></label>
      <label>WHEN TO BUY <span class="hint">One rule per line. Be specific enough that two people would act the same way.</span><textarea name="entry" rows="3" placeholder="RSI(14) drops below 30&#10;Price is above the 200-day SMA">${lines(s.entry)}</textarea></label>
      <label>WHEN TO SELL <span class="hint">One rule per line. Include what you do if you're wrong, not just when you're right.</span><textarea name="exit" rows="3" placeholder="RSI climbs back above 50&#10;Price falls 8% below my buy price">${lines(s.exit)}</textarea></label>
      <label>MANAGING RISK <span class="hint">How much of your money goes into one trade? Where is your stop-loss?</span><textarea name="risk" rows="3" placeholder="Never more than 5% of the account in one stock">${lines(s.risk)}</textarea></label>
      <label>NOTES<textarea name="notes" maxlength="4000" rows="3" placeholder="Anything else: what you learned, questions to ask the tutor…">${escapeHtml(s.notes || '')}</textarea></label>
      <div id="strat-error" class="error" role="alert"></div>
      <div class="strat-actions">
        <button type="submit" class="primary">${isNew ? 'SAVE STRATEGY' : 'SAVE CHANGES'}</button>
        <button type="button" class="ghost" data-act="cancel">CANCEL</button>
      </div>
    </form>`;
  }

  function renderStrategies() {
    const st = state.strat;
    const patterns = state.pat.mode === 'patterns';
    $('strat-lessons').hidden = patterns;
    $('strat-patterns').hidden = !patterns;
    document.querySelectorAll('#strat-mode button').forEach((b) => {
      const on = b.dataset.mode === state.pat.mode;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on);
    });
    if (patterns) { renderPatterns(); return; }
    $('strat-builtin').innerHTML = st.builtin.map(stratItem).join('') || `<li class="empty">${st.loaded ? 'No lessons found.' : 'Loading…'}</li>`;
    $('strat-mine').innerHTML = st.mine.map(stratItem).join('')
      || `<li class="empty">${st.loaded ? "You haven't written one yet. Click + NEW, or open a lesson and start from it." : ''}</li>`;
    const s = selectedStrategy();
    let html;
    if (st.editing) html = strategyForm(st.editing);
    else if (s) html = strategyDoc(s);
    else html = `<div class="strat-empty"><h1>Pick a strategy to learn</h1>
      <p>Start with a <strong>Beginner</strong> lesson on the left. Each one explains the idea, the exact buy and sell rules, how to limit losses, and when it tends to work or fail.</p>
      <p>When you're ready, write your own under <strong>My strategies</strong> and ask the tutor to review it.</p></div>`;
    if (st.error) html = `<p class="strat-form"><span class="error">${escapeHtml(st.error)}</span></p>` + html;
    $('strat-detail').innerHTML = html;
    renderTutorContext();
  }

  function selectStrategy(id) {
    state.strat.selected = id;
    state.strat.editing = null;
    renderStrategies();
    // On narrow screens the detail sits below the list, so bring it into view.
    if (matchMedia('(max-width: 700px)').matches) $('strat-detail').scrollIntoView({ block: 'start' });
  }

  function editStrategy(s) {
    state.strat.editing = s;
    renderStrategies();
    $('strat-form').elements.name.focus();
  }

  async function saveStrategy(form) {
    const f = form.elements;
    const split = (v) => v.split('\n').map((x) => x.trim()).filter(Boolean);
    const body = {
      name: f.name.value, category: f.category.value, timeframe: f.timeframe.value, summary: f.summary.value,
      entry: split(f.entry.value), exit: split(f.exit.value), risk: split(f.risk.value), notes: f.notes.value,
    };
    const id = state.strat.editing.id;
    try {
      const saved = await getJSON(id ? `/api/strategies/${id}` : '/api/strategies', {
        method: id ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      state.strat.editing = null;
      state.strat.selected = saved.id;
      await loadStrategies();
    } catch (err) { if ($('strat-error')) $('strat-error').textContent = err.message; }
  }

  async function deleteStrategy(button) {
    if (!button.classList.contains('armed')) {
      button.classList.add('armed');
      button.textContent = 'CLICK AGAIN TO DELETE';
      setTimeout(() => { if (button.isConnected) { button.classList.remove('armed'); button.textContent = 'DELETE'; } }, 4000);
      return;
    }
    try {
      await getJSON(`/api/strategies/${state.strat.selected}`, { method: 'DELETE' });
      state.strat.selected = null;
      await loadStrategies();
    } catch (err) { state.strat.error = err.message; renderStrategies(); }
  }

  function onStrategyAction(e) {
    const b = e.target.closest('button[data-act]');
    if (!b) return;
    const s = selectedStrategy();
    switch (b.dataset.act) {
      case 'ask':
        setTutorOpen(true);
        askTutor(s.builtin
          ? `Explain the "${s.name}" strategy to me with a simple example.`
          : `Review my strategy "${s.name}": what is good about it, what is missing, and how could I test it safely?`);
        break;
      case 'copy':
        editStrategy({ name: `${s.name} (my version)`, category: s.category, timeframe: s.timeframe, summary: s.summary, entry: s.entry, exit: s.exit, risk: s.risk, notes: '' });
        break;
      case 'edit': editStrategy(s); break;
      case 'delete': deleteStrategy(b); break;
      case 'cancel': state.strat.editing = null; renderStrategies(); break;
    }
  }

  // ---------- patterns ----------
  const BIAS = { bullish: ['▲', 'Bullish'], bearish: ['▼', 'Bearish'], neutral: ['◆', 'Neutral'] };
  const patternById = (id) => state.pat.items.find((p) => p.id === id) || null;
  const selectedPattern = () => patternById(state.pat.selected);
  const biasTag = (b) => `<span class="bias ${b}"><span aria-hidden="true">${BIAS[b][0]}</span> ${BIAS[b][1]}</span>`;
  const signedPct = (v) => `${v > 0 ? '+' : ''}${v.toFixed(1)}%`;
  const dollars = (v) => `$${v.toFixed(2)}`;

  function setPatternMode(mode) {
    state.pat.mode = mode;
    try { localStorage.setItem('ta-strat-mode', mode); } catch {}
    if (mode === 'patterns' && !state.pat.loaded) loadPatterns();
    renderStrategies();
  }

  async function loadPatterns() {
    try {
      const data = await getJSON('/api/patterns');
      Object.assign(state.pat, { families: data.families, items: data.patterns, loaded: true, error: '' });
    } catch (err) { state.pat.error = `Couldn't load patterns: ${err.message}`; }
    renderStrategies();
  }

  async function runScan() {
    const pat = state.pat;
    if (pat.scanning) return;
    pat.scanning = true;
    pat.error = '';
    pat.focus = null;
    renderPatterns();
    try {
      pat.scan = await getJSON(`/api/patterns/scan?ticker=${encodeURIComponent(pat.ticker)}&date=${encodeURIComponent(pat.date)}`);
      pat.focus = pat.scan.recent.length ? pat.scan.recent[0].id : null;
    } catch (err) { pat.scan = null; pat.error = err.message; }
    pat.scanning = false;
    renderPatterns();
  }

  function selectPattern(id) {
    state.pat.selected = id;
    if (id) state.pat.open.add(patternById(id).family);
    renderPatterns();
    if (matchMedia('(max-width: 700px)').matches) $('strat-detail').scrollIntoView({ block: 'start' });
    else window.scrollTo({ top: 0 });
  }

  function renderPatternList() {
    const pat = state.pat;
    const q = pat.query.trim().toLowerCase();
    const filtering = q || pat.bias;
    const found = pat.items.filter((p) => (!pat.bias || p.bias === pat.bias) && (!q || p.name.toLowerCase().includes(q)));
    $('pat-list').innerHTML = pat.families.map((f) => {
      const items = found.filter((p) => p.family === f.id);
      if (!items.length) return '';
      const open = filtering || pat.open.has(f.id);
      return `<details class="pat-family" data-family="${f.id}" ${open ? 'open' : ''}>
        <summary>${escapeHtml(f.name)} <span class="count">${items.length}</span></summary>
        <p>${escapeHtml(f.intro)}</p>
        <ul class="strat-items">${items.map((p) => {
          const on = p.id === pat.selected;
          return `<li><button type="button" data-pattern="${p.id}" class="${on ? 'active' : ''}" aria-current="${on}"><span class="s-name">${escapeHtml(p.name)}</span><span class="s-meta">${biasTag(p.bias)} · ${escapeHtml(p.difficulty)}</span></button></li>`;
        }).join('')}</ul></details>`;
    }).join('') || `<p class="pat-none">${pat.loaded ? 'No patterns match.' : pat.error ? '' : 'Loading…'}</p>`;
  }

  // Candles as SVG; `y` maps a price to a pixel. Rising candles are hollow so direction never relies on colour.
  function candleSvg(bars, x, y, w) {
    return bars.map(([o, h, l, c], i) => {
      const up = c >= o, col = up ? 'var(--bull)' : 'var(--bear)';
      const top = y(Math.max(o, c)), bot = y(Math.min(o, c));
      return `<g stroke="${col}" stroke-width="1.3"><line x1="${x(i)}" x2="${x(i)}" y1="${y(h)}" y2="${top}"/><line x1="${x(i)}" x2="${x(i)}" y1="${bot}" y2="${y(l)}"/><rect x="${x(i) - w / 2}" y="${top}" width="${w}" height="${Math.max(bot - top, 1)}" fill="${up ? 'var(--panel)' : col}"/></g>`;
    }).join('');
  }

  function patternDiagram(p) {
    const d = p.diagram, W = 520, H = 220, M = 16;
    const scale = (vals) => {
      const lo = Math.min(...vals), hi = Math.max(...vals);
      return (v) => +(H - M - ((v - lo) / (hi - lo || 1)) * (H - 2 * M)).toFixed(1);
    };
    const poly = (pts, attrs) => `<polyline fill="none" stroke-linejoin="round" points="${pts.map((q) => q.join(',')).join(' ')}" ${attrs}/>`;
    const main = 'stroke="var(--bull)" stroke-width="2.5"', dash = 'stroke="var(--accent)" stroke-width="1.8" stroke-dasharray="6 5"';
    let body, key = '';
    if (d.type === 'candles') {
      const y = scale(d.bars.flatMap((b) => [b[1], b[2]])), step = Math.min(56, (W - 2 * M) / d.bars.length);
      const x0 = (W - step * d.bars.length) / 2, x = (i) => +(x0 + step * (i + 0.5)).toFixed(1);
      body = `<rect x="${x(d.from) - step / 2}" y="4" width="${step * (d.bars.length - d.from)}" height="${H - 8}" rx="4" class="pat-zone"/>${candleSvg(d.bars, x, y, step * 0.55)}`;
      key = 'Shaded: the pattern. Hollow candles closed up, filled candles closed down.';
    } else if (d.type === 'line') {
      const y = scale([...d.points.map((q) => q[1]), ...d.guides.flatMap((g) => [g[1], g[3]])]);
      const last = d.points[d.points.length - 1], x = (v) => +(M + (v / last[0]) * (W - 2 * M)).toFixed(1);
      body = d.guides.map((g) => `<line x1="${x(g[0])}" y1="${y(g[1])}" x2="${x(g[2])}" y2="${y(g[3])}" ${dash}/>`).join('')
        + poly(d.points.map((q) => [x(q[0]), y(q[1])]), main) + `<circle cx="${x(last[0])}" cy="${y(last[1])}" r="5" fill="var(--bull)"/>`;
      key = 'Solid: price. Dashed: the lines to watch. The dot is after the break.';
    } else if (d.type === 'signal') {
      const x = (i) => +(M + (i / (d.price.length - 1)) * (W - 2 * M)).toFixed(1);
      const osc = d.label === 'RSI';  // RSI has its own 0-100 scale, so it gets its own strip
      const strip = (lo, hi, vals, v) => { const a = Math.min(...vals), b = Math.max(...vals); return +(hi - ((v - a) / (b - a || 1)) * (hi - lo)).toFixed(1); };
      const both = osc ? null : scale([...d.price, ...d.other]);
      const yp = osc ? (v) => strip(12, 110, d.price, v) : both, yo = osc ? (v) => strip(130, 208, [0, 100], v) : both;
      body = (osc ? `<line x1="0" x2="${W}" y1="120" y2="120" stroke="var(--line-2)"/>` : '')
        + d.levels.map((v) => `<line x1="${M}" x2="${W - M}" y1="${yo(v)}" y2="${yo(v)}" stroke="var(--muted)" stroke-dasharray="3 4"/><text x="${W - M}" y="${yo(v) - 4}" text-anchor="end">${v}</text>`).join('')
        + poly(d.other.map((v, i) => [x(i), yo(v)]), osc ? 'stroke="var(--accent)" stroke-width="2"' : dash) + poly(d.price.map((v, i) => [x(i), yp(v)]), main);
      const lead = { 'golden-cross': '50-day average', 'death-cross': '50-day average', 'macd-bullish-cross': 'MACD', 'macd-bearish-cross': 'MACD' }[p.id] || 'Price';
      key = osc ? 'Top: price. Bottom: RSI, from 0 to 100.' : `Solid: ${lead}. Dashed: ${d.label}.`;
    } else if (d.type === 'bars') {
      const step = (W - 2 * M) / d.values.length, max = Math.max(...d.values);
      body = d.values.map((v, i) => { const h = (v / max) * (H - 2 * M); return `<rect x="${M + step * (i + 0.2)}" y="${H - M - h}" width="${step * 0.6}" height="${h}" fill="${v === max ? 'var(--accent)' : 'var(--queued)'}"/>`; }).join('');
      key = 'Shares traded each day.';
    } else {
      const lo = d.prices[0], hi = d.prices[d.prices.length - 1], x = (v) => +(M + ((v - lo) / (hi - lo)) * (W - 2 * M)).toFixed(1), y = scale([...d.values, 0]);
      body = `<line x1="${M}" x2="${W - M}" y1="${y(0)}" y2="${y(0)}" stroke="var(--muted)"/><line x1="${x(d.spot)}" x2="${x(d.spot)}" y1="${M}" y2="${H - M}" stroke="var(--muted)" stroke-dasharray="3 4"/>
        ${poly(d.values.map((v, i) => [x(d.prices[i]), y(v)]), main)}
        <text x="${x(d.spot)}" y="${H - 3}" text-anchor="middle">today $${d.spot}</text><text x="${M}" y="${H - 3}">$${lo}</text><text x="${W - M}" y="${H - 3}" text-anchor="end">$${hi}</text><text x="${M}" y="${y(0) - 5}">break even</text>`;
      key = 'Profit or loss at expiry (up and down) for each stock price (left to right).';
    }
    return `<figure class="panel pat-figure"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Diagram of ${escapeHtml(p.name)}">${body}</svg><figcaption>${escapeHtml(key)}</figcaption></figure>`;
  }

  // How a pattern did on the scanned stock, next to what the stock did on any day.
  function recordText(p, rec, days) {
    const a = rec.after[days];
    if (!a.n) return 'no finished cases';
    if (p.bias === 'neutral') return `moved ${a.size_pct.toFixed(1)}% on average (usual ${a.usual.size_pct.toFixed(1)}%)`;
    // With few cases a percentage sounds far more certain than it is, so give the count.
    const often = a.n < state.pat.scan.few ? `in ${Math.round((a.hit_pct * a.n) / 100)} of ${a.n} finished ${a.n === 1 ? 'case' : 'cases'}` : `${a.hit_pct}% of the time`;
    return `${p.bias === 'bullish' ? 'rose' : 'fell'} ${often} (usual ${a.usual.hit_pct}%), average ${signedPct(a.avg_pct)} (usual ${signedPct(a.usual.avg_pct)})`;
  }

  function recordBlock(p) {
    const s = state.pat.scan, rec = s && s.record[p.id];
    if (!rec) return '';
    return `<ul class="pat-record">${s.horizons.map((d) => `<li><strong>${d} trading days later:</strong> ${recordText(p, rec, d)}</li>`).join('')}</ul>
      <p class="pat-n">Seen ${rec.count} ${rec.count === 1 ? 'time' : 'times'} since ${s.since}.${rec.count < s.few ? ' Too few to mean much.' : ''}</p>`;
  }

  function patternDoc(p) {
    const n = p.numbers;
    const options = p.family === 'options';
    const cell = (label, value) => `<div class="panel"><div class="eyebrow">${label}</div><div class="big">${value}</div></div>`;
    const s = state.pat.scan;
    return `<article class="strat-doc">
      <div class="strat-tags">${biasTag(p.bias)}<span class="chip">${escapeHtml(p.timeframe)}</span><span class="chip lvl-${p.difficulty}">${p.difficulty}</span></div>
      <h1>${escapeHtml(p.name)}</h1>
      <p class="lead">${escapeHtml(p.summary)}</p>
      ${patternDiagram(p)}
      ${n ? `<section><div class="score-tiles">${cell('MOST YOU CAN MAKE', n.max_profit === null ? 'No limit' : dollars(n.max_profit))}${cell('MOST YOU CAN LOSE', n.max_loss === null ? 'No limit' : dollars(n.max_loss))}${cell('BREAKS EVEN AT', n.breakevens.map(dollars).join(' / '))}</div>
        <p class="pat-n">Per share at expiry, before fees. Example prices are estimates for a $100 stock with 45 days to expiry, not market quotes.</p></section>` : ''}
      <section><div class="strat-rules pat-rules">
        <div class="panel"><h2>${options ? 'HOW TO BUILD IT' : 'HOW TO SPOT IT'}</h2>${ruleList(p.spot)}</div>
        <div class="panel entry"><h2>${options ? 'WHEN IT IS USED' : 'HOW TRADERS USE IT'}</h2>${ruleList(p.act)}</div>
        <div class="panel exit"><h2>${options ? 'WHAT GOES WRONG' : 'WHEN THE IDEA IS WRONG'}</h2>${ruleList(p.wrong)}</div>
        <div class="panel risk"><h2>MANAGING RISK</h2>${ruleList(p.risk)}</div>
      </div></section>
      <section><h2>WHY IT FAILS</h2><p class="strat-callout">${escapeHtml(p.fails)}</p></section>
      ${p.scannable ? `<section><h2>TRACK RECORD${s ? ` ON ${escapeHtml(s.ticker)}` : ''}</h2>${s ? recordBlock(p) : '<p>Scan a stock to see how this pattern did on it.</p>'}</section>` : ''}
      <div class="strat-actions">
        <button type="button" class="primary" data-act="pat-ask">ASK THE TUTOR ABOUT THIS</button>
        <button type="button" class="ghost" data-act="pat-copy">START MY OWN FROM THIS</button>
        ${p.scannable ? `<button type="button" class="ghost" data-act="pat-scan">${s ? `BACK TO ${escapeHtml(s.ticker)} SCAN` : 'SCAN A STOCK'}</button>` : ''}
      </div>
    </article>`;
  }

  function scanChart(s) {
    const W = 900, H = 300, R = 58, M = 14, B = 22;
    const hit = s.recent.find((h) => h.id === state.pat.focus);
    const p = hit && patternById(hit.id);
    const lo = Math.min(...s.bars.map((b) => b[3])), hi = Math.max(...s.bars.map((b) => b[2]));
    const y = (v) => +(H - B - ((v - lo) / (hi - lo || 1)) * (H - B - M)).toFixed(1);
    const step = (W - R) / s.bars.length, x = (i) => +(step * (i + 0.5)).toFixed(1);
    const grid = [0, 1, 2, 3].map((k) => { const v = lo + ((hi - lo) * k) / 3; return `<line x1="0" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="#1E252D"/><text x="${W - R + 6}" y="${y(v) + 4}">${v.toFixed(2)}</text>`; }).join('');
    const ticks = [0, Math.floor(s.bars.length / 2)].map((i) => `<text x="${step * i}" y="${H - 5}">${s.bars[i][0]}</text>`).join('') + `<text x="${W - R}" y="${H - 5}" text-anchor="end">${s.as_of}</text>`;
    const zone = hit ? `<rect x="${step * hit.start}" y="2" width="${step * (hit.bar - hit.start + 1)}" height="${H - B}" rx="3" class="pat-zone"/>` : '';
    const outline = hit && hit.points.length > 1 ? `<polyline fill="none" stroke="var(--accent)" stroke-width="2" points="${hit.points.map(([i, v]) => `${x(i)},${y(v)}`).join(' ')}"/>` : '';
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${escapeHtml(s.ticker)} daily candles${p ? `, ${escapeHtml(p.name)} highlighted` : ''}">${grid}${zone}${candleSvg(s.bars.map((b) => b.slice(1)), x, y, Math.max(step * 0.6, 1))}${outline}${ticks}</svg>`;
  }

  function scanView() {
    const pat = state.pat, s = pat.scan;
    let out = '';
    if (pat.scanning) out = '<p class="loading">Reading five years of prices…</p>';
    else if (s) {
      const ago = (n) => (n === 0 ? 'latest day' : n === 1 ? '1 day earlier' : `${n} days earlier`);
      const tally = (b) => s.recent.filter((h) => patternById(h.id).bias === b).length;
      const rows = s.recent.map((h) => {
        const p = patternById(h.id), on = h.id === pat.focus;
        return `<li class="panel pat-hit ${on ? 'active' : ''}">
          <button type="button" class="pat-hit-head" data-focus="${h.id}" aria-expanded="${on}"><span class="s-name">${escapeHtml(p.name)}</span>${biasTag(p.bias)}<span class="s-meta">${h.date} · ${ago(h.days_ago)}</span></button>
          ${on ? `<div class="pat-hit-body"><p>${escapeHtml(p.summary)}</p>${recordBlock(p)}<button type="button" class="ghost small-btn" data-pattern="${h.id}">OPEN THE LESSON</button></div>` : ''}</li>`;
      }).join('');
      const table = pat.items.filter((p) => p.scannable).map((p) => {
        const r = s.record[p.id], a = r.after[20];
        const pct = (v) => (v === null ? '—' : `${v}%`), avg = (v) => (v === null ? '—' : signedPct(v));
        return `<tr class="${r.count < s.few ? 'few' : ''}"><td><button type="button" data-pattern="${p.id}">${escapeHtml(p.name)}</button></td><td>${biasTag(p.bias)}</td><td>${r.count}</td><td>${pct(a.hit_pct)}</td><td>${pct(a.usual.hit_pct)}</td><td>${avg(a.avg_pct)}</td><td>${avg(a.usual.avg_pct)}</td></tr>`;
      }).join('');
      out = `<section class="panel pat-chart"><div class="pat-chart-head"><strong>${escapeHtml(s.ticker)}</strong><span class="muted small">daily prices to ${s.as_of}</span></div>${scanChart(s)}</section>
        <section><h2>ON THE CHART IN THE LAST ${s.recent_days} TRADING DAYS</h2>
          ${s.recent.length ? `<p class="pat-tally">${tally('bullish')} bullish, ${tally('bearish')} bearish, ${tally('neutral')} neutral. Select one to see it on the chart.</p><ul class="pat-hits">${rows}</ul>` : '<p>None. That is a normal result.</p>'}
        </section>
        <section><details class="pat-all"><summary>Track record of every pattern on ${escapeHtml(s.ticker)}, 20 trading days later</summary>
          <div class="panel score-table"><table><thead><tr><th>PATTERN</th><th>DIRECTION</th><th>CASES</th><th>WENT THAT WAY</th><th>USUAL</th><th>AVG MOVE</th><th>USUAL</th></tr></thead><tbody>${table}</tbody></table></div>
          <p class="pat-n">"Usual" is the same measure from every day since ${s.since}, pattern or not. Faded rows have fewer than ${s.few} cases.</p></details></section>
        <p class="strat-callout pat-warn">A pattern is useful only if it beats "usual" over many cases. With this many patterns, a few will look good by luck alone. Moves are measured from the close on the day the pattern appeared, before costs.</p>`;
    } else if (!pat.error) {
      out = `<div class="strat-empty"><p>The scan checks five years of daily prices against every candlestick, chart and indicator pattern in the library. It shows what appeared in the last ten trading days and what this stock did after each one in the past.</p><p>Options strategies are lessons only.</p></div>`;
    }
    return `<div class="strat-doc pat-scan">
      <h1>Scan a stock for patterns</h1>
      <form id="pat-form" class="watch-form">
        <label class="field"><span>TICKER</span><input name="ticker" maxlength="15" required autocomplete="off" spellcheck="false" value="${escapeHtml(pat.ticker)}"></label>
        <label class="field"><span>AS OF</span><input name="date" type="date" required max="${$('date').max}" value="${escapeHtml(pat.date)}"></label>
        <button type="submit" class="run" ${pat.scanning ? 'disabled' : ''}>${pat.scanning ? 'SCANNING…' : 'SCAN'}</button>
      </form>
      ${pat.error ? `<p class="pat-error" role="alert">${escapeHtml(pat.error)}</p>` : ''}${out}</div>`;
  }

  function renderPatterns() {
    const pat = state.pat;
    if (!pat.ticker) { pat.ticker = $('ticker').value.trim().toUpperCase(); pat.date = $('date').value; }
    renderPatternList();
    const p = selectedPattern();
    $('strat-detail').innerHTML = p ? patternDoc(p) : scanView();
    $('pat-scan-open').classList.toggle('active', !p);
    renderTutorContext();
  }

  // The tutor already understands strategies, so hand it a pattern in the same shape.
  const patternForTutor = (p) => (p ? { name: p.name, builtin: true, category: `${p.family} pattern, ${p.bias}`, difficulty: p.difficulty, timeframe: p.timeframe, summary: p.summary,
    how: `${p.family === 'options' ? 'Built from' : 'Spotted by'}: ${p.spot.join('; ')}`, entry: p.act, exit: p.wrong, risk: p.risk, bad_when: p.fails } : null);

  function scanForTutor() {
    const s = state.pat.scan;
    if (state.view !== 'strategies' || state.pat.mode !== 'patterns' || !s) return null;
    const line = (id, when) => { const p = patternById(id), r = s.record[id]; return `${p.name} (${p.bias}), ${when}; seen ${r.count} times in five years; 20 trading days later: ${recordText(p, r, 20)}`; };
    const hits = s.recent.map((h) => line(h.id, `appeared ${h.date}`));
    const p = selectedPattern();
    if (p && p.scannable && !s.recent.some((h) => h.id === p.id)) hits.push(line(p.id, 'not on the chart recently'));
    return { ticker: s.ticker, as_of: s.as_of, hits };
  }

  function onPatternClick(e) {
    const open = e.target.closest('button[data-pattern]');
    if (open) { selectPattern(open.dataset.pattern); return; }
    const focus = e.target.closest('button[data-focus]');
    if (focus) {
      const id = focus.dataset.focus;
      state.pat.focus = state.pat.focus === id ? null : id;
      renderPatterns();
      document.querySelector(`button[data-focus="${id}"]`).focus({ preventScroll: true });
      return;
    }
    const b = e.target.closest('button[data-act^="pat-"]');
    const p = selectedPattern();
    if (!b || !p) return;
    if (b.dataset.act === 'pat-ask') { setTutorOpen(true); askTutor(`Explain the "${p.name}" pattern to me with a simple example.`); }
    if (b.dataset.act === 'pat-scan') selectPattern(null);
    if (b.dataset.act === 'pat-copy') {
      // A bearish pattern is a reason to sell, so it starts the exit rules and leaves the entry to the student.
      const bearish = p.bias === 'bearish' && p.family !== 'options';
      setPatternMode('lessons');
      editStrategy({ name: `${p.name} (my version)`, category: p.family === 'chart' && !bearish ? 'Breakout' : 'Other', timeframe: p.timeframe, summary: p.summary,
        entry: bearish ? [] : [...p.spot, ...p.act], exit: bearish ? p.spot : p.wrong, risk: p.risk, notes: '' });
    }
  }

  // ---------- scorecard ----------
  async function loadScorecard() {
    state.score.loading = true;
    state.score.error = '';
    $('score-refresh').disabled = true;
    renderScorecard();
    try { state.score.data = await getJSON('/api/scorecard'); } catch (err) { state.score.error = `Couldn't load the scorecard: ${err.message}`; }
    state.score.loading = false;
    $('score-refresh').disabled = false;
    renderScorecard();
  }

  const pct = (n) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toFixed(1)}%`;

  function scoreCell(d, h, bench) {
    const r = d.results && d.results[h];
    if (!r) return '<td class="muted">—</td>';
    if (r.pending) return `<td class="muted">waiting (${r.days_so_far} of ${h})</td>`;
    const moves = `${d.ticker} ${pct(r.stock_pct)}, ${bench} ${pct(r.bench_pct)} (to ${r.exit_date})`;
    if (r.hit === null) return `<td class="muted" title="${escapeHtml(moves)}">not graded · ${pct(r.stock_pct)}</td>`;
    return `<td class="${r.hit ? 'hit' : 'miss'}" title="${escapeHtml(moves)}">${r.hit ? '✓' : '✗'} ${pct(r.edge_pct)}</td>`;
  }

  function renderScorecard() {
    const { data, loading, error } = state.score;
    if (!data) {
      $('score-tiles').innerHTML = '';
      $('score-warn').hidden = !error;
      $('score-warn').textContent = error;
      $('score-rows').innerHTML = `<tr><td colspan="7" class="empty">${loading ? 'Checking prices…' : ''}</td></tr>`;
      renderTutorContext();
      return;
    }
    const bench = data.benchmark;
    $('score-tiles').innerHTML = data.horizons.map((h) => {
      const s = data.summary[h];
      const body = s.graded
        ? `<div class="big ${s.hit_rate >= 50 ? 'hit' : 'miss'}">${s.hits} of ${s.graded} right</div>
           <div class="sub">${s.hit_rate}% · average edge vs ${escapeHtml(bench)} <span class="${s.avg_edge_pct >= 0 ? 'hit' : 'miss'}">${pct(s.avg_edge_pct)}</span></div>`
        : '<div class="big muted">—</div><div class="sub">No graded calls yet. Not enough days have passed.</div>';
      return `<div class="panel"><div class="eyebrow">AFTER ${h} TRADING DAYS</div>${body}</div>`;
    }).join('');

    const graded = Math.max(0, ...data.horizons.map((h) => data.summary[h].graded));
    const warn = error || (graded < data.min_graded
      ? `Only ${graded} graded call${graded === 1 ? '' : 's'} so far. With fewer than ${data.min_graded}, a good or bad score is mostly luck. Keep running analyses (and paper trades) and check back.`
      : '');
    $('score-warn').hidden = !warn;
    $('score-warn').textContent = warn;

    $('score-rows').innerHTML = data.decisions.map((d) => {
      const head = `<td>${escapeHtml(d.date)}</td>
        <td><button type="button" data-ticker="${escapeHtml(d.ticker)}" data-date="${escapeHtml(d.date)}" title="Open this run">${escapeHtml(d.ticker)}</button></td>
        <td class="call-${escapeHtml(d.decision)}">${escapeHtml(d.decision)}</td>
        <td>${d.paper_order ? 'Placed' : '<span class="muted">—</span>'}</td>`;
      if (d.error) return `<tr>${head}<td colspan="3" class="err">${escapeHtml(d.error)}</td></tr>`;
      return `<tr>${head}${data.horizons.map((h) => scoreCell(d, h, bench)).join('')}</tr>`;
    }).join('') || '<tr><td colspan="7" class="empty">No saved runs yet. Run an analysis and it will appear here.</td></tr>';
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
    strategies: ['Which strategy suits a beginner?', 'Trend following vs mean reversion: what is the difference?', 'Why do strategies need exit rules?'],
    lesson: ['Explain this with a simple example', 'What could go wrong with this strategy?', 'Would this fit the stock I analysed?'],
    mine: ['Review my strategy: what is missing?', 'How could I test this before using real money?', 'Is my risk rule strong enough?'],
    patterns: ['What do these scan results mean?', 'Do chart patterns actually work?', 'What does "usual" mean here?'],
    pattern: ['Explain this pattern with a simple example', 'How reliable is this pattern?', 'What would prove this pattern wrong?'],
    scorecard: ['How do I read this scorecard?', 'Why compare with SPY instead of just profit?', 'How many calls before this means anything?'],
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
      strategy: state.view !== 'strategies' ? null : state.pat.mode === 'patterns' ? patternForTutor(selectedPattern()) : selectedStrategy(),
      scan: scanForTutor(),
      scorecard: state.view === 'scorecard' ? state.score.data : null,
    };
  }

  function renderTutorContext() {
    if ($('tutor').hidden) return;
    const [ticker, date] = tutorKey().split('|');
    let key;
    if (state.view === 'scorecard') {
      $('tutor-context').textContent = 'Looking at the Scorecard';
      key = 'scorecard';
    } else if (state.view === 'strategies' && state.pat.mode === 'patterns') {
      const p = selectedPattern(), s = state.pat.scan;
      $('tutor-context').textContent = p ? `Looking at Patterns · ${p.name}` : s ? `Looking at the ${s.ticker} pattern scan` : 'Looking at the Pattern library';
      key = p ? 'pattern' : 'patterns';
    } else if (state.view === 'strategies') {
      const s = selectedStrategy();
      $('tutor-context').textContent = s ? `Looking at Strategies · ${s.name}` : 'Looking at the Strategy library';
      key = !s ? 'strategies' : s.builtin ? 'lesson' : 'mine';
    } else {
      const where = state.view === 'room' ? 'Agent Room' : `${TAB_NAMES[state.tab] || state.tab} tab`;
      $('tutor-context').textContent = hasReports() ? `Looking at ${ticker} · ${date} · ${where}` : 'No analysis open yet';
      key = !hasReports() ? 'empty' : state.view === 'room' ? 'room' : state.tab;
    }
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
      if (res.status === 401) location.replace('/login');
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
      $('lock').hidden = !cfg.pin;
      const first = cfg.presets.find((p) => p.available);
      if (first) $('preset').value = first.id;
      else showBanner('No API keys found. Add ANTHROPIC_API_KEY (or another provider key) to .env and restart.');
    } catch (err) { showBanner(`Can't reach the server: ${err.message}`); }

    $('run-form').addEventListener('submit', startRun);
    $('lock').addEventListener('click', async () => {
      try { await getJSON('/api/logout', { method: 'POST' }); location.replace('/login'); } catch (err) { showBanner(`Couldn't lock: ${err.message}`); }
    });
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
      if (b) { setView(b.dataset.view); window.scrollTo({ top: 0 }); }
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
    try {
      saved = localStorage.getItem('ta-view');
      if (localStorage.getItem('ta-strat-mode') === 'patterns') state.pat.mode = 'patterns';
    } catch {}
    setView(['room', 'strategies', 'scorecard'].includes(saved) ? saved : 'terminal');
    $('paper-refresh').addEventListener('click', () => { loadPaper(); loadRisk(); if (state.plan) loadPlan(state.plan.ticker, state.plan.trade_date); });
    $('paper-kill').addEventListener('click', toggleKill);
    $('paper-trade').addEventListener('click', (e) => { if (e.target.closest('#paper-place')) placeOrder(); });
    ['strat-builtin', 'strat-mine'].forEach((id) => $(id).addEventListener('click', (e) => {
      const b = e.target.closest('button[data-strategy]');
      if (b) selectStrategy(b.dataset.strategy);
    }));
    $('strat-new').addEventListener('click', () => editStrategy({ category: 'Other' }));
    $('score-refresh').addEventListener('click', loadScorecard);
    $('score-rows').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-ticker]');
      if (!b) return;
      setView('terminal');
      openHistory(b.dataset.ticker, b.dataset.date);
    });
    $('strat-detail').addEventListener('click', onStrategyAction);
    $('strat-detail').addEventListener('click', onPatternClick);
    $('strat-detail').addEventListener('submit', (e) => {
      e.preventDefault();
      if (e.target.id !== 'pat-form') { saveStrategy(e.target); return; }
      state.pat.ticker = e.target.elements.ticker.value.trim().toUpperCase();
      state.pat.date = e.target.elements.date.value;
      runScan();
    });
    $('strat-mode').addEventListener('click', (e) => { const b = e.target.closest('button[data-mode]'); if (b) setPatternMode(b.dataset.mode); });
    $('pat-scan-open').addEventListener('click', () => selectPattern(null));
    $('pat-search').addEventListener('input', (e) => { state.pat.query = e.target.value; renderPatternList(); });
    $('pat-bias').addEventListener('change', (e) => { state.pat.bias = e.target.value; renderPatternList(); });
    $('pat-list').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-pattern]');
      if (b) { selectPattern(b.dataset.pattern); return; }
      const summary = e.target.closest('summary');
      if (!summary || state.pat.query || state.pat.bias) return;
      const d = summary.parentElement;
      if (d.open) state.pat.open.delete(d.dataset.family); else state.pat.open.add(d.dataset.family);
    });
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
    $('watch-form').addEventListener('submit', addWatch);
    $('watch-list').addEventListener('click', removeWatch);
    $('push-toggle').addEventListener('click', togglePush);
    $('push-test').addEventListener('click', testPush);
    loadPush();
    loadPaper();
    loadRisk();
    loadWatches();
    setInterval(() => { if (!document.hidden) loadRisk(); }, 60000);
    setInterval(() => { if (!document.hidden) { loadPaper(); loadWatches(); } }, 20000);
  }

  init();
})();
