from datetime import date, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from argus.config import AppConfig
from argus.domain import (DataMode, DataProvenance, DataState, FinancialObservation,
                          InstrumentMapping, MarketSession, OHLCVCandle, SessionPhase)
from argus.sessions import as_exchange_time, is_trading, trading_intervals


NOW = datetime(2025, 1, 2, 4, 0, tzinfo=timezone.utc)


@pytest.fixture
def source():
    return DataProvenance(source='fixture', retrieved_at=NOW, data_mode=DataMode.SYNTHETIC)


def test_timestamps_require_offsets_and_normalize(source):
    with pytest.raises(ValidationError):
        DataProvenance(source='fixture', retrieved_at=datetime(2025, 1, 1), data_mode='SYNTHETIC')
    plus = timezone(timedelta(hours=5, minutes=30))
    shifted = DataProvenance(source='fixture', retrieved_at=NOW.astimezone(plus), data_mode='SYNTHETIC')
    assert shifted.retrieved_at == NOW
    assert shifted.retrieved_at.tzinfo == timezone.utc
    with pytest.raises(ValidationError):
        InstrumentMapping(mapping_id='m', instrument_id='i', provider='p', provider_key='k', valid_from=NOW,
                          valid_to=NOW, provenance=source)


def test_candle_validation_and_missing_volume(source):
    good = dict(instrument_id='i', timeframe='5m', session_id='s', start=NOW,
                end=NOW + timedelta(minutes=5), available_at=NOW + timedelta(minutes=5),
                open=10, high=12, low=9, close=11, volume=None,
                volume_state='MISSING', adjustment_basis='unadjusted', provenance=source)
    assert OHLCVCandle(**good).volume is None
    for change in ({'high': 8}, {'volume': -1}, {'volume_state': 'VALID'},
                   {'available_at': NOW}, {'start': datetime(2025, 1, 2)}):
        with pytest.raises(ValidationError):
            OHLCVCandle(**(good | change))


def test_financial_units_values_and_availability_are_distinct(source):
    record = dict(observation_id='o', instrument_id='i', source_field='sales', source_endpoint='fixture',
                  fiscal_period_end=date(2024, 3, 31), frequency='ANNUAL', consolidation='CONSOLIDATED',
                  reporting_basis='IFRS', unit='crore', currency='INR', available_at=None,
                  revision_id='r1', value=100, state='VALID', provenance=source)
    assert FinancialObservation(**record).available_at is None
    for change in ({'currency': None}, {'unit': 'percent'}, {'state': 'MISSING'}, {'value': None}):
        with pytest.raises(ValidationError):
            FinancialObservation(**(record | change))
    missing = FinancialObservation(**(record | {'state': 'MISSING', 'value': None}))
    assert missing.state == DataState.MISSING and missing.value is None


def test_session_phases_holidays_breaks_and_partial(source):
    start = datetime(2025, 1, 2, 3, 45, tzinfo=timezone.utc)  # 09:15 Asia/Kolkata
    regular = MarketSession(session_id='s', exchange='NSE', trading_date=date(2025, 1, 2),
                            phases=[SessionPhase(name='continuous', start=start, end=start + timedelta(hours=6, minutes=15))],
                            provenance=source, calendar_version='fixture-v1')
    intervals = trading_intervals(regular, 60)
    assert len(intervals) == 7
    assert intervals[-1][1] - intervals[-1][0] == timedelta(minutes=15)
    assert as_exchange_time(regular, start).hour == 9 and as_exchange_time(regular, start).minute == 15
    assert is_trading(regular, start) and not is_trading(regular, intervals[-1][1])
    holiday = regular.model_copy(update={'kind': 'HOLIDAY', 'phases': []})
    assert not trading_intervals(holiday, 60)
    special = MarketSession(session_id='special', exchange='NSE', trading_date=date(2025, 1, 2), kind='SPECIAL',
                            phases=[SessionPhase(name='a', start=start, end=start + timedelta(minutes=30)),
                                    SessionPhase(name='break', start=start + timedelta(minutes=30), end=start + timedelta(minutes=45), trading=False),
                                    SessionPhase(name='b', start=start + timedelta(minutes=45), end=start + timedelta(minutes=60))],
                            provenance=source, calendar_version='fixture-v1')
    assert len(trading_intervals(special, 60)) == 2
    assert not is_trading(special, start + timedelta(minutes=35))
    with pytest.raises(ValidationError):
        MarketSession(session_id='bad', exchange='NSE', trading_date=date(2025, 1, 2), kind='HOLIDAY',
                      phases=regular.phases, provenance=source, calendar_version='fixture-v1')


def test_configuration_rejects_contradictions_and_fingerprint_stable():
    config = AppConfig()
    assert len(config.fingerprint()) == 64 and config.fingerprint() == AppConfig().fingerprint()
    assert config.fingerprint() != AppConfig(rvol_threshold=2).fingerprint()
    assert config.screening.pe_max is None and config.screening.peg_max is None
    for values in ({'warmup_completed_candles': 200}, {'provider': 'upstox'},
                   {'sma_periods': (5, 5)}, {'timeframes': ('5m', '5m')},
                   {'rvol_threshold': -1}, {'rvol_lookback': 201}):
        with pytest.raises(ValidationError):
            AppConfig(**values)
