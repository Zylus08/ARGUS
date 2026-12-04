// Browser-independent client behavior smoke test. No network or real market data.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

const nodes = new Map();
function node(selector) {
  if (!nodes.has(selector)) {
    nodes.set(selector, {
      innerHTML: '',
      textContent: '',
      hidden: false,
      value: '',
      checked: false,
      className: '',
      classList: { add() {}, remove() {}, toggle() {} },
      addEventListener(name, fn) {
        this['on' + name] = fn;
      },
      insertAdjacentHTML(_position, markup) { this.innerHTML += markup; },
      remove() { nodes.delete(selector); },
    });
  }
  return nodes.get(selector);
}

const listeners = {};
const baseSettings = {
  schema_version: '1',
  rvol_lookback: 20,
  rvol_threshold: 1.5,
  opportunity_expiry_seconds: 600,
  freshness: { market_seconds: 120, fundamentals_days: 120 },
  screening: {
    mode: 'strict',
    roe_percent_gt: 15,
    roce_percent_gt: 15,
    revenue_cagr_percent_gt: 10,
    debt_equity_lt: 1,
    interest_coverage_gt: 3,
    pe_max: null,
    peg_max: null,
    promoter_min_percent: null,
    institutional_min_percent: null,
  },
  ranking: { minimum_coverage: 0.5 },
  strategies: [],
};

const annualPeriods = ['2022-03-31', '2023-03-31', '2024-03-31'].map((period_end, i) => ({ period_end, label: `FY ${2022 + i}` }));
const yearlyRevenue = annualPeriods.map((period, i) => ({
  ...period, state: 'VALID', value: 1000 + i * 200, comparable_to_latest: true, unit: 'crore', currency: 'INR',
  change: { state: 'VALID', value: 200, percent: 20 }, change_percent: 20,
  methodology: 'reported_annual_flow', inputs: [{ source: 'fixture-filing' }],
}));

