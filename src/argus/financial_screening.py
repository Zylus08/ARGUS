"""Optional client criteria applied to existing point-in-time snapshots."""

from datetime import datetime
from decimal import Decimal, InvalidOperation
from operator import ge, gt, le, lt

from .metric_registry import CLIENT_GROUPS


def history_series(snapshot, identity):
    frequency, field = identity.split('.', 1)
    return snapshot.get('financial_history', {}).get(frequency, {}).get('series', {}).get(field, [])


def client_metric_coverage(snapshot):
    metrics = snapshot.get('metrics', {})
    groups = {}
    for group_id, _, identities, _, _ in CLIENT_GROUPS:
        primary = identities[0]
        if '.' in primary:
            rows = history_series(snapshot, primary)
            groups[group_id] = len(rows) == 3 and all(row.get('comparable_to_latest') is True for row in rows)
        else:
            groups[group_id] = all(metrics.get(metric, {}).get('state') == 'VALID' for metric in identities)
    valid = sum(groups.values())
    return {'valid_groups': valid, 'total_groups': len(groups),
            'ratio': str(Decimal(valid) / len(groups)), 'groups': groups}


def market_cap_category(snapshot, config):
    item = snapshot.get('metrics', {}).get('market_cap', {})
    policy = config.market_cap
    if policy is None or item.get('state') != 'VALID' or item.get('unit') != 'crore':
        return None
    value = _value(item)
    if value is None:
        return None
    if value <= policy.small_max_crore:
        return 'SMALL'
    if value <= policy.mid_max_crore:
        return 'MID'
    return 'LARGE'


def _value(row):
    if row.get('state') != 'VALID' or row.get('value') is None:
        return None
    try:
        value = Decimal(str(row['value']))
        return value if value.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _available(row, decision, max_age):
    inputs = row.get('inputs') or []
    times = [item.get('available_at') for item in inputs]
    times = [value for value in times if value]
    if not times and row.get('available_at'):
        times = [row['available_at']]
    try:
        instants = [datetime.fromisoformat(str(value).replace('Z', '+00:00')) for value in times]
        if not instants or any(instant.tzinfo is None or instant > decision for instant in instants):
            return False
        return (decision - max(instants)).total_seconds() <= max_age * 86400
    except (TypeError, ValueError):
        return False


def apply_metric_criteria(snapshot, config, screen):
    criteria = config.screening.metric_criteria
    if not criteria or screen.get('verdict') == 'UNSUPPORTED':
        return screen
    decision = datetime.fromisoformat(snapshot['as_of'].replace('Z', '+00:00'))
    metrics = snapshot.get('metrics', {})
    extra = []
    for criterion in criteria:
        name, operator = criterion.metric, criterion.operator
        if operator in {'descriptive', 'disabled'}:
            continue
        state, passed, value = 'MISSING', None, None
        if operator == 'minimum_coverage':
            value = Decimal(client_metric_coverage(snapshot)['ratio'])
            state, passed = 'VALID', value >= criterion.threshold
        elif operator in {'improving', 'declining'}:
            rows = history_series(snapshot, name)
            values = [_value(row) for row in rows]
            if len(values) == 3 and all(value is not None for value in values) and all(
                row.get('comparable_to_latest') is True for row in rows
            ):
                latest = max(rows, key=lambda row: row.get('period_end') or '')
                if _available(latest, decision, config.freshness.fundamentals_days):
                    chronological = [_value(row) for row in sorted(rows, key=lambda row: row['period_end'])]
                    compare = lt if operator == 'improving' else gt
                    state, passed = 'VALID', all(compare(left, right) for left, right in zip(chronological, chronological[1:]))
                else:
                    state = 'STALE'
        else:
            row = metrics.get('pe_relative_to_sector' if operator == 'below_sector' else name, {})
            state = row.get('state', 'MISSING')
            value = _value(row)
            if value is not None:
                if row.get('freshness') in ('STALE', 'UNVERIFIED'):
                    state = row['freshness']
                elif not _available(row, decision, config.freshness.fundamentals_days):
                    state = 'STALE'
                elif operator == 'between':
                    passed = criterion.threshold <= value <= criterion.maximum
                elif operator == 'positive':
                    passed = value > 0
                elif operator == 'negative':
                    passed = value < 0
                elif operator == 'below_sector':
                    passed = value < 1
                else:
                    passed = {'gt': gt, 'ge': ge, 'lt': lt, 'le': le}[operator](value, criterion.threshold)
        extra.append({'metric': name, 'operator': operator, 'state': state, 'passed': passed,
                      'value': str(value) if value is not None else None,
                      'threshold': str(criterion.threshold) if criterion.threshold is not None else None,
                      'maximum': str(criterion.maximum) if criterion.maximum is not None else None,
                      'reason': 'Configured client metric comparison.' if passed is not None else 'Required observations are unavailable, stale or incompatible.'})
    verdict = screen['verdict']
    if verdict == 'FAIL' or any(item['passed'] is False for item in extra):
        verdict = 'FAIL'
    elif any(item['passed'] is None for item in extra):
        verdict = 'INSUFFICIENT'
    return {**screen, 'verdict': verdict, 'criteria': [*screen.get('criteria', []), *extra]}
