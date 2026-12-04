const pages = [
  ['overview', 'Overview', '▦', 'Your screening workspace at a glance.'],
  ['opportunities', 'Opportunity Scanner', '◎', 'Inspect opportunities and the evidence behind each signal.'],
  ['technical', 'Technical Screener', '⌁', 'Explore moving averages, trend states and volume participation.'],
  ['fundamental', 'Fundamental Screener', '▤', 'Review financial quality and screening coverage.'],
  ['company', 'Company Intelligence', '◫', 'Look up a company and its available technical and financial information.'],
  ['watchlists', 'Watchlists', '☆', 'Keep track of the instruments that matter to you.'],
  ['history', 'Signal History', '◷', 'Review recorded crossover events and changes.'],
  ['alerts', 'Alerts', '◇', 'Review and acknowledge recorded technical and system alerts.'],
  ['replay', 'Replay & Backtesting', '▷', 'Inspect historical evaluations and their assumptions.'],
  ['settings', 'Strategy Settings', '⚙', 'View and configure screening assumptions.'],
  ['health', 'System Health', '◉', 'Understand provider status, data quality and operating mode.'],
];

const METRIC_GROUPS = {
  Profitability: [['roe', 'ROE'], ['roce', 'ROCE'], ['roa', 'ROA'], ['operating_profit_margin', 'Operating margin'], ['net_profit_margin', 'Net margin']],
  Valuation: [['market_cap', 'Market cap'], ['pe', 'P/E'], ['sector_pe', 'Sector P/E'], ['pe_relative_to_sector', 'P/E vs sector'], ['price_to_book', 'P/B'], ['peg', 'PEG'], ['dividend_yield', 'Dividend yield'], ['ev_ebitda', 'EV / EBITDA']],
  Growth: [['revenue_cagr', 'Revenue CAGR'], ['revenue_cagr_3y', '3-year revenue CAGR'], ['revenue_cagr_5y', '5-year revenue CAGR'], ['profit_cagr_3y', '3-year profit CAGR'], ['profit_cagr_5y', '5-year profit CAGR']],
  Earnings: [['quarterly_profit_growth', 'Quarterly profit growth'], ['quarterly_revenue_growth', 'Quarterly revenue growth'], ['eps_growth', 'EPS growth'], ['eps_cagr', 'EPS CAGR']],
  Strength: [['debt_to_equity', 'Debt / equity'], ['interest_coverage', 'Interest cover'], ['current_ratio', 'Current ratio'], ['quick_ratio', 'Quick ratio'], ['cash_ratio', 'Cash ratio'], ['operating_cash_flow', 'Operating cash flow'], ['free_cash_flow', 'Free cash flow'], ['cash_conversion', 'Cash conversion']],
  Ownership: [['promoter_holding', 'Promoter holding'], ['promoter_pledging', 'Pledged / promoter-held shares'], ['promoter_pledging_outstanding', 'Pledged / all outstanding shares'], ['institutional_ownership', 'Institutional ownership'], ['fii_holding', 'FII holding'], ['dii_holding', 'DII holding']],
  Risk: [['beta', 'Stock beta'], ['annualized_volatility', 'Annualised volatility'], ['52_week_high', '52-week high'], ['52_week_low', '52-week low']],
};
const FUNDAMENTAL_COLUMNS = Object.values(METRIC_GROUPS).flat();
const METRIC_LABELS = Object.fromEntries(FUNDAMENTAL_COLUMNS);
const HISTORY_FIELDS = [['revenue', 'Revenue'], ['net_profit', 'Net profit'], ['debt', 'Interest-bearing debt']];
const HISTORY_CRITERIA = ['annual', 'quarterly'].flatMap((period) => HISTORY_FIELDS.map(([id, label]) => [`${period}.${id}`, `${period === 'annual' ? 'Annual' : 'Quarterly'} ${label.toLowerCase()}`]));
const SCREENER_GROUPS = { ...METRIC_GROUPS, 'Three-year history': HISTORY_CRITERIA.slice(0, 3), 'Three-quarter history': HISTORY_CRITERIA.slice(3) };
const POLICY_OPERATORS = [['gt', 'Greater than'], ['ge', 'At least'], ['lt', 'Less than'], ['le', 'At most'], ['between', 'Between'], ['below_sector', 'Below sector P/E'], ['positive', 'Positive'], ['negative', 'Negative'], ['improving', 'Improving trend'], ['declining', 'Declining trend'], ['minimum_coverage', 'Minimum coverage'], ['descriptive', 'Descriptive only'], ['disabled', 'Disabled']];
const BETA_DEFAULTS = { benchmark: 'NIFTY 50', lookback_days: 365, min_observations: 200 };
const TIMEFRAMES = ['5m', '15m', '60m', '1d'];

const ALERT_TYPES = [
  'NEW_COMBINED_OPPORTUNITY',
  'FRESH_TECHNICAL_CROSSOVER',
  'WATCHLIST_OPPORTUNITY',
  'STALE_DATA_WARNING',
  'PROVIDER_DISCONNECT',
  'PROVIDER_RECOVERY',
  'EXPIRED_OPPORTUNITY',
  'RETRACTED_OPPORTUNITY',
];

const POLICY_NUMBER_FIELDS = [
  ['eps_growth_policy', 'Minimum EPS growth (%)'],
  ['margin_consistency', 'Minimum annual margin (%)'],
  ['reasonable_pe', 'Maximum P/E'],
  ['reasonable_peg', 'Maximum PEG'],
  ['promoter_ownership', 'Minimum promoter holding (%)'],
  ['institutional_ownership', 'Minimum institutional holding (%)'],
  ['operating_cash_flow_policy', 'Minimum operating cash flow'],
  ['freshness_max_days', 'Maximum fundamental age (days)'],
];

const state = {
  page: 'overview',
  filtersDirty: false,
  requests: 0,
  search: '',
  timeframe: '',
  trend: '',
  longTrend: '',
  direction: '',
  volumeConfirmation: '',
  minRvol: '',
  freshness: '',
  orderBy: '',
  descending: false,
  verdict: '',
  sector: '',
  metric: '',
  metricMin: '',
  metricMax: '',
  metricState: '',
  metricGroup: 'Profitability',
  marketCapCategory: '',
  coverageMin: '',
  oppMode: 'combined',
  oppResult: '',
  oppLifecycle: '',
  oppWatchlist: '',
  pendingOppWatchlist: '',
  inspectedOpportunity: null,
  lastOpportunitiesView: null,
  historyAction: '',
  historyObjectType: '',
  alertType: '',
  alertAck: '',
  offset: 0,
  pageSize: 50,
  replay: false,
  watchlist: 'Default',
  watchlistNames: [],
  watchlistsCache: [],
  profile: '',
  profileEdit: '',
  settings: null,
  criterionRows: [],
  nextCriterionId: 0,
  recomputeFeedback: '',
  recomputeOk: true,
};

const $ = (selector) => document.querySelector(selector);
const escapeHtml = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const text = (v, fallback = '—') => (v === null || v === undefined || v === '' ? fallback : escapeHtml(v));
const number = (v, digits = 2) => {
  if (v === null || v === undefined || v === '' || !Number.isFinite(Number(v))) return '—';
  const n = Number(v);
  const options = n !== 0 && Math.abs(n) < 0.01 ? { maximumSignificantDigits: 5 } : { maximumFractionDigits: digits };
  return n.toLocaleString('en-IN', options);
};
const percent = (v, digits = 2) => {
  if (v === null || v === undefined || v === '' || !Number.isFinite(Number(v))) return '—';
  return number(Number(v) * 100, digits) + '%';
};
const timestamp = (v) => {
  if (!v) return '—';
  const d = new Date(v);
  return Number.isNaN(d.getTime())
    ? '—'
    : new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', dateStyle: 'medium', timeStyle: 'short' }).format(d) + ' IST';
};
const statusStyle = (value) => {
  const v = String(value || '').toUpperCase();
  if (['PASS', 'ELIGIBLE', 'ACTIVE', 'MATCH', 'CONFIRMED', 'FRESH', 'VALID', 'CURRENT', 'EMIT', 'OK', 'CONNECTED', 'HEALTHY', 'ACKNOWLEDGED', 'DEFINED'].includes(v)) return 'good';
  if (['STALE', 'EXPIRY_POLICY_UNSET', 'RECOMPUTATION_REQUIRED', 'REVISE', 'RECOVERY_REQUIRED', 'WARN', 'WARNING', 'UNVERIFIED', 'SYNTHETIC', 'INSUFFICIENT', 'INSUFFICIENT_DATA', 'INSUFFICIENT_HISTORY', 'NEW', 'UNACKNOWLEDGED', 'UNDEFINED_NO_LOSSES'].includes(v)) return 'warn';
  if (['FAIL', 'INELIGIBLE', 'NO_MATCH', 'RETRACT', 'RETRACTED', 'EXPIRED', 'UNCONFIRMED', 'DISCONNECTED', 'ERROR', 'BAD', 'UNSUPPORTED', 'INVALID'].includes(v)) return 'bad';
  return '';
};
const tag = (value, style = '') => `<span class="tag ${style || statusStyle(value)}">${text(value, 'UNAVAILABLE')}</span>`;
const trendTag = (value) => tag(value || 'INSUFFICIENT', value === 'BULLISH' ? 'good' : value === 'BEARISH' ? 'bad' : '');
const empty = (title, description, retry = false) =>
  `<div class="empty"><strong>${escapeHtml(title)}</strong><small>${escapeHtml(description)}</small>${retry ? '<button class="button" data-action="refresh">Try again</button>' : ''}</div>`;
const panel = (title, subtitle, body, link = '') =>
  `<section class="panel"><div class="panel-head"><div><h2>${escapeHtml(title)}</h2>${subtitle ? `<p>${escapeHtml(subtitle)}</p>` : ''}</div>${link}</div>${body}</section>`;
const selectOptions = (items, selected, emptyLabel = '') => {
  const head = emptyLabel ? `<option value="">${escapeHtml(emptyLabel)}</option>` : '';
  return head + items.map((item) => {
    const [val, label] = Array.isArray(item) ? item : [item, item];
    return `<option value="${escapeHtml(val)}" ${String(val) === String(selected) ? 'selected' : ''}>${escapeHtml(label)}</option>`;
  }).join('');
};
const metricGroupOptions = (groups, selected) => Object.entries(groups).map(([group, metrics]) =>
  `<optgroup label="${escapeHtml(group)}">${selectOptions(metrics, selected)}</optgroup>`).join('');
const pagination = (total) =>
  `<div class="toolbar"><button class="button" data-action="previous" ${state.offset === 0 ? 'disabled' : ''}>Previous</button><button class="button" data-action="next" ${state.offset + state.pageSize >= total ? 'disabled' : ''}>Next</button><span class="results-count">SHOWING ${total ? state.offset + 1 : 0}–${Math.min(state.offset + state.pageSize, total)} OF ${number(total, 0)}</span></div>`;

async function requestJson(path, options = {}) {
  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 30000);
    let response;
    try {
      response = await fetch(path, { ...options, signal: controller.signal });
    } finally {
      clearTimeout(timeout);
    }
    let data = null;
    try {
      data = await response.json();
    } catch {
      data = null;
    }
    return { ok: response.ok, status: response.status, data };
  } catch {
    return { ok: false, status: 0, data: null };
  }
}

async function get(path, params = {}) {
  const url = new URL(path, window.location.origin);
  Object.entries(params).forEach(([k, v]) => {
    if (v !== '' && v !== undefined && v !== null) url.searchParams.set(k, v);
  });
  return requestJson(url, { headers: { Accept: 'application/json' } });
}

async function optional(path, params) {
  const result = await get(path, params);
  return result.ok ? result.data : null;
}

async function put(path, payload) {
  return requestJson(path, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
  });
}

async function post(path, payload) {
  const res = await requestJson(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
  });
  return {
    ok: res.ok,
    status: res.status,
    data: res.data ?? (res.ok ? {} : { detail: 'The local service did not respond.' }),
  };
}

function rowData(value) {
  if (!value) return [];
  if (Array.isArray(value)) return value;
  return value.records || value.rows || value.items || [];
}

function currentMode(system) {
  return system?.data_mode || 'UNAVAILABLE';
}

function setMode(system, failed) {
  const mode = currentMode(system);
  const pill = $('#mode-pill');
  const banner = $('#banner');
  const status = $('#sidebar-status');
  const replayButton = $('#replay-toggle');
  if (replayButton) {
    replayButton.hidden = failed || !system?.demonstration_strategy || mode !== 'SYNTHETIC';
    replayButton.textContent = state.replay ? 'Exit synthetic replay' : 'Enable synthetic replay';
  }
  if (!system?.demonstration_strategy) state.replay = false;
  pill.textContent = failed
    ? 'DISCONNECTED'
    : mode === 'SYNTHETIC'
      ? 'SYNTHETIC DATA'
      : mode === 'HISTORICAL_REPLAY'
        ? 'HISTORICAL REPLAY'
        : mode === 'AUTHORIZED_HISTORICAL'
          ? 'HISTORICAL DATA'
          : mode === 'AUTHORIZED_LIVE'
            ? 'AUTHORIZED LIVE DATA'
            : 'DATA UNAVAILABLE';
  status.textContent = failed ? 'Backend unavailable' : 'Backend connected';
  banner.hidden = false;
  banner.className = 'banner' + (failed ? ' error' : '');
  banner.textContent = failed
    ? 'Unable to reach the local ARGUS backend. Check that it is running, then retry.'
    : mode === 'SYNTHETIC'
      ? (state.replay
          ? 'SYNTHETIC REPLAY · Historical fixture time, provisional unapproved policies; not current market data.'
          : 'Synthetic demonstration data · Values shown are generated fixtures, not live market observations.')
      : mode === 'HISTORICAL_REPLAY'
        ? 'Historical replay · Values are historical observations, not a live market feed.'
        : mode === 'UNAVAILABLE'
          ? 'Market data is unavailable. Provider access and data rights have not been verified.'
          : 'Review the source and timestamp of each observation before using it.';
}

function renderNavigation() {
  $('#navigation').innerHTML = pages
    .map(([id, title, icon]) => `<a href="#${id}" class="nav-link ${state.page === id ? 'active' : ''}" ${state.page === id ? 'aria-current="page"' : ''}><span class="nav-icon" aria-hidden="true">${icon}</span><span>${escapeHtml(title)}</span></a>`)
    .join('');
}

function updateHeader() {
  const page = pages.find((p) => p[0] === state.page) || pages[0];
  $('#breadcrumb').textContent = page[1];
  $('#page-heading').textContent = page[1];
  $('#page-description').textContent = page[3];
  $('#page-eyebrow').textContent = ['health', 'settings'].includes(state.page) ? 'WORKSPACE CONFIGURATION' : 'RESEARCH WORKSPACE';
  $('#page-actions').innerHTML = '';
  renderNavigation();
}

function stat(label, value, sub, kind = '') {
  return `<article class="stat"><div class="stat-label">${escapeHtml(label)}</div><div class="stat-value">${text(value)}</div><div class="stat-sub ${kind}">${escapeHtml(sub)}</div></article>`;
}

