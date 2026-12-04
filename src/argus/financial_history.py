"""Comparable fiscal series over the existing point-in-time observations."""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, localcontext


FIELDS = ('revenue', 'net_profit', 'debt')
_DEBT_COMPONENTS = ('short_term_borrowings', 'long_term_borrowings', 'current_maturities')
_PERIOD_FIELDS = {'revenue', 'net_profit', 'interest_bearing_debt', *_DEBT_COMPONENTS}
_DETAIL_KEYS = ('period_start', 'fiscal_year_end_month', 'fiscal_year', 'quarter',
                'flow_basis', 'reporting_basis', 'publication_date', 'retrieved_at',
                'data_mode', 'source_kind', 'observation_id')
_CURRENCY_UNITS = frozenset({'currency', 'thousand', 'lakhs', 'million', 'crore'})


def _month_end(day: date, shift: int = 0) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + shift, 12)
    return date(year, month + 1, calendar.monthrange(year, month + 1)[1])


@dataclass(frozen=True)
class _Period:
    end: date
    months: int
    year_end_month: int

    @property
    def start(self):
        return _month_end(self.end, -self.months) + timedelta(days=1)

    @property
    def fiscal_year(self):
        return self.end.year + (self.end.month > self.year_end_month)

    @property
    def quarter(self):
        if self.months == 12:
            return None
        return ((self.end.month - self.year_end_month - 1) % 12) // 3 + 1

    @property
    def fiscal_start(self):
        fy_end = date(self.fiscal_year, self.year_end_month, 1)
        return _month_end(fy_end, -12) + timedelta(days=1)

    def prior(self, months):
        return _Period(_month_end(self.end, -months), self.months, self.year_end_month)

    def metadata(self):
        label = f'FY{self.fiscal_year}'
        if self.quarter is not None:
            label += f' Q{self.quarter}'
        return {'period_end': self.end.isoformat(), 'period_start': self.start.isoformat(),
                'fiscal_year': self.fiscal_year, 'quarter': self.quarter, 'label': label}


def _periods(selected, basis, frequency, annual_anchor):
    observed = [(end, item) for (field, end, freq, scope), item in selected.items()
                if field in _PERIOD_FIELDS and scope == basis and freq == frequency]
    if not observed:
        return [], 'No point-in-time observations are available for this reporting frequency.'
    latest = max(end for end, _ in observed)
    if latest != _month_end(latest):
        return [], 'Latest reporting date falls outside a comparable month-end fiscal calendar.'

    declared = [item.get('fiscal_year_end_month') for end, item in observed
                if end == latest and isinstance(item, dict) and item.get('fiscal_year_end_month') is not None]
    if any(type(month) is not int or not 1 <= month <= 12 for month in declared) or len(set(declared)) > 1:
        return [], 'Reporting observations disagree on the latest fiscal year-end.'
    if declared:
        year_end = declared[0]
    elif frequency == 'annual':
        year_end = latest.month
    elif annual_anchor is not None:
        year_end = annual_anchor.year_end_month
    else:
        return [], 'Quarter labels require an observed annual fiscal year-end or explicit calendar metadata.'

    months = 12 if frequency == 'annual' else 3
    if (latest.month - year_end) % months:
        return [], 'Latest reporting date is incompatible with the disclosed fiscal calendar.'
    anchor = _Period(latest, months, year_end)
    try:
        anchor.prior(5 * 12).start
    except (ValueError, OverflowError):
        return [], 'Reporting date cannot anchor comparable fiscal periods.'
    return [anchor.prior(months * count) for count in (2, 1, 0)], ''