const routes = {
  '/api/v1/system/status': {
    data_mode: 'SYNTHETIC',
    counts: { instruments: 4, mappings: 3, candles: 201 },
    feed_recovery: { status: 'NO_RECORDED_GAPS', affected_contexts: 0, live_connection: 'UNVERIFIED' },
    last_update: '2025-01-01T10:00:00Z',
  },
  '/api/v1/providers': {
    providers: [
      { id: 'fixture', status: 'SYNTHETIC', verified_live: false, active_gaps: 0 },
      { id: 'upstox', status: 'UNVERIFIED', verified_live: false, active_gaps: 1, last_error: 'Token unverified' },
    ],
  },
  '/api/v1/technical/scanner': {
    total: 1,
    records: [
      {
        instrument_id: 'SYN<&>',
        timeframe: '1d',
        close: '100',
        sma: { 5: '99.5', 20: '98.0', 50: '95.0', 200: '90.0' },
        trend: { '5/20': 'BULLISH', '50/200': 'NEUTRAL' },
        rvol: '1.85',
        volume_confirmation: 'CONFIRMED',
        freshness: 'FRESH',
        candle_end: '2025-01-01T10:00:00Z',
        status: 'VALID',
        events: [{ pair: '5/20', direction: 'BULLISH' }],
      },
    ],
  },
  '/api/v1/technical/opportunities': { total: 0, records: [] },
  '/api/v1/data/coverage': {
    status: 'AUDITED',
    data_mode: 'SYNTHETIC',
    universe: { instrument_count: 4, mapped_instruments: 3, unmapped_instruments: 1, mapping_coverage_ratio: 0.75 },
    technical: {
      candle_count: 201,
      technical_state_count: 4,
      valid_technical_states: 3,
      stale_or_invalid_technical_states: 1,
      feed_gap_count: 1,
      timeframes: ['5m', '15m', '60m', '1d'],
    },
    fundamental: {
      instruments_with_snapshots: 2,
      verdict_counts: { PASS: 1, FAIL: 0, INSUFFICIENT: 1, UNSUPPORTED: 0 },
      missing_availability_observations: 1,
    },
    sectors: { Technology: 3, Banking: 1 },
    missing_counts: { unmapped: 1 },
    limitations: ['Synthetic fixture coverage only'],
  },
  '/api/v1/data/quality': {
    status: 'DEGRADED',
    feed_health: { status: 'HEARTBEAT_STALE', last_heartbeat: '2025-01-01T09:55:00Z' },
    feed_gaps: [{ instrument_id: 'SYN1', timeframe: '5m', reason: 'Missing fixture bar', detected_at: '2025-01-01T09:50:00Z' }],
    issues: [{ instrument_id: 'SYN1', severity: 'WARN', reason: 'Missing availability timestamp' }],
    projection_status: { technical_projection_status: 'CURRENT' },
  },
  '/api/v1/opportunities': { total: 0, records: [] },
  '/api/v1/fundamental/metrics': { market_cap_policy: { small_max_crore: '1000', mid_max_crore: '5000' }, sectors: ['Technology', 'Utilities'] },
  '/api/v1/fundamental/scanner': {
    total: 1,
    records: [
      {
        instrument_id: 'SYN1',
        sector: 'Technology',
        freshness: 'FRESH',
        as_of: '2025-01-01T00:00:00Z',
        screen: { verdict: 'INSUFFICIENT' },
        ranking: { state: 'VALID', score: 0.82, coverage: 0.75 },
        metrics: {
          roe: { state: 'MISSING', value: null, unit: 'percent' },
          roce: { state: 'VALID', value: 18.5, unit: 'percent', period_end: '2024-03-31' },
          pe: { state: 'VALID', value: 22.4, unit: 'ratio', period_end: '2024-03-31' },
        },
        financial_history: { annual: { periods: annualPeriods, series: { revenue: yearlyRevenue } } },
        trends: {
          revenue: [
            { period_end: '2023-03-31', value: 1000, unit: 'crore', state: 'VALID' },
            { period_end: '2024-03-31', value: 1200, unit: 'crore', state: 'VALID' },
          ],
        },
      },
    ],
  },
  '/api/v1/fundamental/instruments/SYN1': {
    snapshot: {
      instrument_id: 'SYN1',
      ownership_trends: { promoter_holding: [{ period_end: '2023-03-31', value: '48', state: 'VALID' }, { period_end: '2024-03-31', value: null, state: 'UNVERIFIED' }] },
      sector: 'Technology',
      as_of: '2025-01-01T00:00:00Z',
      screen: { verdict: 'PASS' },
      metrics: {
        roe: { state: 'VALID', value: 21.2, unit: 'percent', period_end: '2024-03-31' },
        roce: { state: 'VALID', value: 24.0, unit: 'percent', period_end: '2024-03-31' },
        promoter_holding: { state: 'VALID', value: 52.3, unit: 'percent', period_end: '2024-03-31' },
        institutional_ownership: { state: 'VALID', value: 28.4, unit: 'percent', period_end: '2024-03-31' },
        quick_ratio: { state: 'VALID', value: '0.87', unit: 'ratio', period_end: '2024-03-31' },
        promoter_pledging: { state: 'VALID', value: '9.5', unit: 'percent', denominator_type: 'promoter_shares' },
        promoter_pledging_outstanding: { state: 'VALID', value: '4.8', unit: 'percent', denominator_type: 'total_outstanding_shares' },
        beta: { state: 'VALID', value: '1.12', benchmark: 'NIFTY 50', lookback_days: 365, observations: 204, adjustment_basis: 'TOTAL_RETURN_ADJUSTED' },
      },
      financial_history: {
        annual: { periods: annualPeriods, series: { revenue: yearlyRevenue }, coverage: { expected_periods: 3, valid_periods: { debt: 0, revenue: 3 } } },
        quarterly: { periods: [{ period_end: '2024-06-30', label: 'FY 2025 Q1' }], series: { net_profit: [{ period_end: '2024-06-30', label: 'FY 2025 Q1', state: 'VALID', value: '-20', unit: 'crore', currency: 'INR', comparable_to_latest: true }] } },
      },
      trends: {
        revenue: [
          { period_end: '2023-03-31', value: 1000, unit: 'crore', state: 'VALID' },
          { period_end: '2024-03-31', value: 1200, unit: 'crore', state: 'VALID' },
        ],
      },
    },
    financial_observations: [],
    fundamental_history: [
      { revision: 2, action: 'REVISE', field: 'net_profit', period_end: '2024-03-31', available_at: '2025-01-01T00:00:00Z', reason: 'Restated annual filing' },
    ],
  },
  '/api/v1/instruments/SYN1': {
    record: { id: 'SYN1', symbol: 'SYN1', name: 'Synthetic One Ltd', sector: 'Technology', exchange: 'NSE', listing_status: 'ACTIVE' },
  },
  '/api/v1/technical/history': {
    total: 1,
    records: [
      {
        instrument_id: 'SYN1',
        timeframe: '1d',
        action: 'RETRACT',
        object_type: 'EVENT',
        lifecycle_status: 'RETRACTED',
        object_id: 'abcdef1234567890abcdef',
        cause: { type: 'CORRECTION', revision: 2, available_at: '2025-01-01T10:00:00Z' },
      },
    ],
  },
  '/api/v1/alerts': {
    total: 1,
    records: [
      {
        id: 'alert-1',
        instrument_id: 'SYN1',
        timeframe: '1d',
        alert_type: 'WATCHLIST_OPPORTUNITY',
        action: 'EMIT',
        message: 'SYN1 matched watchlist opportunity criteria',
        timestamp: '2025-01-01T10:00:00Z',
        acknowledged: false,
      },
    ],
  },
  '/api/v1/watchlists': { total: 1, records: [{ name: 'Default', instruments: ['SYN1'] }] },
  '/api/v1/settings': {
    config: baseSettings,
    fingerprint: 'fp-abc123456789',
    projection_status: { technical_projection_status: 'CURRENT' },
  },
  '/api/v1/settings/history': {
    total: 1,
    records: [
      {
        changed_at: '2025-01-01T09:00:00Z',
        current: 'fp-abc123456789',
        previous: 'fp-000111222333',
        technical_recomputation_required: false,
      },
    ],
  },
};