function overview(system, providers, scanner, opportunities, coverage, fundamentals, combined, settings, unackAlerts, watchlists, quality, eligible, technicalMatches, combinedMatches, staleContexts) {
  const counts = system?.counts || {};
  const providerList = providers?.providers || [];
  const provider = providerList.find((p) => p.id === 'upstox') || providerList[0];
  const projStatus = settings?.projection_status?.technical_projection_status || quality?.projection_status?.technical_projection_status;
  const projBanner = projStatus === 'RECOMPUTATION_REQUIRED'
    ? `<div class="callout warn" style="margin-bottom:14px"><strong>Technical projection rebuild required:</strong> Technical settings changed. Existing projections are stale until rebuilt in Strategy Settings.<div class="callout-actions"><a class="button primary" href="#settings">Open Strategy Settings</a></div></div>`
    : '';
  const universeCov = coverage?.universe || {};
  const techCov = coverage?.technical || {};
  const fundCov = coverage?.fundamental || {};
  const watchCount = watchlists ? (watchlists.total ?? rowData(watchlists).length) : null;
  const summaries = [
    ['Constituents in registry', number(universeCov.instrument_count ?? counts.instruments, 0)],
    ['Provider mappings', number(universeCov.mapped_instruments ?? counts.mappings, 0)],
    ['Mapping coverage', universeCov.mapping_coverage_ratio != null ? percent(universeCov.mapping_coverage_ratio) : 'Unavailable'],
    ['Candles stored', number(techCov.candle_count ?? counts.candles, 0)],
    ['Technical contexts (valid)', `${number(techCov.technical_state_count ?? scanner?.total, 0)} (${number(techCov.valid_technical_states, 0)} valid)`],
    ['Fundamental snapshots', fundCov.instruments_with_snapshots != null ? number(fundCov.instruments_with_snapshots, 0) : fundamentals ? number(fundamentals.total, 0) : 'Unavailable'],
    ['Fundamental PASS verdicts', fundCov.verdict_counts?.PASS != null ? number(fundCov.verdict_counts.PASS, 0) : 'Unavailable'],
    ['Combined records', combined ? number(combined.total, 0) : 'Unavailable'],
    ['Eligible fundamentals (evaluation time)', eligible ? number(eligible.total, 0) : 'Unavailable'],
    ['Technical matches (evaluation contexts)', technicalMatches ? number(technicalMatches.total, 0) : 'Unavailable'],
    ['Combined matches (evaluation contexts)', combinedMatches ? number(combinedMatches.total, 0) : 'Unavailable'],
    ['Instruments with currently stale technical contexts', staleContexts?.distinct_instruments != null ? number(staleContexts.distinct_instruments, 0) : 'Unavailable'],
  ];
  const feedHealthStatus = quality?.feed_health?.status || system?.feed_recovery?.status || 'UNAVAILABLE';
  const gapCount = techCov.feed_gap_count ?? system?.feed_recovery?.affected_contexts;
  const session = system?.market_session;
  const shortcuts = pages
    .filter(([id]) => id !== 'overview')
    .map(([id, title, icon, desc]) => `<a class="shortcut-card" href="#${id}"><strong>${icon} ${escapeHtml(title)}</strong><small>${escapeHtml(desc)}</small></a>`)
    .join('');
  return `${projBanner}<div class="summary-grid">
    ${stat('Universe instruments', number(universeCov.instrument_count ?? counts.instruments, 0), universeCov.mapping_coverage_ratio != null ? `Mapping coverage: ${percent(universeCov.mapping_coverage_ratio)}` : 'Current local registry')}
    ${stat('Technical contexts', number(techCov.technical_state_count ?? scanner?.total, 0), opportunities ? `Recorded tech opps: ${number(opportunities.total, 0)}` : 'Available for screening')}
    ${stat('Unacknowledged alerts', unackAlerts ? number(unackAlerts.total, 0) : '—', 'Pending operator review')}
    ${stat('Watchlists', watchCount !== null ? number(watchCount, 0) : '—', `${fundamentals ? number(fundamentals.total, 0) + ' financial snapshots' : 'Saved locally'}`)}
  </div><div class="section-grid">
    ${panel('Screening overview', 'Current coverage and local workspace state', `<div class="summary-rows">${summaries.map(([k, v]) => `<div class="summary-row"><span>${escapeHtml(k)}</span><b>${escapeHtml(v)}</b></div>`).join('')}</div><div class="note">Counts are based on locally stored records. A missing metric is shown as unavailable rather than zero.</div>`, '<a class="panel-link" href="#opportunities">Open opportunity scanner</a>')}
    ${panel('Data & system status', 'Connection, feed health and source visibility', `<div class="panel-body">
      <div class="health-row"><span>Operating mode</span>${tag(currentMode(system))}</div>
      <div class="health-row"><span>Market session</span><span>${tag(session?.status || 'UNAVAILABLE')} <span class="mono muted">${escapeHtml(session?.data_mode || '')} ${escapeHtml(session?.verification || '')}</span></span></div>
      <div class="health-row"><span>Market feed</span>${tag(provider?.status || 'UNVERIFIED')}</div>
      <div class="health-row"><span>Feed health / gaps</span><span>${tag(feedHealthStatus)} <span class="mono muted">${gapCount == null ? 'Gap count unavailable' : `${number(gapCount, 0)} gaps`}</span></span></div>
      <div class="health-row"><span>Projection status</span>${tag(projStatus || 'UNAVAILABLE')}</div>
      <div class="health-row"><span>Coverage audit</span>${tag(coverage?.status || 'UNAVAILABLE')}</div>
      <div class="health-row"><span>Last update</span><span class="mono">${timestamp(system?.last_update)}</span></div>
      </div><div class="note">Authentication, licensing and live feed availability require independent verification.</div>`, '<a class="panel-link" href="#health">View system health</a>')}
  </div><div class="section-stack">${panel('Workspace workflows', 'Direct navigation to every screening and operational module', `<div class="panel-body"><div class="shortcut-grid">${shortcuts}</div></div>`)}</div>`;
}

function technicalToolbar(total = 0) {
  return `<div class="toolbar">
    <label class="field search-field">Instrument<input id="filter-search" type="search" placeholder="Search instrument identifier" value="${escapeHtml(state.search)}"></label>
    <label class="field">Timeframe<select id="filter-timeframe">${selectOptions([['5m', '5m'], ['15m', '15m'], ['60m', '1 hour'], ['1d', '1 day']], state.timeframe, 'All timeframes')}</select></label>
    <label class="field">Short-term trend (5/20)<select id="filter-trend">${selectOptions([['BULLISH', 'BULLISH'], ['BEARISH', 'BEARISH'], ['NEUTRAL', 'NEUTRAL'], ['INSUFFICIENT_HISTORY', 'INSUFFICIENT HISTORY']], state.trend, 'All trends')}</select></label>
    <label class="field">Long-term trend (50/200)<select id="filter-long-trend">${selectOptions([['BULLISH', 'BULLISH'], ['BEARISH', 'BEARISH'], ['NEUTRAL', 'NEUTRAL'], ['INSUFFICIENT_HISTORY', 'INSUFFICIENT HISTORY']], state.longTrend, 'All long trends')}</select></label>
    <label class="field">Crossover direction<select id="filter-direction">${selectOptions(['BULLISH', 'BEARISH'], state.direction, 'All directions')}</select></label>
    <label class="field">Volume confirmation<select id="filter-volume">${selectOptions(['CONFIRMED', 'UNCONFIRMED'], state.volumeConfirmation, 'All volume states')}</select></label>
    <label class="field">Freshness<select id="filter-freshness">${selectOptions(['FRESH', 'STALE'], state.freshness, 'All freshness')}</select></label>
    <label class="field">Sort by<select id="filter-order-by">${selectOptions([['instrument_id', 'Instrument'], ['timeframe', 'Timeframe'], ['candle_end', 'Bar closed'], ['rvol', 'Relative volume'], ['status', 'Status']], state.orderBy || 'instrument_id')}</select></label>
    <label class="field">Order<select id="filter-descending">${selectOptions([['false', 'Ascending'], ['true', 'Descending']], String(state.descending))}</select></label>
    <button class="button" data-action="apply-filter">Apply filters</button><button class="button" data-action="clear-filter">Clear</button>
    <span class="results-count">${number(total, 0)} RECORDS</span>
  </div>`;
}

function technicalTable(data) {
  const records = rowData(data);
  const body = records.length
    ? `<div class="table-wrap"><table><thead><tr><th>Instrument</th><th>Timeframe</th><th>Close</th><th>5 / 20 trend</th><th>50 / 200 trend</th><th>Crossovers</th><th>Relative volume</th><th>Volume</th><th>Bar closed</th><th>Status / Freshness</th><th></th></tr></thead><tbody>
      ${records.map((item) => {
        const s = item.snapshot || item;
        const t = s.trend || {};
        const id = item.instrument_id || s.instrument_id || '';
        const events = Array.isArray(s.events) && s.events.length
          ? s.events.map((e) => tag(`${e.pair || ''} ${e.direction || ''}`.trim(), e.direction === 'BULLISH' ? 'good' : e.direction === 'BEARISH' ? 'bad' : '')).join(' ')
          : '<span class="muted">—</span>';
        const statusVal = item.freshness || s.status || 'UNAVAILABLE';
        return `<tr><td><a class="symbol" href="#company/${encodeURIComponent(id)}">${text(id)}</a><div class="muted">Instrument</div></td><td class="mono">${text(s.timeframe)}</td><td class="mono">${number(s.close)}</td><td>${trendTag(t['5/20'])}</td><td>${trendTag(t['50/200'])}</td><td>${events}</td><td class="mono">${s.rvol == null ? '—' : number(s.rvol) + '×'}</td><td>${tag(s.volume_confirmation || 'UNAVAILABLE')}</td><td class="mono">${timestamp(s.candle_end)}</td><td>${tag(statusVal)}</td><td><a href="#company/${encodeURIComponent(id)}" class="panel-link">Inspect</a></td></tr>`;
      }).join('')}
    </tbody></table></div>`
    : empty('No matching technical states', 'Try a different filter or load an authorized or synthetic dataset.');
  return panel(
    'Technical states',
    'Completed-candle indicator states from the local database',
    technicalToolbar(data?.total ?? records.length) + body +
      `<div class="note">Showing up to ${state.pageSize} records from offset ${state.offset}. Timestamps are displayed in Asia/Kolkata.</div>` +
      pagination(data?.total ?? records.length)
  );
}

function financialValue(metric, includeUnit = true) {
  if (!metric || metric.state !== 'VALID' || metric.value == null) return '—';
  const formatted = number(metric.value);
  if (!includeUnit || formatted === '—') return formatted;
  if (metric.unit === 'percent') return formatted + '%';
  if (['currency', 'thousand', 'lakhs', 'million', 'crore'].includes(metric.unit)) {
    const unit = [metric.currency, metric.unit === 'currency' ? '' : metric.unit].filter(Boolean).join(' ');
    return unit ? `${formatted} ${text(unit)}` : formatted;
  }
  return formatted;
}

function fundamentalToolbar(total = 0, marketCapPolicy = null, sectors = []) {
  const classes = marketCapPolicy ? [['SMALL', 'Small'], ['MID', 'Mid'], ['LARGE', 'Large'], ['UNAVAILABLE', 'Unavailable']] : [];
  return `<div class="toolbar">
    <label class="field search-field">Instrument<input id="filter-search" type="search" placeholder="Search instrument identifier" value="${escapeHtml(state.search)}"></label>
    <label class="field">Eligibility verdict<select id="filter-verdict">${selectOptions(['PASS', 'FAIL', 'INSUFFICIENT', 'UNSUPPORTED'], state.verdict, 'All verdicts')}</select></label>
    <label class="field">Sector<input id="filter-sector" type="search" list="fundamental-sectors" placeholder="Filter sector" value="${escapeHtml(state.sector)}"><datalist id="fundamental-sectors">${selectOptions(sectors, '')}</datalist></label>
    <label class="field">Metric group<select id="filter-metric-group">${selectOptions(Object.keys(SCREENER_GROUPS), state.metricGroup)}</select></label>
    <label class="field">Market cap category<select id="filter-market-cap-category" ${classes.length ? '' : 'disabled'}>${selectOptions(classes, state.marketCapCategory, classes.length ? 'All categories' : 'Configure cutoffs in Settings')}</select></label>
    <label class="field">Minimum coverage (0–1)<input id="filter-coverage-min" type="number" min="0" max="1" step="any" value="${escapeHtml(state.coverageMin)}"></label>
    <label class="field">Fundamental freshness<select id="filter-freshness">${selectOptions(['FRESH', 'STALE', 'UNAVAILABLE'], state.freshness, 'All freshness states')}</select></label>
    <label class="field">Financial metric<select id="filter-metric">${selectOptions([['score', 'Quality score']], state.metric, 'All metrics')}${metricGroupOptions(METRIC_GROUPS, state.metric)}</select></label>
    <label class="field">Minimum value<input id="filter-metric-min" type="number" step="any" value="${escapeHtml(state.metricMin)}"></label>
    <label class="field">Maximum value<input id="filter-metric-max" type="number" step="any" value="${escapeHtml(state.metricMax)}"></label>
    <label class="field">Metric state<select id="filter-metric-state">${selectOptions(['VALID', 'MISSING', 'UNAVAILABLE', 'UNVERIFIED', 'UNSUPPORTED', 'INVALID', 'INSUFFICIENT_HISTORY', 'NOT_APPLICABLE', 'INCOMPATIBLE_BASIS', 'STALE'], state.metricState, 'All states')}</select></label>
    <span id="fundamental-filter-message" class="message" role="status"></span>
    <label class="field">Sort by<select id="filter-order-by">${selectOptions([['instrument_id', 'Instrument'], ['score', 'Quality score'], ['coverage', 'Coverage']], state.orderBy || 'instrument_id')}${metricGroupOptions(METRIC_GROUPS, state.orderBy)}</select></label>
    <label class="field">Order<select id="filter-descending">${selectOptions([['false', 'Ascending'], ['true', 'Descending']], String(state.descending))}</select></label>
    <button class="button" data-action="apply-filter">Apply filters</button><button class="button" data-action="clear-filter">Clear</button>
    <span class="results-count">${number(total, 0)} RECORDS</span>
  </div>`;
}

function fundamentalTable(data, catalog) {
  const records = rowData(data);
  const columns = SCREENER_GROUPS[state.metricGroup] || METRIC_GROUPS.Profitability;
  const metricCell = (row, key) => {
    if (key.includes('.')) {
      const [group, id] = key.split('.');
      const points = row.financial_history?.[group]?.series?.[id] || [];
      const values = points.map((point) => `<span title="${escapeHtml([point.label, point.state, point.reason].filter(Boolean).join(' · '))}">${financialValue(point)}</span>`);
      return values.length ? values.join(' · ') : '—';
    }
    const metric = row.metrics?.[key];
    const evidence = [metric?.state || 'UNAVAILABLE', metric?.reason, metric?.freshness, metric?.period_end];
    if (key === 'beta') evidence.push(metric?.benchmark, metric?.lookback_days == null ? '' : `${metric.lookback_days} days`);
    return `<span title="${escapeHtml(evidence.filter(Boolean).join(' · '))}">${financialValue(metric)}</span>`;
  };
  const sectors = catalog?.sectors || [...new Set(records.map((row) => row.sector).filter(Boolean))].sort();
  const table = records.length
    ? `<div class="table-wrap"><table><thead><tr><th>Instrument</th><th>Eligibility</th><th>Score / coverage</th><th>Sector</th>${columns.map((c) => `<th>${escapeHtml(c[1])}</th>`).join('')}<th>Freshness</th><th>As of</th></tr></thead><tbody>${records.map((row) => `<tr><td><a class="symbol" href="#company/${encodeURIComponent(row.instrument_id || '')}">${text(row.symbol || row.instrument_id)}</a></td><td>${tag(row.screen?.verdict || 'UNAVAILABLE')}</td><td title="${escapeHtml(row.ranking?.reason || 'Ranking unavailable')}">${row.ranking?.state === 'VALID' ? number(row.ranking.score) : text(row.ranking?.state)} / ${row.ranking?.coverage == null ? '—' : percent(row.ranking.coverage)}</td><td>${text(row.sector)}</td>${columns.map(([key]) => `<td class="mono">${metricCell(row, key)}${key === 'market_cap' && row.market_cap_category ? ' ' + tag(row.market_cap_category) : ''}</td>`).join('')}<td>${tag(row.freshness || 'UNAVAILABLE')}</td><td class="mono">${timestamp(row.as_of)}</td></tr>`).join('')}</tbody></table></div>`
    : empty('No fundamental results', 'Financial metrics appear when compatible observations have been evaluated.');
  return panel(
    'Fundamental results',
    'Metric values require valid, compatible source observations',
    fundamentalToolbar(data?.total ?? records.length, catalog?.market_cap_policy || data?.market_cap_policy, sectors) + table +
      '<div class="note">A dash indicates missing, unsupported or invalid data. Hover over a metric for its status. Values are not investment recommendations.</div>' +
      pagination(data?.total ?? records.length)
  );
}

