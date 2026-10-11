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
    const para = text.split(/\n\s*\n/).map((p) => p.replace(/[#*_>`|-]+/g, ' ').replace(/\s+/g, ' ').trim()).find((p) => p.length > 60) || text;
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
    state.tab = analysts[0];
    renderReport();
    renderStages(defaultStages(analysts));
    $('tool-calls').textContent = 'Tool calls 0';
    const chips = [ticker, date, presetLabel, `${rounds} round${rounds > 1 ? 's' : ''}`];
    renderDecision('pending', '', chips);
    setRunning(true);
    loadMarket(ticker, date);

    const es = new EventSource(`/api/runs/${run.id}/events`);
    state.source = es;
    es.onmessage = (msg) => {
      const ev = JSON.parse(msg.data);
      if (ev.type === 'state') {
        renderStages(ev.stages, analysts);
        state.reports = ev.reports;
        $('tool-calls').textContent = `Tool calls ${ev.tool_calls}`;
        renderReport();
      } else if (ev.type === 'done') {
        es.close();
        setRunning(false);
        $('elapsed').textContent = `Elapsed ${fmtTime(ev.elapsed)}`;
        renderDecision(ev.decision, state.reports.final, chips);
        state.tab = 'final';
        renderReport();
        loadHistory();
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
    try {
      const { items } = await getJSON('/api/history');
      $('history').innerHTML = items.length
        ? items.map((i) => `<li><button type="button" data-ticker="${escapeHtml(i.ticker)}" data-date="${escapeHtml(i.date)}"><span>${escapeHtml(i.ticker)}</span><span>${escapeHtml(i.date)}</span></button></li>`).join('')
        : `<li class="empty">No saved runs yet.</li>`;
    } catch { $('history').innerHTML = `<li class="empty">Couldn't load history.</li>`; }
  }

  async function openHistory(ticker, date) {
    if (state.running) return;
    showBanner('');
    try {
      const data = await getJSON(`/api/history/${encodeURIComponent(ticker)}/${date}`);
      $('ticker').value = ticker;
      $('date').value = date;
      state.reports = data.reports;
      state.tab = 'final';
      renderStages(data.stages, Object.keys(ANALYST_NAMES).filter((a) => data.reports[a]));
      renderReport();
      renderDecision(data.decision, data.reports.final, [ticker, date, 'Saved run']);
      $('elapsed').textContent = 'Elapsed —';
      $('tool-calls').textContent = 'Tool calls —';
      loadMarket(ticker, date, false);
    } catch (err) { showBanner(err.message); }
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
    $('history').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-ticker]');
      if (b) openHistory(b.dataset.ticker, b.dataset.date);
    });
    loadHistory();
    loadMarket($('ticker').value.trim().toUpperCase(), $('date').value, false);
  }

  init();
})();
