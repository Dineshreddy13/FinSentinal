import math
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.schemas import ensure_utc
from app.api.schemas_portfolio import (
    ALLOCATION_TARGET_PCT,
    ALLOCATION_TOLERANCE_PCT,
    AmbiguousOrUnresolvedMention,
    CanonicalEntityOption,
    CompanyEventReference,
    CompanyExposureDetail,
    EventExposureDetail,
    ExposureEvidenceRef,
    ExposureHoldingMatch,
    HoldingInput,
    HoldingUpdateInput,
    PaginatedPortfolioEventExposureResponse,
    PortfolioCompanyExposureListResponse,
    PortfolioCreateRequest,
    PortfolioDetailResponse,
    PortfolioExposureSummaryResponse,
    PortfolioHoldingResponse,
    PortfolioListResponse,
    PortfolioSummaryResponse,
    PortfolioUpdateRequest,
    ReplaceHoldingsRequest,
    SectorExposureBreakdown,
)
from app.db.models import Entity, EventEntity, EventEvidence, FinancialEvent, Portfolio
from app.db.repositories.portfolios import PortfolioRepository

# Only explicitly affected entity roles prove direct company or peer sector impact.
# Regulator, source, publisher, or passive mentions are excluded.
DIRECT_AFFECTED_ROLES: frozenset[str] = frozenset(
    {
        "subject",
        "primary_subject",
        "affected_entity",
        "acquirer",
        "target",
        "counterparty",
        "issuer",
        "borrower",
        "defendant",
    }
)
EXPLICIT_SECTOR_ROLES: frozenset[str] = frozenset(
    {"affected_sector", "sector_directive", "sector_subject"}
)

_RBI_BANKING_POLICY_CATEGORIES: frozenset[str] = frozenset(
    {"macroeconomic_events", "regulatory_policy"}
)
_RBI_SECTOR_EXCLUSION_PHRASES: tuple[str, ...] = (
    "co-operative bank",
    "cooperative bank",
    "sovereign gold bond",
    "for primary dealers",
    "payments regulatory board",
    "non-resident investment in debt",
)
_RBI_BANKING_SECTOR_TERMS: tuple[str, ...] = (
    "cash reserve ratio",
    "statutory liquidity ratio",
    "crr",
    "slr",
    "bank rate",
    "repo rate",
    "reverse repo",
    "monetary policy statement",
    "monetary policy committee",
    "scheduled commercial bank",
    "nbfcs",
    "nbfc",
    "banking sector",
    "capital adequacy",
    "basel",
    "priority sector lending",
)


def _match_whole_phrase(text_lower: str, phrase: str) -> bool:
    if len(phrase) <= 5 and phrase.replace(" ", "").isalnum():
        return bool(re.search(rf"\b{re.escape(phrase)}\b", text_lower))
    return phrase in text_lower


EXPOSURE_BOUNDARY_NOTE = (
    "Exposure percentages measure deterministic structural overlap between persisted financial "
    "events and user-supplied portfolio weights. They do not represent predicted asset losses, "
    "return forecasts, or sentiment scores."
)


class PortfolioError(Exception):
    """Base domain exception for portfolio operations."""


class PortfolioNotFoundError(PortfolioError):
    """Raised when a requested portfolio or holding does not exist."""


class PortfolioConflictError(PortfolioError):
    """Raised on conflicting portfolio names or duplicate company holdings."""


class PortfolioValidationError(PortfolioError):
    """Raised when allocation weights or entity references violate invariants."""


@dataclass(frozen=True, slots=True)
class EventGraphInput:
    """Lightweight typed view of one persisted financial event for pure exposure math."""

    event: FinancialEvent
    entities: list[tuple[EventEntity, Entity | None]]
    evidences: list[tuple[EventEvidence, str | None]]


def _validated_regulator_sector_matches(graph: EventGraphInput) -> list[tuple[str, str, str]]:
    """Return narrowly validated (sector, match_method, rationale) tuples for REG:RBI."""
    ev = graph.event
    if ev.event_category not in _RBI_BANKING_POLICY_CATEGORIES:
        return []

    evidence_chunks = [ev.headline.lower()]
    for evi, _ in graph.evidences:
        if evi.evidence_title:
            evidence_chunks.append(evi.evidence_title.lower())
        if evi.evidence_snippet:
            evidence_chunks.append(evi.evidence_snippet.lower())
        if evi.matched_terms:
            evidence_chunks.append(evi.matched_terms.lower())
    combined = " ".join(evidence_chunks)

    if any(excl in combined for excl in _RBI_SECTOR_EXCLUSION_PHRASES):
        return []

    matched_terms = [t for t in _RBI_BANKING_SECTOR_TERMS if _match_whole_phrase(combined, t)]
    if not matched_terms:
        return []

    terms_summary = ", ".join(matched_terms[:4])
    return [
        (
            "Financial Services",
            f"validated_policy_rule:REG:RBI:{ev.event_category}",
            (
                f"Validated {ev.event_category} rule for REG:RBI matching sector banking/monetary "
                f"policy term(s): {terms_summary}."
            ),
        )
    ]