function opportunityConditions(opp) {
  const conditions = Array.isArray(opp.conditions) ? opp.conditions : [];
  return conditions.length
    ? `<div class="table-wrap"><table><thead><tr><th>Condition</th><th>State</th><th>Reason</th></tr></thead><tbody>${conditions.map((c) => `<tr><td class="mono">${text(c.condition)}</td><td>${tag(c.state)}</td><td>${text(c.reason)}</td></tr>`).join('')}</tbody></table></div>`
    : '<div class="note">No condition breakdown was supplied for this record.</div>';
}

function renderExplanationDrawer(opp) {
  if (!opp) return '';
  const limitations = Array.isArray(opp.limitations) ? opp.limitations : [];
  return `<div class="drawer" role="region" aria-label="Opportunity explanation">
    <div class="drawer-head">
      <div><h3>Explanation · ${text(opp.instrument_id)}</h3><small class="muted">Point-in-time evaluation evidence</small></div>
      <div class="callout-actions" style="margin-top:0">
        <a class="button" href="#company/${encodeURIComponent(opp.instrument_id || '')}">Open Company Intelligence</a>
        <button class="button" data-action="close-explanation">Close</button>
      </div>
    </div>
    <div class="drawer-body">
      <div class="detail-grid">
        ${detailCard('Instrument', opp.instrument_id)}
        ${detailCard('Timeframe', opp.timeframe || 'N/A')}
        ${detailCard('Mode', opp.mode)}
        ${detailCard('Strategy profile', opp.strategy_profile || 'Default')}
        ${detailCard('Result', opp.result)}
        ${detailCard('Lifecycle', opp.lifecycle || 'UNAVAILABLE')}
        ${detailCard('Decision at', timestamp(opp.decision_at))}
        ${detailCard('Configuration fingerprint', opp.configuration_fingerprint || 'Unavailable')}
      </div>
      <div class="section-stack">${opportunityConditions(opp)}</div>
      ${limitations.length ? `<div class="note"><strong>Limitations:</strong> ${limitations.map(escapeHtml).join(' · ')}</div>` : ''}
    </div>
  </div>`;
}

function opportunitiesView(data, profiles, watchlistNames) {
  const records = rowData(data);
  const total = data?.total ?? records.length;
  const picker = `<div class="toolbar">
    <label class="field">Strategy profile<select id="opportunity-profile">${selectOptions(profiles.map((p) => p.name), state.profile, 'Default combined')}</select></label>
    <button class="button" data-action="apply-profile">Apply profile</button>
    <label class="field">Mode<select id="filter-opp-mode">${selectOptions(['combined', 'technical', 'fundamental'], state.oppMode)}</select></label>
    <label class="field">Timeframe<select id="filter-timeframe">${selectOptions([['5m', '5m'], ['15m', '15m'], ['60m', '1 hour'], ['1d', '1 day']], state.timeframe, 'All timeframes')}</select></label>
    <label class="field">Result<select id="filter-opp-result">${selectOptions(['MATCH', 'NO_MATCH', 'INSUFFICIENT_DATA'], state.oppResult, 'All results')}</select></label>
    <label class="field">Lifecycle<select id="filter-opp-lifecycle">${selectOptions(['ACTIVE', 'STALE', 'EXPIRED', 'RETRACTED', 'EXPIRY_POLICY_UNSET'], state.oppLifecycle, 'All lifecycles')}</select></label>
    <label class="field">Watchlist<select id="filter-opp-watchlist">${selectOptions(watchlistNames, state.oppWatchlist, 'All instruments')}</select></label>
    <label class="field">Add to watchlist<select id="scanner-watchlist">${selectOptions(watchlistNames, '', watchlistNames.length ? 'Choose watchlist' : 'No watchlists')}</select></label><span id="scanner-watchlist-message" class="message" role="status"></span>
    <label class="field search-field">Company or symbol<input id="filter-search" type="search" placeholder="Search name, symbol or identifier" value="${escapeHtml(state.search)}"></label>
    <label class="field">Sector<input id="filter-sector" value="${escapeHtml(state.sector)}" placeholder="All sectors"></label>
    <label class="field">Fundamental verdict<select id="filter-verdict">${selectOptions(['PASS', 'FAIL', 'INSUFFICIENT', 'UNSUPPORTED'], state.verdict, 'All verdicts')}</select></label>
    <label class="field">Crossover direction<select id="filter-direction">${selectOptions(['BULLISH', 'BEARISH'], state.direction, 'All directions')}</select></label>
    <label class="field">Short trend<select id="filter-trend">${selectOptions(['BULLISH', 'BEARISH', 'NEUTRAL'], state.trend, 'All trends')}</select></label>
    <label class="field">Freshness<select id="filter-freshness">${selectOptions(['FRESH', 'STALE', 'UNAVAILABLE'], state.freshness, 'All freshness')}</select></label>
    <label class="field">Volume confirmation<select id="filter-volume">${selectOptions(['CONFIRMED', 'UNCONFIRMED'], state.volumeConfirmation, 'All volume states')}</select></label>
    <label class="field">Minimum RVOL<input id="filter-min-rvol" type="number" min="0" step="any" value="${escapeHtml(state.minRvol)}"></label>
    <label class="field">Sort by<select id="filter-order-by">${selectOptions([['instrument_id', 'Instrument'], ['symbol', 'Symbol'], ['company', 'Company'], ['sector', 'Sector'], ['price', 'Signal close'], ['score', 'Fundamental score'], ['coverage', 'Coverage'], ['rvol', 'Relative volume'], ['result', 'Result'], ['lifecycle', 'Lifecycle'], ['timeframe', 'Timeframe'], ['decision_at', 'Decision time']], state.orderBy || 'instrument_id')}</select></label>
    <label class="field">Order<select id="filter-descending">${selectOptions([['false', 'Ascending'], ['true', 'Descending']], String(state.descending))}</select></label>
    <button class="button" data-action="apply-filter">Apply filters</button><button class="button" data-action="clear-filter">Clear</button>
    <span class="results-count">${number(total, 0)} RECORDS</span>
  </div>`;
  const drawer = renderExplanationDrawer(state.inspectedOpportunity);
  const table = records.length
    ? `<div class="table-wrap"><table><thead><tr><th>Symbol</th><th>Company</th><th>Sector</th><th>Signal close</th><th>Timeframe</th><th>Mode</th><th>Result</th><th>Fundamental</th><th>Score</th><th>Coverage</th><th>5m trend</th><th>15m trend</th><th>1h trend</th><th>1d trend</th><th>Short trend</th><th>Long trend</th><th>Crossover</th><th>RVOL</th><th>Volume</th><th>Signal time</th><th>Freshness</th><th>Lifecycle</th><th>Explanation</th></tr></thead><tbody>${records.map((r, idx) => {
      const t = r.technical?.snapshot || r.technical || {};
      const fVerdict = r.fundamental?.screen?.verdict || r.fundamental?.verdict || 'UNAVAILABLE';
      const rank = r.fundamental?.ranking || {};
      const frames = ['5m', '15m', '60m', '1d'].map((tf) => { const s = r.timeframe_states?.[tf]; return s ? `<td>${trendTag(s.trend?.['5/20'])} ${tag(s.freshness || 'UNAVAILABLE')}</td>` : '<td>—</td>'; }).join('');
      const crosses = (t.events || []).map((e) => [e.pair, e.direction].filter(Boolean).join(' ')).filter(Boolean).join(', ');
      const freshness = r.timeframe_states?.[r.timeframe]?.freshness || 'UNAVAILABLE';
      return `<tr><td><a class="symbol" href="#company/${encodeURIComponent(r.instrument_id || '')}">${text(r.instrument?.symbol || r.instrument_id)}</a> <button class="button" data-action="scanner-add-watchlist" data-instrument="${escapeHtml(r.instrument_id || '')}">Add to watchlist</button></td><td>${text(r.instrument?.name)}</td><td>${text(r.instrument?.sector)}</td><td class="mono">${number(t.close)}</td><td class="mono">${text(r.timeframe)}</td><td class="mono">${text(r.mode)}</td><td>${tag(r.result)}</td><td>${tag(fVerdict)}</td><td class="mono">${number(rank.score)}</td><td class="mono">${rank.coverage == null ? '—' : percent(rank.coverage)}</td>${frames}<td>${trendTag(t.trend?.['5/20'])}</td><td>${trendTag(t.trend?.['50/200'])}</td><td>${text(crosses)}</td><td class="mono">${t.rvol == null ? '—' : number(t.rvol) + '×'}</td><td>${tag(t.volume_confirmation || 'UNAVAILABLE')}</td><td class="mono">${timestamp(t.candle_end || t.available_at || r.decision_at)}</td><td>${tag(freshness)}</td><td>${tag(r.lifecycle || 'UNAVAILABLE')}</td><td><button class="button" data-action="inspect-opportunity" data-index="${idx}">Inspect explanation</button></td></tr>`;
    }).join('')}</tbody></table></div>`
    : empty('No combined opportunities', 'Combined results appear only when the required fundamental and technical evidence is available.');
  return panel(
    'Opportunity scanner',
    'Fundamental eligibility and technical timing with inspectable evidence',
    picker + drawer + table + '<div class="note">Missing inputs remain unavailable. A screening result does not predict returns.</div>' + pagination(total)
  );
}

function historyTable(data, includeToolbar = true) {
  const rows = rowData(data);
  const total = data?.total ?? rows.length;
  const bar = includeToolbar
    ? `<div class="toolbar">
        <label class="field search-field">Instrument<input id="filter-search" type="search" placeholder="Search instrument identifier" value="${escapeHtml(state.search)}"></label>
        <label class="field">Timeframe<select id="filter-timeframe">${selectOptions([['5m', '5m'], ['15m', '15m'], ['60m', '1 hour'], ['1d', '1 day']], state.timeframe, 'All timeframes')}</select></label>
        <label class="field">Action<select id="filter-history-action">${selectOptions(['EMIT', 'REVISE', 'RETRACT'], state.historyAction, 'All actions')}</select></label>
        <label class="field">Object type<select id="filter-history-type">${selectOptions(['EVENT', 'OPPORTUNITY', 'STATE'], state.historyObjectType, 'All object types')}</select></label>
        <button class="button" data-action="apply-filter">Apply filters</button><button class="button" data-action="clear-filter">Clear</button>
        <span class="results-count">${number(total, 0)} RECORDS</span>
      </div>`
    : '';
  const body = rows.length
    ? `<div class="table-wrap"><table><thead><tr><th>Instrument</th><th>Timeframe</th><th>Action</th><th>Object type</th><th>Cause / Revision</th><th>Lifecycle</th><th>Available at</th><th>Identifier</th></tr></thead><tbody>${rows.map((r) => {
      const causeType = r.cause?.type || r.cause?.reason || '—';
      const rev = r.cause?.revision != null ? `rev ${r.cause.revision}` : '';
      const causeLabel = rev ? `${causeType} (${rev})` : causeType;
      const lifecycle = r.lifecycle_status || r.value?.lifecycle_status || '—';
      return `<tr><td><a class="symbol" href="#company/${encodeURIComponent(r.instrument_id || '')}">${text(r.instrument_id)}</a></td><td class="mono">${text(r.timeframe)}</td><td>${tag(r.action)}</td><td class="mono">${text(r.object_type)}</td><td class="mono">${text(causeLabel)}</td><td>${lifecycle === '—' ? '<span class="muted">—</span>' : tag(lifecycle)}</td><td class="mono">${timestamp(r.cause?.available_at || r.cause?.as_of)}</td><td class="mono muted">${escapeHtml(String(r.object_id || '').slice(0, 16))}</td></tr>`;
    }).join('')}</tbody></table></div>`
    : empty('No signal history', 'Recorded events and corrections will appear after technical processing.');
  const foot = includeToolbar ? `<div class="note">Actions reflect event emissions, revisions, and retractions.</div>${pagination(total)}` : '';
  return panel('Signal history', 'Persisted technical changes and their causes', bar + body + foot);
}

function alertsView(data) {
  const rows = rowData(data);
  const total = data?.total ?? rows.length;
  const bar = `<div class="toolbar">
    <label class="field search-field">Search<input id="filter-search" type="search" placeholder="Search instrument or message" value="${escapeHtml(state.search)}"></label>
    <label class="field">Alert type<select id="filter-alert-type">${selectOptions(ALERT_TYPES, state.alertType, 'All alert types')}</select></label>
    <label class="field">Status<select id="filter-alert-ack">${selectOptions([['false', 'Unacknowledged'], ['true', 'Acknowledged']], state.alertAck, 'All alerts')}</select></label>
    <button class="button" data-action="apply-filter">Apply filters</button><button class="button" data-action="clear-filter">Clear</button>
    <span class="results-count">${number(total, 0)} RECORDS</span>
  </div>`;
  const table = rows.length
    ? `<div class="table-wrap"><table><thead><tr><th>Instrument</th><th>Timeframe</th><th>Alert type</th><th>Action</th><th>Message / Details</th><th>Recorded at</th><th>Status</th><th></th></tr></thead><tbody>${rows.map((r) => {
      const msg = r.message || r.details?.explanation || r.details?.reason || r.details?.cause?.type || r.object_type || '—';
      const inst = r.instrument_id ? `<a class="symbol" href="#company/${encodeURIComponent(r.instrument_id)}">${text(r.instrument_id)}</a>` : '<span class="muted">—</span>';
      return `<tr><td>${inst}</td><td class="mono">${text(r.timeframe)}</td><td class="mono">${text(r.alert_type || r.object_type)}</td><td>${tag(r.action || r.severity)}</td><td>${text(msg)}</td><td class="mono">${timestamp(r.timestamp)}</td><td>${tag(r.acknowledged ? 'ACKNOWLEDGED' : 'NEW')}</td><td>${r.acknowledged ? '<span class="muted">Done</span>' : `<button class="button" data-action="ack-alert" data-id="${escapeHtml(r.id)}">Acknowledge</button>`}</td></tr>`;
    }).join('')}</tbody></table></div>`
    : empty('No alerts', 'Technical events, watchlist opportunities, and feed notices appear here when recorded.');
  return panel('In-app alerts', 'Derived from persisted technical and system events', bar + table + '<div class="note">External notifications are not configured. A screening alert is not a prediction.</div>' + pagination(total));
}

function detailCard(label, value) {
  return `<div class="detail-block"><small>${escapeHtml(label)}</small><strong>${text(value)}</strong></div>`;
}

