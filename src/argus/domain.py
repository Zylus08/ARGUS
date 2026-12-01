"""Provider-independent, validated records. Timestamps are aware UTC instants.

Models intentionally distinguish event time from availability time; a non-valid
observation is never silently replaced by zero. These are M1 contracts, not a
claim that an exchange calendar or provider payload has been verified.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Record(BaseModel):
    model_config = ConfigDict(extra='forbid', validate_assignment=True, allow_inf_nan=False)

    @field_validator('*', mode='after')
    @classmethod
    def utc_instant(cls, value: Any) -> Any:
        if isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError('timestamps must have an explicit timezone')
            return value.astimezone(timezone.utc)
        return value


class DataState(str, Enum):
    VALID = 'VALID'
    MISSING = 'MISSING'
    INVALID = 'INVALID'
    STALE = 'STALE'
    INSUFFICIENT_HISTORY = 'INSUFFICIENT_HISTORY'
    NOT_APPLICABLE = 'NOT_APPLICABLE'
    UNSUPPORTED = 'UNSUPPORTED'
    UNVERIFIED = 'UNVERIFIED'


class DataMode(str, Enum):
    SYNTHETIC = 'SYNTHETIC'
    HISTORICAL_REPLAY = 'HISTORICAL_REPLAY'
    AUTHORIZED_HISTORICAL = 'AUTHORIZED_HISTORICAL'
    AUTHORIZED_LIVE = 'AUTHORIZED_LIVE'
    UNAVAILABLE = 'UNAVAILABLE'


class DataProvenance(Record):
    source: str = Field(min_length=1)
    retrieved_at: datetime
    data_mode: DataMode
    source_uri: str | None = None
    source_record_id: str | None = None
    source_hash: str | None = None
    schema_version: str = '1'
    verification: DataState = DataState.UNVERIFIED


class Instrument(Record):
    instrument_id: str = Field(min_length=1)
    exchange: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    provenance: DataProvenance
    isin: str | None = None
    series: str | None = None
    listing_status: str = 'UNKNOWN'
    sector: str | None = None
    industry: str | None = None


class InstrumentMapping(Record):
    mapping_id: str = Field(min_length=1)
    instrument_id: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    provider_key: str = Field(min_length=1)
    valid_from: datetime
    provenance: DataProvenance
    valid_to: datetime | None = None
    status: DataState = DataState.UNVERIFIED

    @model_validator(mode='after')
    def valid_interval(self) -> 'InstrumentMapping':
        if self.valid_to is not None and self.valid_to <= self.valid_from:
            raise ValueError('valid_to must be after valid_from')
        return self


class UniverseMembership(Record):
    snapshot_id: str = Field(min_length=1)
    universe: str = Field(min_length=1)
    instrument_id: str = Field(min_length=1)
    observed_at: datetime
    provenance: DataProvenance
    effective_from: date | None = None
    effective_to: date | None = None

    @model_validator(mode='after')
    def valid_interval(self) -> 'UniverseMembership':
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            raise ValueError('membership end precedes start')
        return self


class SessionPhase(Record):
    name: str = Field(min_length=1)
    start: datetime
    end: datetime
    trading: bool = True

    @model_validator(mode='after')
    def ordered(self) -> 'SessionPhase':
        if self.end <= self.start:
            raise ValueError('phase end must follow start')
        return self


class MarketSession(Record):
    session_id: str = Field(min_length=1)
    exchange: str = Field(min_length=1)
    trading_date: date
    timezone: str = 'Asia/Kolkata'
    phases: list[SessionPhase] = Field(default_factory=list)
    provenance: DataProvenance
    kind: str = 'REGULAR'
    instrument_id: str | None = None
    calendar_version: str = Field(min_length=1)
    state: DataState = DataState.UNVERIFIED

    @model_validator(mode='after')
    def ordered_phases(self) -> 'MarketSession':
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            zone = ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError('unknown exchange timezone') from exc
        if any(p.start.astimezone(zone).date() != self.trading_date for p in self.phases):
            raise ValueError('phase start must fall on trading date in exchange timezone')
        for previous, current in zip(self.phases, self.phases[1:]):
            if current.start < previous.end:
                raise ValueError('phases must be ordered and non-overlapping')
        if self.kind == 'HOLIDAY' and self.phases:
            raise ValueError('holiday cannot contain session phases')
        return self


class MarketEvent(Record):
    event_id: str = Field(min_length=1)
    instrument_id: str = Field(min_length=1)
    exchange_event_at: datetime | None = None
    provider_at: datetime | None = None
    received_at: datetime
    available_at: datetime
    provenance: DataProvenance
    price: Decimal | None = Field(default=None, gt=0)
    volume: Decimal | None = Field(default=None, ge=0)
    volume_semantics: str = 'UNKNOWN'
    state: DataState = DataState.UNVERIFIED
    sequence: int | None = None


class OHLCVCandle(Record):
    instrument_id: str = Field(min_length=1)
    timeframe: str
    session_id: str = Field(min_length=1)
    start: datetime
    end: datetime
    available_at: datetime
    open: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    low: Decimal = Field(gt=0)
    close: Decimal = Field(gt=0)
    volume: Decimal | None = Field(default=None, ge=0)
    volume_state: DataState = DataState.UNVERIFIED
    adjustment_basis: str = Field(min_length=1)
    provenance: DataProvenance
    finalized: bool = True
    revision: int = Field(default=1, ge=1)

    @model_validator(mode='after')
    def valid_bar(self) -> 'OHLCVCandle':
        if self.timeframe not in ('5m', '15m', '60m', '1d'):
            raise ValueError('unsupported timeframe')
        if self.end <= self.start:
            raise ValueError('candle end must follow start')
        if self.finalized and self.available_at < self.end:
            raise ValueError('finalized candle cannot be available before end')
        if self.low > min(self.open, self.close, self.high) or self.high < max(self.open, self.close, self.low):
            raise ValueError('OHLC values outside high/low')
        if self.volume is None and self.volume_state == DataState.VALID:
            raise ValueError('valid volume requires a value')
        return self


class CandleRevision(Record):
    revision_id: str = Field(min_length=1)
    candle: OHLCVCandle
    recorded_at: datetime
    supersedes_revision_id: str | None = None
    reason: str = Field(min_length=1)


class DataQualityIssue(Record):
    issue_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    code: str = Field(min_length=1)
    state: DataState
    observed_at: datetime
    provenance: DataProvenance
    details: str = ''


class FinancialStatement(Record):
    statement_id: str = Field(min_length=1)
    instrument_id: str = Field(min_length=1)
    statement_type: str = Field(min_length=1)
    fiscal_period_end: date
    frequency: str
    consolidation: str
    reporting_basis: str = Field(min_length=1)
    currency: str = Field(min_length=3, max_length=3)
    unit: str = Field(min_length=1)
    available_at: datetime | None = None
    revision_id: str = Field(min_length=1)
    provenance: DataProvenance
    state: DataState = DataState.UNVERIFIED

    @model_validator(mode='after')
    def dimensions(self) -> 'FinancialStatement':
        if self.frequency not in ('ANNUAL', 'QUARTERLY', 'TTM'):
            raise ValueError('invalid frequency')
        if self.consolidation not in ('CONSOLIDATED', 'STANDALONE'):
            raise ValueError('invalid consolidation scope')
        if self.unit not in ('currency', 'thousand', 'million', 'crore'):
            raise ValueError('invalid monetary unit')
        return self


class FinancialObservation(Record):
    observation_id: str = Field(min_length=1)
    instrument_id: str = Field(min_length=1)
    source_field: str = Field(min_length=1)
    source_endpoint: str = Field(min_length=1)
    fiscal_period_end: date
    frequency: str
    consolidation: str
    reporting_basis: str = Field(min_length=1)
    unit: str
    currency: str | None = None
    available_at: datetime | None = None
    revision_id: str = Field(min_length=1)
    value: Decimal | None = None
    state: DataState
    provenance: DataProvenance

    @model_validator(mode='after')
    def dimensions(self) -> 'FinancialObservation':
        if self.frequency not in ('ANNUAL', 'QUARTERLY', 'TTM', 'CURRENT'):
            raise ValueError('invalid frequency')
        if self.consolidation not in ('CONSOLIDATED', 'STANDALONE'):
            raise ValueError('invalid consolidation scope')
        if self.unit not in ('currency', 'thousand', 'million', 'crore', 'percent', 'ratio', 'shares', 'currency_per_share'):
            raise ValueError('unsupported unit')
        monetary = self.unit in ('currency', 'thousand', 'million', 'crore', 'currency_per_share')
        if monetary and (self.currency is None or len(self.currency) != 3):
            raise ValueError('monetary observations require a currency code')
        if not monetary and self.currency is not None:
            raise ValueError('non-monetary observations cannot carry currency')
        if self.state == DataState.VALID and self.value is None:
            raise ValueError('valid observation requires a value')
        if self.state in (DataState.MISSING, DataState.NOT_APPLICABLE, DataState.UNSUPPORTED) and self.value is not None:
            raise ValueError('missing, not-applicable and unsupported observations cannot carry a value')
        return self


class FinancialMetric(Record):
    metric_id: str = Field(min_length=1)
    instrument_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    period: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    value: Decimal | None = None
    state: DataState
    available_at: datetime | None = None
    input_observation_ids: list[str] = Field(default_factory=list)
    methodology_version: str = Field(min_length=1)
    provenance: DataProvenance

    @model_validator(mode='after')
    def validate_value(self) -> 'FinancialMetric':
        if self.state == DataState.VALID and self.value is None:
            raise ValueError('valid metric requires a value')
        return self


class ShareholdingSnapshot(Record):
    snapshot_id: str = Field(min_length=1)
    instrument_id: str = Field(min_length=1)
    period_end: date
    available_at: datetime | None = None
    promoter_percent: Decimal | None = Field(default=None, ge=0, le=100)
    fii_percent: Decimal | None = Field(default=None, ge=0, le=100)
    dii_percent: Decimal | None = Field(default=None, ge=0, le=100)
    pledged_percent: Decimal | None = Field(default=None, ge=0, le=100)
    state: DataState = DataState.UNVERIFIED
    provenance: DataProvenance


class ProviderCapability(Record):
    provider: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    status: str
    checked_at: datetime | None = None
    limitation: str | None = None


class ProviderHealth(Record):
    provider: str = Field(min_length=1)
    state: DataState
    checked_at: datetime
    last_event_at: datetime | None = None
    message: str = ''
