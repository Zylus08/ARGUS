from datetime import date, datetime, timedelta, timezone
from math import sqrt
from statistics import covariance, stdev, variance

import pytest

from argus.market_risk import _calculate, compute_market_risk, store_synthetic_benchmark
from argus.storage import Store
from argus.temporal import expected_intervals, fixture_calendar


def _bar(instrument, interval, price, *, revision=1, availability=None, basis='SPLIT_ADJUSTED', **extra):
    return {'instrument_id': instrument, 'timeframe': '1d', 'session_id': interval['session_id'],
            'start': interval['start'].isoformat(), 'end': interval['end'].isoformat(),
            'available_at': (availability or interval['end']).isoformat(), 'open': price,
            'high': price, 'low': price, 'close': price, 'volume': None, 'source': 'fixture',
            'data_mode': 'SYNTHETIC', 'adjustment_basis': basis, 'revision': revision,
            'finalized': True, **extra}


def _seed(store, *, stock_prices=(100, 120, 96, 134.4, 120.96), bench_prices=(100, 110, 99, 118.8, 112.86),
          absent=(), closed_days=(), basis='SPLIT_ADJUSTED'):
    sessions = fixture_calendar(date(2025, 1, 6), date(2025, 1, 10))
    intervals = expected_intervals(sessions, '1d', 'STOCK')
    with store.transaction():
        for instrument in ('STOCK', 'NIFTY 50'):
            store.put_instrument({'id': instrument, 'data_mode': 'SYNTHETIC'})
        for session in sessions:
            if session.trading_date not in closed_days:
                store.put_record('market_session', session.session_id, session.model_dump(mode='json'))
        for name, prices in [('STOCK', stock_prices), ('NIFTY 50', bench_prices)]:
            for index, (interval, price) in enumerate(zip(intervals, prices)):
                if (name, index) not in absent and interval['start'].date() not in closed_days:
                    store.put_candle(_bar(name, interval, price, basis=basis))
    return intervals


def test_beta_and_volatility_match_independent_sample_statistics(tmp_path):
    with Store(tmp_path / 'statistics.sqlite') as db:
        intervals = _seed(db)
        as_of = intervals[-1]['end']
        start_hits = _calculate.cache_info().hits
        values = compute_market_risk(db, 'STOCK', as_of=as_of, min_observations=4)
        repeated = compute_market_risk(db, 'STOCK', as_of=as_of + timedelta(seconds=1), min_observations=4)
        assert _calculate.cache_info().hits == start_hits + 1
    x, y = [0.1, -0.1, 0.2, -0.05], [0.2, -0.2, 0.4, -0.1]
    expected = covariance(x, y) / variance(x)
    beta = values['beta']
    assert repeated['beta']['value'] == beta['value']
    assert repeated['beta']['computation_time'] != beta['computation_time']
    assert beta['state'] == 'VALID'
    assert float(beta['value']) == pytest.approx(expected)
    assert beta['observations'] == 4 and beta['coverage'] == 1
    assert beta['benchmark'] == 'NIFTY 50'
    assert beta['period_start'] == '2025-01-06' and beta['period_end'] == '2025-01-10'
    assert beta['return_frequency'] == 'daily' and beta['return_type'] == 'simple'
    assert beta['adjustment_basis'] == 'SPLIT_ADJUSTED'
    assert beta['available_at'] == as_of.isoformat()
    assert len(beta['inputs']) == 2
    assert float(values['annualized_volatility']['value']) == pytest.approx(stdev(y) * sqrt(252) * 100)
    assert values['52_week_high']['value'] is None


def test_beta_does_not_bridge_missing_or_unpublished_benchmark_session(tmp_path):
    with Store(tmp_path / 'gap.sqlite') as db:
        intervals = _seed(db, absent={('NIFTY 50', 2)})
        as_of = intervals[-1]['end']
        beta = compute_market_risk(db, 'STOCK', as_of=as_of, min_observations=3)['beta']
        assert beta['state'] == 'INSUFFICIENT_HISTORY'
        assert beta['observations'] == 2 and beta['expected_observations'] == 4 and beta['coverage'] == .5
        assert beta['value'] is None
        later = as_of + timedelta(hours=1)
        with db.transaction():
            db.put_candle(_bar('NIFTY 50', intervals[2], 99, availability=later))
        assert compute_market_risk(db, 'STOCK', as_of=as_of, min_observations=3)['beta'] == beta
        result = compute_market_risk(db, 'STOCK', as_of=later, min_observations=3)['beta']
        assert result['state'] == 'VALID' and result['observations'] == 4
        assert float(result['value']) == pytest.approx(2.0)