let lastWrite = null;
let lastPost = null;
let lastGet = null;
let getRequests = [];
let postHandler = null;
let putHandler = null;
let pollCallback = null;

const context = {
  document: { querySelector: node, addEventListener: (name, fn) => { listeners[name] = fn; } },
  window: { location: { origin: 'http://localhost', hash: '#overview' }, addEventListener: (name, fn) => { listeners['window:' + name] = fn; } },
  fetch: async (url, options = {}) => {
    const parsed = new URL(url, 'http://localhost');
    if (options.method === 'PUT') {
      lastWrite = { url: parsed.pathname, body: JSON.parse(options.body) };
      if (putHandler) return putHandler(parsed.pathname, lastWrite.body);
      return { ok: true, status: 200, json: async () => ({ config: lastWrite.body, projection_status: { technical_projection_status: 'CURRENT' } }) };
    }
    if (options.method === 'POST') {
      lastPost = { url: parsed.pathname, body: JSON.parse(options.body) };
      if (postHandler) return postHandler(parsed.pathname, lastPost.body);
      return { ok: true, status: 200, json: async () => ({ acknowledged: true, technical_projection_status: 'CURRENT', recomputed_contexts: 4 }) };
    }
    lastGet = parsed;
    getRequests.push(parsed);
    const body = routes[lastGet.pathname];
    if (body && body.__errorStatus) {
      return { ok: false, status: body.__errorStatus, json: async () => ({ detail: body.detail || 'Error' }) };
    }
    return body ? { ok: true, status: 200, json: async () => body } : { ok: false, status: 404, json: async () => ({ detail: 'Not found' }) };
  },
  URL,
  URLSearchParams,
  AbortController,
  setTimeout,
  setInterval: (callback) => { pollCallback = callback; return 1; },
  clearTimeout,
  Intl,
  Date,
  console,
  Number,
  String,
  Promise,
};
context.location = context.window.location;
vm.runInNewContext(await readFile(new URL('./app.js', import.meta.url), 'utf8'), context);
const settle = () => new Promise((resolve) => setTimeout(resolve, 35));
const clickAction = async (action, extra = {}) => {
  await listeners.click({ target: { closest: () => ({ dataset: { action, ...extra }, disabled: false }) } });
  await settle();
};

// 1. Initial Overview assertions (existing + new metrics & shortcuts)
await settle();
assert.equal(node('#mode-pill').textContent, 'SYNTHETIC DATA');
assert.match(node('#banner').textContent, /not live market observations/);
assert.match(node('#view').innerHTML, /Universe instruments/);
assert.match(node('#view').innerHTML, /Unacknowledged alerts/);
assert.match(node('#view').innerHTML, /Watchlists/);
assert.match(node('#view').innerHTML, /75%/);
assert.match(node('#view').innerHTML, /Workspace workflows/);
assert.match(node('#view').innerHTML, /Market session/);
const requestsBeforePoll = getRequests.length;
pollCallback();
await settle();
assert.ok(getRequests.length > requestsBeforePoll, 'visible read-only page should refresh');
listeners.input({ target: { id: 'filter-search' } });
const requestsBeforeDirtyPoll = getRequests.length;
pollCallback();
await settle();
assert.equal(getRequests.length, requestsBeforeDirtyPoll, 'unsaved filters must prevent refresh');
listeners['window:hashchange']();
await settle();

// Missing operational information must not be displayed as a healthy zero/current state.
const savedFeed = routes['/api/v1/system/status'].feed_recovery;
const savedGapCount = routes['/api/v1/data/coverage'].technical.feed_gap_count;
const savedQualityProjection = routes['/api/v1/data/quality'].projection_status;
const savedSettingsProjection = routes['/api/v1/settings'].projection_status;
delete routes['/api/v1/system/status'].feed_recovery;
delete routes['/api/v1/data/coverage'].technical.feed_gap_count;
delete routes['/api/v1/data/quality'].projection_status;
delete routes['/api/v1/settings'].projection_status;
context.location.hash = '#overview';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /Gap count unavailable/);
assert.match(node('#view').innerHTML, /Projection status<\/span>[^]*?UNAVAILABLE/);
routes['/api/v1/system/status'].feed_recovery = savedFeed;
routes['/api/v1/data/coverage'].technical.feed_gap_count = savedGapCount;
routes['/api/v1/data/quality'].projection_status = savedQualityProjection;
routes['/api/v1/settings'].projection_status = savedSettingsProjection;