function financialHistoryView(history) {
  if (!history?.periods?.length) {
    return empty('Financial history unavailable', history?.reason || 'No eligible reporting periods are available.');
  }
  return `<div class="financial-charts">${HISTORY_FIELDS.map(([id, label]) => {
    const series = new Map((history.series?.[id] || []).map((row) => [row.period_end, row]));
    const rows = history.periods.map((period) => series.get(period.period_end) || { ...period, state: 'UNAVAILABLE' });
    const values = rows.map((row) => row.state === 'VALID' && row.value != null && row.comparable_to_latest
      ? Number(row.value) : null);
    const scale = Math.max(0, ...values.filter(Number.isFinite).map(Math.abs)) || 1;
    const signed = values.some((value) => value < 0);
    const chart = rows.map((row, index) => {
      const value = values[index];
      const width = Math.abs(value) / scale * (signed ? 50 : 100);
      const bar = Number.isFinite(value) ? `<span class="financial-bar ${value < 0 ? 'negative-bar' : ''}" style="--width:${width}%"></span>` : '';
      const changes = [['Prior period', row.change], ['Year over year', row.year_on_year]];
      const detail = [row.period_end && `Period end · ${row.period_end}`, row.methodology, row.basis,
        row.available_at && `Available · ${timestamp(row.available_at)}`,
        ...new Set((row.inputs || []).map((input) => input.source).filter(Boolean)),
        ...changes.filter(([, change]) => change).map(([name, change]) => change.state === 'VALID'
          ? `${name} · ${number(change.value)}${change.percent == null ? '' : ` (${number(change.percent)}%)`}${change.reason ? ` · ${change.reason}` : ''}`
          : `${name} · ${change.state}${change.reason ? ` · ${change.reason}` : ''}`),
        row.reason].filter(Boolean);
      const incomparable = row.state === 'VALID' && !row.comparable_to_latest;
      return `<li><span class="chart-period" title="${escapeHtml(row.period_end || '')}">${text(row.label || row.period_end)}</span><strong class="mono">${financialValue(row)}</strong>
        <span aria-hidden="true" class="financial-bar-track${signed ? ' signed-track' : ''}">${bar}</span>
        <small class="chart-state">${text(row.state || 'UNAVAILABLE')}${incomparable ? ' · Incomparable' : ''}${row.change_percent == null ? '' : ' · Period ' + number(row.change_percent) + '%'}${row.yoy_percent == null ? '' : ' · YoY ' + number(row.yoy_percent) + '%'}</small>
        ${detail.length ? `<details><summary>Period evidence</summary>${detail.map((item) => `<div>${text(item)}</div>`).join('')}</details>` : ''}</li>`;
    }).join('');
    const coverage = history.coverage?.valid_periods?.[id];
    return `<section class="financial-chart" aria-label="${escapeHtml(label)} history"><h3>${escapeHtml(label)}</h3><ul>${chart}</ul><div class="note">${coverage == null ? 'Coverage unavailable' : `${number(coverage, 0)} of ${number(history.coverage.expected_periods, 0)} periods`} · ${text(history.basis || 'Basis unavailable')}</div></section>`;
  }).join('')}</div>`;
}

function companyView(id, instrument, scanner, history, fundamentalScanner, fundamentalDetail, watchlists, opportunities) {
  const lookupBar = `<div class="toolbar"><label class="field search-field">Instrument identifier<input id="company-search" value="${escapeHtml(id)}" placeholder="e.g. SYN-FIN-0000"></label><button class="button" data-action="company-search">Find instrument</button></div>`;
  const item = instrument?.record;
  const states = rowData(scanner);
  const technicalByTimeframe = new Map(states.map((row) => [(row.snapshot || row).timeframe, row]));
  const f = fundamentalDetail?.snapshot || rowData(fundamentalScanner).find((x) => x.instrument_id === id);
  if (!id || (!item && !states.length && !f)) {
    return panel('Company lookup', 'Search the local instrument registry', lookupBar + empty(id ? 'Instrument not found' : 'Find a company', 'Enter an instrument identifier to inspect available records.'));
  }
  const wlList = rowData(watchlists);
  state.watchlistsCache = wlList;
  const wlOptions = wlList.length ? wlList.map((w) => w.name) : [state.watchlist || 'Default'];
  const activeWl = wlOptions.includes(state.watchlist) ? state.watchlist : wlOptions[0];
  const watchlistControl = `<div class="toolbar"><label class="field">Add to watchlist<select id="company-watchlist-select">${selectOptions(wlOptions, activeWl)}</select></label><button class="button primary" data-action="add-to-watchlist" data-instrument="${escapeHtml(id)}">Add to active watchlist</button><span id="company-watchlist-message" class="message" role="status"></span></div>`;

  const sources = [...new Set(Object.values(f?.metrics || {}).flatMap((metric) => (metric?.inputs || []).map((input) => input.source).filter(Boolean)))];
  const meta = `<div class="detail-grid">
    ${detailCard('Instrument', item?.symbol || id)}
    ${detailCard('Company', item?.name || item?.company_name || 'Unavailable')}
    ${detailCard('Sector', item?.sector || f?.sector || 'Unavailable')}
    ${detailCard('Exchange', item?.exchange || 'Unavailable')}
    ${detailCard('Listing status', item?.listing_status || 'Unverified')}
    ${detailCard('Fundamental eligibility', f?.screen?.verdict || 'Unavailable')}
    ${detailCard('Fundamental freshness', f?.freshness || 'Unavailable')}
    ${detailCard('Financial coverage', f?.ranking?.coverage == null ? 'Unavailable' : percent(f.ranking.coverage))}
    ${detailCard('Source', sources.join(', ') || f?.provenance?.source || f?.source || 'Unavailable')}
    ${detailCard('Financial evaluated at', f?.screen_evaluated_at ? timestamp(f.screen_evaluated_at) : 'Unavailable')}
  </div>`;

  const techDetail = `<div class="table-wrap"><table><thead><tr><th>Timeframe</th><th>Close</th><th>SMA 5</th><th>SMA 20</th><th>SMA 50</th><th>SMA 200</th><th>5 / 20</th><th>50 / 200</th><th>RVOL</th><th>Volume confirmation</th><th>Status</th><th>Freshness</th><th>Bar closed</th></tr></thead><tbody>${TIMEFRAMES.map((timeframe) => {
      const row = technicalByTimeframe.get(timeframe) || { timeframe };
      const s = row.snapshot || row;
      const sma = s.sma || {};
      return `<tr><td class="mono">${text(s.timeframe)}</td><td class="mono">${number(s.close)}</td><td class="mono">${number(sma['5'] ?? sma[5])}</td><td class="mono">${number(sma['20'] ?? sma[20])}</td><td class="mono">${number(sma['50'] ?? sma[50])}</td><td class="mono">${number(sma['200'] ?? sma[200])}</td><td>${trendTag(s.trend?.['5/20'])}</td><td>${trendTag(s.trend?.['50/200'])}</td><td class="mono">${s.rvol == null ? '—' : number(s.rvol) + '×'}</td><td>${tag(s.volume_confirmation || 'UNAVAILABLE')}</td><td>${tag(s.status || 'UNAVAILABLE')}</td><td>${tag(row.freshness || s.freshness || 'UNAVAILABLE')}</td><td class="mono">${timestamp(s.bar_closed || s.candle_end)}</td></tr>`;
    }).join('')}</tbody></table></div>`;

  const metricMap = f?.metrics || {};
  const metricKeys = [...new Set([...FUNDAMENTAL_COLUMNS.map(([k]) => k), ...Object.keys(metricMap)])];
  const financial = f
    ? `<div class="table-wrap"><table><thead><tr><th>Metric</th><th>Value</th><th>Unit</th><th>Period</th><th>State</th><th>Evidence</th></tr></thead><tbody>${metricKeys.map((name) => {
      const m = metricMap[name];
      const val = financialValue(m, false);
      const period = m?.period_end || m?.period;
      const denominator = { promoter_shares: 'Promoter-held shares', total_outstanding_shares: 'Total outstanding equity shares' }[m?.denominator_type];
      const metricSources = [...new Set((m?.inputs || []).map((entry) => entry.source).filter(Boolean))];
      const benchmark = m?.benchmark;
      const details = [m?.methodology, m?.reason, denominator && `Denominator · ${denominator}`, m?.calculation,
        m?.basis || m?.adjustment_basis, m?.sector_applicability, m?.freshness, m?.coverage == null ? '' : `Coverage · ${percent(m.coverage)}`,
        m?.available_at && `Available · ${timestamp(m.available_at)}`, metricSources.join(', '),
        benchmark?.source, benchmark?.methodology, benchmark?.effective_at && `Benchmark date · ${timestamp(benchmark.effective_at)}`].filter(Boolean);
      return `<tr><td>${text(METRIC_LABELS[name] || name.replaceAll('_', ' '))}</td><td class="mono">${val}</td><td class="mono">${text([m?.currency, m?.unit].filter(Boolean).join(' '))}</td><td class="mono">${text(period)}</td><td>${tag(m?.state || 'UNAVAILABLE')}</td><td class="metric-evidence">${details.length ? `<details><summary>View evidence</summary>${details.map((item) => `<div>${text(item)}</div>`).join('')}</details>` : '—'}</td></tr>`;
    }).join('')}</tbody></table></div><div class="note">Available as of ${timestamp(f.as_of)}. Missing or unsupported values are not zero.</div>`
    : empty('Financial data unavailable', 'Fundamental metrics and five-year trends require compatible, legitimately sourced observations.');

  const trends = Object.entries(f?.trends || {});
  const trendView = trends.length
    ? `<div class="table-wrap"><table><thead><tr><th>Metric</th><th>5-year annual observations (oldest to newest)</th></tr></thead><tbody>${trends.map(([name, rows]) => `<tr><td>${escapeHtml(name.replaceAll('_', ' '))}</td><td>${(rows || []).map((x) => `<span class="mono" title="${escapeHtml(x.state || 'UNAVAILABLE')}">${escapeHtml(x.period_end || '—')}: ${x.state === 'VALID' && x.value != null ? number(x.value) + (x.unit === 'percent' ? '%' : '') : '—'} (${escapeHtml(x.state || 'UNAVAILABLE')})</span>`).join(' &nbsp; · &nbsp; ')}</td></tr>`).join('')}</tbody></table></div><div class="note">Periods and states are supplied by the financial engine; missing observations are not interpolated.</div>`
    : empty('Trends unavailable', 'Historical financial observations have not been evaluated.');

  const ownership = Object.entries(f?.ownership_trends || {});
  const ownershipView = ownership.some(([, rows]) => rows?.length)
    ? `<div class="table-wrap"><table><thead><tr><th>Ownership category</th><th>Observed periods and states</th></tr></thead><tbody>${ownership.map(([name, rows]) => `<tr><td>${escapeHtml(name.replaceAll('_', ' '))}</td><td>${rows?.length ? rows.map((x) => `<span class="mono">${escapeHtml(x.period_end || '—')}: ${x.state === 'VALID' && x.value != null ? number(x.value) + '%' : '—'} (${escapeHtml(x.state || 'UNAVAILABLE')})</span>`).join(' &nbsp; · &nbsp; ') : 'Unavailable'}</td></tr>`).join('')}</tbody></table></div><div class="note">Only observed, point-in-time ownership periods are shown; missing periods are not interpolated.</div>`
    : empty('Ownership trends unavailable', 'Comparable ownership observations have not been evaluated.');

  const fundHist = rowData(fundamentalDetail?.fundamental_history);
  const fundHistView = fundHist.length
    ? `<div class="table-wrap"><table><thead><tr><th>Action</th><th>Transition</th><th>Period / Scope</th><th>As of</th><th>Cause</th></tr></thead><tbody>${fundHist.map((r) => {
      const transition = (r.previous_verdict || r.new_verdict) ? `${r.previous_verdict || 'NONE'} → ${r.new_verdict || '—'}` : (r.value != null ? number(r.value) : '—');
      const scope = r.field || r.metric || r.new_latest_period || r.period_end || r.object_type || '—';
      const causeText = r.reason || r.summary || r.cause?.type || (r.revision != null ? `rev ${r.revision}` : '—');
      return `<tr><td>${tag(r.action || r.event_type || 'REVISION')}</td><td class="mono">${text(transition)}</td><td class="mono">${text(scope)}</td><td class="mono">${timestamp(r.available_at || r.recorded_at || r.as_of)}</td><td>${text(causeText)}</td></tr>`;
    }).join('')}</tbody></table></div>`
    : empty('No fundamental revisions', 'No fundamental observation revisions or restatements have been recorded for this instrument.');

  const criteria = f?.screen?.criteria || [];
  const explanation = criteria.length ? `<div class="table-wrap"><table><thead><tr><th>Criterion</th><th>State</th><th>Result</th><th>Reason</th></tr></thead><tbody>${criteria.map((c) => `<tr><td>${text(c.metric)}</td><td>${tag(c.state || 'UNAVAILABLE')}</td><td>${c.passed == null ? '—' : c.passed ? 'PASS' : 'FAIL'}</td><td>${text(c.reason)}</td></tr>`).join('')}</tbody></table></div>` : empty('Screening explanation unavailable', 'No criteria have been evaluated for this instrument.');
  const oppRows = rowData(opportunities);
  const oppView = opportunities == null ? empty('Opportunities unavailable', 'The opportunity service did not respond.', true) : oppRows.length ? `<div class="panel-body company-opportunities">${oppRows.map((r) => `<details><summary>${text(r.timeframe)} · ${text(r.strategy_profile || 'Default')} · ${tag(r.result || 'UNAVAILABLE')} ${tag(r.lifecycle || 'UNAVAILABLE')} · ${timestamp(r.decision_at)}</summary>${opportunityConditions(r)}${r.limitations?.length ? `<div class="note">${r.limitations.map(escapeHtml).join(' · ')}</div>` : ''}</details>`).join('')}</div>` : empty('No combined opportunities', 'No combined opportunities are available for this instrument.');

  const beta = metricMap.beta;
  const risk = `<div class="detail-grid panel-body">${detailCard('Stock beta', financialValue(beta, false))}${detailCard('Benchmark', beta?.benchmark || 'Unavailable')}${detailCard('Lookback', beta?.lookback_days == null ? 'Unavailable' : `${beta.lookback_days} days`)}${detailCard('Aligned returns', beta?.observations ?? 'Unavailable')}${detailCard('Adjustment basis', beta?.adjustment_basis || 'Unavailable')}${detailCard('Status', beta?.state || 'UNAVAILABLE')}</div><div class="note">${text(beta?.methodology || 'Daily simple returns aligned to the benchmark calendar.')}${beta?.reason ? ' · ' + text(beta.reason) : ''}</div>`;

  return `${panel('Company intelligence', 'Lookup and watchlist assignment', lookupBar + watchlistControl)}
    <div class="section-stack">${meta}</div>
    <div class="section-stack">${panel('Technical detail', 'Latest persisted states and moving averages by timeframe', techDetail)}</div>
    <div class="section-stack">${panel('Financial intelligence', 'All fundamental metrics with unit, period and validity state', financial)}</div>
    <div class="section-stack">${panel('Three-year financial history', 'Revenue, net profit and year-end financial debt', financialHistoryView(f?.financial_history?.annual))}</div>
    <div class="section-stack">${panel('Three-quarter financial history', 'Standalone quarterly flows and quarter-end financial debt', financialHistoryView(f?.financial_history?.quarterly))}</div>
    <div class="section-stack">${panel('Market risk', 'Historical stock and benchmark returns', risk)}</div>
    <div class="section-stack">${panel('Financial trends', 'Five-year fiscal observations where available', trendView)}</div>
    <div class="section-stack">${panel('Ownership trends', 'Available shareholding observations', ownershipView)}</div>
    <div class="section-stack">${panel('Screening explanation', 'Criteria and missing evidence', explanation)}</div>
    <div class="section-stack">${panel('Combined opportunities', 'Current evaluation for this instrument', oppView)}</div>
    <div class="section-stack">${historyTable(history, false)}</div>
    <div class="section-stack">${panel('Fundamental revision history', 'Recorded financial revisions and restatements', fundHistView)}</div>`;
}

