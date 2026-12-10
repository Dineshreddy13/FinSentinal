from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.schemas_portfolio import (
    CanonicalEntityOption,
    HoldingInput,
    HoldingUpdateInput,
    PaginatedPortfolioEventExposureResponse,
    PortfolioCompanyExposureListResponse,
    PortfolioCreateRequest,
    PortfolioDetailResponse,
    PortfolioExposureSummaryResponse,
    PortfolioListResponse,
    PortfolioUpdateRequest,
    ReplaceHoldingsRequest,
)
from app.db.session import get_db
from app.services.portfolio_exposure import (
    PortfolioConflictError,
    PortfolioError,
    PortfolioManagementService,
    PortfolioNotFoundError,
    PortfolioValidationError,
)
from app.services.risk_contracts import (
    PortfolioRiskCalculationRequest,
    PortfolioRiskReport,
    PortfolioScenarioBatchResponse,
    PortfolioScenarioRequest,
    RiskEngineError,
)
from app.services.risk_engine import PortfolioRiskService

router = APIRouter(prefix="/portfolios", tags=["portfolios"])


def _get_portfolio_service() -> PortfolioManagementService:
    return PortfolioManagementService()


def _get_risk_service() -> PortfolioRiskService:
    return PortfolioRiskService()


def _raise_http(exc: PortfolioError) -> NoReturn:
    if isinstance(exc, PortfolioNotFoundError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, PortfolioConflictError):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if isinstance(exc, PortfolioValidationError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/entities", response_model=list[CanonicalEntityOption])
def list_holdable_entities(
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> list[CanonicalEntityOption]:
    """Return canonical active companies eligible for portfolio allocation."""
    return service.list_canonical_entities(db, entity_type="company")


@router.get("", response_model=PortfolioListResponse)
def list_portfolios(
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
) -> PortfolioListResponse:
    """List persisted portfolios ordered by most recently updated."""
    return service.list_portfolios(db, page=page, page_size=page_size)


@router.post("", response_model=PortfolioDetailResponse, status_code=status.HTTP_201_CREATED)
def create_portfolio(
    payload: PortfolioCreateRequest,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> PortfolioDetailResponse:
    """Create a portfolio and initial weighted holdings summing to 100%."""
    try:
        return service.create_portfolio(db, payload)
    except PortfolioError as exc:
        _raise_http(exc)


@router.get("/{portfolio_id}", response_model=PortfolioDetailResponse)
def get_portfolio_detail(
    portfolio_id: int,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> PortfolioDetailResponse:
    """Return full portfolio details, holdings, and sector weights."""
    try:
        return service.get_portfolio_detail(db, portfolio_id)
    except PortfolioError as exc:
        _raise_http(exc)


@router.patch("/{portfolio_id}", response_model=PortfolioDetailResponse)
def update_portfolio(
    portfolio_id: int,
    payload: PortfolioUpdateRequest,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> PortfolioDetailResponse:
    """Update portfolio name/description and optionally replace holdings atomically."""
    try:
        return service.update_portfolio(db, portfolio_id, payload)
    except PortfolioError as exc:
        _raise_http(exc)


@router.delete("/{portfolio_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_portfolio(
    portfolio_id: int,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> Response:
    """Delete a portfolio and its holdings cleanly."""
    try:
        service.delete_portfolio(db, portfolio_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except PortfolioError as exc:
        _raise_http(exc)


@router.put("/{portfolio_id}/holdings", response_model=PortfolioDetailResponse)
def replace_holdings(
    portfolio_id: int,
    payload: ReplaceHoldingsRequest,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> PortfolioDetailResponse:
    """Atomically replace portfolio holdings with a validated 100%-allocated set."""
    try:
        return service.replace_holdings(db, portfolio_id, payload)
    except PortfolioError as exc:
        _raise_http(exc)


@router.post(
    "/{portfolio_id}/holdings",
    response_model=PortfolioDetailResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_holding(
    portfolio_id: int,
    payload: HoldingInput,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> PortfolioDetailResponse:
    """Add one holding and validate no duplicates and 100% total allocation."""
    try:
        return service.add_holding(db, portfolio_id, payload)
    except PortfolioError as exc:
        _raise_http(exc)


@router.patch("/{portfolio_id}/holdings/{holding_id}", response_model=PortfolioDetailResponse)
def update_holding(
    portfolio_id: int,
    holding_id: int,
    payload: HoldingUpdateInput,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> PortfolioDetailResponse:
    """Update one holding inside a transaction validating 100% total allocation."""
    try:
        return service.update_holding(db, portfolio_id, holding_id, payload)
    except PortfolioError as exc:
        _raise_http(exc)


@router.delete("/{portfolio_id}/holdings/{holding_id}", response_model=PortfolioDetailResponse)
def delete_holding(
    portfolio_id: int,
    holding_id: int,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> PortfolioDetailResponse:
    """Delete one holding inside a transaction validating remaining holdings sum to 100%."""
    try:
        return service.delete_holding(db, portfolio_id, holding_id)
    except PortfolioError as exc:
        _raise_http(exc)


@router.get("/{portfolio_id}/exposure", response_model=PortfolioExposureSummaryResponse)
def get_portfolio_exposure_summary(
    portfolio_id: int,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> PortfolioExposureSummaryResponse:
    """Return deterministic direct, sector-level, and ambiguous/unresolved exposure summary."""
    try:
        return service.get_exposure_summary(db, portfolio_id)
    except PortfolioError as exc:
        _raise_http(exc)


@router.get(
    "/{portfolio_id}/exposure/events",
    response_model=PaginatedPortfolioEventExposureResponse,
)
def get_portfolio_exposure_events(
    portfolio_id: int,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    exposure_type: Annotated[str | None, Query(max_length=32)] = None,
    category: Annotated[str | None, Query(max_length=64)] = None,
) -> PaginatedPortfolioEventExposureResponse:
    """Return paginated event-to-holding exposure details with supporting evidence."""
    try:
        return service.get_exposure_events(
            db,
            portfolio_id,
            page=page,
            page_size=page_size,
            exposure_type=exposure_type,
            category=category,
        )
    except PortfolioError as exc:
        _raise_http(exc)


@router.get(
    "/{portfolio_id}/exposure/companies",
    response_model=PortfolioCompanyExposureListResponse,
)
def get_portfolio_exposure_companies(
    portfolio_id: int,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioManagementService, Depends(_get_portfolio_service)],
) -> PortfolioCompanyExposureListResponse:
    """Return exposure breakdown per portfolio holding company."""
    try:
        return service.get_exposure_companies(db, portfolio_id)
    except PortfolioError as exc:
        _raise_http(exc)


@router.post("/{portfolio_id}/risk", response_model=PortfolioRiskReport)
def calculate_portfolio_risk(
    portfolio_id: int,
    payload: PortfolioRiskCalculationRequest,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioRiskService, Depends(_get_risk_service)],
) -> PortfolioRiskReport:
    """Compute deterministic portfolio risk metrics from authorized price series (no DB save)."""
    try:
        return service.calculate_from_series(
            db,
            portfolio_id,
            payload.price_series,
            risk_free_rate_annual=payload.risk_free_rate_annual,
            var_confidence_level=payload.var_confidence_level,
        )
    except PortfolioError as exc:
        _raise_http(exc)
    except RiskEngineError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.post("/{portfolio_id}/scenarios", response_model=PortfolioScenarioBatchResponse)
def run_portfolio_scenarios(
    portfolio_id: int,
    payload: PortfolioScenarioRequest,
    db: Annotated[Session, Depends(get_db)],
    service: Annotated[PortfolioRiskService, Depends(_get_risk_service)],
) -> PortfolioScenarioBatchResponse:
    """Evaluate hypothetical asset return shocks against fixed portfolio allocations."""
    try:
        return service.run_scenarios(db, portfolio_id, payload.scenarios)
    except PortfolioError as exc:
        _raise_http(exc)
    except RiskEngineError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
