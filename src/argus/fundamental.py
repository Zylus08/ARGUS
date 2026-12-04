"""Point-in-time, provider-independent fundamental metrics and strict screening.

Values are computed only from explicitly verified, compatible observations.
This module does not access a provider, guess missing fields or forecast returns.
The provisional definitions live in reports/M0/09_FUNDAMENTAL_METRIC_DICTIONARY.md.
"""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
import re

FINANCIAL_SECTORS = {'bank', 'banking', 'banks', 'nbfc', 'insurer', 'insurance'}
FINANCIAL_UNSUPPORTED = {'roe', 'roce', 'operating_profit_margin', 'net_profit_margin',
                         'revenue_cagr', 'eps_growth', 'debt_to_equity',
                         'interest_coverage', 'operating_cash_flow', 'free_cash_flow', 'debt',
                         'revenue_yoy', 'eps_cagr', 'cash_conversion', 'capital_expenditure',
                         'current_ratio', 'quick_ratio', 'cash_ratio', 'roa', 'revenue_cagr_3y',
                         'profit_cagr_3y', 'profit_cagr_5y', 'revenue_cagr_5y',
                         'quarterly_revenue_growth', 'quarterly_profit_growth'}
METRICS = ('roe', 'roce', 'operating_profit_margin', 'net_profit_margin', 'revenue_cagr',
           'eps_growth', 'operating_cash_flow', 'debt_to_equity', 'interest_coverage',
           'free_cash_flow', 'pe', 'peg', 'promoter_holding', 'institutional_ownership', 'debt',
           'revenue_yoy', 'eps_cagr', 'cash_conversion', 'capital_expenditure',
           'fii_holding', 'dii_holding', 'mutual_fund_ownership', 'promoter_pledging',
           'market_cap', 'sector_pe', 'pe_relative_to_sector', 'price_to_book', 'dividend_yield',
           'current_ratio', 'quick_ratio', 'cash_ratio', 'promoter_pledging_outstanding',
           'revenue_cagr_3y', 'revenue_cagr_5y', 'profit_cagr_3y', 'profit_cagr_5y',
           'quarterly_revenue_growth', 'quarterly_profit_growth', 'roa')
_RATIOS = {'roe', 'roce', 'operating_profit_margin', 'net_profit_margin', 'revenue_cagr',
           'eps_growth', 'promoter_holding', 'institutional_ownership', 'revenue_yoy', 'eps_cagr',
           'fii_holding', 'dii_holding', 'mutual_fund_ownership', 'promoter_pledging',
           'promoter_pledging_outstanding', 'dividend_yield', 'roa', 'revenue_cagr_3y',
           'profit_cagr_3y', 'profit_cagr_5y', 'revenue_cagr_5y',
           'quarterly_revenue_growth', 'quarterly_profit_growth'}
_CASH = {'operating_cash_flow', 'free_cash_flow', 'debt', 'capital_expenditure', 'market_cap'}
_OWNERSHIP = {'promoter_holding','institutional_ownership','fii_holding','dii_holding','mutual_fund_ownership',
              'promoter_pledging','promoter_pledging_outstanding'}
_LIQUIDITY = {'current_ratio', 'quick_ratio', 'cash_ratio'}
_MARKET_VALUATION = {'pe', 'peg', 'market_cap', 'sector_pe', 'pe_relative_to_sector',
                     'price_to_book', 'dividend_yield'}
_CLIENT_METHODS = {
    'market_cap': 'Total outstanding equity shares multiplied by the compatible per-share market price.',
    'pe': 'Market price per share divided by trailing twelve-month diluted earnings per share.',
    'pe_relative_to_sector': 'Stock P/E divided by a documented sector benchmark with comparable methodology and date.',
    'price_to_book': 'Market price per share divided by compatible common book equity per share.',
    'dividend_yield': 'Trailing twelve-month eligible cash dividends per share divided by market price per share times 100.',
    'current_ratio': 'Current assets divided by current liabilities at the same reporting period.',
    'quick_ratio': 'Cash and equivalents, short-term marketable investments and eligible receivables divided by current liabilities.',
    'cash_ratio': 'Cash and equivalents and short-term marketable investments divided by current liabilities.',
    'promoter_pledging': 'Pledged promoter shares divided by total promoter-held shares times 100.',
    'promoter_pledging_outstanding': 'Pledged promoter shares divided by total outstanding equity shares times 100.',
    'roa': 'Annual net profit divided by average opening and closing assets times 100.',
}
_OBSERVATION_METADATA = (
    'non_overlapping_components', 'forecast_horizon', 'category_definition', 'denominator_type',
    'source_endpoint', 'endpoint', 'observation_id', 'adjustment_basis', 'share_class',
    'methodology', 'effective_at', 'sector', 'coverage_complete', 'period_start', 'market_cap_kind',
    'fiscal_year_end_month', 'fiscal_year', 'quarter', 'flow_basis', 'reporting_basis', 'source_kind',
    'publication_date', 'retrieved_at',
)

_FIELD_ALIASES = {
    'revenue': 'revenue',
    'sales': 'revenue',
    'net_sales': 'revenue',
    'total_revenue': 'revenue',
    'revenue_from_operations': 'revenue',
    'operating_revenue': 'revenue',
    'operating_profit': 'operating_profit',
    'operating_income': 'operating_profit',
    'net_profit': 'net_profit',
    'net_income': 'net_profit',
    'pat': 'net_profit',
    'profit_after_tax': 'net_profit',
    'net_income_common': 'net_income_common',
    'net_profit_common': 'net_income_common',
    'profit_attributable_to_owners': 'net_income_common',
    'common_equity': 'common_equity',
    'shareholders_equity': 'common_equity',
    'total_common_equity': 'common_equity',
    'total_equity': 'total_equity',
    'equity': 'total_equity',
    'ebit': 'ebit',
    'pbit': 'ebit',
    'total_assets': 'total_assets',
    'current_liabilities': 'current_liabilities',
    'total_current_liabilities': 'current_liabilities',
    'short_term_borrowings': 'short_term_borrowings',
    'short_term_debt': 'short_term_borrowings',
    'long_term_borrowings': 'long_term_borrowings',
    'long_term_debt': 'long_term_borrowings',
    'current_maturities': 'current_maturities',
    'current_maturities_of_long_term_debt': 'current_maturities',
    'interest_expense': 'interest_expense',
    'finance_costs': 'interest_expense',
    'interest_cost': 'interest_expense',
    'operating_cash_flow': 'operating_cash_flow',
    'cash_from_operating_activity': 'operating_cash_flow',
    'cfo': 'operating_cash_flow',
    'capital_expenditure_outflow': 'capital_expenditure_outflow',
    'capex_outflow': 'capital_expenditure_outflow',
    'capital_expenditure': 'capital_expenditure_outflow',
    'capex': 'capital_expenditure_outflow',
    'adjusted_diluted_eps': 'adjusted_diluted_eps',
    'diluted_eps_adjusted': 'adjusted_diluted_eps',
    'diluted_ttm_eps': 'diluted_ttm_eps',
    'ttm_diluted_eps': 'diluted_ttm_eps',
    'price_per_share': 'price_per_share',
    'cmp': 'price_per_share',
    'current_price': 'price_per_share',
    'close_price': 'price_per_share',
    'forecast_eps_growth_percent': 'forecast_eps_growth_percent',
    'expected_eps_growth_percent': 'forecast_eps_growth_percent',
    'promoter_holding': 'promoter_holding',
    'promoter_percent': 'promoter_holding',
    'institutional_ownership': 'institutional_ownership',
    'institutional_percent': 'institutional_ownership',
    'fii_holding': 'fii_holding',
    'fii_percent': 'fii_holding',
    'dii_holding': 'dii_holding',
    'dii_percent': 'dii_holding',
    'mutual_fund_ownership': 'mutual_fund_ownership',
    'mf_holding': 'mutual_fund_ownership',
    'promoter_pledging': 'promoter_pledging',
    'pledged_promoter_percent': 'promoter_pledging',
    **{field: field for field in (
        'market_cap_reported', 'outstanding_equity_shares', 'pe_reported', 'sector_pe',
        'price_to_book_reported', 'book_value_per_share', 'dividend_yield_reported',
        'ttm_cash_dividends_per_share', 'current_assets', 'cash_and_equivalents',
        'short_term_marketable_investments', 'eligible_receivables', 'pledged_promoter_shares',
        'promoter_held_shares', 'promoter_pledging_outstanding', 'interest_bearing_debt',
    )},
    'total_current_assets': 'current_assets',
}

