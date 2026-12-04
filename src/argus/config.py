"""Versioned, validated settings; defaults are provisional screening policy."""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .domain import Record
from .metric_registry import HISTORY_METRICS, SCALAR_METRICS


class FreshnessConfig(Record):
    market_seconds: int = Field(default=120, gt=0)
    fundamentals_days: int = Field(default=120, gt=0)


class RateLimitConfig(Record):
    max_concurrency: int = Field(default=2, ge=1, le=20)
    max_requests_per_second: float = Field(default=1, gt=0, le=50)
    retry_attempts: int = Field(default=3, ge=0, le=10)
    backoff_seconds: float = Field(default=1, gt=0, le=60)


class MetricCriterion(Record):
    metric: str = Field(max_length=80)
    operator: Literal['gt', 'ge', 'lt', 'le', 'between', 'below_sector', 'positive', 'negative',
                      'improving', 'declining', 'minimum_coverage', 'descriptive', 'disabled']
    threshold: Decimal | None = None
    maximum: Decimal | None = None

    @model_validator(mode='after')
    def compatible(self):
        if self.metric not in SCALAR_METRICS | HISTORY_METRICS | {'coverage'}:
            raise ValueError('Unsupported screening metric')
        numeric = self.operator in {'gt', 'ge', 'lt', 'le', 'between', 'minimum_coverage'}
        if numeric != (self.threshold is not None):
            raise ValueError('A threshold is required only for numeric comparisons')
        if self.operator == 'between':
            if self.maximum is None or self.maximum < self.threshold:
                raise ValueError('Provide ordered bounds for a between comparison')
        elif self.maximum is not None:
            raise ValueError('Maximum applies only to a between comparison')
        if self.operator == 'minimum_coverage' and (self.metric != 'coverage' or not 0 <= self.threshold <= 1):
            raise ValueError('Coverage minimum requires the coverage metric and a threshold from 0 to 1')
        if self.metric == 'coverage' and self.operator not in {'minimum_coverage', 'descriptive', 'disabled'}:
            raise ValueError('Coverage supports the minimum coverage operator')
        if self.operator == 'below_sector' and self.metric != 'pe':
            raise ValueError('Relative sector comparison requires stock P/E')
        if self.operator in {'improving', 'declining'} and self.metric not in HISTORY_METRICS:
            raise ValueError('Historical trend requires an annual or quarterly series')
        if self.metric in HISTORY_METRICS and self.operator not in {'improving', 'declining', 'descriptive', 'disabled'}:
            raise ValueError('Historical series support trend comparisons')
        return self


class BetaConfig(Record):
    benchmark: str = Field(default='NIFTY 50', min_length=1, max_length=120, pattern=r'^[A-Za-z0-9][A-Za-z0-9 ._&|:-]*$')
    lookback_days: int = Field(default=365, ge=30, le=1827)
    min_observations: int = Field(default=200, ge=2, le=1305)

    @model_validator(mode='after')
    def compatible(self):
        if self.min_observations >= self.lookback_days:
            raise ValueError('Minimum beta observations must fit within the lookback')
        return self


class MarketCapConfig(Record):
    small_max_crore: Decimal = Field(gt=0)
    mid_max_crore: Decimal = Field(gt=0)

    @model_validator(mode='after')
    def ordered(self):
        if self.small_max_crore >= self.mid_max_crore:
            raise ValueError('Small-cap upper bound must be below mid-cap upper bound')
        return self


class ScreeningConfig(Record):
    mode: Literal['strict', 'weighted'] = 'strict'
    weighted_score_min: Decimal | None = Field(default=None, ge=0, le=100)
    roe_percent_gt: float = Field(default=15, ge=15, le=15)
    roce_percent_gt: float = Field(default=15, ge=15, le=20)
    revenue_cagr_percent_gt: float = Field(default=10, ge=10, le=15)
    debt_equity_lt: float = Field(default=1, ge=0.5, le=1)
    interest_coverage_gt: float = Field(default=3, ge=3, le=5)
    pe_max: float | None = Field(default=None, gt=0)
    peg_max: float | None = Field(default=None, gt=0)
    promoter_min_percent: float | None = Field(default=None, ge=0, le=100)
    institutional_min_percent: float | None = Field(default=None, ge=0, le=100)
    metric_criteria: list[MetricCriterion] = Field(default_factory=list, max_length=100)

    @model_validator(mode='after')
    def unique_criteria(self):
        identities = [(criterion.metric, criterion.operator) for criterion in self.metric_criteria]
        if len(identities) != len(set(identities)):
            raise ValueError('Metric and operator combinations must be unique')
        return self