function keyValueRows(entries) {
  return `<div class="summary-rows">${entries.map(([k, v]) => `<div class="summary-row"><span>${escapeHtml(k)}</span><b>${escapeHtml(v)}</b></div>`).join('')}</div>`;
}

function healthView(system, providers, coverage, quality) {
  const counts = system?.counts || {};
  const records = providers?.providers || [];
  const uCov = coverage?.universe || {};
  const tCov = coverage?.technical || {};
  const fCov = coverage?.fundamental || {};
  const verdicts = fCov.verdict_counts || {};
  const missingCounts = coverage?.missing_counts || {};
  const sectors = coverage?.sectors || {};
  const feedHealth = quality?.feed_health;
  const feedGaps = Array.isArray(quality?.feed_gaps) ? quality.feed_gaps : [];
  const issues = Array.isArray(quality?.issues) ? quality.issues : [];
  const projStatus = quality?.projection_status || {};

  const providerBody = records.length
    ? `<div class="panel-body">${records.map((p) => {
      const extras = [
        p.verified_live !== undefined ? `verified_live: ${p.verified_live}` : '',
        p.active_gaps !== undefined ? `gaps: ${p.active_gaps}` : '',
        p.last_error ? `error: ${p.last_error}` : '',
      ].filter(Boolean).join(' · ');
      return `<div class="health-row"><div><span>${text(p.id)}</span>${extras ? `<div class="muted" style="font-size:12px">${escapeHtml(extras)}</div>` : ''}</div>${tag(p.status || p.authentication || 'UNVERIFIED')}</div>`;
    }).join('')}</div>`
    : empty('Provider status unavailable', 'The backend has not returned provider status.');

  const coverageRows = [
    ['Coverage status', coverage?.status || 'UNVERIFIED'],
    ['Universe instruments', number(uCov.instrument_count ?? counts.instruments, 0)],
    ['Mapped instruments', number(uCov.mapped_instruments ?? counts.mappings, 0)],
    ['Unmapped instruments', number(uCov.unmapped_instruments, 0)],
    ['Mapping coverage ratio', uCov.mapping_coverage_ratio != null ? percent(uCov.mapping_coverage_ratio) : '—'],
    ['Candles stored', number(tCov.candle_count ?? counts.candles, 0)],
    ['Technical states (valid / stale)', `${number(tCov.technical_state_count, 0)} (${number(tCov.valid_technical_states, 0)} / ${number(tCov.stale_or_invalid_technical_states, 0)})`],
    ['Technical feed gaps', number(tCov.feed_gap_count, 0)],
    ['Fundamental snapshots', number(fCov.instruments_with_snapshots, 0)],
    ['Fundamental verdicts (P/F/I/U)', `${number(verdicts.PASS, 0)} / ${number(verdicts.FAIL, 0)} / ${number(verdicts.INSUFFICIENT, 0)} / ${number(verdicts.UNSUPPORTED, 0)}`],
    ['Missing availability obs', number(fCov.missing_availability_observations, 0)],
    ['Timeframes', Array.isArray(tCov.timeframes) ? tCov.timeframes.join(', ') : (tCov.timeframes ? Object.keys(tCov.timeframes).join(', ') : '—')],
  ];
  const sectorEntries = Array.isArray(sectors)
    ? sectors.map((s) => [s.sector || s.name, s.count ?? s.instrument_count ?? 0])
    : Object.entries(sectors).map(([k, v]) => [k, (typeof v === 'object' && v !== null) ? (v.instrument_count ?? v.count ?? 0) : v]);
  const missingEntries = Object.entries(missingCounts);

  const feedHealthRows = typeof feedHealth === 'object' && feedHealth !== null
    ? Object.entries(feedHealth).map(([k, v]) => `<div class="health-row"><span>${escapeHtml(k.replaceAll('_', ' '))}</span><span class="mono">${typeof v === 'boolean' ? tag(String(v).toUpperCase()) : text(Array.isArray(v) ? (v.length ? v.join(', ') : 'None') : v)}</span></div>`).join('')
    : `<div class="health-row"><span>Feed health</span>${tag(feedHealth || system?.feed_recovery?.status || 'UNAVAILABLE')}</div>`;

  const gapsTable = feedGaps.length
    ? `<div class="table-wrap"><table><thead><tr><th>Instrument</th><th>Timeframe</th><th>Status / Reason</th><th>Window start</th></tr></thead><tbody>${feedGaps.map((g) => typeof g === 'string' ? `<tr><td colspan="4">${escapeHtml(g)}</td></tr>` : `<tr><td class="symbol">${text(g.instrument_id)}</td><td class="mono">${text(g.timeframe)}</td><td>${tag(g.status || g.reason || 'RECOVERY_REQUIRED')}</td><td class="mono">${timestamp(g.detected_at || g.gap_start || g.start)}</td></tr>`).join('')}</tbody></table></div>`
    : '<div class="note">No active feed gaps recorded.</div>';

  const issuesTable = issues.length
    ? `<div class="table-wrap"><table><thead><tr><th>Subject</th><th>Type / Code</th><th>Reason / Details</th></tr></thead><tbody>${issues.map((i) => typeof i === 'string' ? `<tr><td colspan="3">${escapeHtml(i)}</td></tr>` : `<tr><td class="symbol">${text(i.instrument_id || i.metric || i.provider || i.id)}</td><td>${tag(i.code || i.severity || i.type || 'ISSUE')}</td><td>${text(i.reason || i.message || i.code)}</td></tr>`).join('')}</tbody></table></div>`
    : '<div class="note">No data quality issues reported.</div>';

  return `<div class="summary-grid">
      ${stat('Operating mode', currentMode(system), 'Source state')}
      ${stat('Instruments', number(uCov.instrument_count ?? counts.instruments, 0), 'Local registry')}
      ${stat('Mapping coverage', uCov.mapping_coverage_ratio != null ? percent(uCov.mapping_coverage_ratio) : number(counts.mappings, 0), 'Provider identifiers')}
      ${stat('Candles', number(tCov.candle_count ?? counts.candles, 0), 'Stored records')}
    </div>
    <div class="section-grid">
      ${panel('Provider connections', 'Authentication and feed state', providerBody + '<div class="note">No credentials or account details are displayed.</div>')}
      ${panel('Data quality & feed health', 'Heartbeat, projection status and live feed recovery', `<div class="panel-body">
        <div class="health-row"><span>Quality assessment</span>${tag(quality?.status || 'UNVERIFIED')}</div>
        <div class="health-row"><span>Projection status</span>${tag(typeof projStatus === 'string' ? projStatus : projStatus.technical_projection_status || 'CURRENT')}</div>
        <div class="health-row"><span>Feed recovery</span>${tag(system?.feed_recovery?.status || 'UNAVAILABLE')}</div>
        <div class="health-row"><span>Affected contexts</span><span class="mono">${number(system?.feed_recovery?.affected_contexts, 0)}</span></div>
        <div class="health-row"><span>Last update</span><span class="mono">${timestamp(system?.last_update)}</span></div>
        ${feedHealthRows}
      </div>`)}
    </div>
    <div class="section-stack">${panel('Data & universe coverage', 'Audited coverage across universe, technical and fundamental layers', keyValueRows(coverageRows) + (sectorEntries.length ? `<div class="panel-body"><h3>Sector breakdown</h3><div class="chip-list">${sectorEntries.map(([k, v]) => `<span class="tag">${escapeHtml(k)}: ${number(v, 0)}</span>`).join('')}</div></div>` : '') + (missingEntries.length ? `<div class="panel-body"><h3>Missing counts</h3><div class="chip-list">${missingEntries.map(([k, v]) => `<span class="tag warn">${escapeHtml(k)}: ${number(v, 0)}</span>`).join('')}</div></div>` : '') + (coverage?.limitations?.length ? `<div class="note">${coverage.limitations.map(escapeHtml).join(' · ')}</div>` : ''))}</div>
    <div class="section-grid">
      ${panel('Feed gap contexts', 'Recorded missing intervals affecting freshness', gapsTable)}
      ${panel('Feed & quality issues', 'Recorded data quality warnings and anomalies', issuesTable)}
    </div>`;
}

function unavailablePage(title, description, hint) {
  return panel(title, description, `<div class="panel-body"><div class="callout warn">${escapeHtml(hint)}</div></div>` + empty('Not available in this workspace', 'This section needs its corresponding backend service and data before it can show results.'));
}

function watchlistView(data) {
  const lists = rowData(data);
  state.watchlistNames = lists.map((x) => x.name);
  if (lists.length && !lists.some((x) => x.name === state.watchlist)) state.watchlist = lists[0].name;
  const list = lists.find((x) => x.name === state.watchlist) || { name: state.watchlist, instruments: [] };
  const instruments = Array.isArray(list.instruments) ? list.instruments : [];
  return panel(
    'Watchlists',
    'Saved locally for this workspace',
    `<div class="panel-body"><div class="callout">Enter instrument identifiers separated by commas. Saving replaces the selected list.</div>
      <div class="toolbar" style="padding-left:0;border:0">
        <label class="field">Watchlist<select id="watchlist-select">${(lists.length ? lists : [list]).map((x) => `<option value="${escapeHtml(x.name)}" ${x.name === state.watchlist ? 'selected' : ''}>${escapeHtml(x.name)}</option>`).join('')}</select></label>
        <button class="button" data-action="select-watchlist">Open list</button>
        <button class="button" data-action="open-watchlist-opportunities">Inspect watchlist opportunities</button>
        <label class="field">New name<input id="watchlist-name" maxlength="80"></label>
        <button class="button" data-action="create-watchlist">Create</button>
        <button class="button" data-action="rename-watchlist">Rename</button>
        <button class="button" data-action="delete-watchlist">Delete</button>
      </div>
      <div class="toolbar" style="padding-left:0;border:0">
        <label class="field search-field">Instrument identifiers<input id="watchlist-instruments" value="${escapeHtml(instruments.join(', '))}" placeholder="e.g. SYN-DEMO"></label>
        <button class="button primary" data-action="save-watchlist">Save watchlist</button>
        <span id="watchlist-message" class="message" role="status"></span>
      </div></div>` +
      (instruments.length
        ? `<div class="table-wrap"><table><thead><tr><th>Instrument</th><th>Details</th></tr></thead><tbody>${instruments.map((id) => `<tr><td class="symbol">${text(id)}</td><td><a class="panel-link" href="#company/${encodeURIComponent(id)}">Inspect company</a></td></tr>`).join('')}</tbody></table></div>`
        : empty('Watchlist is empty', 'Add one or more instrument identifiers above to save them.')) +
      '<div class="note">Identifiers are saved locally; inclusion does not imply an investment recommendation.</div>'
  );
}

function metricCriterionRow(id, criterion) {
  const prefix = `criterion-${id}-`;
  const metricGroups = { ...SCREENER_GROUPS, Coverage: [['coverage', 'Ranking coverage']] };
  const groupOptions = metricGroupOptions(metricGroups, criterion.metric);
  return `<div class="settings-grid criterion-row" id="criterion-row-${id}">
    <label class="field">Metric<select id="${prefix}metric">${groupOptions}</select></label>
    <label class="field">Operator<select id="${prefix}operator">${selectOptions(POLICY_OPERATORS, criterion.operator)}</select></label>
    <label class="field">Threshold<input id="${prefix}threshold" type="number" step="any" value="${escapeHtml(criterion.threshold ?? '')}"></label>
    <label class="field">Upper bound<input id="${prefix}maximum" type="number" step="any" value="${escapeHtml(criterion.maximum ?? '')}"></label>
    <button class="button" data-action="remove-criterion" data-id="${id}">Remove criterion</button>
  </div>`;
}