def build_financial_history(selected, *, decision, basis, get, allow_debt=True):
    """Build three positioned annual and quarterly periods and their growth metrics.

    ``selected`` and ``get`` come from the canonical snapshot selector. Thus
    rows honor its cutoff, conflict policy and verified-semantics requirement.
    A quarter flow must declare its reporting basis or supply a compatible
    period start. Balance-sheet amounts always describe one reporting date.
    """
    from .fundamental import _Unavailable, _compatible, _date, _result, _timestamp

    def fiscal_metadata(row, period):
        for key, expected in (('fiscal_year_end_month', period.year_end_month),
                              ('fiscal_year', period.fiscal_year), ('quarter', period.quarter)):
            if key in row and row[key] is not None and (type(row[key]) is not int or row[key] != expected):
                raise _Unavailable('INCOMPATIBLE_BASIS', 'Observation uses a different fiscal calendar.')
        if row.get('period_start') is None:
            return None
        try:
            start = _date(row['period_start'])
        except (TypeError, ValueError):
            raise _Unavailable('INVALID', 'Invalid reporting period start.') from None
        if start > period.end:
            raise _Unavailable('INVALID', 'Reporting period start follows its end.')
        return start

    def get_monetary(field, period, frequency):
        item = selected.get((field, period.end, frequency, basis))
        if isinstance(item, dict) and item.get('state') in ('MISSING', 'STALE', 'UNSUPPORTED', 'NOT_APPLICABLE'):
            raise _Unavailable(item['state'], f'{field} is marked {item["state"].lower()}.')
        value, row = get(field, period.end, frequency=frequency)
        currency = row.get('currency')
        if (row.get('unit') not in _CURRENCY_UNITS or not isinstance(currency, str)
                or len(currency) != 3 or not currency.isalpha()):
            raise _Unavailable('INCOMPATIBLE_BASIS', 'An explicit monetary unit and currency are required.')
        return value, row

    def compatible(rows):
        _compatible(rows)
        if len({row.get('reporting_basis') for row in rows}) != 1:
            raise _Unavailable('INCOMPATIBLE_BASIS', 'Observations use different accounting definitions.')
        if len({row.get('data_mode') for row in rows}) != 1:
            raise _Unavailable('INCOMPATIBLE_BASIS', 'Observations use different data modes.')

    def flow(field, period, frequency):
        value, row = get_monetary(field, period, frequency)
        start = fiscal_metadata(row, period)
        flow_basis = row.get('flow_basis')
        if flow_basis not in (None, 'standalone', 'cumulative'):
            raise _Unavailable('UNVERIFIED', 'Flow observation has an unrecognized reporting basis.')
        if frequency == 'annual':
            if start not in (None, period.start):
                raise _Unavailable('INCOMPATIBLE_BASIS', 'Annual flow does not span a comparable fiscal year.')
            return value, [row], 'reported_annual_flow'

        if flow_basis is None:
            if start == period.start:
                flow_basis = 'standalone'
            elif start == period.fiscal_start:
                flow_basis = 'cumulative'
            else:
                raise _Unavailable('UNVERIFIED', 'Standalone or year-to-date quarter-flow basis is required.')
        expected_start = period.fiscal_start if flow_basis == 'cumulative' else period.start
        if start not in (None, expected_start):
            raise _Unavailable('INCOMPATIBLE_BASIS', 'Quarter-flow start is inconsistent with its reporting basis.')
        if flow_basis == 'standalone' or period.quarter == 1:
            return value, [row], 'reported_quarter_flow' if flow_basis == 'standalone' else 'first_quarter_ytd_flow'

        prior = period.prior(3)
        previous, previous_row = get_monetary(field, prior, frequency)
        prior_start = fiscal_metadata(previous_row, prior)
        prior_basis = previous_row.get('flow_basis')
        if (prior.fiscal_year != period.fiscal_year or prior_start not in (None, period.fiscal_start)
                or (prior_basis != 'cumulative' and not (prior.quarter == 1 and prior_basis == 'standalone')
                    and not (prior_basis is None and prior_start == period.fiscal_start))):
            raise _Unavailable('INCOMPATIBLE_BASIS', 'Prior year-to-date flow must use the same fiscal year and reporting basis.')
        compatible([row, previous_row])
        if previous_row.get('source') != row.get('source'):
            raise _Unavailable('INCOMPATIBLE_BASIS', 'Year-to-date flows must have consistent provenance.')
        return value - previous, [row, previous_row], 'difference_of_consecutive_ytd_flows'

    def debt(period, frequency):
        if not allow_debt:
            raise _Unavailable('UNSUPPORTED', 'Interest-bearing debt is not enabled for this sector profile.')
        direct_key = ('interest_bearing_debt', period.end, frequency, basis)
        if direct_key in selected:
            value, row = get_monetary(direct_key[0], period, frequency)
            fiscal_metadata(row, period)
            if value < 0:
                raise _Unavailable('INVALID', 'Interest-bearing debt must be nonnegative.')
            return value, [row], 'reported_interest_bearing_debt'
        observations = [get_monetary(field, period, frequency) for field in _DEBT_COMPONENTS]
        values, inputs = zip(*observations)
        compatible(inputs)
        for row in inputs:
            fiscal_metadata(row, period)
        if min(values) < 0:
            raise _Unavailable('INVALID', 'Borrowing components must be nonnegative.')
        if any(row.get('non_overlapping_components') is not True for row in inputs):
            raise _Unavailable('UNVERIFIED', 'Borrowing component overlap is unresolved.')
        return sum(values), inputs, 'sum_of_nonoverlapping_borrowing_components'

    def result(name, state, period=None, *, value=None, rows=(), method=None, reason='', unit=None):
        item = _result(name, state, value=value, period=period.end if period else None,
                       unit=unit or (rows[0]['unit'] if rows else None), inputs=rows, reason=reason)
        if period:
            item.update(period.metadata())
        item.update(basis=basis, methodology=method, currency=rows[0].get('currency') if rows else None,
                    available_at=max(_timestamp(row['available_at']) for row in rows).isoformat() if rows else None,
                    computed_at=decision.isoformat())
        for detail, row in zip(item['inputs'], rows):
            detail.update({key: row[key] for key in _DETAIL_KEYS if row.get(key) is not None})
        return item

    raw_cache = {}

    def measure(field, period, frequency):
        cache_key = (field, period, frequency)
        if cache_key not in raw_cache:
            raw_cache[cache_key] = debt(period, frequency) if field == 'debt' else flow(field, period, frequency)
        return raw_cache[cache_key]

    def comparison(field, current, prior, frequency):
        try:
            value, inputs, method = measure(field, current, frequency)
            old, old_inputs, old_method = measure(field, prior, frequency)
            if field == 'debt' and method != old_method:
                raise _Unavailable('INCOMPATIBLE_BASIS', 'Interest-bearing debt uses different definitions across periods.')
            compatible([*inputs, *old_inputs])
        except _Unavailable as exc:
            return {'state': exc.state, 'value': None, 'percent': None, 'reason': str(exc)}
        change = value - old
        return {'state': 'VALID', 'value': str(change), 'percent': str((change * 100) / old) if old > 0 else None,
                'reason': '' if old > 0 else 'Percentage change requires a positive prior value.'}

    def build_section(periods, reason, frequency):
        series = {}
        for field in FIELDS:
            items = []
            for period in periods:
                try:
                    value, inputs, method = measure(field, period, frequency)
                    item = result(field, 'VALID', period, value=value, rows=inputs, method=method)
                except _Unavailable as exc:
                    item = result(field, exc.state, period, reason=str(exc))
                change = comparison(field, period, period.prior(period.months), frequency)
                yoy = change if period.months == 12 else comparison(field, period, period.prior(12), frequency)
                item.update(change=change, year_on_year=yoy, change_percent=change['percent'], yoy_percent=yoy['percent'])
                items.append(item)
            latest_valid = next((period for period, item in zip(reversed(periods), reversed(items))
                                 if item['state'] == 'VALID'), None)
            for period, item in zip(periods, items):
                item['comparable_to_latest'] = (item['state'] == 'VALID' and
                                                comparison(field, latest_valid, period, frequency)['state'] == 'VALID')
            series[field] = items
        valid = {field: sum(row['state'] == 'VALID' for row in rows) for field, rows in series.items()}
        return {'periods': [period.metadata() for period in periods], 'series': series, 'basis': basis,
                'coverage': {'expected_periods': 3, 'valid_periods': valid}, 'reason': reason}

    annual, annual_reason = _periods(selected, basis, 'annual', None)
    annual_anchor = annual[-1] if annual else None
    quarterly, quarterly_reason = _periods(selected, basis, 'quarterly', annual_anchor)
    quarterly_anchor = quarterly[-1] if quarterly else None
    history = {'annual': build_section(annual, annual_reason, 'annual'),
               'quarterly': build_section(quarterly, quarterly_reason, 'quarterly')}

    def growth(name, field, anchor, frequency, years=None):
        if anchor is None:
            return result(name, 'INSUFFICIENT_HISTORY', reason='No comparable reporting periods are available.', unit='percent')
        method = 'compound_annual_growth' if years else 'quarter_over_quarter_growth'
        try:
            # Require each consecutive period so fiscal changes and intermediate
            # gaps cannot masquerade as a comparable multi-year series.
            periods = [anchor.prior(12 * step) for step in range(years, -1, -1)] if years else [anchor.prior(3), anchor]
            observed = [measure(field, period, frequency) for period in periods]
            inputs = [row for _, rows, _ in observed for row in rows]
            compatible(inputs)
            first, last = observed[0][0], observed[-1][0]
            if first <= 0 or (years and last <= 0):
                raise _Unavailable('INVALID', 'Growth needs a positive prior value and CAGR needs positive endpoints.')
            with localcontext() as context:
                context.prec = 34
                rate = ((last / first) ** (Decimal(1) / years) - 1) if years else (last - first) / first
                percentage = rate * 100
            item = result(name, 'VALID', anchor, value=percentage, rows=inputs, method=method, unit='percent')
            item['growth_intervals'] = years or 1
            return item
        except _Unavailable as exc:
            state = 'INSUFFICIENT_HISTORY' if exc.state == 'MISSING' else exc.state
            return result(name, state, anchor, reason=str(exc), method=method, unit='percent')

    metrics = {}
    for field, label in (('revenue', 'revenue'), ('net_profit', 'profit')):
        for years in (3, 5):
            name = f'{label}_cagr_{years}y'
            metrics[name] = growth(name, field, annual_anchor, 'annual', years)
        name = f'quarterly_{label}_growth'
        metrics[name] = growth(name, field, quarterly_anchor, 'quarterly')
    return history, metrics