class StrategyProfile(Record):
    name: str = Field(min_length=1)
    mode: Literal['technical', 'fundamental', 'combined'] = 'technical'
    entry_timeframe: Literal['5m', '15m', '60m', '1d']
    confirmation_timeframe: Literal['5m', '15m', '60m', '1d'] | None = None
    broader_timeframe: Literal['5m', '15m', '60m', '1d'] | None = None
    crossover_pair: Literal['5/20', '50/200', 'either'] = '5/20'
    crossover_direction: Literal['BULLISH', 'BEARISH'] = 'BULLISH'
    fundamental_required: bool = False
    require_long_trend: bool = True
    require_crossover: bool = True
    require_volume: bool = True
    freshness_seconds: int | None = Field(default=None, gt=0)
    expiry_seconds: int | None = Field(default=None, gt=0)
    enabled: bool = False

    @model_validator(mode='after')
    def valid_alignment(self):
        if self.confirmation_timeframe == self.entry_timeframe:
            raise ValueError('confirmation timeframe must differ from entry timeframe')
        if self.broader_timeframe is not None and self.broader_timeframe in (self.entry_timeframe, self.confirmation_timeframe):
            raise ValueError('broader timeframe must differ from entry and confirmation timeframes')
        if self.mode == 'fundamental' and self.confirmation_timeframe:
            raise ValueError('fundamental mode cannot use technical confirmation')
        if self.mode == 'fundamental' and self.broader_timeframe:
            raise ValueError('fundamental mode cannot use broader timeframe')
        return self


class SectorProfile(Record):
    """Explicit opt-in metric policy for financial or specialized sectors."""

    sector: str = Field(min_length=1)
    enabled: bool = False
    supported_metrics: tuple[str, ...] = ()
    policy_note: str = ''

    @model_validator(mode='after')
    def non_empty_sector(self):
        if not self.sector.strip():
            raise ValueError('sector name must be non-empty')
        return self


def provisional_default_strategies() -> list[StrategyProfile]:
    """Return disabled provisional strategy profiles for intraday, swing, and positional modes."""
    return [
        StrategyProfile(
            name='intraday',
            mode='technical',
            entry_timeframe='5m',
            confirmation_timeframe='15m',
            broader_timeframe='60m',
            fundamental_required=False,
            enabled=False,
        ),
        StrategyProfile(
            name='swing',
            mode='technical',
            entry_timeframe='60m',
            confirmation_timeframe='1d',
            broader_timeframe=None,
            fundamental_required=False,
            enabled=False,
        ),
        StrategyProfile(
            name='positional',
            mode='combined',
            entry_timeframe='1d',
            confirmation_timeframe=None,
            broader_timeframe=None,
            fundamental_required=True,
            enabled=False,
        ),
    ]


class FundamentalPolicies(Record):
    """Optional explicit client policies; unset values cannot silently pass."""
    revenue_consistency: Literal['strictly_increasing'] | None = None
    earnings_consistency: Literal['positive','strictly_increasing'] | None = None
    eps_growth_policy: float | None = None
    margin_consistency: float | None = None
    reasonable_pe: float | None = Field(default=None,gt=0)
    reasonable_peg: float | None = Field(default=None,gt=0)
    promoter_ownership: float | None = Field(default=None,ge=0,le=100)
    institutional_ownership: float | None = Field(default=None,ge=0,le=100)
    operating_cash_flow_policy: float | None = None
    freshness_max_days: int | None = Field(default=None,gt=0)


class RankingConfig(Record):
    minimum_coverage: Decimal | None = Field(default=None, gt=0, le=1)
    profitability: Decimal = Field(default=Decimal('0.25'), gt=0)
    growth: Decimal = Field(default=Decimal('0.25'), gt=0)
    strength: Decimal = Field(default=Decimal('0.25'), gt=0)
    valuation: Decimal = Field(default=Decimal('0.15'), gt=0)
    ownership: Decimal = Field(default=Decimal('0.10'), gt=0)

    @model_validator(mode='after')
    def weights_sum_to_one(self):
        if sum((self.profitability,self.growth,self.strength,self.valuation,self.ownership)) != Decimal('1'):
            raise ValueError('ranking category weights must sum exactly to one')
        return self