_MONETARY_UNIT_ALIASES = {
    'currency': ('currency', Decimal('1')),
    'inr': ('currency', Decimal('1')),
    'rs': ('currency', Decimal('1')),
    'thousand': ('thousand', Decimal('1000')),
    'thousands': ('thousand', Decimal('1000')),
    'k': ('thousand', Decimal('1000')),
    'lakh': ('lakhs', Decimal('100000')),
    'lakhs': ('lakhs', Decimal('100000')),
    'lac': ('lakhs', Decimal('100000')),
    'lacs': ('lakhs', Decimal('100000')),
    'million': ('million', Decimal('1000000')),
    'millions': ('million', Decimal('1000000')),
    'mn': ('million', Decimal('1000000')),
    'crore': ('crore', Decimal('10000000')),
    'crores': ('crore', Decimal('10000000')),
    'cr': ('crore', Decimal('10000000')),
    'inr crore': ('crore', Decimal('10000000')),
    'inr_crore': ('crore', Decimal('10000000')),
}

_UNSCALED_UNIT_ALIASES = {
    'percent': 'percent',
    '%': 'percent',
    'pct': 'percent',
    'ratio': 'ratio',
    'x': 'ratio',
    'multiple': 'ratio',
    'currency_per_share': 'currency_per_share',
    'inr_per_share': 'currency_per_share',
    'per_share': 'currency_per_share',
    'shares': 'shares',
}

_MONTH_NAMES = {
    'jan': 1, 'january': 1, 'feb': 2, 'february': 2, 'mar': 3, 'march': 3,
    'apr': 4, 'april': 4, 'may': 5, 'jun': 6, 'june': 6, 'jul': 7, 'july': 7,
    'aug': 8, 'august': 8, 'sep': 9, 'sept': 9, 'september': 9,
    'oct': 10, 'october': 10, 'nov': 11, 'november': 11, 'dec': 12, 'december': 12,
}

_VALID_STATES = {'VALID', 'MISSING', 'INVALID', 'STALE', 'INSUFFICIENT_HISTORY', 'NOT_APPLICABLE', 'UNSUPPORTED', 'UNVERIFIED'}
_VALID_DATA_MODES = {'SYNTHETIC', 'HISTORICAL_REPLAY', 'AUTHORIZED_HISTORICAL', 'AUTHORIZED_LIVE', 'UNAVAILABLE'}
_CRITERION_METRIC = {
    'roe': 'roe',
    'roce': 'roce',
    'revenue_cagr': 'revenue_cagr',
    'debt_to_equity': 'debt_to_equity',
    'interest_coverage': 'interest_coverage',
    'free_cash_flow': 'free_cash_flow',
    'operating_profit_margin_trend': 'operating_profit_margin',
    'net_profit_margin_trend': 'net_profit_margin',
    'eps_growth_policy': 'eps_growth',
    'operating_cash_flow_policy': 'operating_cash_flow',
    'reasonable_pe': 'pe',
    'reasonable_peg': 'peg',
    'promoter_ownership': 'promoter_holding',
    'institutional_ownership': 'institutional_ownership',
}


def _format_decimal(value: Decimal) -> str:
    normalized = value.normalize()
    if normalized == 0:
        return '0'
    return format(normalized, 'f')