def test_beta_does_not_infer_an_unrecorded_calendar_date_is_a_holiday(tmp_path):
    with Store(tmp_path / 'calendar.sqlite') as db:
        intervals = _seed(db, closed_days={date(2025, 1, 8)})
        beta = compute_market_risk(db, 'STOCK', as_of=intervals[-1]['end'], min_observations=3)['beta']
    assert beta['state'] == 'INSUFFICIENT_HISTORY'
    assert beta['observations'] == 2


def test_beta_rejects_zero_variance_incompatible_and_unverified_adjustments(tmp_path):
    with Store(tmp_path / 'flat.sqlite') as db:
        intervals = _seed(db, bench_prices=(100,) * 5)
        beta = compute_market_risk(db, 'STOCK', as_of=intervals[-1]['end'], min_observations=4)['beta']
    assert beta['state'] == 'INVALID' and 'variance' in beta['reason'] and beta['value'] is None
    with Store(tmp_path / 'adjustments.sqlite') as db:
        intervals = _seed(db)
        as_of = intervals[-1]['end']
        with db.transaction():
            db.put_candle(_bar('NIFTY 50', intervals[-1], 112.86, revision=2, basis='TOTAL_RETURN_ADJUSTED'))
        beta = compute_market_risk(db, 'STOCK', as_of=as_of, min_observations=4)['beta']
    assert beta['state'] == 'INCOMPATIBLE_BASIS' and beta['value'] is None
    with Store(tmp_path / 'unverified.sqlite') as db:
        intervals = _seed(db, basis='UNVERIFIED')
        beta = compute_market_risk(db, 'STOCK', as_of=intervals[-1]['end'], min_observations=4)['beta']
    assert beta['state'] == 'UNVERIFIED' and beta['value'] is None


def test_latest_eligible_revision_controls_beta_and_discontinuity_is_rejected(tmp_path):
    with Store(tmp_path / 'revision.sqlite') as db:
        intervals = _seed(db)
        before = intervals[-1]['end']
        after = before + timedelta(minutes=1)
        with db.transaction():
            db.put_candle(_bar('STOCK', intervals[-1], 134.4, revision=2, availability=after))
        prior = compute_market_risk(db, 'STOCK', as_of=before, min_observations=4)['beta']
        updated = compute_market_risk(db, 'STOCK', as_of=after, min_observations=4)['beta']
        expected = covariance([.1, -.1, .2, -.05], [.2, -.2, .4, 0]) / variance([.1, -.1, .2, -.05])
        assert float(prior['value']) == pytest.approx(2.0)
        assert float(updated['value']) == pytest.approx(expected)
        assert updated['inputs'][0]['revision_digest'] != prior['inputs'][0]['revision_digest']
        with db.transaction():
            db.put_candle(_bar('STOCK', intervals[-1], 70, revision=3, availability=after,
                               corporate_action_discontinuity=True))
        final = compute_market_risk(db, 'STOCK', as_of=after, min_observations=4)['beta']
    assert final['state'] == 'INVALID' and final['value'] is None


def test_synthetic_benchmark_and_52_week_extrema_use_canonical_coverage(tmp_path):
    sessions = fixture_calendar(date(2024, 1, 1), date(2024, 12, 31))
    intervals = expected_intervals(sessions, '1d', 'STOCK')
    as_of = datetime(2024, 12, 31, 23, 0, tzinfo=timezone.utc)
    with Store(tmp_path / 'one-year.sqlite') as db:
        with db.transaction():
            db.put_instrument({'id': 'STOCK', 'data_mode': 'SYNTHETIC'})
            for session in sessions:
                db.put_record('market_session', session.session_id, session.model_dump(mode='json'))
            for index, interval in enumerate(intervals):
                db.put_candle(_bar('STOCK', interval, index + 100, basis='fixture-unadjusted'))
        store_synthetic_benchmark(db, sessions)
        values = compute_market_risk(db, 'STOCK', as_of=as_of)
        assert values['beta']['state'] == 'VALID'
        assert values['beta']['adjustment_basis'] == 'SYNTHETIC_NO_CORPORATE_ACTIONS'
        assert values['52_week_high']['state'] == 'VALID' and float(values['52_week_high']['value']) == 361
        assert values['52_week_low']['state'] == 'VALID' and float(values['52_week_low']['value']) == 102
        assert db.db.execute('SELECT COUNT(*) FROM memberships').fetchone()[0] == 0