class AppConfig(Record):
    schema_version: Literal['1'] = '1'
    data_mode: Literal['SYNTHETIC', 'HISTORICAL_REPLAY', 'AUTHORIZED_HISTORICAL', 'AUTHORIZED_LIVE'] = 'SYNTHETIC'
    provider: Literal['fixture', 'upstox', 'zerodha', 'replay'] = 'fixture'
    calendar_policy: str = 'fixture_unverified'
    storage_path: str = 'data/argus.sqlite3'
    log_level: Literal['DEBUG', 'INFO', 'WARNING', 'ERROR'] = 'INFO'
    timeframes: tuple[Literal['5m', '15m', '60m', '1d'], ...] = ('5m', '15m', '60m', '1d')
    sma_periods: tuple[int, ...] = (5, 20, 50, 200)
    warmup_completed_candles: int = Field(default=201, ge=201)
    rvol_lookback: int = Field(default=20, ge=1)
    rvol_threshold: float = Field(default=1.5, gt=0)
    opportunity_expiry_seconds: int | None = Field(default=None, gt=0)
    freshness: FreshnessConfig = Field(default_factory=FreshnessConfig)
    rate_limit: RateLimitConfig = Field(default_factory=RateLimitConfig)
    screening: ScreeningConfig = Field(default_factory=ScreeningConfig)
    fundamental_policies: FundamentalPolicies = Field(default_factory=FundamentalPolicies)
    ranking: RankingConfig = Field(default_factory=RankingConfig)
    strategies: list[StrategyProfile] = Field(default_factory=list)
    sector_profiles: list[SectorProfile] = Field(default_factory=list)
    beta: BetaConfig = Field(default_factory=BetaConfig)
    market_cap: MarketCapConfig | None = None
    hidden_alert_categories: list[Literal[
        'NEW_COMBINED_OPPORTUNITY', 'FRESH_TECHNICAL_CROSSOVER', 'WATCHLIST_OPPORTUNITY',
        'STALE_DATA_WARNING', 'PROVIDER_DISCONNECT', 'PROVIDER_RECOVERY',
        'EXPIRED_OPPORTUNITY', 'RETRACTED_OPPORTUNITY',
    ]] = Field(default_factory=list)

    @model_validator(mode='after')
    def compatible(self) -> 'AppConfig':
        if not self.timeframes or len(set(self.timeframes)) != len(self.timeframes):
            raise ValueError('timeframes must be nonempty and unique')
        if not self.sma_periods or any(n < 1 for n in self.sma_periods) or len(set(self.sma_periods)) != len(self.sma_periods):
            raise ValueError('SMA periods must be positive and unique')
        if self.warmup_completed_candles < max(self.sma_periods) + 1:
            raise ValueError('warmup must include one bar beyond the largest SMA')
        if self.warmup_completed_candles < self.rvol_lookback + 1:
            raise ValueError('warmup must include the current bar plus RVOL baseline')
        if self.data_mode == 'SYNTHETIC' and self.provider != 'fixture':
            raise ValueError('synthetic mode requires fixture provider')
        if self.data_mode == 'HISTORICAL_REPLAY' and self.provider != 'replay':
            raise ValueError('historical replay requires replay provider')
        if self.data_mode in ('AUTHORIZED_HISTORICAL', 'AUTHORIZED_LIVE') and self.provider in ('fixture', 'replay'):
            raise ValueError('fixture/replay cannot claim authorized market data')
        if len({p.name for p in self.strategies}) != len(self.strategies):
            raise ValueError('strategy names must be unique')
        if any(
            p.entry_timeframe not in self.timeframes
            or (p.confirmation_timeframe and p.confirmation_timeframe not in self.timeframes)
            or (p.broader_timeframe and p.broader_timeframe not in self.timeframes)
            for p in self.strategies
        ):
            raise ValueError('strategy timeframes must be enabled')
        if len({p.sector.strip().casefold() for p in self.sector_profiles}) != len(self.sector_profiles):
            raise ValueError('sector profile names must be unique')
        if len(set(self.hidden_alert_categories)) != len(self.hidden_alert_categories):
            raise ValueError('hidden alert categories must be unique')
        return self

    def fingerprint(self) -> str:
        values = self.model_dump(mode='json')
        # Preserve fingerprints of persisted settings created before alert visibility existed.
        if not values['hidden_alert_categories']:
            del values['hidden_alert_categories']
        # Older persisted configurations did not include an optional weighted
        # threshold. Absence and explicit null must retain their old identity.
        if values['screening']['weighted_score_min'] is None:
            del values['screening']['weighted_score_min']
        if not self.screening.metric_criteria:
            del values['screening']['metric_criteria']
        if self.beta == BetaConfig():
            del values['beta']
        if self.market_cap is None:
            del values['market_cap']
        payload = json.dumps(values, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
        return hashlib.sha256(payload.encode()).hexdigest()


def load_config(path: str | Path | None = None) -> AppConfig:
    """Load JSON settings, or deterministic fixture defaults when omitted."""
    return AppConfig.model_validate_json(Path(path).read_text(encoding='utf-8')) if path else AppConfig()