def _parse_fiscal_period(raw_period, *, frequency: str, fiscal_year_end_month: int | None = 3) -> date:
    """Parse explicit fiscal period strings into canonical month-end dates."""
    if isinstance(raw_period, datetime):
        raise ValueError('period_end must be a fiscal date or period string, not datetime')
    if isinstance(raw_period, date):
        return raw_period
    if not isinstance(raw_period, str) or not raw_period.strip():
        raise ValueError('period_end is required')
    text = raw_period.strip()
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        return date.fromisoformat(text)
    if re.fullmatch(r'\d{4}-\d{2}', text):
        year, month = (int(part) for part in text.split('-'))
        if not 1 <= month <= 12:
            raise ValueError('invalid month in fiscal period')
        return date(year, month, calendar.monthrange(year, month)[1])
    mon_match = re.fullmatch(r'([A-Za-z]+)[\s,\-]+(\d{4})', text)
    if mon_match:
        month = _MONTH_NAMES.get(mon_match.group(1).casefold())
        year = int(mon_match.group(2))
        if month is None:
            raise ValueError('unknown month in fiscal period')
        return date(year, month, calendar.monthrange(year, month)[1])
    fy_span = re.fullmatch(r'FY[\s\-]?(\d{2}|\d{4})[\-/](\d{2}|\d{4})', text, flags=re.IGNORECASE)
    if fy_span:
        if frequency == 'quarterly' or fiscal_year_end_month is None:
            raise ValueError('fiscal year label is ambiguous for this frequency or calendar')
        start_raw, end_raw = fy_span.group(1), fy_span.group(2)
        start_year = int(start_raw) if len(start_raw) == 4 else (2000 + int(start_raw) if int(start_raw) <= 50 else 1900 + int(start_raw))
        end_year = int(end_raw) if len(end_raw) == 4 else (start_year // 100) * 100 + int(end_raw)
        if end_year != start_year + 1:
            raise ValueError('invalid fiscal year span')
        return date(end_year, fiscal_year_end_month, calendar.monthrange(end_year, fiscal_year_end_month)[1])
    fy_match = re.fullmatch(r'FY[\s\-]?(\d{2}|\d{4})', text, flags=re.IGNORECASE)
    if fy_match:
        if frequency == 'quarterly' or fiscal_year_end_month is None:
            raise ValueError('fiscal year label is ambiguous for this frequency or calendar')
        raw_year = fy_match.group(1)
        year = int(raw_year) if len(raw_year) == 4 else (2000 + int(raw_year) if int(raw_year) <= 50 else 1900 + int(raw_year))
        return date(year, fiscal_year_end_month, calendar.monthrange(year, fiscal_year_end_month)[1])
    raise ValueError(f'ambiguous or invalid fiscal period: {raw_period!r}')


def _active_sector_profile(sector, sector_profiles):
    """Return enabled metric set for a financial sector if explicitly vetted, else None."""
    label = str(sector or '').strip().casefold()
    if not sector_profiles or label in ('', 'unknown', 'unverified'):
        return None
    for profile in sector_profiles:
        if isinstance(profile, dict):
            p_sector = profile.get('sector', '')
            enabled = bool(profile.get('enabled', False))
            supported = tuple(profile.get('supported_metrics') or ())
        else:
            p_sector = getattr(profile, 'sector', '')
            enabled = bool(getattr(profile, 'enabled', False))
            supported = tuple(getattr(profile, 'supported_metrics', ()) or ())
        if str(p_sector).strip().casefold() == label:
            if enabled and supported:
                return {str(m).strip().casefold() for m in supported if str(m).strip()}
            return None
    return None


def normalize_financial_observations(
    raw_rows,
    *,
    instrument_id: str,
    source: str,
    data_mode: str = 'SYNTHETIC',
    retrieved_at=None,
    target_unit: str = 'crore',
) -> dict:
    """Normalize raw/provider financial rows into canonical ``compute_metrics`` observations.

    Converts monetary amounts into ``target_unit`` (default ``'crore'``) using
    exact Decimal arithmetic while keeping ``'percent'``, ``'ratio'``,
    ``'currency_per_share'``, and ``'shares'`` unscaled. Missing ``available_at``
    is never guessed: it sets ``state='UNVERIFIED'`` and
    ``availability_status='MISSING'`` with an explicit warning so PIT selection
    excludes the observation. Unmapped fields or ambiguous/invalid periods are
    placed in ``rejected``.
    """
    if not isinstance(instrument_id, str) or not instrument_id.strip():
        raise ValueError('instrument_id must be a nonempty string')
    if not isinstance(source, str) or not source.strip():
        raise ValueError('source must be a nonempty string')
    if data_mode not in _VALID_DATA_MODES:
        raise ValueError(f'unsupported data_mode: {data_mode!r}')
    target_key = str(target_unit or '').strip().lower()
    if target_key not in _MONETARY_UNIT_ALIASES:
        raise ValueError(f'unsupported target_unit: {target_unit!r}')
    canonical_target_unit, target_scale = _MONETARY_UNIT_ALIASES[target_key]
    retrieved_iso = _timestamp(retrieved_at).isoformat() if retrieved_at is not None else None

    observations = []
    rejected = []
    warnings = []
    unverified_count = 0

    for row in raw_rows:
        if not isinstance(row, dict):
            rejected.append({'row': row, 'reason': 'observation row must be a mapping'})
            continue
        row_iid = row.get('instrument_id')
        if row_iid is not None and str(row_iid).strip() != instrument_id:
            rejected.append({'row': row, 'reason': 'instrument_id mismatch'})
            continue
        raw_field = row.get('field') if row.get('field') is not None else row.get('source_field')
        if not isinstance(raw_field, str) or not raw_field.strip():
            rejected.append({'row': row, 'reason': 'missing source field'})
            continue
        alias_key = raw_field.strip().lower().replace(' ', '_').replace('-', '_')
        canonical_field = _FIELD_ALIASES.get(alias_key)
        if canonical_field is None:
            rejected.append({'row': row, 'reason': f'unmapped source field: {raw_field}'})
            continue
        source_field = str(row.get('source_field') or raw_field)

        frequency = str(row.get('frequency') or '').strip().lower()
        if frequency not in ('annual', 'quarterly', 'ttm', 'current'):
            rejected.append({'row': row, 'reason': f'invalid frequency: {row.get("frequency")!r}'})
            continue

        basis = str(row.get('basis') if row.get('basis') is not None else row.get('consolidation') or '').strip().lower()
        if basis not in ('consolidated', 'standalone'):
            rejected.append({'row': row, 'reason': f'invalid basis: {row.get("basis")!r}'})
            continue

        raw_period = row.get('period_end') if row.get('period_end') is not None else row.get('fiscal_period_end')
        fy_month = row.get('fiscal_year_end_month', 3)
        try:
            if fy_month is not None and (type(fy_month) is not int or not 1 <= fy_month <= 12):
                raise ValueError('fiscal_year_end_month must be an integer from 1 to 12')
            period_end = _parse_fiscal_period(raw_period, frequency=frequency, fiscal_year_end_month=fy_month)
            period_start = _date(row['period_start']) if row.get('period_start') is not None else None
            if period_start and period_start > period_end:
                raise ValueError('period_start must not follow period_end')
            fiscal_year = row.get('fiscal_year')
            if fiscal_year is not None and (type(fiscal_year) is not int or not 1000 <= fiscal_year <= 9999):
                raise ValueError('fiscal_year must be a four-digit end year')
            quarter = row.get('quarter')
            if quarter is not None and (type(quarter) is not int or not 1 <= quarter <= 4):
                raise ValueError('quarter must be an integer from 1 to 4')
            flow_basis = row.get('flow_basis')
            if flow_basis is not None:
                flow_basis = str(flow_basis).strip().casefold()
                if flow_basis not in ('standalone', 'cumulative'):
                    raise ValueError('flow_basis must be standalone or cumulative')
        except (TypeError, ValueError) as exc:
            rejected.append({'row': row, 'reason': str(exc)})
            continue

        raw_unit = str(row.get('unit') or '').strip().lower()
        if not raw_unit:
            rejected.append({'row': row, 'reason': 'unit is required'})
            continue
        is_monetary = raw_unit in _MONETARY_UNIT_ALIASES
        is_unscaled = raw_unit in _UNSCALED_UNIT_ALIASES
        if not is_monetary and not is_unscaled:
            rejected.append({'row': row, 'reason': f'unsupported unit: {row.get("unit")!r}'})
            continue

        raw_currency = row.get('currency')
        if raw_currency is None and raw_unit.startswith('inr'):
            raw_currency = 'INR'
        currency = str(raw_currency).strip().upper() if raw_currency not in (None, '') else None
        if (is_monetary or _UNSCALED_UNIT_ALIASES.get(raw_unit) == 'currency_per_share') and (not currency or len(currency) != 3):
            rejected.append({'row': row, 'reason': 'monetary observations require a 3-letter currency code'})
            continue

        raw_state = str(row.get('state') or 'VALID').strip().upper()
        if raw_state not in _VALID_STATES:
            rejected.append({'row': row, 'reason': f'invalid observation state: {raw_state!r}'})
            continue

        raw_value = row.get('value')
        converted_value = None
        original_value = None
        if raw_value is not None:
            try:
                num = _number(raw_value)
            except ValueError as exc:
                rejected.append({'row': row, 'reason': f'invalid value: {exc}'})
                continue
            original_value = _format_decimal(num)
            if is_monetary:
                _, source_scale = _MONETARY_UNIT_ALIASES[raw_unit]
                with localcontext() as ctx:
                    ctx.prec = 34
                    scaled = (num * source_scale) / target_scale
                converted_value = _format_decimal(scaled)
                canonical_unit = canonical_target_unit
            else:
                converted_value = _format_decimal(num)
                canonical_unit = _UNSCALED_UNIT_ALIASES[raw_unit]
        else:
            if raw_state == 'VALID':
                rejected.append({'row': row, 'reason': 'VALID observation requires a numeric value'})
                continue
            canonical_unit = canonical_target_unit if is_monetary else _UNSCALED_UNIT_ALIASES[raw_unit]

        raw_available = row.get('available_at')
        if raw_available in (None, ''):
            available_at = None
            availability_status = 'MISSING'
            warnings.append(f'{canonical_field}: availability time missing')
        else:
            try:
                available_dt = _timestamp(raw_available)
            except ValueError as exc:
                rejected.append({'row': row, 'reason': f'invalid available_at: {exc}'})
                continue
            available_at = available_dt.isoformat()
            availability_status = 'PRESENT'
            if period_end > available_dt.date() and canonical_field != 'forecast_eps_growth_percent':
                warnings.append(f'{canonical_field}: period ends after reported availability')
                raw_state = 'INVALID'

        semantics_verified = row.get('semantics_verified') is True
        revision = row.get('revision') if row.get('revision') is not None else row.get('revision_id')
        if revision == '':
            revision = None

        if availability_status == 'MISSING':
            effective_state = raw_state if raw_state in ('MISSING', 'INVALID', 'UNSUPPORTED', 'NOT_APPLICABLE') else 'UNVERIFIED'
        elif not semantics_verified or revision is None:
            effective_state = raw_state if raw_state in ('MISSING', 'INVALID', 'UNSUPPORTED', 'NOT_APPLICABLE') else 'UNVERIFIED'
            if not semantics_verified:
                warnings.append(f'{canonical_field}: semantics_verified is not True')
            if revision is None:
                warnings.append(f'{canonical_field}: revision identity missing')
        else:
            effective_state = raw_state

        if effective_state == 'UNVERIFIED':
            unverified_count += 1

        normalized = {
            'instrument_id': instrument_id,
            'field': canonical_field,
            'source_field': source_field,
            'period_end': period_end.isoformat(),
            'frequency': frequency,
            'basis': basis,
            'currency': currency,
            'unit': canonical_unit,
            'original_unit': str(row.get('unit')),
            'state': effective_state,
            'value': converted_value,
            'original_value': original_value,
            'available_at': available_at,
            'availability_status': availability_status,
            'revision': revision,
            'source': str(row.get('source') or source),
            'data_mode': str(row.get('data_mode') or data_mode),
            'semantics_verified': semantics_verified,
        }
        if retrieved_iso is not None:
            normalized['retrieved_at'] = retrieved_iso
        for optional_key in _OBSERVATION_METADATA:
            if optional_key in row and row[optional_key] is not None:
                normalized[optional_key] = row[optional_key]
        if period_start is not None:
            normalized['period_start'] = period_start.isoformat()
        if flow_basis is not None:
            normalized['flow_basis'] = flow_basis
        observations.append(normalized)

    return {
        'instrument_id': instrument_id,
        'source': source,
        'data_mode': data_mode,
        'target_unit': canonical_target_unit,
        'retrieved_at': retrieved_iso,
        'observations': observations,
        'rejected': rejected,
        'warnings': warnings,
        'summary': {
            'input_count': len(observations) + len(rejected),
            'normalized_count': len(observations),
            'unverified_count': unverified_count,
            'rejected_count': len(rejected),
        },
    }


def _requires_financial_policy(sector):
    """Conservatively flag known and broad financial labels for manual policy."""
    label=str(sector or '').strip().casefold()
    if label in ('', 'unknown', 'unverified'):
        return True
    return any(fragment in label for fragment in ('bank', 'nbfc', 'financial', 'finance', 'insur'))


def _timestamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError('aware information-availability timestamp required')
    return value.astimezone(timezone.utc)


def _number(value):
    if isinstance(value, bool) or value is None:
        raise ValueError('finite number required')
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError('finite number required') from None
    if not number.is_finite():
        raise ValueError('finite number required')
    return number


def _date(value):
    if isinstance(value, datetime):
        raise ValueError('period_end must be a fiscal date')
    if isinstance(value, date):
        return value
    return date.fromisoformat(value)


class _Unavailable(Exception):
    def __init__(self, state, reason):
        super().__init__(reason)
        self.state = state


def _result(name, state, *, value=None, period=None, unit=None, inputs=(), reason=''):
    evidence = []
    for row in inputs:
        item = dict(field=row['field'], period_end=_date(row['period_end']).isoformat(),
                    available_at=_timestamp(row['available_at']).isoformat(),
                    revision=row.get('revision'), source=row.get('source'),
                    source_field=row.get('source_field', row['field']),
                    basis=row.get('basis'), currency=row.get('currency'), unit=row.get('unit'),
                    frequency=row.get('frequency'), category_definition=row.get('category_definition'),
                    denominator_type=row.get('denominator_type'))
        for key in ('adjustment_basis', 'share_class', 'methodology', 'effective_at', 'sector',
                    'coverage_complete', 'period_start', 'market_cap_kind', 'source_kind',
                    'data_mode', 'retrieved_at', 'publication_date', 'forecast_horizon',
                    'fiscal_year', 'quarter', 'flow_basis', 'reporting_basis', 'non_overlapping_components',
                    'original_unit', 'original_value'):
            if row.get(key) is not None:
                item[key] = row[key]
        evidence.append(item)
    return {
        'metric': name,
        'state': state,
        'value': str(value) if value is not None else None,
        'unit': unit or ('percent' if name in _RATIOS else 'currency' if name in _CASH else 'ratio'),
        'period_end': period.isoformat() if period else None,
        'inputs': evidence,
        'reason': reason,
    }


def _compatible(items, *, dimensions=('basis', 'currency', 'unit', 'frequency')):
    for dim in dimensions:
        values = {item.get(dim) for item in items}
        if None in values or '' in values or len(values) != 1:
            raise _Unavailable('INCOMPATIBLE_BASIS', f'Inputs have missing or incompatible {dim}.')


def _select(observations, as_of):
    """Select the latest eligible publication for each field/period/frequency.

    Missing availability never becomes an implicit filing date. Identically timed
    conflicting revisions are rejected rather than selected using an opaque ID.
    """
    groups = defaultdict(list)
    warnings = []
    for item in observations:
        try:
            field = item['field']
            period = _date(item['period_end'])
            frequency = str(item['frequency']).lower()
            if not field or frequency not in ('annual', 'quarterly', 'ttm', 'current'):
                raise ValueError('invalid observation identity')
            if not item.get('available_at'):
                warnings.append(f'{field}: availability time missing')
                continue
            available = _timestamp(item['available_at'])
            if period > available.date() and field != 'forecast_eps_growth_percent':
                warnings.append(f'{field}: period ends after reported availability')
                continue
            if available > as_of or (item.get('ingested_at') and _timestamp(item['ingested_at']) > as_of):
                continue
            groups[(field, period, frequency, item.get('basis'))].append((available, item))
        except (KeyError, ValueError, TypeError):
            warnings.append('invalid observation identity or timestamp')
    selected = {}
    for key, candidates in groups.items():
        latest = max(x[0] for x in candidates)
        versions = [item for when, item in candidates if when == latest]
        if len(versions) > 1 and any(item != versions[0] for item in versions[1:]):
            selected[key] = _Unavailable('UNVERIFIED', 'Conflicting observations share the latest availability time.')
        else:
            selected[key] = versions[0]
    return selected, warnings


def compute_metrics(observations, *, as_of, sector='unknown', basis='consolidated', sector_profiles=None):
    """Compute an as-of fundamental snapshot from normalized observation dicts.

    Monetary amounts must already have matching currency/scale and consolidated
    basis. Observations require explicit verified semantics, source, publication
    timestamp and revision identity. EPS growth uses split-adjusted diluted EPS;
    capital expenditure must be a positive-outflow field. No stale fallback.
    """
    observations = list(observations)
    identifiers = {item.get('instrument_id') for item in observations}
    if len(identifiers) > 1:
        raise ValueError('observations must belong to one instrument and use consistent identity metadata')
    instrument_id = next(iter(identifiers), None)
    if instrument_id is not None and (not isinstance(instrument_id, str) or not instrument_id.strip()):
        raise ValueError('instrument_id must be a nonempty string')
    decision = _timestamp(as_of)
    if basis not in ('consolidated', 'standalone'):
        raise ValueError('basis must be consolidated or standalone')
    selected, warnings = _select(observations, decision)
    annual_dates = sorted({period for field, period, freq, scope in selected if freq == 'annual' and scope == basis})
    latest = annual_dates[-1] if annual_dates else None
    financial = _requires_financial_policy(sector)
    active_profile = _active_sector_profile(sector, sector_profiles) if financial else None

    def get(field, period=None, frequency='annual'):
        if period is None:
            dates = sorted(p for f, p, freq, scope in selected if f == field and freq == frequency and scope == basis)
            if not dates:
                raise _Unavailable('MISSING', f'{field} is unavailable.')
            period = dates[-1]
        item = selected.get((field, period, frequency, basis))
        if item is None:
            if any(f == field and p == period and freq == frequency for f,p,freq,_ in selected):
                raise _Unavailable('INCOMPATIBLE_BASIS', f'{field} exists only on another reporting basis.')
            raise _Unavailable('MISSING', f'{field} missing for {period}.')
        if isinstance(item, _Unavailable):
            raise item
        if item.get('state') == 'UNVERIFIED':
            raise _Unavailable('UNVERIFIED', f'{field} is marked unverified.')
        if item.get('state') != 'VALID':
            state = item.get('state')
            raise _Unavailable(state if state in _VALID_STATES else 'INVALID', f'{field} is not marked valid.')
        if item.get('semantics_verified') is not True or not item.get('source') or item.get('revision') is None:
            raise _Unavailable('UNVERIFIED', f'{field} semantics, source or revision is unverified.')
        try:
            value = _number(item.get('value'))
        except ValueError as exc:
            raise _Unavailable('INVALID', f'{field}: {exc}') from None
        return value, item

    def require_period():
        if latest is None:
            raise _Unavailable('INSUFFICIENT_HISTORY', 'No available annual fiscal period.')
        return latest

    def previous(period, years=1):
        try:
            year = period.year - years
            day = period.day
            if day == calendar.monthrange(period.year, period.month)[1]:
                day = calendar.monthrange(year, period.month)[1]
            return period.replace(year=year, day=day)
        except ValueError:
            raise _Unavailable('INSUFFICIENT_HISTORY', 'Comparable fiscal endpoint not available.') from None

    def inputs_for(fields, period, frequency='annual'):
        pairs = [get(field, period, frequency) for field in fields]
        _compatible([x[1] for x in pairs])
        return [x[0] for x in pairs], [x[1] for x in pairs]

    def ratio(numerator, denominator, multiplier=Decimal(1)):
        if denominator <= 0:
            raise _Unavailable('INVALID', 'Denominator must be positive.')
        return multiplier * numerator / denominator

    def market_price():
        value, row = get('price_per_share', frequency='current')
        if value <= 0 or row.get('unit') != 'currency_per_share' or not row.get('currency'):
            raise _Unavailable('INVALID', 'Market price must be a positive amount per share with an explicit currency.')
        return value, row

    def compatible_shares(rows):
        _compatible(rows, dimensions=('basis', 'adjustment_basis', 'share_class'))

    def reported_ratio(field, *, allow_zero=False):
        value, row = get(field, frequency='current')
        if row.get('unit') != ('percent' if field == 'dividend_yield_reported' else 'ratio'):
            raise _Unavailable('INCOMPATIBLE_BASIS', 'Reported ratio has incompatible units.')
        if value < 0 or (value == 0 and not allow_zero):
            raise _Unavailable('INVALID', 'Reported ratio must have a meaningful nonnegative value.')
        if not isinstance(row.get('methodology'), str) or not row['methodology'].strip():
            raise _Unavailable('UNVERIFIED', 'Reported ratio methodology is not established.')
        if row.get('effective_at') is None:
            raise _Unavailable('UNVERIFIED', 'Reported ratio effective timestamp is missing.')
        try:
            effective = _timestamp(row['effective_at'])
            if effective > _timestamp(row['available_at']) or effective.date() != _date(row['period_end']):
                raise ValueError
        except (ValueError, TypeError):
            raise _Unavailable('INVALID', 'Reported ratio effective timestamp is incompatible with its period.') from None
        return value, row

    def balance_period(fields):
        dates = [(p, f) for field, p, f, scope in selected
                 if field in fields and f in ('annual', 'quarterly') and scope == basis]
        if not dates:
            raise _Unavailable('MISSING', 'No eligible balance sheet period is available.')
        return max(dates, key=lambda pair: (pair[0], pair[1] == 'quarterly'))

    def book_per_share(price_row):
        try:
            book, book_row = get('book_value_per_share', frequency='current')
        except _Unavailable as exc:
            if exc.state != 'MISSING':
                raise
        else:
            compatible_shares([price_row, book_row])
            _compatible([price_row, book_row], dimensions=('currency', 'unit'))
            if _date(book_row['period_end']) > _date(price_row['period_end']):
                raise _Unavailable('INCOMPATIBLE_BASIS', 'Book value applies after the price date.')
            return book, [book_row]
        period, frequency = balance_period({'common_equity'})
        equity, equity_row = get('common_equity', period, frequency)
        shares, shares_row = get('outstanding_equity_shares', period, frequency)
        if period > _date(price_row['period_end']):
            raise _Unavailable('INCOMPATIBLE_BASIS', 'Book value applies after the price date.')
        compatible_shares([price_row, equity_row, shares_row])
        _compatible([price_row, equity_row], dimensions=('currency',))
        units = _MONETARY_UNIT_ALIASES.get(str(equity_row.get('unit') or '').casefold())
        if not units or shares_row.get('unit') != 'shares':
            raise _Unavailable('INCOMPATIBLE_BASIS', 'Book value requires monetary equity and a count of common shares.')
        return ratio(equity * units[1], shares), [equity_row, shares_row]

    def ownership_value(name, period=None):
        if name in ('promoter_pledging', 'promoter_pledging_outstanding'):
            denominator = 'promoter_shares' if name == 'promoter_pledging' else 'total_outstanding_shares'
            denominator_field = 'promoter_held_shares' if name == 'promoter_pledging' else 'outstanding_equity_shares'
            if period is None:
                dates = [p for field, p, f, scope in selected
                         if field in (name, 'pledged_promoter_shares') and f == 'quarterly' and scope == basis]
                if dates:
                    period = max(dates)
            try:
                value, row = get(name, period, frequency='quarterly')
            except _Unavailable as exc:
                if exc.state != 'MISSING' or (name, period, 'quarterly', basis) in selected:
                    raise
                pledged, pledged_row = get('pledged_promoter_shares', period, frequency='quarterly')
                held, held_row = get(denominator_field, _date(pledged_row['period_end']), frequency='quarterly')
                compatible_shares([pledged_row, held_row])
                if any(r.get('unit') != 'shares' for r in (pledged_row, held_row)) or not 0 <= pledged <= held:
                    raise _Unavailable('INVALID', 'Pledged shares must be a subset of the stated share count.')
                return ratio(pledged, held, Decimal(100)), [pledged_row, held_row]
        else:
            value, row = get(name, period, frequency='quarterly')
            denominator = 'total_outstanding_shares'
        if row.get('unit') != 'percent' or not 0 <= value <= 100:
            raise _Unavailable('INVALID', 'Ownership must be a percentage between 0 and 100.')
        if not row.get('category_definition') or row.get('denominator_type') != denominator:
            raise _Unavailable('UNVERIFIED', f'Ownership category and denominator ({denominator}) must be explicit.')
        return value, [row]

    def calculate(name, period):
        percent = Decimal(100)
        if name in ('roe', 'roce', 'roa'):
            prior = previous(period)
            if name == 'roe':
                (income, eq_end), end_rows = inputs_for(('net_income_common', 'common_equity'), period)
                eq_start, opening = get('common_equity', prior)
                _compatible(end_rows + [opening])
                return ratio(income, (eq_start + eq_end)/2, percent), end_rows + [opening]
            if name == 'roa':
                (income, assets_end), end_rows = inputs_for(('net_profit', 'total_assets'), period)
                assets_start, opening = get('total_assets', prior)
                _compatible(end_rows + [opening])
                return ratio(income, (assets_start + assets_end)/2, percent), end_rows + [opening]
            (ebit, assets_end, liabilities_end), end_rows = inputs_for(('ebit','total_assets','current_liabilities'), period)
            (assets_start, liabilities_start), opening = inputs_for(('total_assets','current_liabilities'), prior)
            _compatible(end_rows + opening)
            return ratio(ebit, ((assets_start-liabilities_start)+(assets_end-liabilities_end))/2, percent), end_rows+opening
        if name in ('operating_profit_margin','net_profit_margin'):
            numerator = 'operating_profit' if name == 'operating_profit_margin' else 'net_profit'
            (profit,revenue), rows = inputs_for((numerator,'revenue'), period)
            return ratio(profit,revenue,percent), rows
        if name in ('revenue_cagr','eps_growth','revenue_yoy','eps_cagr'):
            field = 'revenue' if name in ('revenue_cagr','revenue_yoy') else 'adjusted_diluted_eps'
            years = 5 if name in ('revenue_cagr','eps_cagr') else 1
            periods = [previous(period, n) for n in range(years,-1,-1)]
            pairs = [get(field,p) for p in periods]
            _compatible([x[1] for x in pairs])
            beginning, end = pairs[0][0], pairs[-1][0]
            if beginning <= 0 or (years > 1 and end <= 0):
                raise _Unavailable('INVALID', 'Growth requires a positive base and CAGR requires positive endpoints.')
            with localcontext() as ctx:
                ctx.prec = 34
                value = ((end/beginning) ** (Decimal(1)/years)-1)*percent if years > 1 else ((end-beginning)/beginning)*percent
            return value,[x[1] for x in pairs]
        if name == 'operating_cash_flow':
            value,row=get('operating_cash_flow',period)
            _compatible([row])
            return value,[row]
        if name == 'capital_expenditure':
            value,row=get('capital_expenditure_outflow',period)
            if value < 0: raise _Unavailable('INVALID','Capital expenditure outflow must be nonnegative.')
            return value,[row]
        if name == 'cash_conversion':
            (cash,profit),rows=inputs_for(('operating_cash_flow','net_profit'),period)
            return ratio(cash,profit),rows
        if name in ('debt_to_equity','debt'):
            fields=('short_term_borrowings','long_term_borrowings','current_maturities')
            if name == 'debt_to_equity': fields += ('total_equity',)
            if ('interest_bearing_debt', period, 'annual', basis) in selected:
                reported_fields = ('interest_bearing_debt', 'total_equity') if name == 'debt_to_equity' else ('interest_bearing_debt',)
                amounts, rows = inputs_for(reported_fields, period)
                debt = amounts[0]
                if debt < 0:
                    raise _Unavailable('INVALID', 'Interest-bearing debt must be nonnegative.')
            else:
                amounts, rows = inputs_for(fields, period)
                short, long, current = amounts[:3]
                if min(short, long, current) < 0:
                    raise _Unavailable('INVALID', 'Borrowing components must be nonnegative.')
                if any(o.get('non_overlapping_components') is not True for o in rows[:3]):
                    raise _Unavailable('UNVERIFIED', 'Borrowing component overlap is unresolved.')
                debt = short + long + current
            return (ratio(debt, amounts[-1]) if name == 'debt_to_equity' else debt), rows
        if name == 'interest_coverage':
            (ebit,interest),rows=inputs_for(('ebit','interest_expense'),period)
            return ratio(ebit,interest),rows
        if name == 'free_cash_flow':
            (ocf,capex),rows=inputs_for(('operating_cash_flow','capital_expenditure_outflow'),period)
            if capex < 0:
                raise _Unavailable('INVALID', 'Capital expenditure outflow must be nonnegative.')
            return ocf-capex,rows
        if name == 'pe':
            try:
                price, price_row = market_price()
                eps, eps_row = get('diluted_ttm_eps', frequency='ttm')
            except _Unavailable as exc:
                if exc.state != 'MISSING':
                    raise
                value, row = reported_ratio('pe_reported')
                return value, [row]
            _compatible([price_row,eps_row], dimensions=('basis','currency','unit'))
            if any(row.get('adjustment_basis') or row.get('share_class') for row in (price_row, eps_row)):
                compatible_shares([price_row, eps_row])
            price_date, eps_date = (_date(row['period_end']) for row in (price_row, eps_row))
            if not 0 <= (price_date - eps_date).days <= 366:
                raise _Unavailable('INCOMPATIBLE_BASIS', 'TTM earnings period is incompatible with the market price date.')
            return ratio(price,eps),[price_row,eps_row]
        if name == 'peg':
            pe,pe_rows=calculate('pe',period)
            growth,growth_row=get('forecast_eps_growth_percent',frequency='current')
            if pe <= 0 or growth <= 0: raise _Unavailable('INVALID', 'PEG requires positive P/E and forecast growth.')
            if growth_row.get('unit') != 'percent' or not growth_row.get('forecast_horizon'):
                raise _Unavailable('UNVERIFIED','Forecast growth unit or horizon is not established.')
            if pe_rows[0]['field'] == 'pe_reported' and pe_rows[0]['methodology'] != 'ttm_diluted_eps':
                raise _Unavailable('INCOMPATIBLE_BASIS', 'PEG requires a trailing diluted P/E and a disclosed forecast horizon.')
            return pe/growth,pe_rows+[growth_row]
        if name in ('sector_pe', 'pe_relative_to_sector'):
            benchmark, sector_row = reported_ratio('sector_pe')
            sector_label = str(sector_row.get('sector') or '').strip().casefold()
            if sector_label in ('', 'unknown', 'unverified') or sector_label != str(sector).strip().casefold():
                raise _Unavailable('INCOMPATIBLE_BASIS', 'The documented benchmark must match the company sector.')
            if name == 'sector_pe':
                return benchmark, [sector_row]
            stock, stock_rows = calculate('pe', period)
            stock_method = stock_rows[0].get('methodology') if stock_rows[0]['field'] == 'pe_reported' else 'ttm_diluted_eps'
            same_observation_date = _date(stock_rows[0]['period_end']) == _date(sector_row['period_end'])
            if stock_method != sector_row['methodology'] or not same_observation_date:
                raise _Unavailable('INCOMPATIBLE_BASIS', 'Stock and sector P/E must share methodology and observation date.')
            if stock_rows[0]['field'] == 'pe_reported' and _timestamp(stock_rows[0]['effective_at']) != _timestamp(sector_row['effective_at']):
                raise _Unavailable('INCOMPATIBLE_BASIS', 'Reported stock and sector P/E must share an effective instant.')
            return ratio(stock, benchmark), stock_rows + [sector_row]
        if name == 'market_cap':
            try:
                amount, row = get('market_cap_reported', frequency='current')
            except _Unavailable as exc:
                if exc.state != 'MISSING':
                    raise
            else:
                monetary_unit = _MONETARY_UNIT_ALIASES.get(str(row.get('unit') or '').casefold())
                if amount <= 0 or not monetary_unit or row.get('currency') != 'INR':
                    raise _Unavailable('INVALID', 'Reported market cap must be a positive INR amount.')
                if row.get('market_cap_kind') != 'total_equity':
                    raise _Unavailable('UNVERIFIED', 'Reported amount must identify total equity market capitalisation.')
                return amount * monetary_unit[1] / Decimal(10_000_000), [row]
            price, price_row = market_price()
            shares, shares_row = get('outstanding_equity_shares', _date(price_row['period_end']), frequency='current')
            compatible_shares([price_row, shares_row])
            if shares <= 0 or shares_row.get('unit') != 'shares' or price_row.get('currency') != 'INR':
                raise _Unavailable('INVALID', 'Market cap requires positive outstanding shares and an INR share price.')
            return price * shares / Decimal(10_000_000), [price_row, shares_row]
        if name == 'price_to_book':
            try:
                price, price_row = market_price()
                book, book_rows = book_per_share(price_row)
            except _Unavailable as exc:
                if exc.state != 'MISSING':
                    raise
                value, reported = reported_ratio('price_to_book_reported')
                return value, [reported]
            return ratio(price, book), [price_row] + book_rows
        if name == 'dividend_yield':
            try:
                price, price_row = market_price()
                dividend, dividend_row = get('ttm_cash_dividends_per_share', _date(price_row['period_end']), frequency='ttm')
            except _Unavailable as exc:
                if exc.state != 'MISSING':
                    raise
                value, reported = reported_ratio('dividend_yield_reported', allow_zero=True)
                if reported['methodology'] != 'trailing_12_month_cash_dividends' or reported.get('coverage_complete') is not True:
                    raise _Unavailable('UNVERIFIED', 'Reported yield requires verified trailing cash dividend coverage.')
                return value, [reported]
            compatible_shares([price_row, dividend_row])
            _compatible([price_row, dividend_row], dimensions=('currency', 'unit'))
            if dividend_row.get('coverage_complete') is not True:
                raise _Unavailable('UNVERIFIED', 'Complete trailing cash dividend coverage is required.')
            end = _date(dividend_row['period_end'])
            if end.year < 2:
                raise _Unavailable('INVALID', 'Dividend period does not support a trailing year.')
            prior_day = min(end.day, calendar.monthrange(end.year - 1, end.month)[1])
            expected_start = end.replace(year=end.year - 1, day=prior_day) + timedelta(days=1)
            try:
                if _date(dividend_row.get('period_start')) != expected_start:
                    raise ValueError
            except (TypeError, ValueError):
                raise _Unavailable('UNVERIFIED', 'Dividend observation does not cover the trailing twelve months.') from None
            if dividend < 0:
                raise _Unavailable('INVALID', 'Cash dividends per share must be nonnegative.')
            return ratio(dividend, price, percent), [price_row, dividend_row]
        if name in _LIQUIDITY:
            components = {
                'current_ratio': ('current_assets',),
                'quick_ratio': ('cash_and_equivalents', 'short_term_marketable_investments', 'eligible_receivables'),
                'cash_ratio': ('cash_and_equivalents', 'short_term_marketable_investments'),
            }[name]
            relevant = set(components) | {'current_assets', 'current_liabilities'}
            period, frequency = balance_period(relevant)
            amounts, rows = inputs_for(components + ('current_liabilities',), period, frequency)
            if any(value < 0 for value in amounts[:-1]):
                raise _Unavailable('INVALID', 'Liquidity numerator components must be nonnegative.')
            if len(components) > 1 and any(row.get('non_overlapping_components') is not True for row in rows[:-1]):
                raise _Unavailable('UNVERIFIED', 'Liquid asset components must be verified as non-overlapping.')
            return ratio(sum(amounts[:-1]), amounts[-1]), rows
        if name in _OWNERSHIP:
            return ownership_value(name)
        raise _Unavailable('UNSUPPORTED','Metric not supported.')

    def build(name, period):
        if financial and name in FINANCIAL_UNSUPPORTED:
            if active_profile is None:
                return _result(name,'UNSUPPORTED',period=period,reason='Vetted financial-sector policy is not configured.')
            if name not in active_profile:
                return _result(name,'UNSUPPORTED',period=period,reason=f'Metric {name} is not enabled in the configured sector profile.')
        try:
            if period is None and name not in (_MARKET_VALUATION | _OWNERSHIP | _LIQUIDITY):
                require_period()
            value,rows = calculate(name,period)
            unit = 'crore' if name == 'market_cap' else rows[0].get('unit') if name in _CASH else None
            effective_period = _date(rows[0]['period_end']) if name in (_MARKET_VALUATION | _OWNERSHIP | _LIQUIDITY) else period
            result = _result(name, 'VALID', value=value, period=effective_period, unit=unit, inputs=rows)
            if name == 'market_cap':
                result['value_inr'] = _format_decimal(value * Decimal(10_000_000))
                result['market_cap_kind'] = 'total_equity'
            if name in ('promoter_pledging', 'promoter_pledging_outstanding'):
                result['denominator_type'] = 'promoter_shares' if name == 'promoter_pledging' else 'total_outstanding_shares'
            if name in ('sector_pe', 'pe_relative_to_sector'):
                result['benchmark'] = {key: rows[-1][key] for key in ('sector', 'effective_at', 'methodology', 'source')}
            if name == 'peg':
                result['methodology'] = 'Trailing diluted P/E divided by forecast EPS growth in percentage points.'
                result['forecast_horizon'] = rows[-1]['forecast_horizon']
            if name in _MARKET_VALUATION:
                if rows[0]['field'].endswith('_reported') or name == 'sector_pe':
                    result['calculation'] = 'REPORTED'
                    result.setdefault('methodology', rows[0].get('methodology') or 'Reported total issuer market capitalisation.')
                elif name != 'pe_relative_to_sector':
                    result['calculation'] = 'DERIVED'
            return result
        except _Unavailable as exc:
            return _result(name,exc.state,period=period,reason=str(exc))
    from .financial_history import build_financial_history
    history, growth_metrics = build_financial_history(
        selected, decision=decision, basis=basis, get=get,
        allow_debt=not financial or (active_profile is not None and 'debt' in active_profile),
    )
    metrics = {}
    for name in METRICS:
        if name in growth_metrics and (not financial or (active_profile is not None and name in active_profile)):
            metrics[name] = growth_metrics[name]
        else:
            metrics[name] = build(name, latest)
    for name, result in metrics.items():
        inputs = result.get('inputs') or []
        availability = [_timestamp(row['available_at']) for row in inputs if row.get('available_at')]
        as_available = max(availability, default=None)
        result.setdefault('available_at', as_available.isoformat() if as_available else None)
        result.setdefault('computed_at', decision.isoformat())
        result.setdefault('age_seconds', (decision - as_available).total_seconds() if as_available else None)
        result.setdefault('basis', basis)
        result.setdefault('currency', inputs[0].get('currency') if name in _CASH and inputs else None)
        result.setdefault('coverage', 1 if result['state'] == 'VALID' else 0)
        result.setdefault('sector_applicability', 'UNSUPPORTED' if result['state'] == 'UNSUPPORTED' else 'APPLICABLE')
        result.setdefault('calculation', 'DERIVED' if result['state'] == 'VALID' else None)
        if name in _CLIENT_METHODS:
            result.setdefault('methodology', _CLIENT_METHODS[name])
    trend_fields=('revenue','net_profit','adjusted_diluted_eps','operating_cash_flow')
    trends={}
    periods = [previous(latest, n) for n in range(min(4, latest.year - 1), -1, -1)] if latest else []
    for field in trend_fields:
        rows=[]
        for period in periods:
            try:
                value,item=get(field,period)
                rows.append(_result(field,'VALID',value=value,period=period,unit=item.get('unit'),inputs=[item]))
            except _Unavailable as exc:
                rows.append(_result(field,exc.state,period=period,reason=str(exc)))
        trends[field]=rows
    for name in ('operating_profit_margin','net_profit_margin','roe','roce','free_cash_flow','debt','debt_to_equity'):
        trends[name]=[build(name,period) for period in periods]
    ownership_trends = {}
    for name in sorted(_OWNERSHIP):
        fields = {name, 'pledged_promoter_shares'} if name in ('promoter_pledging', 'promoter_pledging_outstanding') else {name}
        dates = sorted({p for f, p, freq, scope in selected if f in fields and freq == 'quarterly' and scope == basis})
        if dates:
            try:
                cutoff = previous(dates[-1], 5)
            except _Unavailable:
                cutoff = date.min
            dates = [period for period in dates if period > cutoff]
        rows = []
        for period in dates:
            try:
                value, inputs = ownership_value(name, period)
                rows.append(_result(name, 'VALID', value=value, period=period, unit='percent', inputs=inputs))
            except _Unavailable as exc:
                rows.append(_result(name, exc.state, period=period, unit='percent', reason=str(exc)))
        ownership_trends[name] = rows
    return {'instrument_id':instrument_id,'as_of':decision.isoformat(),'sector':sector,'basis':basis,'latest_annual_period':latest.isoformat() if latest else None,
            'metrics':metrics,'trends':trends,'financial_history':history,'ownership_trends':ownership_trends,'warnings':warnings,
            'limitations':['Source field definitions and verified semantics must be established before ingestion.',
                           'No point-in-time claim where availability or revision history is incomplete.',
                           'Thresholds are provisional screening rules, not predicted returns.']}


def strict_screen(snapshot, thresholds=None, policies=None, sector_profiles=None):
    """Conservative screening; a PASS requires explicit complete client policies.

    Policies: revenue_consistency='strictly_increasing'; earnings_consistency is
    'positive' or 'strictly_increasing'; margin_consistency and eps_growth_policy
    are strict minimum percentages; reasonable_pe/peg are strict ratio maxima;
    promoter_ownership/institutional_ownership are strict percentage minima;
    operating_cash_flow_policy is a strict currency minimum; freshness_max_days
    is the maximum permitted age of the newest input to each evaluated metric.
    No missing value, undefined policy or financial-sector exception can pass.
    """
    defaults={'roe_min':Decimal('15'),'roce_min':Decimal('15'),'revenue_cagr_min':Decimal('10'),
              'debt_to_equity_max':Decimal('1'),'interest_coverage_min':Decimal('3'),
              'free_cash_flow_min':Decimal('0')}
    if thresholds:
        unknown=set(thresholds)-set(defaults)
        if unknown: raise ValueError('unknown threshold: '+', '.join(sorted(unknown)))
        defaults.update({k:_number(v) for k,v in thresholds.items()})
    if (defaults['roe_min'] != 15 or defaults['free_cash_flow_min'] != 0
        or not 15 <= defaults['roce_min'] <= 20
        or not 10 <= defaults['revenue_cagr_min'] <= 15
        or not Decimal('0.5') <= defaults['debt_to_equity_max'] <= 1
        or not 3 <= defaults['interest_coverage_min'] <= 5):
        raise ValueError('threshold outside agreed provisional client ranges')
    limits={'roe':('gt','roe_min'),'roce':('gt','roce_min'),'revenue_cagr':('gt','revenue_cagr_min'),
            'debt_to_equity':('lt','debt_to_equity_max'),'interest_coverage':('gt','interest_coverage_min'),
            'free_cash_flow':('gt','free_cash_flow_min')}
    criteria=[]
    for metric,(comparison,threshold) in limits.items():
        item=snapshot['metrics'][metric]
        state=item['state']
        passed=None
        if state == 'VALID':
            value=_number(item['value']); bound=defaults[threshold]
            passed=value>bound if comparison=='gt' else value<bound
        criteria.append({'metric':metric,'state':state,'passed':passed,'operator':comparison,
                         'threshold':str(defaults[threshold]),'value':item['value'],'reason':item['reason']})
    # These client requirements need an approved policy before a strict pass.
    policy_names=['revenue_consistency','earnings_consistency','eps_growth_policy','margin_consistency',
           'reasonable_pe','reasonable_peg','promoter_ownership','institutional_ownership',
           'operating_cash_flow_policy','freshness_max_days']
    policies = policies or {}
    unknown=set(policies)-set(policy_names)
    if unknown: raise ValueError('unknown policy: '+', '.join(sorted(unknown)))
    unset=[name for name in policy_names if name not in policies or policies[name] is None]
    decision=_timestamp(snapshot['as_of'])
    age_days = _number(policies['freshness_max_days']) if 'freshness_max_days' not in unset else None
    if age_days is not None and age_days <= 0:
        raise ValueError('freshness_max_days must be positive')

    def is_fresh(items):
        if age_days is None: return False
        if any(not item.get('inputs') for item in items): return False
        # Historical trend and opening-balance inputs are intentionally old.
        # Check the latest fiscal observation per input field, rather than
        # treating the oldest required history as a stale current filing.
        newest = {}
        for item in items:
            for entry in item['inputs']:
                key=entry['field']
                rank=(_date(entry['period_end']),_timestamp(entry['available_at']))
                if key not in newest or rank > newest[key]:
                    newest[key]=rank
        for _, available in newest.values():
            if Decimal(str((decision-available).total_seconds())) > age_days * 86400:
                return False
        return True

    def append_policy(name, items, mode, bound=None):
        states=[item['state'] for item in items]
        reason=''
        verdict=None
        if any(state!='VALID' for state in states):
            state='UNSUPPORTED' if 'UNSUPPORTED' in states else 'UNAVAILABLE'
            reason='One or more inputs are unavailable or unsupported.'
        elif not is_fresh(items):
            state='STALE_OR_UNVERIFIED'
            reason='Freshness policy unset or input age exceeds its limit.'
        else:
            refs=[i for row in items for i in row.get('inputs',[])]
            if len(items)>1 and any(len({r.get(k) for r in refs})!=1 or refs[0].get(k) is None for k in ('basis','unit','currency','frequency')):
                state='INCOMPATIBLE_BASIS'
                reason='Trend observations have incompatible dimensions.'
            else:
                numbers=[_number(item['value']) for item in items]
                state='VALID'
                if mode=='increasing': verdict=all(b>a for a,b in zip(numbers,numbers[1:]))
                elif mode=='all_gt': verdict=all(v>bound for v in numbers)
                elif mode=='lt': verdict=numbers[0]<bound
                else: verdict=numbers[0]>bound
        criteria.append({'metric':name,'state':state,'passed':verdict,'operator':mode,
                         'threshold':str(bound) if bound is not None else None,
                         'value':items[-1]['value'] if items else None,'reason':reason})

    trend_specs={'revenue_consistency':('revenue',('strictly_increasing',)),
                 'earnings_consistency':('net_profit',('positive','strictly_increasing'))}
    for name,(metric,allowed) in trend_specs.items():
        if name in unset: continue
        if policies[name] not in allowed: raise ValueError('unsupported '+name+' policy')
        items=snapshot['trends'][metric]
        if len(items)!=5:
            criteria.append({'metric':name,'state':'INSUFFICIENT_HISTORY','passed':None,'operator':policies[name],
                             'threshold':None,'value':None,'reason':'Five comparable annual observations required.'})
        else:
            append_policy(name,items,'increasing' if policies[name]=='strictly_increasing' else 'all_gt',Decimal(0))
    if 'margin_consistency' not in unset:
        bound=_number(policies['margin_consistency'])
        for margin in ('operating_profit_margin','net_profit_margin'):
            items=snapshot['trends'][margin]
            if len(items)!=5:
                criteria.append({'metric':margin+'_trend','state':'INSUFFICIENT_HISTORY','passed':None,
                                 'operator':'all_gt','threshold':str(bound),'value':None,
                                 'reason':'Five comparable annual observations required.'})
            else: append_policy(margin+'_trend',items,'all_gt',bound)
    metric_specs={'eps_growth_policy':('eps_growth','gt'),'reasonable_pe':('pe','lt'),
                  'reasonable_peg':('peg','lt'),'promoter_ownership':('promoter_holding','gt'),
                  'institutional_ownership':('institutional_ownership','gt'),
                  'operating_cash_flow_policy':('operating_cash_flow','gt')}
    for policy,(metric,mode) in metric_specs.items():
        if policy not in unset:
            append_policy(policy,[snapshot['metrics'][metric]],mode,_number(policies[policy]))
    # Configured threshold metrics must also be fresh; a stale passing value
    # cannot satisfy eligibility.
    for criterion in criteria[:len(limits)]:
        item=snapshot['metrics'][criterion['metric']]
        if criterion['passed'] is not None and not is_fresh([item]):
            criterion.update(state='STALE_OR_UNVERIFIED',passed=None,reason='Freshness policy unset or exceeded.')
    if _requires_financial_policy(snapshot.get('sector')):
        active_profile = _active_sector_profile(snapshot.get('sector'), sector_profiles)
        for criterion in criteria:
            underlying = _CRITERION_METRIC.get(criterion['metric'])
            if underlying in FINANCIAL_UNSUPPORTED and (active_profile is None or underlying not in active_profile):
                criterion.update(
                    state='UNSUPPORTED',
                    passed=None,
                    reason=('Vetted financial-sector policy is not configured.' if active_profile is None
                            else f'Metric {underlying} is not enabled in the configured sector profile.'),
                )
    valid=sum(c['passed'] is not None for c in criteria)
    if any(c['passed'] is False for c in criteria): verdict='FAIL'
    elif any(c['state']=='UNSUPPORTED' for c in criteria): verdict='UNSUPPORTED'
    elif unset or any(c['passed'] is None for c in criteria): verdict='INSUFFICIENT'
    else: verdict='PASS'
    return {'verdict':verdict,'criteria':criteria,'policy_unset':unset,'evaluated_criteria':valid,
            'total_configured_criteria':len(criteria),'limitation':'Policies are configurable assumptions, not return predictions.'}


def rank_quality(snapshot, *, thresholds=None, policies=None, weights=None, minimum_coverage=None, sector_profiles=None):
    """Transparent proposed weighted score, with no per-company reweighting.

    Missing or invalid criteria contribute zero to a conservative lower-bound
    score; applicable coverage is reported separately. No score is available
    until all criterion policies and an explicit minimum coverage are supplied.
    Scores are not probabilities or calibrated evidence of investment returns.
    """
    categories={
        'profitability':('roe','roce','operating_profit_margin_trend','net_profit_margin_trend'),
        'growth':('revenue_cagr','revenue_consistency','earnings_consistency','eps_growth_policy'),
        'strength':('debt_to_equity','interest_coverage','free_cash_flow','operating_cash_flow_policy'),
        'valuation':('reasonable_pe','reasonable_peg'),
        'ownership':('promoter_ownership','institutional_ownership'),
    }
    configured={'profitability':Decimal('0.25'),'growth':Decimal('0.25'),
                'strength':Decimal('0.25'),'valuation':Decimal('0.15'),'ownership':Decimal('0.10')}
    if weights is not None:
        if set(weights)!=set(categories): raise ValueError('all five category weights are required')
        configured={k:_number(v) for k,v in weights.items()}
    if any(x<=0 for x in configured.values()) or sum(configured.values())!=1:
        raise ValueError('positive category weights must sum exactly to one')
    if minimum_coverage is None:
        return {'state':'UNAVAILABLE','score':None,'coverage':None,'data_completeness':None,
                'eligibility':None,'reason':'An explicit minimum coverage policy is required.',
                'weights':{k:str(v) for k,v in configured.items()}}
    minimum=_number(minimum_coverage)
    if not 0 < minimum <= 1: raise ValueError('minimum coverage must be in (0, 1]')
    result=strict_screen(snapshot,thresholds=thresholds,policies=policies,sector_profiles=sector_profiles)
    if result['policy_unset']:
        return {'state':'UNAVAILABLE','score':None,'coverage':None,'data_completeness':None,
                'eligibility':result['verdict'],'policy_unset':result['policy_unset'],
                'reason':'All scoring and freshness policies must be explicitly configured.',
                'weights':{k:str(v) for k,v in configured.items()}}
    financial = _requires_financial_policy(snapshot.get('sector'))
    active_profile = _active_sector_profile(snapshot.get('sector'), sector_profiles) if financial else None
    if (financial and active_profile is None) or (not financial and any(item['state']=='UNSUPPORTED' for item in result['criteria'])):
        return {'state':'UNSUPPORTED','score':None,'coverage':None,'data_completeness':None,
                'eligibility':'UNSUPPORTED','reason':'No approved sector-specific scoring profile.',
                'weights':{k:str(v) for k,v in configured.items()}}
    criteria={x['metric']:x for x in result['criteria']}
    score=Decimal(0); covered=Decimal(0); observed=0; details=[]
    for category, names in categories.items():
        per_criterion=configured[category]/len(names)
        for name in names:
            criterion=criteria.get(name)
            verdict=criterion.get('passed') if criterion else None
            if verdict is not None:
                covered+=per_criterion
                observed+=1
                if verdict: score+=per_criterion
            details.append({'category':category,'criterion':name,'weight':str(per_criterion),
                            'state':criterion.get('state') if criterion else 'UNAVAILABLE',
                            'passed':verdict})
    if all(d['state'] == 'UNSUPPORTED' for d in details):
        return {'state':'UNSUPPORTED','score':None,'coverage':None,'data_completeness':None,
                'eligibility':'UNSUPPORTED','reason':'No approved sector-specific scoring profile.',
                'weights':{k:str(v) for k,v in configured.items()}}
    state='VALID' if covered >= minimum else 'INSUFFICIENT'
    return {'state':state,'score':str(score*100) if state=='VALID' else None,
            'coverage':str(covered),'data_completeness':str(Decimal(observed)/len(details)),
            'eligibility':result['verdict'],'minimum_coverage':str(minimum),
            'weights':{k:str(v) for k,v in configured.items()},'criteria':details,
            'reason':'Fixed-weight lower bound; missing criteria contribute zero; not a probability.'}