def _split_csv(raw: str | None) -> list[str]:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _validate_holdings_collection(
    holdings: list[HoldingInput],
    entity_map: dict[int, Entity],
) -> list[tuple[int, float, str | None]]:
    """Validate positive finite allocations, uniqueness, entity eligibility, and 100% sum."""
    if not holdings:
        raise PortfolioValidationError("Portfolio must contain at least one holding.")

    seen_entities: set[int] = set()
    normalized_specs: list[tuple[int, float, str | None]] = []
    total_pct = 0.0

    for item in holdings:
        if item.entity_id in seen_entities:
            raise PortfolioValidationError(
                f"Duplicate holding for entity_id={item.entity_id} within the same portfolio."
            )
        seen_entities.add(item.entity_id)

        entity = entity_map.get(item.entity_id)
        if entity is None or not entity.is_active:
            raise PortfolioValidationError(
                f"Unknown or inactive canonical entity_id={item.entity_id}."
            )
        if entity.entity_type != "company":
            raise PortfolioValidationError(
                f"Entity '{entity.canonical_name}' ({entity.entity_type}) is not holdable; "
                "select a canonical company."
            )
        if not math.isfinite(item.allocation_pct) or item.allocation_pct <= 0.0:
            raise PortfolioValidationError(
                f"Holding allocation for {entity.canonical_key} must be positive (> 0%)."
            )
        if item.allocation_pct > 100.0:
            raise PortfolioValidationError(
                f"Holding allocation for {entity.canonical_key} cannot exceed 100%."
            )

        weight = round(float(item.allocation_pct), 4)
        total_pct += weight
        normalized_specs.append((item.entity_id, weight, item.notes))

    if abs(total_pct - ALLOCATION_TARGET_PCT) > ALLOCATION_TOLERANCE_PCT:
        raise PortfolioValidationError(
            f"Total portfolio allocation must equal {ALLOCATION_TARGET_PCT:.2f}% "
            f"(±{ALLOCATION_TOLERANCE_PCT:.2f}%); got {total_pct:.4f}%."
        )

    return normalized_specs


def _to_portfolio_summary(portfolio: Portfolio) -> PortfolioSummaryResponse:
    total_pct = round(sum(h.allocation_pct for h in portfolio.holdings), 4)
    return PortfolioSummaryResponse(
        id=portfolio.id,
        name=portfolio.name,
        description=portfolio.description,
        base_currency=portfolio.base_currency,
        is_active=portfolio.is_active,
        holdings_count=len(portfolio.holdings),
        total_allocation_pct=total_pct,
        created_at_utc=ensure_utc(portfolio.created_at_utc),
        updated_at_utc=ensure_utc(portfolio.updated_at_utc),
    )


def _to_portfolio_detail(portfolio: Portfolio) -> PortfolioDetailResponse:
    holding_dtos: list[PortfolioHoldingResponse] = []
    sector_totals: dict[str, float] = defaultdict(float)

    for h in portfolio.holdings:
        ent = h.entity
        holding_dtos.append(
            PortfolioHoldingResponse(
                id=h.id,
                portfolio_id=h.portfolio_id,
                entity_id=h.entity_id,
                canonical_key=ent.canonical_key,
                canonical_name=ent.canonical_name,
                ticker=ent.ticker,
                exchange=ent.exchange,
                sector=ent.sector,
                allocation_pct=round(float(h.allocation_pct), 4),
                notes=h.notes,
                created_at_utc=ensure_utc(h.created_at_utc),
                updated_at_utc=ensure_utc(h.updated_at_utc),
            )
        )
        sector_key = ent.sector or "Unassigned"
        sector_totals[sector_key] += float(h.allocation_pct)

    summary = _to_portfolio_summary(portfolio)
    return PortfolioDetailResponse(
        **summary.model_dump(),
        holdings=holding_dtos,
        sector_weights={k: round(v, 4) for k, v in sorted(sector_totals.items())},
    )


