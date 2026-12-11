import re
from dataclasses import dataclass
from enum import StrEnum

_CORP_SUFFIX_RE = re.compile(
    r"\b(limited|ltd|incorporated|inc|corporation|corp|private|pvt|plc)\b",
    re.IGNORECASE,
)
_PUNCT_SPACE_RE = re.compile(r"[^a-z0-9]+")
_WHITESPACE_RE = re.compile(r"\s+")


class EntityResolutionStatus(StrEnum):
    """Resolution state of a company or regulator mention."""

    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    UNRESOLVED = "unresolved"


NIFTY50_PROVENANCE_SOURCE = (
    "NSE Indices (niftyindices.com) verified via NSE Market Data MCP "
    "(bhavcopy/nse_lookup_symbol & search_symbols)"
)
NIFTY50_VERIFICATION_DATE = "2026-12-10"


@dataclass(frozen=True, slots=True)
class EntitySeedSpec:
    """Seed definition for a canonical entity and its aliases."""

    canonical_key: str
    canonical_name: str
    ticker: str | None
    exchange: str | None
    entity_type: str
    sector: str | None
    aliases: tuple[tuple[str, str, bool], ...]  # (alias_text, alias_type, is_ambiguous)
    is_active: bool = True
    membership_note: str | None = None


@dataclass(frozen=True, slots=True)
class EntityAliasRecord:
    """Loaded alias entry for deterministic matching."""

    entity_id: int
    canonical_key: str
    canonical_name: str
    ticker: str | None
    sector: str | None
    alias_text: str
    normalized_alias: str
    alias_type: str
    is_ambiguous: bool


@dataclass(frozen=True, slots=True)
class EntityMentionMatch:
    """Outcome of resolving one entity mention in an article."""

    entity_id: int | None
    canonical_key: str | None
    mention_text: str
    normalized_mention: str
    resolution_status: EntityResolutionStatus
    match_method: str
    candidate_entity_keys: tuple[str, ...] = ()


def normalize_entity_text(raw: str) -> str:
    """Normalize entity names conservatively without fuzzy guesswork."""
    lowered = raw.strip().lower().replace("&", " and ")
    without_suffix = _CORP_SUFFIX_RE.sub(" ", lowered)
    alnum = _PUNCT_SPACE_RE.sub(" ", without_suffix)
    return _WHITESPACE_RE.sub(" ", alnum).strip()