// Overview RECOMPUTATION_REQUIRED warning banner
routes['/api/v1/settings'].projection_status = { technical_projection_status: 'RECOMPUTATION_REQUIRED' };
context.location.hash = '#overview';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /Technical projection rebuild required/);
routes['/api/v1/settings'].projection_status = { technical_projection_status: 'CURRENT' };

routes['/api/v1/settings'].projection_status = { technical_projection_status: 'CURRENT', opportunity_sync_status: 'RECOMPUTATION_REQUIRED' };
context.location.hash = '#settings';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /Opportunity reevaluation failed/);
assert.match(node('#view').innerHTML, /Rebuild technical projections/);
routes['/api/v1/settings'].projection_status = { technical_projection_status: 'CURRENT' };

// 2. Technical Screener: XSS escaping + new filters
context.location.hash = '#technical';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /SYN&lt;&amp;&gt;/);
assert.doesNotMatch(node('#view').innerHTML, /SYN<&>/);

node('#filter-search').value = 'SYN';
node('#filter-timeframe').value = '1d';
node('#filter-trend').value = 'BULLISH';
node('#filter-long-trend').value = 'BULLISH';
node('#filter-direction').value = 'BEARISH';
node('#filter-volume').value = 'CONFIRMED';
node('#filter-freshness').value = 'STALE';
node('#filter-order-by').value = 'rvol';
node('#filter-descending').value = 'true';
await clickAction('apply-filter');
assert.equal(lastGet.pathname, '/api/v1/technical/scanner');
assert.equal(lastGet.searchParams.get('direction'), 'BEARISH');
assert.equal(lastGet.searchParams.get('long_trend'), 'BULLISH');
assert.equal(lastGet.searchParams.get('volume_confirmation'), 'CONFIRMED');
assert.equal(lastGet.searchParams.get('freshness'), 'STALE');
assert.equal(lastGet.searchParams.get('order_by'), 'rvol');
assert.equal(lastGet.searchParams.get('descending'), 'true');

// Graceful error state on Technical Screener
const savedTech = routes['/api/v1/technical/scanner'];
routes['/api/v1/technical/scanner'] = { __errorStatus: 500 };
await clickAction('refresh');
assert.match(node('#view').innerHTML, /Technical data unavailable/);
routes['/api/v1/technical/scanner'] = savedTech;

// 3. Fundamental Screener: missing values + new filters
context.location.hash = '#fundamental';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /INSUFFICIENT/);
assert.match(node('#view').innerHTML, /MISSING/);

node('#filter-verdict').value = 'PASS';
node('#filter-sector').value = 'Technology';
node('#filter-metric').value = 'roe';
node('#filter-metric-min').value = '15';
node('#filter-metric-max').value = '30';
node('#filter-metric-state').value = 'VALID';
node('#filter-freshness').value = 'FRESH';
node('#filter-market-cap-category').value = 'UNAVAILABLE';
node('#filter-coverage-min').value = '0.7';
node('#filter-metric-group').value = 'Three-year history';
node('#filter-order-by').value = 'roe';
node('#filter-descending').value = 'true';
await clickAction('apply-filter');
assert.equal(lastGet.pathname, '/api/v1/fundamental/scanner');
assert.equal(lastGet.searchParams.get('verdict'), 'PASS');
assert.equal(lastGet.searchParams.get('sector'), 'Technology');
assert.equal(lastGet.searchParams.get('metric'), 'roe');
assert.equal(lastGet.searchParams.get('metric_min'), '15');
assert.equal(lastGet.searchParams.get('metric_max'), '30');
assert.equal(lastGet.searchParams.get('metric_state'), 'VALID');
assert.equal(lastGet.searchParams.get('freshness'), 'FRESH');
assert.equal(lastGet.searchParams.get('market_cap_category'), 'UNAVAILABLE');
assert.equal(lastGet.searchParams.get('coverage_min'), '0.7');
assert.equal(lastGet.searchParams.get('order_by'), 'roe');
assert.equal(lastGet.searchParams.get('descending'), 'true');
assert.match(node('#view').innerHTML, /Annual revenue<\/th>/);
assert.match(node('#view').innerHTML, /FY 2024 · VALID">1,400 INR crore/);
assert.match(node('#view').innerHTML, /value="Utilities"/);
assert.doesNotMatch(node('#view').innerHTML, /<th>ROE<\/th>/);

// 4. Synthetic Replay toggle & as_of propagation
routes['/api/v1/system/status'].demonstration_strategy = { evaluation_at: '2025-01-01T00:00:00Z' };
node('#replay-toggle').onclick();
await settle();
assert.match(node('#banner').textContent, /SYNTHETIC REPLAY/);
assert.equal(lastGet.searchParams.get('as_of'), '2025-01-01T00:00:00Z');
node('#replay-toggle').onclick();
await settle();
assert.equal(lastGet.searchParams.get('as_of'), null);

// 5. Opportunities empty state, then populated + filters + explanation drawer
context.location.hash = '#opportunities';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /No combined opportunities/);