def analyze_portfolio_exposure(
    portfolio: PortfolioDetailResponse,
    event_graphs: list[EventGraphInput],
) -> tuple[
    PortfolioExposureSummaryResponse, list[EventExposureDetail], list[CompanyExposureDetail]
]:
    """Deterministically compute direct, sector-level, and unresolved/ambiguous exposure."""
    holdings_by_entity_id = {h.entity_id: h for h in portfolio.holdings}
    holdings_by_canonical_key = {h.canonical_key: h for h in portfolio.holdings}
    holdings_by_sector: dict[str, list[PortfolioHoldingResponse]] = defaultdict(list)
    for h in portfolio.holdings:
        if h.sector:
            holdings_by_sector[h.sector].append(h)

    unique_direct_entity_ids: set[int] = set()
    unique_sector_entity_ids: set[int] = set()
    direct_event_ids: set[int] = set()
    sector_event_ids: set[int] = set()
    ambiguous_event_ids: set[int] = set()
    unresolved_event_ids: set[int] = set()
    ambiguous_relevant_event_ids: set[int] = set()

    # Company-level event tracking deduplicated per (entity_id, event_id, exposure_type)
    company_direct_events: dict[int, set[int]] = defaultdict(set)
    company_sector_events: dict[int, set[int]] = defaultdict(set)
    company_ambiguous_events: dict[int, set[int]] = defaultdict(set)
    company_event_refs: dict[int, dict[tuple[int, str], CompanyEventReference]] = defaultdict(dict)

    # Sector-level event tracking
    sector_direct_events: dict[str, set[int]] = defaultdict(set)
    sector_spillover_events: dict[str, set[int]] = defaultdict(set)
    sector_direct_holdings: dict[str, set[int]] = defaultdict(set)
    sector_spillover_holdings: dict[str, set[int]] = defaultdict(set)

    exposed_events: list[EventExposureDetail] = []
    unresolved_ambig_events: list[EventExposureDetail] = []

    for graph in event_graphs:
        ev = graph.event
        direct_matches_by_holding: dict[int, ExposureHoldingMatch] = {}
        sector_matches_by_holding: dict[int, ExposureHoldingMatch] = {}
        ambig_or_unresolved: list[AmbiguousOrUnresolvedMention] = []

        event_has_ambiguous = False
        event_has_unresolved = False
        event_has_relevant_ambiguous = False

        # Pass 1: Identify explicitly affected direct company matches first so a holding
        # is never counted in sector spillover on the exact event where it is directly affected.
        # Passive/source/regulator roles never qualify as direct company exposure.
        for ee, ent in graph.entities:
            role_norm = ee.relationship_role.strip().lower()
            if (
                ee.resolution_status == "resolved"
                and ent is not None
                and ent.entity_type == "company"
                and ee.entity_id in holdings_by_entity_id
                and role_norm in DIRECT_AFFECTED_ROLES
            ):
                holding = holdings_by_entity_id[ee.entity_id]
                if holding.entity_id not in direct_matches_by_holding:
                    rationale = (
                        f"Explicitly affected company {holding.canonical_key} via "
                        f"{ee.match_method} (role={ee.relationship_role})."
                    )
                    direct_matches_by_holding[holding.entity_id] = ExposureHoldingMatch(
                        entity_id=holding.entity_id,
                        canonical_key=holding.canonical_key,
                        canonical_name=holding.canonical_name,
                        ticker=holding.ticker,
                        sector=holding.sector,
                        allocation_pct=holding.allocation_pct,
                        exposure_type="direct",
                        match_method=f"direct:{ee.match_method}",
                        matching_rationale=rationale,
                        relationship_role=ee.relationship_role,
                        resolution_status=ee.resolution_status,
                        mention_text=ee.mention_text,
                    )

        # Pass 2: Evaluate explicit/narrow sector matches and ambiguous/unresolved mentions
        for ee, ent in graph.entities:
            role_norm = ee.relationship_role.strip().lower()
            if ee.resolution_status == "resolved" and ent is not None:
                trigger_sectors: list[tuple[str, str, str]] = []
                if (
                    ent.entity_type == "company"
                    and ent.sector
                    and role_norm in DIRECT_AFFECTED_ROLES
                ):
                    trigger_sectors.append(
                        (
                            ent.sector,
                            f"affected_company_sector_match:{ent.canonical_key}",
                            (
                                f"Sector spillover from explicitly affected company "
                                f"{ent.canonical_key} (role={ee.relationship_role}) in sector "
                                f"'{ent.sector}'."
                            ),
                        )
                    )
                elif ent.sector and role_norm in EXPLICIT_SECTOR_ROLES:
                    trigger_sectors.append(
                        (
                            ent.sector,
                            f"explicit_affected_sector:{ent.canonical_key}",
                            (
                                f"Explicit sector-level relationship (role={ee.relationship_role}) "
                                f"targeting sector '{ent.sector}'."
                            ),
                        )
                    )
                elif ent.canonical_key == "REG:RBI":
                    trigger_sectors.extend(_validated_regulator_sector_matches(graph))

                for sec_name, match_reason, rationale in trigger_sectors:
                    for holding in holdings_by_sector.get(sec_name, []):
                        if holding.entity_id in direct_matches_by_holding:
                            continue
                        if holding.entity_id not in sector_matches_by_holding:
                            sector_matches_by_holding[holding.entity_id] = ExposureHoldingMatch(
                                entity_id=holding.entity_id,
                                canonical_key=holding.canonical_key,
                                canonical_name=holding.canonical_name,
                                ticker=holding.ticker,
                                sector=holding.sector,
                                allocation_pct=holding.allocation_pct,
                                exposure_type="sector",
                                match_method=match_reason,
                                matching_rationale=rationale,
                                relationship_role=ee.relationship_role,
                                resolution_status=ee.resolution_status,
                                mention_text=ee.mention_text,
                            )

            elif ee.resolution_status == "ambiguous":
                event_has_ambiguous = True
                candidates = _split_csv(ee.candidate_entity_keys)
                overlapping = [
                    (
                        holdings_by_canonical_key[k].ticker
                        or holdings_by_canonical_key[k].canonical_key
                    )
                    for k in candidates
                    if k in holdings_by_canonical_key
                ]
                if overlapping:
                    event_has_relevant_ambiguous = True
                    for k in candidates:
                        held = holdings_by_canonical_key.get(k)
                        if held is not None:
                            company_ambiguous_events[held.entity_id].add(ev.id)
                            company_event_refs[held.entity_id].setdefault(
                                (ev.id, "ambiguous_candidate"),
                                CompanyEventReference(
                                    event_id=ev.id,
                                    event_category=ev.event_category,
                                    headline=ev.headline,
                                    event_date_utc=(
                                        ensure_utc(ev.event_date_utc) if ev.event_date_utc else None
                                    ),
                                    exposure_type="ambiguous_candidate",
                                    match_method=ee.match_method,
                                    relationship_role=ee.relationship_role,
                                    resolution_status="ambiguous",
                                    extraction_confidence=ev.extraction_confidence,
                                    factual_certainty=ev.factual_certainty,
                                    needs_review=ev.needs_review,
                                    evidence_count=ev.evidence_count,
                                ),
                            )
                ambig_or_unresolved.append(
                    AmbiguousOrUnresolvedMention(
                        mention_text=ee.mention_text,
                        resolution_status="ambiguous",
                        relationship_role=ee.relationship_role,
                        match_method=ee.match_method,
                        candidate_entity_keys=candidates,
                        overlapping_portfolio_tickers=overlapping,
                    )
                )

            elif ee.resolution_status == "unresolved":
                event_has_unresolved = True
                ambig_or_unresolved.append(
                    AmbiguousOrUnresolvedMention(
                        mention_text=ee.mention_text,
                        resolution_status="unresolved",
                        relationship_role=ee.relationship_role,
                        match_method=ee.match_method,
                    )
                )

        if event_has_ambiguous:
            ambiguous_event_ids.add(ev.id)
        if event_has_unresolved:
            unresolved_event_ids.add(ev.id)
        if event_has_relevant_ambiguous:
            ambiguous_relevant_event_ids.add(ev.id)

        ev_direct_pct = round(sum(m.allocation_pct for m in direct_matches_by_holding.values()), 4)
        ev_sector_pct = round(sum(m.allocation_pct for m in sector_matches_by_holding.values()), 4)

        # Accumulate portfolio-wide unique holding/sector/company sets
        if direct_matches_by_holding:
            direct_event_ids.add(ev.id)
            for eid, match in direct_matches_by_holding.items():
                unique_direct_entity_ids.add(eid)
                company_direct_events[eid].add(ev.id)
                sec = match.sector or "Unassigned"
                sector_direct_events[sec].add(ev.id)
                sector_direct_holdings[sec].add(eid)
                company_event_refs[eid][(ev.id, "direct")] = CompanyEventReference(
                    event_id=ev.id,
                    event_category=ev.event_category,
                    headline=ev.headline,
                    event_date_utc=ensure_utc(ev.event_date_utc) if ev.event_date_utc else None,
                    exposure_type="direct",
                    match_method=match.match_method,
                    matching_rationale=match.matching_rationale,
                    relationship_role=match.relationship_role,
                    resolution_status=match.resolution_status,
                    extraction_confidence=ev.extraction_confidence,
                    factual_certainty=ev.factual_certainty,
                    needs_review=ev.needs_review,
                    evidence_count=ev.evidence_count,
                )

        if sector_matches_by_holding:
            sector_event_ids.add(ev.id)
            for eid, match in sector_matches_by_holding.items():
                unique_sector_entity_ids.add(eid)
                company_sector_events[eid].add(ev.id)
                sec = match.sector or "Unassigned"
                sector_spillover_events[sec].add(ev.id)
                sector_spillover_holdings[sec].add(eid)
                company_event_refs[eid].setdefault(
                    (ev.id, "sector"),
                    CompanyEventReference(
                        event_id=ev.id,
                        event_category=ev.event_category,
                        headline=ev.headline,
                        event_date_utc=(
                            ensure_utc(ev.event_date_utc) if ev.event_date_utc else None
                        ),
                        exposure_type="sector",
                        match_method=match.match_method,
                        matching_rationale=match.matching_rationale,
                        relationship_role=match.relationship_role,
                        resolution_status=match.resolution_status,
                        extraction_confidence=ev.extraction_confidence,
                        factual_certainty=ev.factual_certainty,
                        needs_review=ev.needs_review,
                        evidence_count=ev.evidence_count,
                    ),
                )

        if direct_matches_by_holding or sector_matches_by_holding or ambig_or_unresolved:
            if direct_matches_by_holding and sector_matches_by_holding:
                classification = "direct_and_sector"
            elif direct_matches_by_holding:
                classification = "direct"
            elif sector_matches_by_holding:
                classification = "sector"
            else:
                classification = "ambiguous_or_unresolved"

            evidence_refs = [
                ExposureEvidenceRef(
                    id=evi.id,
                    news_item_id=evi.news_item_id,
                    evidence_title=evi.evidence_title,
                    evidence_snippet=evi.evidence_snippet,
                    matched_terms=_split_csv(evi.matched_terms),
                    source_attribution=evi.source_attribution,
                    canonical_url=canonical_url,
                    published_at_utc=(
                        ensure_utc(evi.published_at_utc) if evi.published_at_utc else None
                    ),
                    extraction_confidence=evi.extraction_confidence,
                    factual_certainty=evi.factual_certainty,
                )
                for evi, canonical_url in graph.evidences
            ]

            item_detail = EventExposureDetail(
                event_id=ev.id,
                event_category=ev.event_category,
                headline=ev.headline,
                event_date_utc=ensure_utc(ev.event_date_utc) if ev.event_date_utc else None,
                extraction_confidence=ev.extraction_confidence,
                factual_certainty=ev.factual_certainty,
                resolution_status=ev.resolution_status,
                needs_review=ev.needs_review,
                review_reason=ev.review_reason,
                evidence_count=ev.evidence_count,
                exposure_classification=classification,
                direct_exposure_pct=ev_direct_pct,
                sector_exposure_pct=ev_sector_pct,
                direct_holdings=list(direct_matches_by_holding.values()),
                sector_holdings=list(sector_matches_by_holding.values()),
                ambiguous_or_unresolved_mentions=ambig_or_unresolved,
                evidences=evidence_refs,
            )
            if direct_matches_by_holding or sector_matches_by_holding:
                exposed_events.append(item_detail)
            else:
                unresolved_ambig_events.append(item_detail)

    direct_exposure_pct = round(
        sum(holdings_by_entity_id[eid].allocation_pct for eid in unique_direct_entity_ids),
        4,
    )
    sector_exposure_pct = round(
        sum(holdings_by_entity_id[eid].allocation_pct for eid in unique_sector_entity_ids),
        4,
    )
    unique_total_exposure_pct = round(
        sum(
            holdings_by_entity_id[eid].allocation_pct
            for eid in (unique_direct_entity_ids | unique_sector_entity_ids)
        ),
        4,
    )

    # Sector breakdown across portfolio sectors
    sector_breakdown: list[SectorExposureBreakdown] = []
    for sec, total_wt in portfolio.sector_weights.items():
        d_ids = sector_direct_holdings.get(sec, set())
        s_ids = sector_spillover_holdings.get(sec, set())
        u_ids = d_ids | s_ids
        sector_breakdown.append(
            SectorExposureBreakdown(
                sector=sec,
                portfolio_weight_pct=total_wt,
                direct_exposed_weight_pct=round(
                    sum(holdings_by_entity_id[eid].allocation_pct for eid in d_ids), 4
                ),
                sector_exposed_weight_pct=round(
                    sum(holdings_by_entity_id[eid].allocation_pct for eid in s_ids), 4
                ),
                unique_exposed_weight_pct=round(
                    sum(holdings_by_entity_id[eid].allocation_pct for eid in u_ids), 4
                ),
                holding_count=len(
                    [h for h in portfolio.holdings if (h.sector or "Unassigned") == sec]
                ),
                direct_event_count=len(sector_direct_events.get(sec, set())),
                sector_event_count=len(sector_spillover_events.get(sec, set())),
            )
        )

    company_exposures: list[CompanyExposureDetail] = []
    for h in portfolio.holdings:
        d_cnt = len(company_direct_events.get(h.entity_id, set()))
        s_cnt = len(company_sector_events.get(h.entity_id, set()))
        a_cnt = len(company_ambiguous_events.get(h.entity_id, set()))
        refs = list(company_event_refs.get(h.entity_id, {}).values())
        company_exposures.append(
            CompanyExposureDetail(
                entity_id=h.entity_id,
                canonical_key=h.canonical_key,
                canonical_name=h.canonical_name,
                ticker=h.ticker,
                sector=h.sector,
                allocation_pct=h.allocation_pct,
                has_direct_exposure=d_cnt > 0,
                has_sector_exposure=s_cnt > 0,
                direct_exposure_pct=h.allocation_pct if d_cnt > 0 else 0.0,
                sector_exposure_pct=h.allocation_pct if s_cnt > 0 else 0.0,
                direct_event_count=d_cnt,
                sector_event_count=s_cnt,
                ambiguous_candidate_count=a_cnt,
                events=refs,
            )
        )

    all_flagged = sorted(
        exposed_events,
        key=lambda e: (e.direct_exposure_pct, e.sector_exposure_pct, e.event_id),
        reverse=True,
    )
    summary = PortfolioExposureSummaryResponse(
        portfolio=portfolio,
        generated_at_utc=datetime.now(UTC),
        direct_exposure_pct=direct_exposure_pct,
        sector_exposure_pct=sector_exposure_pct,
        unique_total_exposure_pct=unique_total_exposure_pct,
        direct_holding_count=len(unique_direct_entity_ids),
        sector_holding_count=len(unique_sector_entity_ids),
        direct_event_count=len(direct_event_ids),
        sector_event_count=len(sector_event_ids),
        ambiguous_event_count=len(ambiguous_event_ids),
        unresolved_event_count=len(unresolved_event_ids),
        ambiguous_relevant_event_count=len(ambiguous_relevant_event_ids),
        sector_breakdown=sector_breakdown,
        company_exposures=company_exposures,
        top_exposed_events=all_flagged[:15],
        unresolved_and_ambiguous_events=unresolved_ambig_events[:25],
        boundary_note=EXPOSURE_BOUNDARY_NOTE,
    )
    return summary, [*exposed_events, *unresolved_ambig_events], company_exposures


