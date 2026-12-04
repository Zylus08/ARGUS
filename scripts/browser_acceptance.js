// Run with the Playwright browser's run-code tool against an isolated
// scripts/seed_demo.py database on loopback port 18764.
async (page) => {
  const origin = 'http://127.0.0.1:18764';
  const apiRoot = origin + '/api/v1';
  const example = 'SYN-FIN-0000';
  const failures = [];
  const expectedFailures = [];
  const exceptions = [];
  const consoleErrors = [];
  const proven = [];
  let statusRequests = 0;
  const by = (selector) => page.locator(selector);
  const action = (name) => by(`[data-action="${name}"]`);
  const assert = (condition, why) => {
    if (!condition) throw new Error(why);
  };
  const get = async (path) => {
    const response = await page.request.get(apiRoot + path);
    assert(response.ok(), `HTTP ${response.status()} ${path}`);
    return response.json();
  };
  const waitResponse = (path, method = 'GET') => page.waitForResponse((response) =>
    new URL(response.url()).pathname === '/api/v1' + path && response.request().method() === method);
  const clickAndWait = async (name, path, method = 'GET', status = 200, target = action(name)) => {
    const waiting = waitResponse(path, method);
    await target.click();
    const response = await waiting;
    assert(response.status() === status, `${name}: expected ${status}, got ${response.status()}`);
    if (status >= 400) expectedFailures.push(`${method} ${path} ${status}`);
    return response;
  };
  const visit = async (route, ready) => {
    await page.evaluate((hash) => { location.hash = hash; }, '#' + route);
    await by(ready).first().waitFor();
  };
  const group = async (label, follow) => {
    try {
      await follow();
      proven.push(label);
    } catch (error) {
      throw new Error(`${label}: ${error.message}. Prior checks: ${proven.join(', ')}`);
    }
  };
  page.on('response', (event) => {
    const url = new URL(event.url());
    if (url.origin === origin && event.status() >= 400) {
      failures.push(`${event.request().method()} ${url.pathname.replace(/^\/api\/v1/, '')} ${event.status()}`);
    }
  });
  page.on('request', (event) => {
    if (event.url() === apiRoot + '/system/status') statusRequests += 1;
  });
  page.on('requestfailed', (event) => exceptions.push(event.failure()?.errorText + ' ' + event.url()));
  page.on('pageerror', (error) => exceptions.push(error.message));
  page.on('console', (entry) => {
    if (entry.type() === 'error' && !entry.text().includes('status of 422')) consoleErrors.push(entry.text());
  });

  await group('startup, overview, synthetic disclosure and replay', async () => {
    await page.clock.install();
    await page.goto(origin + '/app/#overview');
    await by('#view').getByText('Universe instruments', { exact: true }).waitFor();
    const system = await get('/system/status');
    assert(system.data_mode === 'SYNTHETIC', 'an isolated synthetic database is required');
    assert((await by('#mode-pill').textContent()).includes('SYNTHETIC DATA'), 'data mode must be visible');
    assert((await get('/settings/history')).total === 0, 'run acceptance against a fresh seeded database');
    await by('#replay-toggle').click();
    await by('#banner').getByText(/SYNTHETIC REPLAY/).waitFor();
    await by('#view').getByText('Universe instruments', { exact: true }).waitFor();
  });

  const originalSettings = (await get('/settings')).config;
  const watchlistName = `Browser acceptance ${Date.now()}`;
  const renamed = watchlistName + ' renamed';
  await group('watchlist creation', async () => {
    await visit('watchlists', '#watchlist-name');
    await by('#watchlist-name').fill(watchlistName);
    await clickAndWait('create-watchlist', '/watchlists/' + encodeURIComponent(watchlistName), 'PUT');
    await by('#watchlist-select').locator('option:checked').getByText(watchlistName).waitFor({ state: 'attached' });
    assert((await get('/watchlists')).records.some((row) => row.name === watchlistName), 'new watchlist missing from HTTP');
  });

  await group('opportunity sorting, pagination, filtering, explanation and watchlist inclusion', async () => {
    await visit('opportunities', '#filter-order-by');
    await by('#filter-order-by').selectOption('instrument_id');
    await by('#filter-descending').selectOption('true');
    const sortedResponse = await clickAndWait('apply-filter', '/opportunities');
    const sorted = await sortedResponse.json();
    assert(new URL(sortedResponse.url()).searchParams.get('descending') === 'true', 'descending sort missing on HTTP');
    assert(sorted.records.length > 1 && sorted.records[0].instrument_id > sorted.records.at(-1).instrument_id, 'unexpected order');
    await action('inspect-opportunity').first().waitFor();
    if (sorted.total > sorted.records.length) {
      const next = await (await clickAndWait('next', '/opportunities')).json();
      assert(next.records.length && next.records[0].id !== sorted.records[0].id, 'second page must contain different rows');
      const previous = await (await clickAndWait('previous', '/opportunities')).json();
      assert(previous.records[0].id === sorted.records[0].id, 'previous page must be stable');
    } else {
      throw new Error(`fixture has only ${sorted.total} opportunities, which is insufficient for pagination`);
    }
    await by('#filter-search').fill(example);
    await clickAndWait('apply-filter', '/opportunities');
    await action('inspect-opportunity').first().click();
    await by('[aria-label="Opportunity explanation"]').getByText('Condition', { exact: true }).waitFor();
    await action('close-explanation').click();
    await by('#scanner-watchlist').selectOption(watchlistName);
    await clickAndWait('scanner-add-watchlist', '/watchlists/' + encodeURIComponent(watchlistName) + '/instruments', 'POST', 200, action('scanner-add-watchlist').first());
    await by('#scanner-watchlist-message').getByText(/Added/).waitFor();
    const saved = (await get('/watchlists')).records.find((row) => row.name === watchlistName);
    assert(saved.instruments.includes(example), 'scanner addition was not persisted');
  });

  await group('watchlist rename, browser reload, remove, and delete', async () => {
    await visit('watchlists', '#watchlist-select');
    await by('#watchlist-select').selectOption(watchlistName);
    await action('select-watchlist').click();
    await by('#watchlist-instruments').waitFor();
    assert((await by('#watchlist-instruments').inputValue()).includes(example), 'watchlist misses added symbol');
    await by('#watchlist-name').fill(renamed);
    await action('rename-watchlist').click();
    await by('#watchlist-select option:checked').getByText(renamed).waitFor({ state: 'attached' });
    await page.reload();
    await by('#watchlist-select').selectOption(renamed);
    await action('select-watchlist').click();
    await by('#watchlist-instruments').waitFor();
    assert((await by('#watchlist-instruments').inputValue()).includes(example), 'watchlist did not survive reload');
    await by('#watchlist-instruments').fill('');
    await clickAndWait('save-watchlist', '/watchlists/' + encodeURIComponent(renamed), 'PUT');
    await by('#view').getByText('Watchlist is empty', { exact: true }).waitFor();
    await action('delete-watchlist').click();
    await by(`#watchlist-select option[value="${renamed}"]`).waitFor({ state: 'detached' });
    assert(!(await get('/watchlists')).records.some((row) => row.name === renamed), 'deleted watchlist still exists');
    await by('#replay-toggle').click();
    await by('#banner').getByText(/SYNTHETIC REPLAY/).waitFor();
  });

  await group('technical timeframe selection', async () => {
    await visit('technical', '#filter-timeframe');
    await by('#filter-timeframe').selectOption('15m');
    const response = await clickAndWait('apply-filter', '/technical/scanner');
    const rows = (await response.json()).records;
    assert(rows.length > 0 && rows.every((row) => (row.snapshot || row).timeframe === '15m'), 'unexpected technical context');
  });

  await group('financial groups, ranges, missing-state, category, coverage, sector and freshness', async () => {
    await visit('fundamental', '#filter-metric-group');
    const filter = async (metric, options) => {
      await by('#filter-metric').selectOption(metric);
      await by('#filter-metric-state').selectOption(options.state || '');
      await by('#filter-metric-min').fill(options.min || '');
      await by('#filter-metric-max').fill(options.max || '');
      const response = await clickAndWait('apply-filter', '/fundamental/scanner');
      assert(new URL(response.url()).searchParams.get('metric') === metric, `metric filter absent for ${metric}`);
      return (await response.json()).records;
    };
    const cap = await get('/fundamental/metrics');
    assert(cap.records.length === 20 && cap.sectors.includes('industrial'), 'client metric registry or sector catalog incomplete');
    await by('#filter-metric-group').selectOption('Valuation');
    await by('#filter-sector').fill('industrial');
    await by('#filter-market-cap-category').selectOption('SMALL');
    await by('#filter-coverage-min').fill('0.1');
    await by('#filter-freshness').selectOption('FRESH');
    for (const metric of ['pe_relative_to_sector', 'price_to_book', 'dividend_yield']) {
      const rows = await filter(metric, { min: '0.01', max: '100', state: 'VALID' });
      assert(rows.length > 0 && rows.every((row) => row.market_cap_category === 'SMALL' && row.sector === 'industrial' &&
        row.freshness === 'FRESH' && row.metrics[metric].state === 'VALID' && Number(row.metrics[metric].value) >= 0.01 &&
        Number(row.metrics[metric].value) <= 100 && row.ranking.coverage >= 0.1), 'filtered result does not satisfy controls');
      await by('#view').getByRole('columnheader', { name: 'Dividend yield', exact: true }).waitFor();
    }
    await action('clear-filter').click();
    await by('#filter-metric-group').waitFor();
    await by('#filter-metric-group').selectOption('Strength');
    const missing = await filter('interest_coverage', { state: 'MISSING' });
    assert(missing.length > 0 && missing.every((row) => row.metrics.interest_coverage.state === 'MISSING'), 'missing state filter did not narrow records');
    await by('#replay-toggle').click();
    await by('#filter-search').waitFor();
    await by('#filter-search').fill('unapplied draft');
    await by('#filter-search').blur();
    const beforeDirtyPoll = statusRequests;
    await page.clock.fastForward(31_000);
    assert((await by('#filter-search').inputValue()) === 'unapplied draft' && statusRequests === beforeDirtyPoll, 'polling overwrote a changed filter');
    await action('clear-filter').click();
    await by('#filter-search').waitFor();
    const refreshed = waitResponse('/system/status');
    await page.clock.fastForward(31_000);
    assert((await refreshed).ok(), 'clean view did not refresh on its polling interval');
    await by('#filter-freshness').selectOption('STALE');
    const stale = (await (await clickAndWait('apply-filter', '/fundamental/scanner')).json()).records;
    assert(stale.length > 0 && stale.every((row) => row.freshness === 'STALE'), 'stale statement history did not propagate to scanner freshness');
    await by('#view tbody').getByText('STALE', { exact: true }).first().waitFor();
    await by('#replay-toggle').click();
    await by('#banner').getByText(/SYNTHETIC REPLAY/).waitFor();
  });

  await group('company liquidity, ownership denominators, beta and six positioned financial series', async () => {
    await visit('company/' + example, '.financial-charts');
    const detail = (await get(`/fundamental/instruments/${example}?as_of=2025-01-01T00:00:00Z`)).snapshot;
    const row = (label) => by('#view tbody tr').filter({ has: page.getByRole('cell', { name: label, exact: true }) });
    for (const label of ['Market cap', 'P/E', 'Sector P/E', 'P/E vs sector', 'P/B', 'Dividend yield', 'ROE', 'ROCE',
      'Debt / equity', 'Interest cover', 'Current ratio', 'Quick ratio', 'PEG', 'Promoter holding',
      'Pledged / promoter-held shares', 'Pledged / all outstanding shares', 'Stock beta']) {
      await row(label).waitFor();
    }
    const pledge = row('Pledged / promoter-held shares');
    await pledge.getByText('View evidence', { exact: true }).click();
    await pledge.getByText('Denominator · Promoter-held shares', { exact: true }).waitFor();
    await by('#view').getByText(detail.metrics.beta.benchmark, { exact: true }).waitFor();
    assert(detail.metrics.beta.state === 'VALID' && detail.metrics.beta.observations >= 200, 'demo beta lacks aligned observations');
    for (const [frequency, title] of [['annual', 'Three-year financial history'], ['quarterly', 'Three-quarter financial history']]) {
      const panel = by('#view section.panel').filter({ has: page.getByRole('heading', { name: title, exact: true }) });
      for (const [field, label] of [['revenue', 'Revenue'], ['net_profit', 'Net profit'], ['debt', 'Interest-bearing debt']]) {
        const points = detail.financial_history[frequency].series[field];
        const rows = panel.getByRole('region', { name: label + ' history', exact: true }).getByRole('listitem');
        assert(await rows.count() === 3, `${frequency} ${field} should show three reporting slots`);
        for (const [index, point] of points.entries()) {
          const item = rows.nth(index);
          await item.getByText(point.label, { exact: true }).waitFor();
          const value = await item.locator('strong').textContent();
          if (point.state === 'VALID') {
            assert(value.startsWith(Number(point.value).toLocaleString('en-IN', { maximumFractionDigits: 2 })), 'chart amount differs from backend');
            assert(await item.locator('.financial-bar').count() === Number(point.comparable_to_latest), 'chart must respect comparability');
          } else {
            assert(value === '—' && await item.locator('.financial-bar').count() === 0, 'missing observation rendered as a bar or a number');
          }
        }
      }
    }
    for (const timeframe of ['5m', '15m', '60m', '1d']) {
      await by('#view section.panel').filter({ has: page.getByRole('heading', { name: 'Technical detail', exact: true }) })
        .getByRole('cell', { name: timeframe, exact: true }).waitFor();
    }
    await by('.company-opportunities summary').first().click();
    await by('.company-opportunities').getByText('Condition', { exact: true }).first().waitFor();
  });

  await group('settings validation, financial threshold, beta, cap, criteria, reload, history and automatic synchronization', async () => {
    await visit('settings', '#setting-beta_benchmark');
    const before = (await get('/settings/history')).total;
    await by('#setting-beta_min_observations').fill('999');
    await action('save-settings').click();
    await by('#settings-message').getByText(/minimum return count/).waitFor();
    await by('#setting-beta_min_observations').fill('190');
    await by('#setting-beta_lookback_days').fill('360');
    await by('#setting-small_max_crore').fill('400');
    await by('#setting-mid_max_crore').fill('1900');
    await by('#setting-roe_percent_gt').fill('200');
    await clickAndWait('save-settings', '/settings', 'PUT', 422);
    await by('#settings-message').getByText(/screening\.roe_percent_gt/).waitFor();
    await by('#setting-roe_percent_gt').fill('15');
    await by('#setting-roce_percent_gt').fill('16');
    await action('add-criterion').click();
    await by('#criterion-0-metric').selectOption('quarterly.revenue');
    await by('#criterion-0-operator').selectOption('improving');
    await by('#criterion-0-operator').blur();
    await page.clock.fastForward(31_000);
    assert(await by('#criterion-0-operator').inputValue() === 'improving', 'polling overwrote a changed setting');
    assert(await by('#setting-roce_percent_gt').inputValue() === '16', 'polling overwrote unsaved settings');
    const save = await (await clickAndWait('save-settings', '/settings', 'PUT')).json();
    await by('#settings-message').getByText(/Settings saved/).waitFor();
    assert(save.projection_status.opportunity_sync_status === 'CURRENT', 'opportunities did not synchronize');
    await page.reload();
    await by('#setting-beta_min_observations').waitFor();
    assert(await by('#setting-beta_min_observations').inputValue() === '190', 'persisted beta missing after reload');
    assert(await by('#setting-small_max_crore').inputValue() === '400', 'persisted cap cutoffs missing after reload');
    assert(await by('#criterion-0-operator').inputValue() === 'improving', 'persisted criterion missing after reload');
    const history = await get('/settings/history');
    assert(history.total > before && history.records.some((row) => row.current === save.fingerprint), 'configuration history missing');
  });

  await group('strategy profile create and select', async () => {
    const profileName = 'Browser acceptance profile';
    await by('#profile-name').fill(profileName);
    await by('#profile-mode').selectOption('technical');
    await by('#profile-entry').selectOption('5m');
    await by('#profile-confirm').selectOption('15m');
    await by('#profile-broader').selectOption('60m');
    await clickAndWait('save-profile', '/settings', 'PUT');
    await visit('opportunities', '#opportunity-profile');
    await by('#opportunity-profile').selectOption(profileName);
    const response = await clickAndWait('apply-profile', '/opportunities');
    assert(new URL(response.url()).searchParams.get('profile') === profileName, 'selected strategy was not queried');
  });

  await group('alert acknowledgement, signal corrections and retractions, provider and data coverage', async () => {
    await visit('alerts', '#filter-alert-ack');
    const ack = action('ack-alert').first();
    const id = await ack.getAttribute('data-id');
    assert(id, 'no unacknowledged alerts');
    await clickAndWait('ack-alert', '/alerts/' + encodeURIComponent(id) + '/acknowledge', 'POST', 200, ack);
    await by('#view').getByText('ACKNOWLEDGED', { exact: true }).first().waitFor();
    await visit('history', '#filter-history-action');
    await by('#filter-history-action').selectOption('EMIT');
    const rows = await (await clickAndWait('apply-filter', '/technical/history')).json();
    assert(rows.records.length > 0 && rows.records.every((row) => row.action === 'EMIT'), 'signal history filter failed');
    for (const [historyAction, revision] of [['REVISE', 2], ['RETRACT', 3]]) {
      await by('#filter-history-action').selectOption(historyAction);
      await by('#filter-search').fill('SYN-BROWSER-REVISION');
      const entries = (await (await clickAndWait('apply-filter', '/technical/history')).json()).records;
      assert(entries.length > 0 && entries.every((entry) => entry.action === historyAction && entry.cause.revision === revision), 'incorrect canonical revision history');
      await by('#view tbody').getByText(`${entries[0].cause.type} (rev ${revision})`, { exact: true }).first().waitFor();
      if (historyAction === 'RETRACT') await by('#view tbody').getByText('RETRACTED', { exact: true }).first().waitFor();
    }
    await visit('health', '#view section.panel');
    await by('#view').getByRole('heading', { name: 'Provider connections', exact: true }).waitFor();
    await by('#view').getByText('Coverage status', { exact: true }).waitFor();
    const coverage = await get('/data/coverage?as_of=2025-01-01T00:00:00Z');
    assert(coverage, 'missing data coverage');
    const providers = await get('/providers');
    assert(providers.providers.some((provider) => provider.id === 'upstox' && !provider.verified_live), 'misleading authenticated-provider status');
  });

  await group('technical backtest and trade log', async () => {
    await visit('replay', '#backtest-id');
    await by('#backtest-id').fill('SYN-BROWSER-TRADE');
    await by('#backtest-timeframe').selectOption('1d');
    const response = await clickAndWait('run-backtest', '/backtest/run', 'POST');
    assert((await response.json()).trade_count > 0, 'selected fixture produced no simulated trades');
    await by('#backtest-result').getByRole('heading', { name: 'Simulated trade log', exact: true }).waitFor();
    assert(await by('#backtest-result table tbody tr').count() > 0, 'simulated trade log is empty');
  });

  await group('restore initial settings and check network and browser errors', async () => {
    const restore = await page.request.put(apiRoot + '/settings', { data: originalSettings });
    assert(restore.ok(), 'could not restore initial settings');
    assert(JSON.stringify(failures) === JSON.stringify(expectedFailures), `unexpected HTTP failures: ${failures.join(', ')}`);
    assert(exceptions.length === 0, `unexpected browser errors: ${exceptions.join(', ')}`);
    assert(consoleErrors.length === 0, `unexpected console errors: ${consoleErrors.join(', ')}`);
  });
  return { browser: page.context().browser().version(), origin, proven, expectedFailures, unexpectedFailures: failures.filter((failure) => !expectedFailures.includes(failure)), exceptions };
}