// 6. Strategy Settings: preserve existing checks + new controls, profile fields, recompute button, config history
context.location.hash = '#settings';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /Screening configuration/);
assert.match(node('#view').innerHTML, /Configuration history/);
assert.match(node('#view').innerHTML, /fp-abc123456789/);

for (const [key, value] of Object.entries({
  roe_percent_gt: '15',
  roce_percent_gt: '15',
  revenue_cagr_percent_gt: '10',
  debt_equity_lt: '1',
  interest_coverage_gt: '3',
  rvol_threshold: '1.5',
  rvol_lookback: '20',
  market_seconds: '120',
  fundamentals_days: '120',
  beta_benchmark: 'NIFTY 50',
  beta_lookback_days: '365',
  beta_min_observations: '200',
  mode: 'strict',
})) {
  node('#setting-' + key).value = value;
}
for (const key of [
  'revenue_consistency',
  'earnings_consistency',
  'eps_growth_policy',
  'margin_consistency',
  'reasonable_pe',
  'reasonable_peg',
  'promoter_ownership',
  'institutional_ownership',
  'operating_cash_flow_policy',
  'freshness_max_days',
]) {
  node('#policy-' + key).value = '';
}
node('#alert-hide-WATCHLIST_OPPORTUNITY').checked = true;
for (const tf of ['5m', '15m', '60m', '1d']) node('#enabled-timeframe-' + tf).checked = true;
await clickAction('save-settings');
assert.equal(lastWrite.url, '/api/v1/settings');
assert.deepEqual(Array.from(lastWrite.body.hidden_alert_categories), ['WATCHLIST_OPPORTUNITY']);
assert.deepEqual(Array.from(lastWrite.body.timeframes), ['5m', '15m', '60m', '1d']);
node('#alert-hide-WATCHLIST_OPPORTUNITY').checked = false;
assert.equal(lastWrite.body.screening.roe_percent_gt, 15);
assert.equal(lastWrite.body.fundamental_policies.reasonable_pe, null);

// New settings fields saved cleanly
node('#setting-opportunity_expiry_seconds').value = '900';
node('#setting-minimum_coverage').value = '0.6';
node('#setting-pe_max').value = '25';
node('#setting-peg_max').value = '1.5';
node('#setting-promoter_min_percent').value = '40';
node('#setting-institutional_min_percent').value = '10';
node('#setting-weighted_score_min').value = '95';
node('#setting-mode').value = 'weighted';
node('#setting-beta_benchmark').value = 'NIFTY 100';
node('#setting-beta_lookback_days').value = '400';
node('#setting-beta_min_observations').value = '180';
node('#setting-small_max_crore').value = '1000';
node('#setting-mid_max_crore').value = '5000';
await clickAction('add-criterion');
assert.match(node('#metric-criteria').innerHTML, /criterion-0-operator/);
node('#criterion-0-metric').value = 'quarterly.revenue';
node('#criterion-0-operator').value = 'improving';
await clickAction('add-criterion');
node('#criterion-1-metric').value = 'roe';
node('#criterion-1-operator').value = 'gt';
node('#criterion-1-threshold').value = '20';
await clickAction('remove-criterion', { id: '1' });
await clickAction('save-settings');
assert.deepEqual(lastWrite.body.beta, { benchmark: 'NIFTY 100', lookback_days: 400, min_observations: 180 });
assert.deepEqual(lastWrite.body.market_cap, { small_max_crore: 1000, mid_max_crore: 5000 });
assert.deepEqual(lastWrite.body.screening.metric_criteria, [{ metric: 'quarterly.revenue', operator: 'improving', threshold: null, maximum: null }]);
assert.equal(lastWrite.body.opportunity_expiry_seconds, 900);
assert.equal(lastWrite.body.ranking.minimum_coverage, 0.6);
assert.equal(lastWrite.body.screening.pe_max, 25);
assert.equal(lastWrite.body.screening.peg_max, 1.5);
assert.equal(lastWrite.body.screening.promoter_min_percent, 40);
assert.equal(lastWrite.body.screening.institutional_min_percent, 10);
assert.equal(lastWrite.body.screening.mode, 'weighted');
assert.equal(lastWrite.body.screening.weighted_score_min, 95);
node('#setting-mode').value = 'strict';

putHandler = async () => ({ ok: false, status: 422, json: async () => ({ detail: [
  { loc: ['body', 'screening', 'roe_percent_gt'], msg: 'Input should be less than or equal to 15' },
] }) });
await clickAction('save-settings');
assert.match(node('#settings-message').textContent, /screening\.roe_percent_gt: Input should be less than or equal to 15/);
putHandler = null;