function settingsView(data, historyData) {
  const c = data?.config || data?.configuration || data;
  if (!c?.screening || !c?.freshness) return unavailablePage('Strategy settings', 'Screening configuration', 'The settings service returned an unsupported configuration shape.');
  state.settings = JSON.parse(JSON.stringify(c));
  const beta = c.beta || BETA_DEFAULTS;
  const criteria = c.screening.metric_criteria || [];
  state.criterionRows = criteria.map((_, id) => id);
  state.nextCriterionId = criteria.length;
  const fields = [
    ['roe_percent_gt', 'ROE threshold (%)', c.screening.roe_percent_gt, false],
    ['roce_percent_gt', 'ROCE threshold (%)', c.screening.roce_percent_gt, false],
    ['revenue_cagr_percent_gt', 'Revenue CAGR threshold (%)', c.screening.revenue_cagr_percent_gt, false],
    ['debt_equity_lt', 'Maximum debt / equity', c.screening.debt_equity_lt, false],
    ['interest_coverage_gt', 'Minimum interest coverage', c.screening.interest_coverage_gt, false],
    ['pe_max', 'Maximum P/E (screening)', c.screening.pe_max ?? '', true],
    ['peg_max', 'Maximum PEG (screening)', c.screening.peg_max ?? '', true],
    ['promoter_min_percent', 'Minimum promoter % (screening)', c.screening.promoter_min_percent ?? '', true],
    ['institutional_min_percent', 'Minimum institutional % (screening)', c.screening.institutional_min_percent ?? '', true],
    ['weighted_score_min', 'Weighted minimum score (0–100)', c.screening.weighted_score_min ?? '', true],
    ['rvol_threshold', 'Relative volume threshold', c.rvol_threshold, false],
    ['rvol_lookback', 'Relative volume lookback', c.rvol_lookback, false],
    ['market_seconds', 'Market freshness (seconds)', c.freshness.market_seconds, false],
    ['fundamentals_days', 'Fundamental freshness (days)', c.freshness.fundamentals_days, false],
    ['opportunity_expiry_seconds', 'Opportunity expiry (seconds)', c.opportunity_expiry_seconds ?? '', true],
    ['minimum_coverage', 'Ranking minimum coverage (0–1)', c.ranking?.minimum_coverage ?? '', true],
  ];
  const policies = c.fundamental_policies || {};
  const projection = data?.projection_status?.technical_projection_status;
  const opportunitySync = data?.projection_status?.opportunity_sync_status;
  const recomputeError = data?.projection_status?.recomputation_error;
  const feedbackBanner = state.recomputeFeedback
    ? `<div class="callout ${state.recomputeOk ? 'good' : 'error'}" style="margin-bottom:12px">${escapeHtml(state.recomputeFeedback)}</div>`
    : '';
  const projectionNotice = `<div id="projection-notice-slot">${projection === 'RECOMPUTATION_REQUIRED' || opportunitySync === 'RECOMPUTATION_REQUIRED'
    ? `<div class="callout warn" style="margin-bottom:12px">${projection === 'RECOMPUTATION_REQUIRED' ? 'Technical projections are stale until rebuilt using the applicable session calendar.' : 'Opportunity reevaluation failed; persisted results remain stale until rebuilt.'}${recomputeError ? ' ' + escapeHtml(recomputeError) : ''}<div class="callout-actions"><button class="button primary" data-action="recompute-settings">Rebuild technical projections</button><span id="recompute-message" class="message" role="status"></span></div></div>`
    : ''}</div>`;
  const profiles = c.strategies || [];
  const chosen = profiles.find((p) => p.name === state.profileEdit) || {};
  const profileEditor = `<div class="note">Strategy profiles are provisional. Confirmation uses a valid, fresh completed observation on the selected timeframe.</div><div class="settings-grid">
    <label class="field">Saved profile<select id="profile-edit-select"><option value="">New profile</option>${profiles.map((p) => `<option value="${escapeHtml(p.name)}" ${p.name === state.profileEdit ? 'selected' : ''}>${escapeHtml(p.name)}</option>`).join('')}</select></label><button class="button" data-action="load-profile">Load profile</button>
    <label class="field">Profile name<input id="profile-name" value="${escapeHtml(chosen.name || '')}" maxlength="80"></label>
    <label class="field">Mode<select id="profile-mode">${selectOptions(['technical', 'fundamental', 'combined'], chosen.mode || 'technical')}</select></label>
    <label class="field">Entry timeframe<select id="profile-entry">${selectOptions(['5m', '15m', '60m', '1d'], chosen.entry_timeframe || '5m')}</select></label>
    <label class="field">Confirmation timeframe<select id="profile-confirm">${selectOptions(['5m', '15m', '60m', '1d'], chosen.confirmation_timeframe || '', 'None')}</select></label>
    <label class="field">Broader timeframe<select id="profile-broader">${selectOptions(['5m', '15m', '60m', '1d'], chosen.broader_timeframe || '', 'None')}</select></label>
    <label class="field">Crossover pair<select id="profile-crossover-pair">${selectOptions(['5/20', '50/200', 'either'], chosen.crossover_pair || '5/20')}</select></label>
    <label class="field">Crossover direction<select id="profile-crossover-direction">${selectOptions(['BULLISH', 'BEARISH'], chosen.crossover_direction || 'BULLISH')}</select></label>
    <label class="field">Freshness seconds (blank uses global)<input id="profile-freshness" type="number" min="1" value="${escapeHtml(chosen.freshness_seconds ?? '')}"></label>
    <label class="field">Expiry seconds (blank uses global)<input id="profile-expiry" type="number" min="1" value="${escapeHtml(chosen.expiry_seconds ?? '')}"></label>
    ${[['enabled', 'Enabled', true], ['require_crossover', 'Require crossover', true], ['require_long_trend', 'Require long trend', true], ['require_volume', 'Require volume confirmation', true], ['fundamental_required', 'Require fundamentals', false]].map(([k, label, def]) => `<label class="checkbox-field"><input id="profile-${k}" type="checkbox" ${(chosen[k] ?? def) ? 'checked' : ''}> ${escapeHtml(label)}</label>`).join('')}
    </div><div class="setting-actions"><button class="button" data-action="save-profile">Save profile</button><button class="button" data-action="delete-profile">Delete profile</button><span class="message" id="profile-message" role="status"></span></div>`;

  const policyControls = `<div class="note">Optional client policies: leave blank until agreed. Strict eligibility remains insufficient while required policies are unset.</div><div class="settings-grid">
    <label class="field">Revenue consistency<select id="policy-revenue_consistency"><option value="">Unset</option><option value="strictly_increasing" ${policies.revenue_consistency === 'strictly_increasing' ? 'selected' : ''}>Strictly increasing</option></select></label>
    <label class="field">Earnings consistency<select id="policy-earnings_consistency"><option value="">Unset</option><option value="positive" ${policies.earnings_consistency === 'positive' ? 'selected' : ''}>Positive</option><option value="strictly_increasing" ${policies.earnings_consistency === 'strictly_increasing' ? 'selected' : ''}>Strictly increasing</option></select></label>
    ${POLICY_NUMBER_FIELDS.map(([id, label]) => `<label class="field">${escapeHtml(label)}<input id="policy-${id}" type="number" step="any" value="${escapeHtml(policies[id] ?? '')}" placeholder="Unset"></label>`).join('')}
  </div>`;

  const metricControls = `<div class="settings-section"><h3>Metric eligibility criteria</h3>
    <p>Enter a threshold for numeric comparisons, including minimum coverage. Enter an upper bound only for Between. Annual and quarterly trend comparisons use comparable periods.</p>
    <div id="metric-criteria">${criteria.map((criterion, id) => metricCriterionRow(id, criterion)).join('')}</div>
    <button class="button" data-action="add-criterion">Add criterion</button>
  </div><div class="settings-section"><h3>Market capitalisation categories</h3>
    <p>Set both cutoffs to enable categories. Small and mid caps include their upper bounds.</p><div class="settings-grid">
    <label class="field">Small-cap upper bound (INR crore)<input id="setting-small_max_crore" type="number" step="any" value="${escapeHtml(c.market_cap?.small_max_crore ?? '')}" placeholder="Unset"></label>
    <label class="field">Mid-cap upper bound (INR crore)<input id="setting-mid_max_crore" type="number" step="any" value="${escapeHtml(c.market_cap?.mid_max_crore ?? '')}" placeholder="Unset"></label>
  </div></div><div class="settings-section"><h3>Stock beta</h3><div class="settings-grid">
    <label class="field">Benchmark identifier<input id="setting-beta_benchmark" maxlength="120" value="${escapeHtml(beta.benchmark)}"></label>
    <label class="field">Lookback (calendar days)<input id="setting-beta_lookback_days" type="number" step="1" min="30" max="1827" value="${escapeHtml(beta.lookback_days)}"></label>
    <label class="field">Minimum aligned returns<input id="setting-beta_min_observations" type="number" step="1" min="2" max="1305" value="${escapeHtml(beta.min_observations)}"></label>
  </div></div>`;

  const histRows = rowData(historyData);
  const historyPanel = panel(
    'Configuration history',
    'Recorded strategy and policy updates',
    histRows.length
      ? `<div class="table-wrap"><table><thead><tr><th>Changed at</th><th>Current fingerprint</th><th>Previous fingerprint</th><th>Recomputation required</th></tr></thead><tbody>${histRows.map((r) => `<tr><td class="mono">${timestamp(r.changed_at)}</td><td class="mono">${text(String(r.current || '').slice(0, 16))}</td><td class="mono muted">${text(String(r.previous || '').slice(0, 16))}</td><td>${tag(r.technical_recomputation_required ? 'REQUIRED' : 'NO', r.technical_recomputation_required ? 'warn' : 'good')}</td></tr>`).join('')}</tbody></table></div>`
      : empty('No configuration history', 'Saved changes to thresholds, policies, or strategy profiles will appear here.')
  );

  return panel(
    'Screening configuration',
    'Provisional settings, subject to client approval',
    `<div class="panel-body">${feedbackBanner}${projectionNotice}<div class="callout warn">These thresholds are provisional assumptions, not predictions of returns. A fixed-weight score is displayed only when all required policies and minimum coverage are configured.</div>
      <div class="settings-grid" style="margin-top:18px">${fields.map(([id, label, value, optionalField]) => `<label class="field">${escapeHtml(label)}<input id="setting-${id}" type="number" step="any" value="${escapeHtml(value)}" ${optionalField ? 'placeholder="Unset"' : ''}></label>`).join('')}<label class="field">Eligibility mode<select id="setting-mode"><option value="strict" ${c.screening.mode === 'strict' ? 'selected' : ''}>Strict screening</option><option value="weighted" ${c.screening.mode === 'weighted' ? 'selected' : ''}>Weighted screening</option></select></label></div>
      ${policyControls}
      ${metricControls}
      <div class="note">Enabled technical timeframes</div><div class="settings-grid">${['5m', '15m', '60m', '1d'].map((tf) => `<label class="checkbox-field"><input id="enabled-timeframe-${tf}" type="checkbox" ${(c.timeframes || []).includes(tf) ? 'checked' : ''}> ${tf}</label>`).join('')}</div>
      <div class="note">Hidden alert categories remain recorded and are restored when unhidden.</div><div class="settings-grid">${ALERT_TYPES.map((type) => `<label class="checkbox-field"><input id="alert-hide-${escapeHtml(type)}" type="checkbox" ${(c.hidden_alert_categories || []).includes(type) ? 'checked' : ''}> Hide ${escapeHtml(type.replaceAll('_', ' '))}</label>`).join('')}</div>
      <div class="setting-actions"><button class="button primary" data-action="save-settings">Save settings</button><button class="button" data-action="reset-settings">Restore proposed defaults</button><span class="message" id="settings-message" role="status"></span></div>
      ${profileEditor}
    </div><div class="note">Configuration version: ${text(data.fingerprint || data.version || c.schema_version)}. Policy values remain unset unless explicitly supplied.</div>`
  ) + `<div class="section-stack">${historyPanel}</div>`;
}

function replayView() {
  return panel(
    'Technical backtest',
    'Evaluate stored synthetic candles with explicit assumptions',
    `<div class="panel-body"><div class="callout warn">Synthetic fixture calendar only. Signals use completed bars and entry occurs at the next available bar open. This is not a trading order.</div>
      <div class="settings-grid" style="margin-top:14px">
        <label class="field">Instrument ID<input id="backtest-id" value="SYN-FIN-0000"></label>
        <label class="field">Timeframe<select id="backtest-timeframe"><option>1d</option><option>60m</option><option>15m</option><option>5m</option></select></label>
        <label class="field">Holding bars<input id="backtest-holding" type="number" value="5" min="1" max="1000"></label>
        <label class="field">Costs per side (bps)<input id="backtest-cost" type="number" value="10" min="0" max="1000"></label>
        <label class="field">Slippage per side (bps)<input id="backtest-slippage" type="number" value="5" min="0" max="1000"></label>
      </div>
      <div class="setting-actions"><button class="button primary" data-action="run-backtest">Run backtest</button></div>
      <div id="backtest-result" role="status" class="section-stack"></div></div>`
  );
}

function renderBacktestResult(d) {
  const skipped = Array.isArray(d.skipped_signals) ? d.skipped_signals : [];
  const trades = Array.isArray(d.trades) ? d.trades : [];
  const assumptions = d.assumptions && typeof d.assumptions === 'object' ? Object.entries(d.assumptions) : [];
  const pfLabel = (d.profit_factor == null ? '—' : number(d.profit_factor)) + (d.profit_factor_status ? ` (${d.profit_factor_status})` : '');
  const metricsHtml = `<div class="summary-rows">
    ${[
      ['Data mode', d.data_mode || 'HISTORICAL_REPLAY'],
      ['Signals', number(d.signal_count, 0)],
      ['Simulated trades', number(d.trade_count, 0)],
      ['Skipped signals', number(skipped.length, 0)],
      ['Win rate', percent(d.win_rate)],
      ['Profit factor', pfLabel],
      ['Gross compounded return', percent(d.gross_compounded_return)],
      ['Net compounded return', percent(d.net_compounded_return)],
      ['Maximum drawdown', percent(d.max_drawdown)],
    ].map(([label, v]) => `<div class="summary-row"><span>${escapeHtml(label)}</span><b>${escapeHtml(v)}</b></div>`).join('')}
  </div>`;
  const tradesHtml = trades.length
    ? `<div class="section-stack">${panel('Simulated trade log', 'Entry at next bar open strictly after signal availability', `<div class="table-wrap"><table><thead><tr><th>Signal ID</th><th>Signal available</th><th>Entry time</th><th>Exit time</th><th>Entry price</th><th>Exit price</th><th>Bars</th><th>Gross return</th><th>Net return</th></tr></thead><tbody>${trades.map((t) => `<tr><td class="mono">${escapeHtml(String(t.signal_id || '').slice(0, 14))}</td><td class="mono">${timestamp(t.signal_available_at)}</td><td class="mono">${timestamp(t.entry_time)}</td><td class="mono">${timestamp(t.exit_time)}</td><td class="mono">${number(t.entry_price)}</td><td class="mono">${number(t.exit_price)}</td><td class="mono">${number(t.holding_bars, 0)}</td><td class="mono ${Number(t.gross_return) >= 0 ? 'positive' : 'negative'}">${percent(t.gross_return)}</td><td class="mono ${Number(t.net_return) >= 0 ? 'positive' : 'negative'}">${percent(t.net_return)}</td></tr>`).join('')}</tbody></table></div>`)}</div>`
    : `<div class="section-stack">${panel('Simulated trade log', 'No completed trades executed', empty('No simulated trades', 'No eligible signals had sufficient future bars in this context.'))}</div>`;
  const skippedHtml = skipped.length
    ? `<div class="section-stack">${panel('Skipped signals', 'Signals excluded from simulated execution', `<div class="table-wrap"><table><thead><tr><th>Signal ID</th><th>Reason</th></tr></thead><tbody>${skipped.map((s) => `<tr><td class="mono">${escapeHtml(String(s.signal_id || ''))}</td><td>${text(s.reason)}</td></tr>`).join('')}</tbody></table></div>`)}</div>`
    : '';
  const assumptionsHtml = assumptions.length
    ? `<div class="section-stack">${panel('Backtest assumptions', 'Explicit execution and calculation rules', keyValueRows(assumptions.map(([k, v]) => [k.replaceAll('_', ' '), String(v)])))}</div>`
    : '';
  const limitationsHtml = d.limitations?.length ? `<div class="note">${d.limitations.map(escapeHtml).join(' · ')}</div>` : '';
  return metricsHtml + tradesHtml + skippedHtml + assumptionsHtml + limitationsHtml;
}

