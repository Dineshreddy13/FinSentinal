import math
from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator


class RiskEngineError(Exception):
    """Base domain error for quantitative portfolio risk calculation."""


class RiskValidationError(RiskEngineError):
    """Raised on invalid price inputs, mixed exchanges/currencies/frequencies, or bad shocks."""


class RiskInsufficientDataError(RiskEngineError):
    """Raised when aligned observations are insufficient for requested statistical metrics."""


class DataFrequency(StrEnum):
    """Supported regular observation frequencies with explicit annualization periods."""

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


ANNUALIZATION_FACTORS: dict[DataFrequency, int] = {
    DataFrequency.DAILY: 252,
    DataFrequency.WEEKLY: 52,
    DataFrequency.MONTHLY: 12,
}


class AdjustmentBasis(StrEnum):
    """Corporate-action and dividend adjustment basis of a price series."""

    SPLIT_AND_DIVIDEND_ADJUSTED = "split_and_dividend_adjusted"
    SPLIT_ADJUSTED_ONLY = "split_adjusted_only"
    UNADJUSTED = "unadjusted"


class PriceObservation(BaseModel):
    """Single historical adjusted-close price observation."""

    observation_date: date
    adjusted_close: float

    @field_validator("adjusted_close")
    @classmethod
    def _validate_positive_finite(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0.0:
            raise ValueError(
                f"adjusted_close must be finite and strictly positive (> 0); got {value!r}."
            )
        return float(value)


class AuthorizedPriceSeries(BaseModel):
    """Validated provider-independent historical price series contract."""

    entity_id: int | None = Field(default=None, ge=1)
    canonical_key: str = Field(min_length=1, max_length=64)
    exchange: str = Field(min_length=1, max_length=32)
    currency: str = Field(min_length=3, max_length=16)
    frequency: DataFrequency
    source: str = Field(min_length=1, max_length=120)
    source_revision: str = Field(min_length=1, max_length=120)
    adjustment_basis: AdjustmentBasis
    retrieved_at_utc: datetime | None = None
    observations: list[PriceObservation]

    @field_validator("canonical_key", "exchange", "currency", "source", "source_revision")
    @classmethod
    def _normalize_text(cls, value: str, info) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(f"{info.field_name} cannot be blank.")
        if info.field_name in {"canonical_key", "exchange", "currency"}:
            return cleaned.upper()
        return cleaned

    @model_validator(mode="after")
    def _validate_chronological_observations(self) -> "AuthorizedPriceSeries":
        if len(self.observations) < 2:
            raise ValueError(
                f"Series {self.canonical_key} requires at least 2 valid observations; "
                f"got {len(self.observations)}."
            )
        prev_date: date | None = None
        for obs in self.observations:
            if prev_date is not None:
                if obs.observation_date == prev_date:
                    raise ValueError(
                        f"Duplicate observation_date {obs.observation_date} in series "
                        f"{self.canonical_key}."
                    )
                if obs.observation_date < prev_date:
                    raise ValueError(
                        f"Observations in {self.canonical_key} must be strictly ascending by date."
                    )
            prev_date = obs.observation_date
        return self


class RiskAssumptions(BaseModel):
    """Explicit statistical assumptions, conventions, and diagnostics for a risk run."""

    exchange: str
    currency: str
    frequency: DataFrequency
    annualization_factor: int
    adjustment_basis: AdjustmentBasis
    risk_free_rate_annual: float
    risk_free_rate_period: float
    var_confidence_level: float
    aligned_price_observations: int
    return_observations: int
    dropped_unaligned_dates_count: int
    date_coverage_start: date
    date_coverage_end: date
    variance_ddof: int = 1
    annualized_return_formula: str
    sharpe_formula: str
    var_cvar_formula: str
    warnings: list[str] = Field(default_factory=list)


class AssetReturnSeries(BaseModel):
    """Aligned simple and logarithmic return series plus summary performance for one holding."""

    entity_id: int
    canonical_key: str
    ticker: str | None = None
    allocation_pct: float
    source: str
    source_revision: str
    simple_returns: list[float]
    log_returns: list[float]
    cumulative_simple_return: float
    annualized_return: float | None = None
    annualized_volatility: float
    sample_period_variance: float
    max_drawdown: float
    max_drawdown_peak_date: date | None = None
    max_drawdown_trough_date: date | None = None


class PortfolioRiskMetrics(BaseModel):
    """Deterministic portfolio-level return and downside risk metrics."""

    cumulative_return: float
    mean_period_simple_return: float
    mean_period_log_return: float | None = None
    annualized_return: float | None = None
    period_volatility: float
    annualized_volatility: float
    sharpe_ratio: float | None = None
    sharpe_undefined_reason: str | None = None
    max_drawdown: float
    max_drawdown_peak_date: date | None = None
    max_drawdown_trough_date: date | None = None
    max_drawdown_recovery_date: date | None = None
    var_confidence_level: float
    historical_var_loss: float
    historical_var_return_threshold: float
    conditional_var_loss: float
    conditional_var_tail_count: int


class NamedMatrix(BaseModel):
    """Symmetric labeled matrix indexed in holding canonical_key order."""

    labels: list[str]
    values: list[list[float | None]]


class PortfolioRiskReport(BaseModel):
    """Complete quantitative risk report for an existing fixed-weight portfolio."""

    portfolio_id: int
    portfolio_name: str
    generated_at_utc: datetime
    aligned_return_dates: list[date]
    portfolio_simple_returns: list[float]
    portfolio_log_returns: list[float]
    assumptions: RiskAssumptions
    portfolio_metrics: PortfolioRiskMetrics
    asset_metrics: list[AssetReturnSeries]
    period_covariance_matrix: NamedMatrix
    annualized_covariance_matrix: NamedMatrix
    correlation_matrix: NamedMatrix
    boundary_note: str


class HypotheticalScenarioInput(BaseModel):
    """Deterministic user-supplied asset shock scenario (no loss prediction from events)."""

    scenario_name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    asset_shocks: dict[str, float] = Field(min_length=1)
    default_unshocked_return: float = Field(default=0.0, gt=-1.0, le=10.0)

    @field_validator("asset_shocks")
    @classmethod
    def _validate_shocks(cls, value: dict[str, float]) -> dict[str, float]:
        normalized: dict[str, float] = {}
        for k, shock in value.items():
            clean_key = k.strip().upper()
            if not clean_key:
                raise ValueError("Scenario shock asset key cannot be blank.")
            if not math.isfinite(shock) or shock <= -1.0:
                raise ValueError(
                    f"Shock return for {clean_key} must be finite and > -1.0; got {shock!r}."
                )
            normalized[clean_key] = float(shock)
        return normalized


class ScenarioHoldingContribution(BaseModel):
    """Weighted portfolio contribution from one holding under a hypothetical shock."""

    entity_id: int
    canonical_key: str
    ticker: str | None = None
    allocation_pct: float
    applied_shock_return: float
    weighted_contribution: float
    was_explicitly_shocked: bool


class ScenarioAnalysisResult(BaseModel):
    """Estimated fixed-weight portfolio return under explicit hypothetical shocks."""

    portfolio_id: int
    portfolio_name: str
    scenario_name: str
    description: str | None = None
    estimated_portfolio_return: float
    estimated_portfolio_return_pct: float
    explicitly_shocked_weight_pct: float
    unshocked_weight_pct: float
    unknown_shock_keys: list[str] = Field(default_factory=list)
    holding_contributions: list[ScenarioHoldingContribution]
    assumptions: list[str]
    boundary_note: str


class PortfolioRiskCalculationRequest(BaseModel):
    """Request body for stateless portfolio risk evaluation from authorized series."""

    price_series: list[AuthorizedPriceSeries] = Field(min_length=1)
    risk_free_rate_annual: float | None = Field(default=None, ge=0.0, le=1.0)
    var_confidence_level: float | None = Field(default=None, gt=0.5, lt=1.0)


class PortfolioScenarioRequest(BaseModel):
    """Request body for evaluating one or more deterministic hypothetical scenarios."""

    scenarios: list[HypotheticalScenarioInput] = Field(min_length=1, max_length=25)


class PortfolioScenarioBatchResponse(BaseModel):
    """Batch scenario evaluation response."""

    portfolio_id: int
    portfolio_name: str
    generated_at_utc: datetime
    results: list[ScenarioAnalysisResult]