// Profile editor including broader_timeframe, crossover_pair, crossover_direction
for (const [key, value] of Object.entries({
  name: 'intraday',
  mode: 'combined',
  entry: '5m',
  confirm: '1d',
  broader: '60m',
  'crossover-pair': 'either',
  'crossover-direction': 'BEARISH',
  freshness: '120',
  expiry: '300',
})) {
  node('#profile-' + key).value = value;
}
for (const key of ['enabled', 'require_crossover', 'require_long_trend', 'require_volume']) {
  node('#profile-' + key).checked = true;
}
node('#profile-fundamental_required').checked = false;
await clickAction('save-profile');
assert.equal(lastWrite.url, '/api/v1/settings');
assert.equal(lastWrite.body.strategies[0].name, 'intraday');
assert.equal(lastWrite.body.strategies[0].confirmation_timeframe, '1d');
assert.equal(lastWrite.body.strategies[0].broader_timeframe, '60m');
assert.equal(lastWrite.body.strategies[0].crossover_pair, 'either');
assert.equal(lastWrite.body.strategies[0].crossover_direction, 'BEARISH');
assert.equal(lastWrite.body.strategies[0].expiry_seconds, 300);
assert.equal(lastWrite.body.beta.benchmark, 'NIFTY 100', 'saving a profile must retain just-saved beta settings');
assert.equal(lastWrite.body.screening.metric_criteria[0].metric, 'quarterly.revenue', 'saving a profile must retain just-saved eligibility criteria');

// Rebuild technical projections button in RECOMPUTATION_REQUIRED state
routes['/api/v1/settings'].projection_status = { technical_projection_status: 'RECOMPUTATION_REQUIRED' };
context.location.hash = '#settings';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /Rebuild technical projections/);
await clickAction('recompute-settings');
assert.equal(lastPost.url, '/api/v1/settings/recompute');
assert.match(node('#view').innerHTML, /Technical projections rebuilt/);
routes['/api/v1/settings'].projection_status = { technical_projection_status: 'CURRENT' };

// Apply profile in opportunities + inspect explanation drawer + filters
routes['/api/v1/settings'] = { config: { ...baseSettings, strategies: [{ name: 'intraday', enabled: true }] }, projection_status: { technical_projection_status: 'CURRENT' } };
routes['/api/v1/opportunities'] = {
  total: 1,
  records: [
    {
      instrument_id: 'SYN1',
      timeframe: '5m',
      mode: 'combined',
      strategy_profile: 'intraday',
      instrument: { symbol: 'SYN', name: 'Synthetic Company', sector: 'Technology' },
      timeframe_states: { '5m': { trend: { '5/20': 'BULLISH' }, freshness: 'STALE' } },
      result: 'MATCH',
      lifecycle: 'ACTIVE',
      decision_at: '2025-01-01T10:00:00Z',
      configuration_fingerprint: 'fp-abc123456789',
      conditions: [
        { condition: 'bullish_crossover', state: 'PASS', reason: 'Fresh 5/20 bullish crossover.' },
        { condition: 'fundamental', state: 'PASS', reason: 'Fundamental verdict: PASS.' },
      ],
      limitations: ['screening conditions are provisional'],
      technical: { trend: { '5/20': 'BULLISH', '50/200': 'BULLISH' }, rvol: '2.1', volume_confirmation: 'CONFIRMED' },
      fundamental: { screen: { verdict: 'PASS' } },
    },
  ],
};
context.location.hash = '#opportunities';
listeners['window:hashchange']();
await settle();
node('#opportunity-profile').value = 'intraday';
await clickAction('apply-profile');
assert.equal(lastGet.searchParams.get('profile'), 'intraday');
assert.match(node('#view').innerHTML, /Inspect explanation/);
assert.match(node('#view').innerHTML, /Synthetic Company/);
assert.match(node('#view').innerHTML, /5m trend/);
assert.match(node('#view').innerHTML, /Add to watchlist/);
node('#scanner-watchlist').value = 'Default';
await clickAction('scanner-add-watchlist', { instrument: 'SYN1' });
assert.equal(lastPost.url, '/api/v1/watchlists/Default/instruments');
assert.equal(lastPost.body.instrument_id, 'SYN1');

await clickAction('inspect-opportunity', { index: '0' });
assert.match(node('#view').innerHTML, /Explanation · SYN1/);
assert.match(node('#view').innerHTML, /bullish_crossover/);
assert.match(node('#view').innerHTML, /fp-abc123456789/);
assert.match(node('#view').innerHTML, /Open Company Intelligence/);

await clickAction('close-explanation');
assert.doesNotMatch(node('#view').innerHTML, /Explanation · SYN1/);