async function render() {
  const request = ++state.requests;
  updateHeader();
  $('#view').innerHTML = '<div class="empty"><div class="spinner"></div>Loading workspace…</div>';
  const sys = await get('/api/v1/system/status');
  if (request !== state.requests) return;
  setMode(sys.data, !sys.ok);
  if (!sys.ok) {
    $('#view').innerHTML = panel('Connection unavailable', 'The local service did not respond', empty('Unable to load data', 'Start the local backend and retry. No data is being shown as live.', true));
    return;
  }
  const system = sys.data;
  const replayParams = state.replay && system.demonstration_strategy ? { as_of: system.demonstration_strategy.evaluation_at } : {};
  let html = '';

  if (state.page === 'overview') {
    const [providers, scanner, opportunities, coverage, fundamentals, combined, settings, unackAlerts, watchlists, quality, eligible, technicalMatches, combinedMatches, staleContexts] = await Promise.all([
      optional('/api/v1/providers'),
      optional('/api/v1/technical/scanner', { limit: 1 }),
      optional('/api/v1/technical/opportunities', { limit: 1 }),
      optional('/api/v1/data/coverage', replayParams),
      optional('/api/v1/fundamental/scanner', { limit: 1, ...replayParams }),
      optional('/api/v1/opportunities', { limit: 1, ...replayParams }),
      optional('/api/v1/settings'),
      optional('/api/v1/alerts', { acknowledged: 'false', limit: 1 }),
      optional('/api/v1/watchlists'),
      optional('/api/v1/data/quality'),
      optional('/api/v1/fundamental/scanner', { verdict: 'PASS', limit: 1, ...replayParams }),
      optional('/api/v1/opportunities', { mode: 'technical', result: 'MATCH', limit: 1, ...replayParams }),
      optional('/api/v1/opportunities', { mode: 'combined', result: 'MATCH', limit: 1, ...replayParams }),
      optional('/api/v1/technical/scanner', { freshness: 'STALE', limit: 1 }),
    ]);
    html = overview(system, providers, scanner, opportunities, coverage, fundamentals, combined, settings, unackAlerts, watchlists, quality, eligible, technicalMatches, combinedMatches, staleContexts);
  } else if (state.page === 'technical') {
    const response = await get('/api/v1/technical/scanner', {
      search: state.search,
      timeframe: state.timeframe,
      short_trend: state.trend,
      long_trend: state.longTrend,
      direction: state.direction,
      volume_confirmation: state.volumeConfirmation,
      freshness: state.freshness,
      order_by: state.orderBy || 'instrument_id',
      descending: state.descending ? 'true' : 'false',
      limit: state.pageSize,
      offset: state.offset,
    });
    html = response.ok ? technicalTable(response.data) : panel('Technical states', 'Local technical data', empty('Technical data unavailable', 'The scanner service could not return data.', true));
  } else if (state.page === 'opportunities') {
    const [settings, watchlists] = await Promise.all([optional('/api/v1/settings'), optional('/api/v1/watchlists')]);
    const profiles = (settings?.config?.strategies || []).filter((p) => p.enabled);
    if (state.profile && !profiles.some((p) => p.name === state.profile)) state.profile = '';
    const watchlistNames = rowData(watchlists).map((w) => w.name);
    const response = await get('/api/v1/opportunities', {
      mode: state.oppMode,
      profile: state.profile,
      timeframe: state.profile ? '' : state.timeframe,
      result: state.oppResult,
      lifecycle: state.oppLifecycle,
      watchlist: state.oppWatchlist,
      search: state.search,
      sector: state.sector,
      fundamental_verdict: state.verdict,
      volume_confirmation: state.volumeConfirmation,
      min_rvol: state.minRvol,
      direction: state.direction,
      trend: state.trend,
      freshness: state.freshness,
      order_by: state.orderBy || '',
      descending: state.orderBy ? (state.descending ? 'true' : 'false') : '',
      limit: state.pageSize,
      offset: state.offset,
      ...replayParams,
    });
    state.lastOpportunitiesView = response.ok ? { data: response.data, profiles, watchlistNames } : null;
    html = response.ok
      ? opportunitiesView(response.data, profiles, watchlistNames)
      : panel('Opportunity scanner', 'Fundamental and technical screening', empty('Combined screening unavailable', 'The combined opportunity service is unavailable.', true));
  } else if (state.page === 'history') {
    const response = await get('/api/v1/technical/history', {
      search: state.search,
      timeframe: state.timeframe,
      action: state.historyAction,
      object_type: state.historyObjectType,
      limit: state.pageSize,
      offset: state.offset,
    });
    html = response.ok ? historyTable(response.data, true) : unavailablePage('Signal history', 'Technical events and corrections', 'Signal history is not available from the current backend.');
  } else if (state.page === 'alerts') {
    const response = await get('/api/v1/alerts', {
      acknowledged: state.alertAck,
      alert_type: state.alertType,
      search: state.search,
      limit: state.pageSize,
      offset: state.offset,
    });
    html = response.ok ? alertsView(response.data) : unavailablePage('Alerts', 'In-app alerts', 'Alerts are unavailable from the local service.');
  } else if (state.page === 'company') {
    const id = decodeURIComponent(location.hash.split('/')[1] || '');
    const [instrument, scanner, history, fundamentalScanner, fundamentalDetail, watchlists, opportunities] = id
      ? await Promise.all([
          optional('/api/v1/instruments/' + encodeURIComponent(id)),
          optional('/api/v1/technical/scanner', { instrument: id, limit: 20 }),
          optional('/api/v1/technical/history', { instrument: id, limit: 20 }),
          optional('/api/v1/fundamental/scanner', { instrument: id, limit: 500, ...replayParams }),
          optional('/api/v1/fundamental/instruments/' + encodeURIComponent(id), replayParams),
          optional('/api/v1/watchlists'),
          optional('/api/v1/opportunities', { instrument: id, mode: 'combined', limit: 20, ...replayParams }),
        ])
      : [null, null, null, null, null, null, null];
    html = companyView(id, instrument, scanner, history, fundamentalScanner, fundamentalDetail, watchlists, opportunities);
  } else if (state.page === 'health') {
    const [providers, coverage, quality] = await Promise.all([
      optional('/api/v1/providers'),
      optional('/api/v1/data/coverage', replayParams),
      optional('/api/v1/data/quality'),
    ]);
    html = healthView(system, providers, coverage, quality);
  } else if (state.page === 'fundamental') {
    const [catalog, response] = await Promise.all([optional('/api/v1/fundamental/metrics'), get('/api/v1/fundamental/scanner', {
      search: state.search,
      verdict: state.verdict,
      sector: state.sector,
      metric: state.metric,
      metric_min: state.metricMin,
      metric_max: state.metricMax,
      metric_state: state.metricState,
      market_cap_category: state.marketCapCategory,
      coverage_min: state.coverageMin,
      freshness: state.freshness,
      order_by: state.orderBy || '',
      descending: state.orderBy ? (state.descending ? 'true' : 'false') : '',
      limit: state.pageSize,
      offset: state.offset,
      ...replayParams,
    })]);
    html = response.ok
      ? fundamentalTable(response.data, catalog)
      : unavailablePage('Fundamental screening', 'Financial metrics and eligibility', 'Financial statement coverage and screening are not currently available. No missing figures are treated as zero.');
  } else if (state.page === 'watchlists') {
    const response = await get('/api/v1/watchlists');
    html = response.ok ? watchlistView(response.data) : unavailablePage('Watchlists', 'Saved instruments', 'Watchlist persistence is not available through this service.');
  } else if (state.page === 'replay') {
    html = replayView();
  } else {
    const [response, historyData] = await Promise.all([
      get('/api/v1/settings'),
      optional('/api/v1/settings/history', { limit: 25 }),
    ]);
    html = response.ok ? settingsView(response.data, historyData) : unavailablePage('Strategy settings', 'Screening configuration', 'Editable and persisted strategy settings are not available through this service.');
  }

  if (request === state.requests) $('#view').innerHTML = html;
}

function resetFilters() {
  state.filtersDirty = false;
  state.offset = 0;
  state.search = '';
  state.timeframe = '';
  state.trend = '';
  state.longTrend = '';
  state.direction = '';
  state.volumeConfirmation = '';
  state.minRvol = '';
  state.freshness = '';
  state.orderBy = '';
  state.descending = false;
  state.verdict = '';
  state.sector = '';
  state.metric = '';
  state.metricMin = '';
  state.metricMax = '';
  state.metricState = '';
  state.metricGroup = 'Profitability';
  state.marketCapCategory = '';
  state.coverageMin = '';
  state.oppMode = 'combined';
  state.oppResult = '';
  state.oppLifecycle = '';
  state.oppWatchlist = state.pendingOppWatchlist || '';
  state.pendingOppWatchlist = '';
  state.inspectedOpportunity = null;
  state.lastOpportunitiesView = null;
  state.historyAction = '';
  state.historyObjectType = '';
  state.alertType = '';
  state.alertAck = '';
}

function route() {
  const id = location.hash.slice(1).split('/')[0] || 'overview';
  state.page = pages.some((p) => p[0] === id) ? id : 'overview';
  state.recomputeFeedback = '';
  state.filtersDirty = false;
  resetFilters();
  $('.sidebar').classList.remove('open');
  render();
}

function readFiltersFromDom() {
  state.filtersDirty = false;
  state.search = $('#filter-search')?.value.trim() || '';
  state.timeframe = $('#filter-timeframe')?.value || '';
  state.trend = $('#filter-trend')?.value || '';
  state.longTrend = $('#filter-long-trend')?.value || '';
  state.direction = $('#filter-direction')?.value || '';
  state.volumeConfirmation = $('#filter-volume')?.value || '';
  state.minRvol = $('#filter-min-rvol')?.value || '';
  state.freshness = $('#filter-freshness')?.value || '';
  state.orderBy = $('#filter-order-by')?.value || '';
  state.descending = $('#filter-descending')?.value === 'true';
  state.verdict = $('#filter-verdict')?.value || '';
  state.sector = $('#filter-sector')?.value.trim() || '';
  state.metric = $('#filter-metric')?.value || '';
  state.metricMin = $('#filter-metric-min')?.value || '';
  state.metricMax = $('#filter-metric-max')?.value || '';
  state.metricState = $('#filter-metric-state')?.value || '';
  state.metricGroup = $('#filter-metric-group')?.value || 'Profitability';
  state.marketCapCategory = $('#filter-market-cap-category')?.value || '';
  state.coverageMin = $('#filter-coverage-min')?.value || '';
  state.oppMode = $('#filter-opp-mode')?.value || 'combined';
  state.oppResult = $('#filter-opp-result')?.value || '';
  state.oppLifecycle = $('#filter-opp-lifecycle')?.value || '';
  state.oppWatchlist = $('#filter-opp-watchlist')?.value || '';
  state.historyAction = $('#filter-history-action')?.value || '';
  state.historyObjectType = $('#filter-history-type')?.value || '';
  state.alertType = $('#filter-alert-type')?.value || '';
  state.alertAck = $('#filter-alert-ack')?.value || '';
}

function parseOptionalNumber(raw, { integer = false, min = null, max = null, exclusiveMin = null } = {}) {
  const trimmed = String(raw ?? '').trim();
  if (trimmed === '') return { ok: true, value: null };
  const num = Number(trimmed);
  if (!Number.isFinite(num)) return { ok: false, value: null };
  if (integer && !Number.isInteger(num)) return { ok: false, value: null };
  if (min !== null && num < min) return { ok: false, value: null };
  if (exclusiveMin !== null && num <= exclusiveMin) return { ok: false, value: null };
  if (max !== null && num > max) return { ok: false, value: null };
  return { ok: true, value: num };
}