class PortfolioManagementService:
    """Transactional CRUD and deterministic exposure service for FinSentinel portfolios."""

    def __init__(self, repository: PortfolioRepository | None = None) -> None:
        self._repo = repository or PortfolioRepository()

    def list_canonical_entities(
        self, session: Session, *, entity_type: str | None = "company"
    ) -> list[CanonicalEntityOption]:
        entities = self._repo.list_entities(session, entity_type=entity_type)
        return [
            CanonicalEntityOption(
                id=e.id,
                canonical_key=e.canonical_key,
                canonical_name=e.canonical_name,
                ticker=e.ticker,
                exchange=e.exchange,
                entity_type=e.entity_type,
                sector=e.sector,
            )
            for e in entities
        ]

    def list_portfolios(
        self, session: Session, *, page: int = 1, page_size: int = 20
    ) -> PortfolioListResponse:
        offset = (page - 1) * page_size
        items, total = self._repo.list_portfolios(session, limit=page_size, offset=offset)
        return PortfolioListResponse(
            items=[_to_portfolio_summary(p) for p in items],
            total=total,
        )

    def get_portfolio_detail(self, session: Session, portfolio_id: int) -> PortfolioDetailResponse:
        portfolio = self._repo.get_portfolio(session, portfolio_id)
        if portfolio is None:
            raise PortfolioNotFoundError(f"Portfolio id={portfolio_id} not found.")
        return _to_portfolio_detail(portfolio)

    def create_portfolio(
        self, session: Session, payload: PortfolioCreateRequest
    ) -> PortfolioDetailResponse:
        clean_name = payload.name.strip()
        if not clean_name:
            raise PortfolioValidationError("Portfolio name cannot be empty.")

        entity_ids = [h.entity_id for h in payload.holdings]
        entity_map = self._repo.get_entities_by_ids(session, entity_ids)
        normalized_holdings = _validate_holdings_collection(payload.holdings, entity_map)

        try:
            if self._repo.get_portfolio_by_name(session, clean_name) is not None:
                raise PortfolioConflictError(f"Portfolio '{clean_name}' already exists.")
            portfolio = self._repo.create_portfolio(
                session,
                name=clean_name,
                description=payload.description,
                base_currency=payload.base_currency,
                holdings=normalized_holdings,
            )
            session.commit()
            return _to_portfolio_detail(portfolio)
        except IntegrityError as exc:
            session.rollback()
            raise PortfolioConflictError(
                "Portfolio creation conflicted with existing data."
            ) from exc
        except Exception:
            session.rollback()
            raise

    def update_portfolio(
        self,
        session: Session,
        portfolio_id: int,
        payload: PortfolioUpdateRequest,
    ) -> PortfolioDetailResponse:
        portfolio = self._repo.get_portfolio(session, portfolio_id)
        if portfolio is None:
            raise PortfolioNotFoundError(f"Portfolio id={portfolio_id} not found.")

        try:
            if payload.name is not None:
                clean_name = payload.name.strip()
                if not clean_name:
                    raise PortfolioValidationError("Portfolio name cannot be empty.")
                existing = self._repo.get_portfolio_by_name(session, clean_name)
                if existing is not None and existing.id != portfolio_id:
                    raise PortfolioConflictError(f"Portfolio '{clean_name}' already exists.")
                portfolio.name = clean_name

            if payload.description is not None:
                portfolio.description = payload.description.strip() or None

            if payload.holdings is not None:
                entity_ids = [h.entity_id for h in payload.holdings]
                entity_map = self._repo.get_entities_by_ids(session, entity_ids)
                normalized = _validate_holdings_collection(payload.holdings, entity_map)
                portfolio = self._repo.replace_holdings(session, portfolio, normalized)

            session.commit()
            refreshed = self._repo.get_portfolio(session, portfolio_id)
            assert refreshed is not None
            return _to_portfolio_detail(refreshed)
        except IntegrityError as exc:
            session.rollback()
            raise PortfolioConflictError("Portfolio update conflicted with existing data.") from exc
        except Exception:
            session.rollback()
            raise

    def replace_holdings(
        self,
        session: Session,
        portfolio_id: int,
        payload: ReplaceHoldingsRequest,
    ) -> PortfolioDetailResponse:
        portfolio = self._repo.get_portfolio(session, portfolio_id)
        if portfolio is None:
            raise PortfolioNotFoundError(f"Portfolio id={portfolio_id} not found.")

        entity_ids = [h.entity_id for h in payload.holdings]
        entity_map = self._repo.get_entities_by_ids(session, entity_ids)
        normalized = _validate_holdings_collection(payload.holdings, entity_map)

        try:
            updated = self._repo.replace_holdings(session, portfolio, normalized)
            session.commit()
            return _to_portfolio_detail(updated)
        except IntegrityError as exc:
            session.rollback()
            raise PortfolioConflictError("Duplicate company holding rejected.") from exc
        except Exception:
            session.rollback()
            raise

    def add_holding(
        self,
        session: Session,
        portfolio_id: int,
        payload: HoldingInput,
    ) -> PortfolioDetailResponse:
        portfolio = self._repo.get_portfolio(session, portfolio_id)
        if portfolio is None:
            raise PortfolioNotFoundError(f"Portfolio id={portfolio_id} not found.")

        if any(h.entity_id == payload.entity_id for h in portfolio.holdings):
            raise PortfolioConflictError(
                f"Company entity_id={payload.entity_id} already exists in portfolio {portfolio_id}."
            )

        candidate = [
            *[
                HoldingInput(entity_id=h.entity_id, allocation_pct=h.allocation_pct, notes=h.notes)
                for h in portfolio.holdings
            ],
            payload,
        ]
        entity_map = self._repo.get_entities_by_ids(session, [h.entity_id for h in candidate])
        _validate_holdings_collection(candidate, entity_map)

        try:
            self._repo.add_holding(
                session,
                portfolio_id,
                entity_id=payload.entity_id,
                allocation_pct=round(float(payload.allocation_pct), 4),
                notes=payload.notes,
            )
            session.commit()
            refreshed = self._repo.get_portfolio(session, portfolio_id)
            assert refreshed is not None
            return _to_portfolio_detail(refreshed)
        except IntegrityError as exc:
            session.rollback()
            raise PortfolioConflictError("Duplicate company holding rejected.") from exc
        except Exception:
            session.rollback()
            raise

    def update_holding(
        self,
        session: Session,
        portfolio_id: int,
        holding_id: int,
        payload: HoldingUpdateInput,
    ) -> PortfolioDetailResponse:
        portfolio = self._repo.get_portfolio(session, portfolio_id)
        if portfolio is None:
            raise PortfolioNotFoundError(f"Portfolio id={portfolio_id} not found.")
        holding = self._repo.get_holding(session, portfolio_id, holding_id)
        if holding is None:
            raise PortfolioNotFoundError(
                f"Holding id={holding_id} not found in portfolio id={portfolio_id}."
            )

        try:
            if payload.allocation_pct is not None:
                holding.allocation_pct = round(float(payload.allocation_pct), 4)
            if payload.notes is not None:
                holding.notes = payload.notes.strip() or None

            candidate = [
                HoldingInput(
                    entity_id=h.entity_id,
                    allocation_pct=h.allocation_pct,
                    notes=h.notes,
                )
                for h in portfolio.holdings
            ]
            entity_map = self._repo.get_entities_by_ids(session, [h.entity_id for h in candidate])
            _validate_holdings_collection(candidate, entity_map)
            session.commit()
            refreshed = self._repo.get_portfolio(session, portfolio_id)
            assert refreshed is not None
            return _to_portfolio_detail(refreshed)
        except Exception:
            session.rollback()
            raise

    def delete_holding(
        self, session: Session, portfolio_id: int, holding_id: int
    ) -> PortfolioDetailResponse:
        portfolio = self._repo.get_portfolio(session, portfolio_id)
        if portfolio is None:
            raise PortfolioNotFoundError(f"Portfolio id={portfolio_id} not found.")
        holding = self._repo.get_holding(session, portfolio_id, holding_id)
        if holding is None:
            raise PortfolioNotFoundError(
                f"Holding id={holding_id} not found in portfolio id={portfolio_id}."
            )

        try:
            self._repo.delete_holding(session, holding)
            remaining = [
                HoldingInput(
                    entity_id=h.entity_id,
                    allocation_pct=h.allocation_pct,
                    notes=h.notes,
                )
                for h in portfolio.holdings
                if h.id != holding_id
            ]
            entity_map = self._repo.get_entities_by_ids(session, [h.entity_id for h in remaining])
            _validate_holdings_collection(remaining, entity_map)
            session.commit()
            refreshed = self._repo.get_portfolio(session, portfolio_id)
            assert refreshed is not None
            return _to_portfolio_detail(refreshed)
        except Exception:
            session.rollback()
            raise

    def delete_portfolio(self, session: Session, portfolio_id: int) -> None:
        portfolio = self._repo.get_portfolio(session, portfolio_id)
        if portfolio is None:
            raise PortfolioNotFoundError(f"Portfolio id={portfolio_id} not found.")
        try:
            self._repo.delete_portfolio(session, portfolio)
            session.commit()
        except Exception:
            session.rollback()
            raise

    def get_exposure_summary(
        self, session: Session, portfolio_id: int
    ) -> PortfolioExposureSummaryResponse:
        portfolio_detail = self.get_portfolio_detail(session, portfolio_id)
        events, entities_map, evidences_map = self._repo.load_events_for_exposure(session)
        graphs = [
            EventGraphInput(
                event=ev,
                entities=entities_map.get(ev.id, []),
                evidences=evidences_map.get(ev.id, []),
            )
            for ev in events
        ]
        summary, _, _ = analyze_portfolio_exposure(portfolio_detail, graphs)
        return summary

    def get_exposure_events(
        self,
        session: Session,
        portfolio_id: int,
        *,
        page: int = 1,
        page_size: int = 20,
        exposure_type: str | None = None,
        category: str | None = None,
    ) -> PaginatedPortfolioEventExposureResponse:
        portfolio_detail = self.get_portfolio_detail(session, portfolio_id)
        events, entities_map, evidences_map = self._repo.load_events_for_exposure(session)
        graphs = [
            EventGraphInput(
                event=ev,
                entities=entities_map.get(ev.id, []),
                evidences=evidences_map.get(ev.id, []),
            )
            for ev in events
        ]
        _, all_items, _ = analyze_portfolio_exposure(portfolio_detail, graphs)
        available_cats = sorted({item.event_category for item in all_items})

        filtered = all_items
        if exposure_type:
            et = exposure_type.strip().lower()
            if et == "direct":
                filtered = [i for i in filtered if i.direct_holdings]
            elif et == "sector":
                filtered = [i for i in filtered if i.sector_holdings]
            elif et in {"ambiguous", "unresolved", "ambiguous_or_unresolved"}:
                filtered = [
                    i
                    for i in filtered
                    if any(
                        m.resolution_status == et or et == "ambiguous_or_unresolved"
                        for m in i.ambiguous_or_unresolved_mentions
                    )
                ]
        if category:
            filtered = [i for i in filtered if i.event_category == category.strip()]

        total = len(filtered)
        total_pages = math.ceil(total / page_size) if total > 0 else 0
        start = (page - 1) * page_size
        page_items = filtered[start : start + page_size]

        return PaginatedPortfolioEventExposureResponse(
            portfolio_id=portfolio_detail.id,
            portfolio_name=portfolio_detail.name,
            items=page_items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            available_categories=available_cats,
        )

    def get_exposure_companies(
        self, session: Session, portfolio_id: int
    ) -> PortfolioCompanyExposureListResponse:
        summary = self.get_exposure_summary(session, portfolio_id)
        return PortfolioCompanyExposureListResponse(
            portfolio_id=summary.portfolio.id,
            portfolio_name=summary.portfolio.name,
            direct_exposure_pct=summary.direct_exposure_pct,
            sector_exposure_pct=summary.sector_exposure_pct,
            unique_total_exposure_pct=summary.unique_total_exposure_pct,
            companies=summary.company_exposures,
            boundary_note=summary.boundary_note,
        )