node('#filter-opp-mode').value = 'technical';
node('#filter-opp-result').value = 'MATCH';
node('#filter-opp-lifecycle').value = 'ACTIVE';
node('#filter-opp-watchlist').value = 'Default';
node('#filter-sector').value = 'Technology';
node('#filter-verdict').value = 'PASS';
node('#filter-volume').value = 'CONFIRMED';
node('#filter-min-rvol').value = '2';
node('#filter-direction').value = 'BULLISH';
node('#filter-trend').value = 'BULLISH';
node('#filter-freshness').value = 'FRESH';
node('#filter-order-by').value = 'decision_at';
node('#filter-descending').value = 'true';
await clickAction('apply-filter');
assert.equal(lastGet.searchParams.get('mode'), 'technical');
assert.equal(lastGet.searchParams.get('result'), 'MATCH');
assert.equal(lastGet.searchParams.get('lifecycle'), 'ACTIVE');
assert.equal(lastGet.searchParams.get('watchlist'), 'Default');
assert.equal(lastGet.searchParams.get('sector'), 'Technology');
assert.equal(lastGet.searchParams.get('fundamental_verdict'), 'PASS');
assert.equal(lastGet.searchParams.get('volume_confirmation'), 'CONFIRMED');
assert.equal(lastGet.searchParams.get('min_rvol'), '2');
assert.equal(lastGet.searchParams.get('direction'), 'BULLISH');
assert.equal(lastGet.searchParams.get('trend'), 'BULLISH');
assert.equal(lastGet.searchParams.get('freshness'), 'FRESH');
assert.equal(lastGet.searchParams.get('order_by'), 'decision_at');

// Validation guard on missing required settings threshold
routes['/api/v1/settings'] = {
  schema_version: '1',
  rvol_lookback: 20,
  rvol_threshold: 1.5,
  freshness: { market_seconds: 120, fundamentals_days: 120 },
  screening: { mode: 'strict', roe_percent_gt: 15, roce_percent_gt: 15, revenue_cagr_percent_gt: 10, debt_equity_lt: 1, interest_coverage_gt: 3 },
};
context.location.hash = '#settings';
listeners['window:hashchange']();
await settle();
lastWrite = null;
node('#setting-roe_percent_gt').value = '';
await clickAction('save-settings');
assert.equal(lastWrite, null, 'missing thresholds must not be silently converted to zero');

// 7. Watchlists + quick link to opportunities
context.location.hash = '#watchlists';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /SYN1/);
node('#watchlist-instruments').value = 'SYN1, SYN2, SYN1';
await clickAction('save-watchlist');
assert.equal(lastWrite.url, '/api/v1/watchlists/Default');
assert.deepEqual(Array.from(lastWrite.body.instruments), ['SYN1', 'SYN2']);

await clickAction('open-watchlist-opportunities');
assert.equal(context.location.hash, '#opportunities');
listeners['window:hashchange']();
await settle();
assert.equal(lastGet.searchParams.get('watchlist'), 'Default');

// 8. Company Intelligence with replay as_of, 14+ metrics, SMAs, fundamental_history & add-to-watchlist
node('#replay-toggle').onclick();
await settle();
getRequests = [];
context.location.hash = '#company/SYN1';
listeners['window:hashchange']();
await settle();
const fundDetailReq = getRequests.find((u) => u.pathname === '/api/v1/fundamental/instruments/SYN1');
const fundScanReq = getRequests.find((u) => u.pathname === '/api/v1/fundamental/scanner');
assert.ok(fundDetailReq, 'should fetch fundamental instrument detail');
assert.equal(fundDetailReq.searchParams.get('as_of'), '2025-01-01T00:00:00Z');
assert.equal(fundScanReq.searchParams.get('as_of'), '2025-01-01T00:00:00Z');
assert.match(node('#view').innerHTML, /SMA 200/);
assert.match(node('#view').innerHTML, /Promoter holding<\/td><td class="mono">52\.3/);
assert.match(node('#view').innerHTML, /Institutional ownership<\/td><td class="mono">28\.4/);
assert.match(node('#view').innerHTML, /Quick ratio<\/td><td class="mono">0\.87/);
assert.match(node('#view').innerHTML, /Denominator · Promoter-held shares/);
assert.match(node('#view').innerHTML, /Denominator · Total outstanding equity shares/);
assert.match(node('#view').innerHTML, /<small>Benchmark<\/small><strong>NIFTY 50/);
assert.match(node('#view').innerHTML, /<small>Aligned returns<\/small><strong>204/);
assert.match(node('#view').innerHTML, /Three-year financial history/);
assert.match(node('#view').innerHTML, /Three-quarter financial history/);
assert.match(node('#view').innerHTML, /FY 2025 Q1<\/span><strong class="mono">-20 INR crore/);
assert.match(node('#view').innerHTML, /financial-bar negative-bar/);
assert.match(node('#view').innerHTML, /0 of 3 periods/);
assert.match(node('#view').innerHTML, /fixture-filing/);
assert.match(node('#view').innerHTML, /Ownership trends/);
assert.match(node('#view').innerHTML, /2024-03-31: — \(UNVERIFIED\)/);
assert.match(node('#view').innerHTML, /Screening explanation/);
assert.match(node('#view').innerHTML, /Combined opportunities/);
assert.match(node('#view').innerHTML, /Restated annual filing/);

node('#company-watchlist-select').value = 'Default';
routes['/api/v1/watchlists'] = { total: 1, records: [{ name: 'Default', instruments: ['SYN2'] }] };
context.location.hash = '#company/SYN1';
listeners['window:hashchange']();
await settle();
await clickAction('add-to-watchlist', { instrument: 'SYN1' });
assert.equal(lastPost.url, '/api/v1/watchlists/Default/instruments');
assert.equal(lastPost.body.instrument_id, 'SYN1');
node('#replay-toggle').onclick();
await settle();