document.addEventListener('click', async (event) => {
  const button = event.target.closest('[data-action]');
  if (!button) return;
  const action = button.dataset.action;

  if (action === 'refresh') render();
  if (action === 'apply-profile') {
    state.profile = $('#opportunity-profile').value;
    state.offset = 0;
    state.timeframe = '';
    state.inspectedOpportunity = null;
    render();
  }
  if (action === 'inspect-opportunity') {
    const idx = Number(button.dataset.index);
    const cached = state.lastOpportunitiesView;
    if (cached) {
      const records = rowData(cached.data);
      state.inspectedOpportunity = records[idx] || null;
      $('#view').innerHTML = opportunitiesView(cached.data, cached.profiles, cached.watchlistNames);
    }
  }
  if (action === 'close-explanation') {
    state.inspectedOpportunity = null;
    if (state.lastOpportunitiesView) {
      const cached = state.lastOpportunitiesView;
      $('#view').innerHTML = opportunitiesView(cached.data, cached.profiles, cached.watchlistNames);
    }
  }
  if (action === 'load-profile') {
    state.profileEdit = $('#profile-edit-select').value;
    render();
  }
  if (action === 'save-profile') {
    const config = JSON.parse(JSON.stringify(state.settings || {}));
    const name = $('#profile-name').value.trim();
    const message = $('#profile-message');
    const entry = $('#profile-entry').value;
    const confirmation = $('#profile-confirm').value || null;
    const broader = $('#profile-broader')?.value || null;
    const crossover_pair = $('#profile-crossover-pair')?.value || '5/20';
    const crossover_direction = $('#profile-crossover-direction')?.value || 'BULLISH';
    const mode = $('#profile-mode').value;
    const fresh = $('#profile-freshness').value.trim();
    const expiry = $('#profile-expiry').value.trim();
    const invalidTimeframe =
      confirmation === entry ||
      (broader && (broader === entry || broader === confirmation)) ||
      (mode === 'fundamental' && (confirmation || broader));
    const invalidDuration = [fresh, expiry].some((x) => x !== '' && (!Number.isInteger(Number(x)) || Number(x) < 1));
    if (!name || name.length > 80 || invalidTimeframe || invalidDuration) {
      message.textContent = 'Enter a name, distinct timeframes, and positive whole-number durations.';
      return;
    }
    const profile = {
      name,
      mode,
      entry_timeframe: entry,
      confirmation_timeframe: confirmation,
      broader_timeframe: broader,
      crossover_pair,
      crossover_direction,
      freshness_seconds: fresh ? Number(fresh) : null,
      expiry_seconds: expiry ? Number(expiry) : null,
    };
    for (const key of ['enabled', 'require_crossover', 'require_long_trend', 'require_volume', 'fundamental_required']) {
      profile[key] = $('#profile-' + key).checked;
    }
    const strategies = config.strategies || [];
    if (name !== state.profileEdit && strategies.some((p) => p.name === name)) {
      message.textContent = 'A profile with that name already exists.';
      return;
    }
    config.strategies = [...strategies.filter((p) => p.name !== state.profileEdit), profile];
    button.disabled = true;
    const response = await put('/api/v1/settings', config);
    button.disabled = false;
    if (response.ok) {
      state.profileEdit = name;
      render();
    } else {
      message.textContent = 'Could not save profile. Check values and retry.';
    }
  }
  if (action === 'delete-profile') {
    const message = $('#profile-message');
    if (!state.profileEdit) {
      message.textContent = 'Choose a saved profile to delete.';
      return;
    }
    const config = JSON.parse(JSON.stringify(state.settings || {}));
    config.strategies = (config.strategies || []).filter((p) => p.name !== state.profileEdit);
    button.disabled = true;
    const response = await put('/api/v1/settings', config);
    button.disabled = false;
    if (response.ok) {
      if (state.profile === state.profileEdit) state.profile = '';
      state.profileEdit = '';
      render();
    } else {
      message.textContent = 'Could not delete profile.';
    }
  }
  if (action === 'apply-filter') {
    if (state.page === 'fundamental') {
      const metric = $('#filter-metric')?.value;
      const min = $('#filter-metric-min')?.value;
      const max = $('#filter-metric-max')?.value;
      const metricState = $('#filter-metric-state')?.value;
      const message = $('#fundamental-filter-message');
      const coverage = parseOptionalNumber($('#filter-coverage-min')?.value, { min: 0, max: 1 });
      if (!coverage.ok) {
        message.textContent = 'Minimum coverage must be between 0 and 1.';
        return;
      }
      if ((!metric && (min || max || metricState)) || (min !== '' && max !== '' && Number(min) > Number(max))) {
        message.textContent = 'Select a metric and ensure the minimum does not exceed the maximum.';
        return;
      }
    }
    readFiltersFromDom();
    state.offset = 0;
    state.inspectedOpportunity = null;
    render();
  }
  if (action === 'clear-filter') {
    resetFilters();
    if (state.page === 'opportunities') state.profile = '';
    render();
  }
  if (action === 'previous') {
    state.offset = Math.max(0, state.offset - state.pageSize);
    state.inspectedOpportunity = null;
    render();
  }
  if (action === 'next') {
    state.offset += state.pageSize;
    state.inspectedOpportunity = null;
    render();
  }
  if (action === 'company-search') {
    const id = $('#company-search')?.value.trim();
    if (id) location.hash = '#company/' + encodeURIComponent(id);
  }
  if (action === 'add-to-watchlist') {
    const instrumentId = button.dataset.instrument;
    const targetName = $('#company-watchlist-select')?.value || state.watchlist || 'Default';
    const message = $('#company-watchlist-message');
    if (!instrumentId) return;
    button.disabled = true;
    const response = await post('/api/v1/watchlists/' + encodeURIComponent(targetName) + '/instruments', { instrument_id: instrumentId });
    button.disabled = false;
    if (response.ok) {
      state.watchlist = targetName;
      state.watchlistsCache = [...state.watchlistsCache.filter((w) => w.name !== targetName), response.data];
      message.textContent = `Added to ${targetName}.`;
    } else {
      message.textContent = 'Could not update watchlist.';
    }
  }
  if (action === 'scanner-add-watchlist') {
    const name = $('#scanner-watchlist')?.value;
    const message = $('#scanner-watchlist-message');
    if (!name) { message.textContent = 'Choose a watchlist first.'; return; }
    button.disabled = true;
    const response = await post('/api/v1/watchlists/' + encodeURIComponent(name) + '/instruments', { instrument_id: button.dataset.instrument });
    button.disabled = false;
    message.textContent = response.ok ? `Added to ${name}.` : 'Could not update watchlist.';
  }
  if (action === 'open-watchlist-opportunities') {
    state.pendingOppWatchlist = state.watchlist;
    location.hash = '#opportunities';
  }
  if (action === 'ack-alert') {
    button.disabled = true;
    const response = await post('/api/v1/alerts/' + encodeURIComponent(button.dataset.id) + '/acknowledge', {});
    button.disabled = false;
    if (response.ok) render();
    else button.textContent = 'Retry';
  }
  if (action === 'run-backtest') {
    const instrument_id = $('#backtest-id')?.value.trim();
    const holdingRaw = $('#backtest-holding')?.value.trim();
    const costRaw = $('#backtest-cost')?.value.trim();
    const slippageRaw = $('#backtest-slippage')?.value.trim();
    const holding_bars = Number(holdingRaw);
    const cost_bps = Number(costRaw);
    const slippage_bps = Number(slippageRaw);
    const target = $('#backtest-result');
    if (!instrument_id || !holdingRaw || !costRaw || !slippageRaw || !Number.isInteger(holding_bars) || holding_bars < 1 || !Number.isFinite(cost_bps) || cost_bps < 0 || !Number.isFinite(slippage_bps) || slippage_bps < 0) {
      target.textContent = 'Enter a valid instrument and nonnegative costs.';
      return;
    }
    button.disabled = true;
    target.innerHTML = '<div class="empty"><div class="spinner"></div>Running backtest…</div>';
    const response = await post('/api/v1/backtest/run', {
      instrument_id,
      timeframe: $('#backtest-timeframe').value,
      holding_bars,
      cost_bps,
      slippage_bps,
    });
    button.disabled = false;
    if (!response.ok) {
      target.innerHTML = `<div class="callout error">${escapeHtml(response.data?.detail || 'Backtest failed.')}</div>`;
      return;
    }
    target.innerHTML = renderBacktestResult(response.data);
  }
  if (action === 'save-watchlist') {
    const values = ($('#watchlist-instruments')?.value || '').split(',').map((x) => x.trim()).filter(Boolean);
    const message = $('#watchlist-message');
    if (values.length > 500) {
      message.textContent = 'Maximum 500 identifiers.';
      return;
    }
    button.disabled = true;
    const response = await put('/api/v1/watchlists/' + encodeURIComponent(state.watchlist), { instruments: [...new Set(values)] });
    button.disabled = false;
    if (response.ok) render();
    else message.textContent = 'Could not save watchlist. Check the backend and retry.';
  }
  if (action === 'select-watchlist') {
    state.watchlist = $('#watchlist-select').value;
    render();
  }
  if (action === 'create-watchlist') {
    const name = $('#watchlist-name').value.trim();
    const message = $('#watchlist-message');
    if (!name || state.watchlistNames.includes(name)) {
      message.textContent = 'Enter a new, unused watchlist name.';
      return;
    }
    const response = await put('/api/v1/watchlists/' + encodeURIComponent(name), { instruments: [] });
    if (response.ok) {
      state.watchlist = name;
      render();
    } else {
      message.textContent = 'Could not create watchlist.';
    }
  }
  if (action === 'rename-watchlist') {
    const name = $('#watchlist-name').value.trim();
    const message = $('#watchlist-message');
    if (!name) {
      message.textContent = 'Enter a new name.';
      return;
    }
    const response = await post('/api/v1/watchlists/' + encodeURIComponent(state.watchlist) + '/rename', { name });
    if (response.ok) {
      state.watchlist = name;
      render();
    } else {
      message.textContent = response.data?.detail || 'Could not rename watchlist.';
    }
  }
  if (action === 'delete-watchlist') {
    const message = $('#watchlist-message');
    try {
      const response = await fetch('/api/v1/watchlists/' + encodeURIComponent(state.watchlist), { method: 'DELETE' });
      if (response.ok) {
        state.watchlist = 'Default';
        render();
      } else {
        message.textContent = 'Could not delete watchlist.';
      }
    } catch {
      message.textContent = 'Could not delete watchlist.';
    }
  }
  if (action === 'add-criterion') {
    if (state.criterionRows.length >= 100) {
      $('#settings-message').textContent = 'A maximum of 100 metric criteria is supported.';
      return;
    }
    const id = state.nextCriterionId++;
    state.criterionRows.push(id);
    $('#metric-criteria').insertAdjacentHTML('beforeend', metricCriterionRow(id, { metric: 'roe', operator: 'descriptive' }));
    $(`#criterion-${id}-metric`)?.focus?.();
  }
  if (action === 'remove-criterion') {
    const id = Number(button.dataset.id);
    state.criterionRows = state.criterionRows.filter((row) => row !== id);
    $(`#criterion-row-${id}`)?.remove();
  }
  if (action === 'reset-settings') {
    ALERT_TYPES.forEach((type) => { const input = $('#alert-hide-' + type); if (input) input.checked = false; });
    ['5m', '15m', '60m', '1d'].forEach((tf) => { const input = $('#enabled-timeframe-' + tf); if (input) input.checked = true; });
    const values = {
      roe_percent_gt: 15,
      roce_percent_gt: 15,
      revenue_cagr_percent_gt: 10,
      debt_equity_lt: 1,
      interest_coverage_gt: 3,
      rvol_threshold: 1.5,
      rvol_lookback: 20,
      market_seconds: 120,
      fundamentals_days: 120,
      pe_max: '',
      peg_max: '',
      promoter_min_percent: '',
      institutional_min_percent: '',
      weighted_score_min: '',
      opportunity_expiry_seconds: '',
      minimum_coverage: '',
      small_max_crore: '',
      mid_max_crore: '',
      beta_benchmark: BETA_DEFAULTS.benchmark,
      beta_lookback_days: BETA_DEFAULTS.lookback_days,
      beta_min_observations: BETA_DEFAULTS.min_observations,
    };
    Object.entries(values).forEach(([k, v]) => {
      const input = $('#setting-' + k);
      if (input) input.value = v;
    });
    $('#policy-revenue_consistency').value = '';
    $('#policy-earnings_consistency').value = '';
    POLICY_NUMBER_FIELDS.forEach(([id]) => {
      const input = $('#policy-' + id);
      if (input) input.value = '';
    });
    $('#setting-mode').value = 'strict';
    $('#metric-criteria').innerHTML = '';
    state.criterionRows = [];
    $('#settings-message').textContent = 'Defaults loaded; save to apply.';
  }
  if (action === 'recompute-settings') {
    const msg = $('#recompute-message');
    button.disabled = true;
    const response = await post('/api/v1/settings/recompute', {});
    button.disabled = false;
    if (response.ok) {
      const count = response.data?.recomputed_contexts;
      const statusText = response.data?.technical_projection_status || 'CURRENT';
      state.recomputeOk = true;
      state.recomputeFeedback = `Technical projections rebuilt (${count != null ? count + ' contexts, ' : ''}status: ${statusText}).`;
      render();
    } else {
      state.recomputeOk = false;
      const errMsg = response.data?.detail || 'Could not rebuild technical projections.';
      if (msg) msg.textContent = errMsg;
    }
  }
  if (action === 'save-settings') {
    const config = JSON.parse(JSON.stringify(state.settings || {}));
    config.hidden_alert_categories = ALERT_TYPES.filter((type) => $('#alert-hide-' + type)?.checked);
    config.timeframes = ['5m', '15m', '60m', '1d'].filter((tf) => $('#enabled-timeframe-' + tf)?.checked);
    const fields = ['roe_percent_gt', 'roce_percent_gt', 'revenue_cagr_percent_gt', 'debt_equity_lt', 'interest_coverage_gt', 'rvol_threshold', 'rvol_lookback', 'market_seconds', 'fundamentals_days'];
    const rawValues = Object.fromEntries(fields.map((k) => [k, String($('#setting-' + k)?.value ?? '').trim()]));
    const values = Object.fromEntries(fields.map((k) => [k, Number(rawValues[k])]));
    const message = $('#settings-message');
    if (!config.timeframes.length) { message.textContent = 'Enable at least one timeframe.'; return; }
    if (
      fields.some((k) => rawValues[k] === '' || !Number.isFinite(values[k])) ||
      values.debt_equity_lt <= 0 ||
      values.interest_coverage_gt < 0 ||
      values.rvol_threshold <= 0 ||
      !Number.isInteger(values.rvol_lookback) ||
      values.rvol_lookback < 1 ||
      !Number.isInteger(values.market_seconds) ||
      values.market_seconds < 1 ||
      !Number.isInteger(values.fundamentals_days) ||
      values.fundamentals_days < 1
    ) {
      message.textContent = 'Enter valid positive thresholds and whole-number lookbacks.';
      return;
    }
    const expiryOpt = parseOptionalNumber($('#setting-opportunity_expiry_seconds')?.value, { integer: true, min: 1 });
    const minCovOpt = parseOptionalNumber($('#setting-minimum_coverage')?.value, { exclusiveMin: 0, max: 1 });
    const peOpt = parseOptionalNumber($('#setting-pe_max')?.value, { exclusiveMin: 0 });
    const pegOpt = parseOptionalNumber($('#setting-peg_max')?.value, { exclusiveMin: 0 });
    const promoOpt = parseOptionalNumber($('#setting-promoter_min_percent')?.value, { min: 0, max: 100 });
    const instOpt = parseOptionalNumber($('#setting-institutional_min_percent')?.value, { min: 0, max: 100 });
    const weightedOpt = parseOptionalNumber($('#setting-weighted_score_min')?.value, { min: 0, max: 100 });
    if ([expiryOpt, minCovOpt, peOpt, pegOpt, promoOpt, instOpt, weightedOpt].some((x) => !x.ok)) {
      message.textContent = 'Optional thresholds, expiry seconds, and coverage (0–1] must be valid numbers in range.';
      return;
    }

    const betaBenchmark = $('#setting-beta_benchmark').value.trim();
    const betaLookback = parseOptionalNumber($('#setting-beta_lookback_days').value, { integer: true, min: 30, max: 1827 });
    const betaSamples = parseOptionalNumber($('#setting-beta_min_observations').value, { integer: true, min: 2, max: 1305 });
    if (!/^[A-Za-z0-9][A-Za-z0-9 ._&|:-]{0,119}$/.test(betaBenchmark) || !betaLookback.ok || !betaSamples.ok ||
        betaLookback.value === null || betaSamples.value === null || betaSamples.value >= betaLookback.value) {
      message.textContent = 'Enter a valid benchmark identifier and a minimum return count smaller than the lookback.';
      return;
    }
    config.beta = { benchmark: betaBenchmark, lookback_days: betaLookback.value, min_observations: betaSamples.value };

    const smallCap = parseOptionalNumber($('#setting-small_max_crore').value, { exclusiveMin: 0 });
    const midCap = parseOptionalNumber($('#setting-mid_max_crore').value, { exclusiveMin: 0 });
    const capUnset = smallCap.value === null && midCap.value === null;
    if (!smallCap.ok || !midCap.ok || (!capUnset && (smallCap.value === null || midCap.value === null || smallCap.value >= midCap.value))) {
      message.textContent = 'Enter positive, increasing market-cap cutoffs or leave both blank.';
      return;
    }
    config.market_cap = capUnset ? null : { small_max_crore: smallCap.value, mid_max_crore: midCap.value };

    const metricCriteria = [];
    for (const id of state.criterionRows) {
      const prefix = `#criterion-${id}-`;
      const metric = $(prefix + 'metric').value;
      const operator = $(prefix + 'operator').value;
      const threshold = $(prefix + 'threshold').value;
      const maximum = $(prefix + 'maximum').value;
      metricCriteria.push({ metric, operator, threshold: threshold || null, maximum: maximum || null });
    }

    Object.assign(config.screening, {
      roe_percent_gt: values.roe_percent_gt,
      roce_percent_gt: values.roce_percent_gt,
      revenue_cagr_percent_gt: values.revenue_cagr_percent_gt,
      debt_equity_lt: values.debt_equity_lt,
      interest_coverage_gt: values.interest_coverage_gt,
      pe_max: peOpt.value,
      peg_max: pegOpt.value,
      promoter_min_percent: promoOpt.value,
      institutional_min_percent: instOpt.value,
      weighted_score_min: weightedOpt.value,
      metric_criteria: metricCriteria,
      mode: $('#setting-mode').value,
    });
    Object.assign(config, {
      rvol_threshold: values.rvol_threshold,
      rvol_lookback: values.rvol_lookback,
      opportunity_expiry_seconds: expiryOpt.value,
    });
    Object.assign(config.freshness, { market_seconds: values.market_seconds, fundamentals_days: values.fundamentals_days });
    config.ranking = { ...(config.ranking || {}), minimum_coverage: minCovOpt.value };

    config.fundamental_policies = {
      revenue_consistency: $('#policy-revenue_consistency').value || null,
      earnings_consistency: $('#policy-earnings_consistency').value || null,
    };
    for (const [name] of POLICY_NUMBER_FIELDS) {
      const raw = $('#policy-' + name).value.trim();
      config.fundamental_policies[name] = raw === '' ? null : Number(raw);
    }
    if (POLICY_NUMBER_FIELDS.some(([name]) => config.fundamental_policies[name] !== null && !Number.isFinite(config.fundamental_policies[name]))) {
      message.textContent = 'Policy values must be valid numbers.';
      return;
    }
    button.disabled = true;
    const response = await put('/api/v1/settings', config);
    button.disabled = false;
    state.recomputeFeedback = '';
    if (response.ok) {
      state.settings = JSON.parse(JSON.stringify(response.data?.config || config));
      const technicalStale = response.data?.projection_status?.technical_projection_status === 'RECOMPUTATION_REQUIRED';
      const needsRebuild = technicalStale || response.data?.projection_status?.opportunity_sync_status === 'RECOMPUTATION_REQUIRED';
      const slot = $('#projection-notice-slot');
      if (slot) {
        const recErr = response.data?.projection_status?.recomputation_error || response.data?.projection_status?.opportunity_sync_error;
        slot.innerHTML = needsRebuild
          ? `<div class="callout warn" style="margin-bottom:12px">${technicalStale ? 'Technical projections are stale until rebuilt using the applicable session calendar.' : 'Opportunity reevaluation failed; persisted results remain stale until rebuilt.'}${recErr ? ' ' + escapeHtml(recErr) : ''}<div class="callout-actions"><button class="button primary" data-action="recompute-settings">Rebuild technical projections</button><span id="recompute-message" class="message" role="status"></span></div></div>`
          : '';
      }
      message.textContent = needsRebuild
        ? 'Settings saved. Technical projections are stale until rebuilt.'
        : 'Settings saved.';
    } else {
      const detail = response.data?.detail;
      const errors = Array.isArray(detail)
        ? detail.map((item) => `${(item.loc || []).filter((part) => part !== 'body').join('.')}: ${item.msg || 'Invalid value'}`).join('; ')
        : (typeof detail === 'string' ? detail : 'Check the values and retry.');
      message.textContent = `Settings were not saved. ${errors}`;
    }
  }
});

document.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && event.target.id === 'company-search') {
    event.preventDefault();
    document.querySelector('[data-action="company-search"]')?.click();
  }
});
// Refresh read-only views while visible, without discarding unsaved filters,
// form edits, open explanations, or historical replay state.
document.addEventListener('input', (event) => { if (event.target.id?.startsWith('filter-')) state.filtersDirty = true; });
document.addEventListener('change', (event) => { if (event.target.id?.startsWith('filter-')) state.filtersDirty = true; });
setInterval(() => {
  const readOnly = ['overview', 'opportunities', 'technical', 'fundamental', 'history', 'alerts', 'health'];
  const focused = document.activeElement?.matches?.('input, select, textarea, button');
  if (document.visibilityState !== 'hidden' && readOnly.includes(state.page) && !focused && !state.filtersDirty && !state.inspectedOpportunity && !state.replay) render();
}, 30000);
$('#refresh').addEventListener('click', render);
$('#replay-toggle').addEventListener('click', () => {
  state.replay = !state.replay;
  state.offset = 0;
  render();
});
$('#menu-toggle').addEventListener('click', () => $('.sidebar').classList.toggle('open'));
window.addEventListener('hashchange', route);
route();
