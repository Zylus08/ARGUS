"""Validate explicitly authorized, operator-provided financial observations."""

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, Field, StrictBool, model_validator

from .domain import Record


class ImportedFinancialObservation(Record):
    field: str = Field(min_length=1, max_length=80, pattern=r'^[a-z][a-z0-9_]*$')
    source_field: str | None = Field(default=None, min_length=1, max_length=120, pattern=r'^[A-Za-z0-9][A-Za-z0-9 ._(),/-]*$')
    value: Decimal | None
    state: Literal['VALID', 'MISSING', 'INVALID', 'UNVERIFIED', 'UNSUPPORTED', 'NOT_APPLICABLE'] = 'VALID'
    frequency: Literal['annual', 'quarterly', 'ttm', 'current']
    period_end: date
    period_start: date | None = None
    fiscal_year: int | None = Field(default=None, ge=1900, le=2200)
    fiscal_year_end_month: int | None = Field(default=None, ge=1, le=12)
    quarter: int | None = Field(default=None, ge=1, le=4)
    flow_basis: Literal['standalone', 'cumulative'] | None = None
    basis: Literal['consolidated', 'standalone']
    unit: str = Field(min_length=1, max_length=40, pattern=r'^[A-Za-z][A-Za-z0-9 _/-]*$')
    currency: str | None = Field(default=None, pattern=r'^[A-Z]{3}$')
    source: str = Field(min_length=1, max_length=160, pattern=r'^[A-Za-z0-9][A-Za-z0-9 ._(),/-]*$')
    available_at: AwareDatetime
    retrieved_at: AwareDatetime
    revision: str = Field(min_length=1, max_length=80, pattern=r'^[A-Za-z0-9][A-Za-z0-9 ._-]*$')
    semantics_verified: StrictBool = False
    methodology: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9 _.-]+$')
    adjustment_basis: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9 _.-]+$')
    share_class: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9 _.-]+$')
    category_definition: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9 _.-]+$')
    denominator_type: Literal['promoter_shares', 'total_outstanding_shares'] | None = None
    coverage_complete: StrictBool | None = None
    market_cap_kind: Literal['total_equity', 'free_float'] | None = None
    forecast_horizon: str | None = Field(default=None, min_length=1, max_length=80, pattern=r'^[A-Za-z0-9][A-Za-z0-9 ._-]*$')
    non_overlapping_components: StrictBool | None = None
    reporting_basis: str | None = Field(default=None, min_length=1, max_length=80, pattern=r'^[A-Za-z0-9][A-Za-z0-9 ._-]*$')
    sector: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z0-9 &_.-]+$')
    effective_at: AwareDatetime | None = None

    @model_validator(mode='after')
    def validate_reporting(self):
        if self.period_start is not None and self.period_start > self.period_end:
            raise ValueError('Reporting period starts after it ends')
        future_period = self.period_end > self.available_at.date() and self.field != 'forecast_eps_growth_percent'
        if future_period or self.available_at > self.retrieved_at:
            raise ValueError('Reporting, availability and retrieval dates are out of order')
        if self.retrieved_at > datetime.now(timezone.utc):
            raise ValueError('Retrieval timestamp is in the future')
        if self.effective_at is not None and self.effective_at > self.available_at:
            raise ValueError('Effective timestamp is after availability')
        if (self.value is None) == (self.state == 'VALID'):
            raise ValueError('Only valid observations may contain a value')
        if self.quarter is not None and self.frequency != 'quarterly':
            raise ValueError('Quarter number requires quarterly frequency')
        return self


class FinancialImport(Record):
    instrument_id: str = Field(min_length=1, max_length=120, pattern=r'^[A-Za-z0-9][A-Za-z0-9 ._&|:-]*$')
    basis: Literal['consolidated', 'standalone'] = 'consolidated'
    operator_authorized: StrictBool
    observations: list[ImportedFinancialObservation] = Field(min_length=1, max_length=1000)

    @model_validator(mode='after')
    def require_authorization(self):
        if self.operator_authorized is not True:
            raise ValueError('Explicit operator authorization required')
        return self