// 9. Signal History filtering & cause details
context.location.hash = '#history';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /CORRECTION \(rev 2\)/);
assert.match(node('#view').innerHTML, /RETRACTED/);
node('#filter-history-action').value = 'RETRACT';
node('#filter-history-type').value = 'EVENT';
node('#filter-timeframe').value = '1d';
node('#filter-search').value = 'SYN1';
await clickAction('apply-filter');
assert.equal(lastGet.pathname, '/api/v1/technical/history');
assert.equal(lastGet.searchParams.get('action'), 'RETRACT');
assert.equal(lastGet.searchParams.get('object_type'), 'EVENT');
assert.equal(lastGet.searchParams.get('timeframe'), '1d');
assert.equal(lastGet.searchParams.get('search'), 'SYN1');

// 10. Alerts filtering & acknowledge
context.location.hash = '#alerts';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /WATCHLIST_OPPORTUNITY/);
assert.match(node('#view').innerHTML, /SYN1 matched watchlist opportunity criteria/);
node('#filter-alert-type').value = 'WATCHLIST_OPPORTUNITY';
node('#filter-alert-ack').value = 'false';
node('#filter-search').value = 'SYN1';
await clickAction('apply-filter');
assert.equal(lastGet.pathname, '/api/v1/alerts');
assert.equal(lastGet.searchParams.get('alert_type'), 'WATCHLIST_OPPORTUNITY');
assert.equal(lastGet.searchParams.get('acknowledged'), 'false');
await clickAction('ack-alert', { id: 'alert-1' });
assert.equal(lastPost.url, '/api/v1/alerts/alert-1/acknowledge');

// 11. System Health coverage & quality rendering
context.location.hash = '#health';
listeners['window:hashchange']();
await settle();
assert.match(node('#view').innerHTML, /75%/);
assert.match(node('#view').innerHTML, /HEARTBEAT_STALE/);
assert.match(node('#view').innerHTML, /Missing fixture bar/);
assert.match(node('#view').innerHTML, /Missing availability timestamp/);
assert.match(node('#view').innerHTML, /Technology: 3/);

// 12. Replay & Backtesting trade log, profit factor, skipped signals, assumptions & error state
context.location.hash = '#replay';
listeners['window:hashchange']();
await settle();
node('#backtest-id').value = 'SYN1';
node('#backtest-timeframe').value = '1d';
node('#backtest-holding').value = '5';
node('#backtest-cost').value = '10';
node('#backtest-slippage').value = '5';
postHandler = async () => ({
  ok: true,
  status: 200,
  json: async () => ({
    data_mode: 'HISTORICAL_REPLAY',
    signal_count: 2,
    trade_count: 1,
    trades: [
      {
        signal_id: 'sig-001',
        signal_available_at: '2025-01-01T10:00:00Z',
        entry_time: '2025-01-02T03:45:00Z',
        exit_time: '2025-01-06T10:00:00Z',
        entry_price: '100',
        exit_price: '106',
        gross_return: '0.06',
        net_return: '0.0568',
        holding_bars: 5,
      },
    ],
    skipped_signals: [{ signal_id: 'sig-002', reason: 'insufficient_future_bars' }],
    win_rate: '1',
    profit_factor: '2.5',
    profit_factor_status: 'DEFINED',
    gross_compounded_return: '0.06',
    net_compounded_return: '0.0568',
    max_drawdown: '0',
    assumptions: { entry: 'first bar open strictly after signal availability' },
    limitations: ['technical only'],
  }),
});
await clickAction('run-backtest');
assert.equal(lastPost.url, '/api/v1/backtest/run');
assert.match(node('#backtest-result').innerHTML, /Simulated trade log/);
assert.match(node('#backtest-result').innerHTML, /sig-001/);
assert.match(node('#backtest-result').innerHTML, /2\.5 \(DEFINED\)/);
assert.match(node('#backtest-result').innerHTML, /insufficient_future_bars/);
assert.match(node('#backtest-result').innerHTML, /first bar open strictly after signal availability/);

postHandler = async () => ({ ok: false, status: 422, json: async () => ({ detail: 'Stored candles have a missing interval.' }) });
await clickAction('run-backtest');
assert.match(node('#backtest-result').innerHTML, /Stored candles have a missing interval\./);
postHandler = null;

// 13. Disconnection fallback
delete routes['/api/v1/system/status'];
context.location.hash = '#overview';
listeners['window:hashchange']();
await settle();
assert.equal(node('#mode-pill').textContent, 'DISCONNECTED');
assert.match(node('#view').innerHTML, /Unable to load data/);

console.log('Frontend smoke checks passed: all views, filters, drawer, rebuild, alerts, coverage/quality, backtest trade log and disconnection.');