DEFAULT_ENTITY_SEEDS: tuple[EntitySeedSpec, ...] = (
    EntitySeedSpec(
        canonical_key="NSE:RELIANCE",
        canonical_name="Reliance Industries Limited",
        ticker="RELIANCE",
        exchange="NSE",
        entity_type="company",
        sector="Oil, Gas & Consumable Fuels",
        aliases=(
            ("RELIANCE", "ticker", False),
            ("Reliance Industries Limited", "legal_name", False),
            ("Reliance Industries", "common_name", False),
            ("RIL", "short_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:TCS",
        canonical_name="Tata Consultancy Services Limited",
        ticker="TCS",
        exchange="NSE",
        entity_type="company",
        sector="Information Technology",
        aliases=(
            ("TCS", "ticker", False),
            ("Tata Consultancy Services Limited", "legal_name", False),
            ("Tata Consultancy Services", "common_name", False),
            ("Tata", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:INFY",
        canonical_name="Infosys Limited",
        ticker="INFY",
        exchange="NSE",
        entity_type="company",
        sector="Information Technology",
        aliases=(
            ("INFY", "ticker", False),
            ("Infosys Limited", "legal_name", False),
            ("Infosys", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:HDFCBANK",
        canonical_name="HDFC Bank Limited",
        ticker="HDFCBANK",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("HDFCBANK", "ticker", False),
            ("HDFC Bank Limited", "legal_name", False),
            ("HDFC Bank", "common_name", False),
            ("HDFC", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:HDFCLIFE",
        canonical_name="HDFC Life Insurance Company Limited",
        ticker="HDFCLIFE",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("HDFCLIFE", "ticker", False),
            ("HDFC Life Insurance Company Limited", "legal_name", False),
            ("HDFC Life", "common_name", False),
            ("HDFC", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:ICICIBANK",
        canonical_name="ICICI Bank Limited",
        ticker="ICICIBANK",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("ICICIBANK", "ticker", False),
            ("ICICI Bank Limited", "legal_name", False),
            ("ICICI Bank", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:SBIN",
        canonical_name="State Bank of India",
        ticker="SBIN",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("SBIN", "ticker", False),
            ("State Bank of India", "legal_name", False),
            ("SBI", "short_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:BHARTIARTL",
        canonical_name="Bharti Airtel Limited",
        ticker="BHARTIARTL",
        exchange="NSE",
        entity_type="company",
        sector="Telecommunication",
        aliases=(
            ("BHARTIARTL", "ticker", False),
            ("Bharti Airtel Limited", "legal_name", False),
            ("Bharti Airtel", "common_name", False),
            ("Airtel", "short_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:LT",
        canonical_name="Larsen & Toubro Limited",
        ticker="LT",
        exchange="NSE",
        entity_type="company",
        sector="Construction",
        aliases=(
            ("Larsen & Toubro Limited", "legal_name", False),
            ("Larsen & Toubro", "common_name", False),
            ("Larsen and Toubro", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:ITC",
        canonical_name="ITC Limited",
        ticker="ITC",
        exchange="NSE",
        entity_type="company",
        sector="Fast Moving Consumer Goods",
        aliases=(
            ("ITC Limited", "legal_name", False),
            ("ITC", "ticker", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:HINDUNILVR",
        canonical_name="Hindustan Unilever Limited",
        ticker="HINDUNILVR",
        exchange="NSE",
        entity_type="company",
        sector="Fast Moving Consumer Goods",
        aliases=(
            ("HINDUNILVR", "ticker", False),
            ("Hindustan Unilever Limited", "legal_name", False),
            ("Hindustan Unilever", "common_name", False),
            ("HUL", "short_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:AXISBANK",
        canonical_name="Axis Bank Limited",
        ticker="AXISBANK",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("AXISBANK", "ticker", False),
            ("Axis Bank Limited", "legal_name", False),
            ("Axis Bank", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:KOTAKBANK",
        canonical_name="Kotak Mahindra Bank Limited",
        ticker="KOTAKBANK",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("KOTAKBANK", "ticker", False),
            ("Kotak Mahindra Bank Limited", "legal_name", False),
            ("Kotak Mahindra Bank", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:WIPRO",
        canonical_name="Wipro Limited",
        ticker="WIPRO",
        exchange="NSE",
        entity_type="company",
        sector="Information Technology",
        aliases=(
            ("WIPRO", "ticker", False),
            ("Wipro Limited", "legal_name", False),
            ("Wipro", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:SUNPHARMA",
        canonical_name="Sun Pharmaceutical Industries Limited",
        ticker="SUNPHARMA",
        exchange="NSE",
        entity_type="company",
        sector="Healthcare",
        aliases=(
            ("SUNPHARMA", "ticker", False),
            ("Sun Pharmaceutical Industries Limited", "legal_name", False),
            ("Sun Pharma", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:MARUTI",
        canonical_name="Maruti Suzuki India Limited",
        ticker="MARUTI",
        exchange="NSE",
        entity_type="company",
        sector="Automobile and Auto Components",
        aliases=(
            ("MARUTI", "ticker", False),
            ("Maruti Suzuki India Limited", "legal_name", False),
            ("Maruti Suzuki", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:TATAMOTORS",
        canonical_name="Tata Motors Limited",
        ticker="TATAMOTORS",
        exchange="NSE",
        entity_type="company",
        sector="Automobile and Auto Components",
        aliases=(
            ("TATAMOTORS", "ticker", False),
            ("Tata Motors Limited", "legal_name", False),
            ("Tata Motors", "common_name", False),
            ("Tata", "short_name", True),
        ),
        is_active=False,
        membership_note=(
            "Historical pre-demerger ticker (last traded 2025-10-23 on NSE); active NIFTY 50 "
            "passenger vehicle constituent continues under NSE:TMPV."
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:TMPV",
        canonical_name="Tata Motors Passenger Vehicles Limited",
        ticker="TMPV",
        exchange="NSE",
        entity_type="company",
        sector="Automobile and Auto Components",
        aliases=(
            ("TMPV", "ticker", False),
            ("Tata Motors Passenger Vehicles Limited", "legal_name", False),
            ("Tata Motors Passenger Vehicles", "common_name", False),
            ("Tata", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:TATASTEEL",
        canonical_name="Tata Steel Limited",
        ticker="TATASTEEL",
        exchange="NSE",
        entity_type="company",
        sector="Metals & Mining",
        aliases=(
            ("TATASTEEL", "ticker", False),
            ("Tata Steel Limited", "legal_name", False),
            ("Tata Steel", "common_name", False),
            ("Tata", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:BAJFINANCE",
        canonical_name="Bajaj Finance Limited",
        ticker="BAJFINANCE",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("BAJFINANCE", "ticker", False),
            ("Bajaj Finance Limited", "legal_name", False),
            ("Bajaj Finance", "common_name", False),
            ("Bajaj", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:BAJAJ-AUTO",
        canonical_name="Bajaj Auto Limited",
        ticker="BAJAJ-AUTO",
        exchange="NSE",
        entity_type="company",
        sector="Automobile and Auto Components",
        aliases=(
            ("BAJAJ-AUTO", "ticker", False),
            ("Bajaj Auto Limited", "legal_name", False),
            ("Bajaj Auto", "common_name", False),
            ("Bajaj", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:BAJAJFINSV",
        canonical_name="Bajaj Finserv Limited",
        ticker="BAJAJFINSV",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("BAJAJFINSV", "ticker", False),
            ("Bajaj Finserv Limited", "legal_name", False),
            ("Bajaj Finserv", "common_name", False),
            ("Bajaj", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:HCLTECH",
        canonical_name="HCL Technologies Limited",
        ticker="HCLTECH",
        exchange="NSE",
        entity_type="company",
        sector="Information Technology",
        aliases=(
            ("HCLTECH", "ticker", False),
            ("HCL Technologies Limited", "legal_name", False),
            ("HCL Technologies", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:NTPC",
        canonical_name="NTPC Limited",
        ticker="NTPC",
        exchange="NSE",
        entity_type="company",
        sector="Power",
        aliases=(
            ("NTPC", "ticker", False),
            ("NTPC Limited", "legal_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:ADANIENT",
        canonical_name="Adani Enterprises Limited",
        ticker="ADANIENT",
        exchange="NSE",
        entity_type="company",
        sector="Metals & Mining",
        aliases=(
            ("ADANIENT", "ticker", False),
            ("Adani Enterprises Limited", "legal_name", False),
            ("Adani Enterprises", "common_name", False),
            ("Adani", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:ADANIPORTS",
        canonical_name="Adani Ports and Special Economic Zone Limited",
        ticker="ADANIPORTS",
        exchange="NSE",
        entity_type="company",
        sector="Services",
        aliases=(
            ("ADANIPORTS", "ticker", False),
            ("Adani Ports and Special Economic Zone Limited", "legal_name", False),
            ("Adani Ports and Special Economic Zone", "common_name", False),
            ("Adani Ports", "common_name", False),
            ("Adani", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:APOLLOHOSP",
        canonical_name="Apollo Hospitals Enterprise Limited",
        ticker="APOLLOHOSP",
        exchange="NSE",
        entity_type="company",
        sector="Healthcare",
        aliases=(
            ("APOLLOHOSP", "ticker", False),
            ("Apollo Hospitals Enterprise Limited", "legal_name", False),
            ("Apollo Hospitals", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:ASIANPAINT",
        canonical_name="Asian Paints Limited",
        ticker="ASIANPAINT",
        exchange="NSE",
        entity_type="company",
        sector="Consumer Durables",
        aliases=(
            ("ASIANPAINT", "ticker", False),
            ("Asian Paints Limited", "legal_name", False),
            ("Asian Paints", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:BEL",
        canonical_name="Bharat Electronics Limited",
        ticker="BEL",
        exchange="NSE",
        entity_type="company",
        sector="Capital Goods",
        aliases=(
            ("BEL", "ticker", False),
            ("Bharat Electronics Limited", "legal_name", False),
            ("Bharat Electronics", "common_name", False),
        ),
        membership_note="Included in NIFTY 50 effective 2024-09-30.",
    ),
    EntitySeedSpec(
        canonical_key="NSE:CIPLA",
        canonical_name="Cipla Limited",
        ticker="CIPLA",
        exchange="NSE",
        entity_type="company",
        sector="Healthcare",
        aliases=(
            ("CIPLA", "ticker", False),
            ("Cipla Limited", "legal_name", False),
            ("Cipla", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:COALINDIA",
        canonical_name="Coal India Limited",
        ticker="COALINDIA",
        exchange="NSE",
        entity_type="company",
        sector="Oil, Gas & Consumable Fuels",
        aliases=(
            ("COALINDIA", "ticker", False),
            ("Coal India Limited", "legal_name", False),
            ("Coal India", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:DRREDDY",
        canonical_name="Dr. Reddy's Laboratories Limited",
        ticker="DRREDDY",
        exchange="NSE",
        entity_type="company",
        sector="Healthcare",
        aliases=(
            ("DRREDDY", "ticker", False),
            ("Dr. Reddy's Laboratories Limited", "legal_name", False),
            ("Dr Reddy's Laboratories", "common_name", False),
            ("Dr. Reddy's Laboratories", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:EICHERMOT",
        canonical_name="Eicher Motors Limited",
        ticker="EICHERMOT",
        exchange="NSE",
        entity_type="company",
        sector="Automobile and Auto Components",
        aliases=(
            ("EICHERMOT", "ticker", False),
            ("Eicher Motors Limited", "legal_name", False),
            ("Eicher Motors", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:ETERNAL",
        canonical_name="Eternal Limited",
        ticker="ETERNAL",
        exchange="NSE",
        entity_type="company",
        sector="Consumer Services",
        aliases=(
            ("ETERNAL", "ticker", False),
            ("Eternal Limited", "legal_name", False),
            ("Zomato Limited", "historical_legal_name", False),
            ("Zomato", "historical_common_name", False),
        ),
        membership_note=(
            "Included in NIFTY 50 effective 2025-03-28 (as Zomato Limited; now ETERNAL)."
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:GRASIM",
        canonical_name="Grasim Industries Limited",
        ticker="GRASIM",
        exchange="NSE",
        entity_type="company",
        sector="Construction Materials",
        aliases=(
            ("GRASIM", "ticker", False),
            ("Grasim Industries Limited", "legal_name", False),
            ("Grasim Industries", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:HINDALCO",
        canonical_name="Hindalco Industries Limited",
        ticker="HINDALCO",
        exchange="NSE",
        entity_type="company",
        sector="Metals & Mining",
        aliases=(
            ("HINDALCO", "ticker", False),
            ("Hindalco Industries Limited", "legal_name", False),
            ("Hindalco Industries", "common_name", False),
            ("Hindalco", "short_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:INDIGO",
        canonical_name="InterGlobe Aviation Limited",
        ticker="INDIGO",
        exchange="NSE",
        entity_type="company",
        sector="Services",
        aliases=(
            ("INDIGO", "ticker", False),
            ("InterGlobe Aviation Limited", "legal_name", False),
            ("InterGlobe Aviation", "common_name", False),
            ("IndiGo", "short_name", False),
        ),
        membership_note="Included in NIFTY 50 effective 2025-09-30.",
    ),
    EntitySeedSpec(
        canonical_key="NSE:JIOFIN",
        canonical_name="Jio Financial Services Limited",
        ticker="JIOFIN",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("JIOFIN", "ticker", False),
            ("Jio Financial Services Limited", "legal_name", False),
            ("Jio Financial Services", "common_name", False),
        ),
        membership_note="Included in NIFTY 50 effective 2025-03-28.",
    ),
    EntitySeedSpec(
        canonical_key="NSE:JSWSTEEL",
        canonical_name="JSW Steel Limited",
        ticker="JSWSTEEL",
        exchange="NSE",
        entity_type="company",
        sector="Metals & Mining",
        aliases=(
            ("JSWSTEEL", "ticker", False),
            ("JSW Steel Limited", "legal_name", False),
            ("JSW Steel", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:M&M",
        canonical_name="Mahindra & Mahindra Limited",
        ticker="M&M",
        exchange="NSE",
        entity_type="company",
        sector="Automobile and Auto Components",
        aliases=(
            ("M&M", "ticker", False),
            ("Mahindra & Mahindra Limited", "legal_name", False),
            ("Mahindra & Mahindra", "common_name", False),
            ("Mahindra and Mahindra", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:MAXHEALTH",
        canonical_name="Max Healthcare Institute Limited",
        ticker="MAXHEALTH",
        exchange="NSE",
        entity_type="company",
        sector="Healthcare",
        aliases=(
            ("MAXHEALTH", "ticker", False),
            ("Max Healthcare Institute Limited", "legal_name", False),
            ("Max Healthcare Institute", "common_name", False),
            ("Max Healthcare", "common_name", False),
        ),
        membership_note="Included in NIFTY 50 effective 2025-09-30.",
    ),
    EntitySeedSpec(
        canonical_key="NSE:NESTLEIND",
        canonical_name="Nestle India Limited",
        ticker="NESTLEIND",
        exchange="NSE",
        entity_type="company",
        sector="Fast Moving Consumer Goods",
        aliases=(
            ("NESTLEIND", "ticker", False),
            ("Nestle India Limited", "legal_name", False),
            ("Nestle India", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:ONGC",
        canonical_name="Oil & Natural Gas Corporation Limited",
        ticker="ONGC",
        exchange="NSE",
        entity_type="company",
        sector="Oil, Gas & Consumable Fuels",
        aliases=(
            ("ONGC", "ticker", False),
            ("Oil & Natural Gas Corporation Limited", "legal_name", False),
            ("Oil and Natural Gas Corporation Limited", "legal_name", False),
            ("Oil & Natural Gas Corporation", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:POWERGRID",
        canonical_name="Power Grid Corporation of India Limited",
        ticker="POWERGRID",
        exchange="NSE",
        entity_type="company",
        sector="Power",
        aliases=(
            ("POWERGRID", "ticker", False),
            ("Power Grid Corporation of India Limited", "legal_name", False),
            ("Power Grid Corporation of India", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:SBILIFE",
        canonical_name="SBI Life Insurance Company Limited",
        ticker="SBILIFE",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("SBILIFE", "ticker", False),
            ("SBI Life Insurance Company Limited", "legal_name", False),
            ("SBI Life Insurance", "common_name", False),
            ("SBI Life", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:SHRIRAMFIN",
        canonical_name="Shriram Finance Limited",
        ticker="SHRIRAMFIN",
        exchange="NSE",
        entity_type="company",
        sector="Financial Services",
        aliases=(
            ("SHRIRAMFIN", "ticker", False),
            ("Shriram Finance Limited", "legal_name", False),
            ("Shriram Finance", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:TATACONSUM",
        canonical_name="Tata Consumer Products Limited",
        ticker="TATACONSUM",
        exchange="NSE",
        entity_type="company",
        sector="Fast Moving Consumer Goods",
        aliases=(
            ("TATACONSUM", "ticker", False),
            ("Tata Consumer Products Limited", "legal_name", False),
            ("Tata Consumer Products", "common_name", False),
            ("Tata", "short_name", True),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:TECHM",
        canonical_name="Tech Mahindra Limited",
        ticker="TECHM",
        exchange="NSE",
        entity_type="company",
        sector="Information Technology",
        aliases=(
            ("TECHM", "ticker", False),
            ("Tech Mahindra Limited", "legal_name", False),
            ("Tech Mahindra", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:TITAN",
        canonical_name="Titan Company Limited",
        ticker="TITAN",
        exchange="NSE",
        entity_type="company",
        sector="Consumer Durables",
        aliases=(
            ("TITAN", "ticker", False),
            ("Titan Company Limited", "legal_name", False),
            ("Titan Company", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="NSE:TRENT",
        canonical_name="Trent Limited",
        ticker="TRENT",
        exchange="NSE",
        entity_type="company",
        sector="Consumer Services",
        aliases=(
            ("TRENT", "ticker", False),
            ("Trent Limited", "legal_name", False),
            ("Trent", "common_name", False),
        ),
        membership_note="Included in NIFTY 50 effective 2024-09-30.",
    ),
    EntitySeedSpec(
        canonical_key="NSE:ULTRACEMCO",
        canonical_name="UltraTech Cement Limited",
        ticker="ULTRACEMCO",
        exchange="NSE",
        entity_type="company",
        sector="Construction Materials",
        aliases=(
            ("ULTRACEMCO", "ticker", False),
            ("UltraTech Cement Limited", "legal_name", False),
            ("UltraTech Cement", "common_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="REG:RBI",
        canonical_name="Reserve Bank of India",
        ticker=None,
        exchange=None,
        entity_type="regulator",
        sector="Monetary & Banking Regulation",
        aliases=(
            ("Reserve Bank of India", "legal_name", False),
            ("RBI", "short_name", False),
        ),
    ),
    EntitySeedSpec(
        canonical_key="REG:SEBI",
        canonical_name="Securities and Exchange Board of India",
        ticker=None,
        exchange=None,
        entity_type="regulator",
        sector="Capital Markets Regulation",
        aliases=(
            ("Securities and Exchange Board of India", "legal_name", False),
            ("SEBI", "short_name", False),
        ),
    ),
)


class EntityResolver:
    """Deterministic exact and normalized alias resolver (no fuzzy guesswork)."""

    def __init__(self, aliases: list[EntityAliasRecord]) -> None:
        self._by_exact_lower: dict[str, list[EntityAliasRecord]] = {}
        self._by_normalized: dict[str, list[EntityAliasRecord]] = {}
        for rec in aliases:
            exact_key = rec.alias_text.strip().lower()
            self._by_exact_lower.setdefault(exact_key, []).append(rec)
            norm_key = rec.normalized_alias.strip()
            if norm_key:
                self._by_normalized.setdefault(norm_key, []).append(rec)

        # Sort longest aliases first so "Tata Consultancy Services" matches before "Tata"
        self._sorted_norm_keys = sorted(
            self._by_normalized.keys(),
            key=lambda k: len(k),
            reverse=True,
        )

    @classmethod
    def from_seed_specs(
        cls,
        seeds: tuple[EntitySeedSpec, ...] = DEFAULT_ENTITY_SEEDS,
    ) -> "EntityResolver":
        """Build an in-memory resolver directly from seed specifications (for unit tests)."""
        records: list[EntityAliasRecord] = []
        for idx, spec in enumerate(seeds, start=1):
            for alias_text, alias_type, is_ambig in spec.aliases:
                records.append(
                    EntityAliasRecord(
                        entity_id=idx,
                        canonical_key=spec.canonical_key,
                        canonical_name=spec.canonical_name,
                        ticker=spec.ticker,
                        sector=spec.sector,
                        alias_text=alias_text,
                        normalized_alias=normalize_entity_text(alias_text),
                        alias_type=alias_type,
                        is_ambiguous=is_ambig,
                    )
                )
        return cls(records)

    def resolve_mention(
        self,
        mention: str,
        *,
        method_prefix: str = "exact_alias",
    ) -> EntityMentionMatch:
        """Resolve an explicit organization/company mention string."""
        cleaned = mention.strip()
        norm = normalize_entity_text(cleaned)

        exact_hits = self._by_exact_lower.get(cleaned.lower(), [])
        if exact_hits:
            return self._classify_hits(cleaned, norm, exact_hits, match_method=f"{method_prefix}")

        norm_hits = self._by_normalized.get(norm, []) if norm else []
        if norm_hits:
            return self._classify_hits(cleaned, norm, norm_hits, match_method="normalized_alias")

        return EntityMentionMatch(
            entity_id=None,
            canonical_key=None,
            mention_text=cleaned,
            normalized_mention=norm or cleaned.lower(),
            resolution_status=EntityResolutionStatus.UNRESOLVED,
            match_method="unresolved_mention",
        )

    @staticmethod
    def _classify_hits(
        mention: str,
        norm: str,
        hits: list[EntityAliasRecord],
        *,
        match_method: str,
    ) -> EntityMentionMatch:
        unique_entities = {h.entity_id: h for h in hits}
        candidate_keys = tuple(sorted(h.canonical_key for h in unique_entities.values()))
        any_marked_ambig = any(h.is_ambiguous for h in hits)

        if len(unique_entities) == 1 and not any_marked_ambig:
            target = next(iter(unique_entities.values()))
            return EntityMentionMatch(
                entity_id=target.entity_id,
                canonical_key=target.canonical_key,
                mention_text=mention,
                normalized_mention=norm or mention.lower(),
                resolution_status=EntityResolutionStatus.RESOLVED,
                match_method=match_method,
            )

        return EntityMentionMatch(
            entity_id=None,
            canonical_key=None,
            mention_text=mention,
            normalized_mention=norm or mention.lower(),
            resolution_status=EntityResolutionStatus.AMBIGUOUS,
            match_method=match_method,
            candidate_entity_keys=candidate_keys,
        )

    def resolve_from_article(
        self,
        *,
        title: str,
        summary: str | None = None,
        gkg_organizations: list[str] | None = None,
        source_attribution: str = "",
    ) -> list[EntityMentionMatch]:
        """Resolve all company/regulator mentions from title, summary, and GKG orgs."""
        matches: list[EntityMentionMatch] = []
        resolved_ids: set[int] = set()
        seen_ambig_keys: set[tuple[str, ...]] = set()
        seen_unresolved_norms: set[str] = set()

        # 1. Exact/normalized match against NSE filing title or explicit GKG organization list
        explicit_candidates: list[tuple[str, str]] = []
        for org in gkg_organizations or []:
            if org.strip():
                explicit_candidates.append((org.strip(), "gkg_organization"))

        if "NSE" in source_attribution.upper() and title.strip():
            explicit_candidates.append((title.strip(), "title_company_name"))

        for candidate_text, method in explicit_candidates:
            res = self.resolve_mention(candidate_text, method_prefix=method)
            if (
                res.resolution_status == EntityResolutionStatus.RESOLVED
                and res.entity_id is not None
            ):
                if res.entity_id not in resolved_ids:
                    resolved_ids.add(res.entity_id)
                    matches.append(res)
            elif res.resolution_status == EntityResolutionStatus.AMBIGUOUS:
                if res.candidate_entity_keys not in seen_ambig_keys:
                    seen_ambig_keys.add(res.candidate_entity_keys)
                    matches.append(res)
            else:
                if res.normalized_mention not in seen_unresolved_norms:
                    seen_unresolved_norms.add(res.normalized_mention)
                    matches.append(res)

        # 2. Scan normalized title + summary text with word boundaries, masking matched spans
        #    so "Tata Consultancy Services" does not also trigger ambiguous "Tata".
        combined_raw = f"{title} {summary or ''}".strip()
        norm_text = f" {normalize_entity_text(combined_raw)} "
        masked_text = norm_text

        for norm_alias in self._sorted_norm_keys:
            if len(norm_alias) < 2:
                continue
            pattern = re.compile(rf"(?<!\S){re.escape(norm_alias)}(?!\S)")
            if not pattern.search(masked_text):
                continue

            hits = self._by_normalized[norm_alias]
            match_obj = self._classify_hits(
                hits[0].alias_text,
                norm_alias,
                hits,
                match_method="normalized_alias",
            )
            if match_obj.resolution_status == EntityResolutionStatus.RESOLVED:
                assert match_obj.entity_id is not None
                if match_obj.entity_id not in resolved_ids:
                    resolved_ids.add(match_obj.entity_id)
                    matches.append(match_obj)
                # Mask resolved longer name so embedded ambiguous token isn't double-counted
                masked_text = pattern.sub(" ", masked_text)
            elif match_obj.resolution_status == EntityResolutionStatus.AMBIGUOUS:
                # Only report ambiguity if none of its candidate entities were already resolved
                candidate_ids = {h.entity_id for h in hits}
                if not (candidate_ids & resolved_ids):
                    if match_obj.candidate_entity_keys not in seen_ambig_keys:
                        seen_ambig_keys.add(match_obj.candidate_entity_keys)
                        matches.append(match_obj)

        return matches
