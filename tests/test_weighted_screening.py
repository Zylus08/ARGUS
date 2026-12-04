from datetime import datetime, timezone
from decimal import Decimal

from argus.config import AppConfig, FundamentalPolicies, RankingConfig, ScreeningConfig
from argus.financial_fixtures import SYNTHETIC_SCREENING_POLICIES, synthetic_observations
from argus.fundamental import compute_metrics
from argus.fundamental_service import ingest_financial_observations, screen_for_config
from argus.opportunities import evaluate_fundamentals_map
from argus.product import fundamentals
from argus.storage import Store


AS_OF = datetime(2025, 1, 1, tzinfo=timezone.utc)


def config(*, mode='weighted', score=95, coverage=Decimal('0.8'), policies=True):
    return AppConfig(screening=ScreeningConfig(mode=mode, weighted_score_min=score),
                     fundamental_policies=FundamentalPolicies(**(SYNTHETIC_SCREENING_POLICIES if policies else {})),
                     ranking=RankingConfig(minimum_coverage=coverage))


def observations():
    rows = synthetic_observations('A')
    next(row for row in rows if row['field'] == 'promoter_holding')['value'] = '5'
    return rows


def test_weighted_threshold_is_explicit_and_uses_fixed_category_weights():
    snapshot = compute_metrics(observations(), as_of=AS_OF, sector='industrial')
    strict, _ = screen_for_config(snapshot, config(mode='strict'))
    weighted, ranking = screen_for_config(snapshot, config(score=95))
    assert strict['verdict'] == 'FAIL'
    # Ownership has 10% weight split equally between two criteria: one failure costs 5 points.
    assert Decimal(ranking['score']) == Decimal('95')
    assert weighted['verdict'] == 'PASS' and weighted['mode'] == 'weighted'
    assert screen_for_config(snapshot, config(score=96))[0]['verdict'] == 'FAIL'
    assert screen_for_config(snapshot, config(score=None))[0]['verdict'] == 'INSUFFICIENT'
    assert screen_for_config(snapshot, config(coverage=None))[0]['verdict'] == 'INSUFFICIENT'
    assert screen_for_config(snapshot, config(policies=False))[0]['verdict'] == 'INSUFFICIENT'


def test_weighted_screen_is_consistent_in_persistence_and_read_paths(tmp_path):
    path = tmp_path / 'weighted.sqlite'
    settings = config(score=95)
    with Store(path) as store:
        with store.transaction():
            store.put_instrument({'id': 'A', 'data_mode': 'SYNTHETIC', 'sector': 'industrial'})
            store.put_record('settings', 'current', settings.model_dump(mode='json'))
        outcome = ingest_financial_observations(store, 'A', observations(), as_of=AS_OF, sector='industrial', config=settings)
        assert outcome['verdict'] == 'PASS'
        assert evaluate_fundamentals_map(store, now=AS_OF, config=settings)['A']['screen']['verdict'] == 'PASS'
    result = fundamentals(path, evaluation_at=AS_OF)
    assert result['records'][0]['screen']['verdict'] == 'PASS'
    assert result['records'][0]['screen']['mode'] == 'weighted'


def test_weighted_screen_does_not_pass_without_required_coverage_or_sector_policy():
    rows = [row for row in observations() if row['field'] not in ('promoter_holding', 'institutional_ownership')]
    snapshot = compute_metrics(rows, as_of=AS_OF, sector='industrial')
    screen, ranking = screen_for_config(snapshot, config(score=0, coverage=Decimal('0.95')))
    assert ranking['state'] == 'INSUFFICIENT' and screen['verdict'] == 'INSUFFICIENT'
    bank = compute_metrics(observations(), as_of=AS_OF, sector='bank')
    screen, ranking = screen_for_config(bank, config(score=0))
    assert ranking['state'] == 'UNSUPPORTED' and screen['verdict'] == 'UNSUPPORTED'


def test_unset_weighted_threshold_preserves_historical_configuration_fingerprint():
    import hashlib
    import json
    historical = AppConfig().model_dump(mode='json')
    del historical['screening']['weighted_score_min']
    del historical['hidden_alert_categories']
    del historical['screening']['metric_criteria']
    del historical['beta']
    del historical['market_cap']
    encoded = json.dumps(historical, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    expected = hashlib.sha256(encoded.encode()).hexdigest()
    assert AppConfig().fingerprint() == expected
    assert config(mode='strict', score=None).fingerprint() != config(mode='strict', score=50).fingerprint()
