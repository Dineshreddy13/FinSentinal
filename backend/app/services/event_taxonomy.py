from dataclasses import dataclass
from enum import StrEnum

TAXONOMY_VERSION = "1.0.0"


class EventCategory(StrEnum):
    """Extensible versioned financial event taxonomy."""

    EARNINGS_FINANCIAL_RESULTS = "earnings_financial_results"
    MERGERS_ACQUISITIONS = "mergers_acquisitions"
    REGULATORY_POLICY = "regulatory_policy"
    LITIGATION_INVESTIGATIONS = "litigation_investigations"
    MANAGEMENT_CHANGES = "management_changes"
    CONTRACTS_ORDERS = "contracts_orders"
    PRODUCT_BUSINESS_DEVELOPMENTS = "product_business_developments"
    FINANCING_CREDIT = "financing_credit"
    OPERATIONS_SUPPLY_CHAIN = "operations_supply_chain"
    CYBERSECURITY_INCIDENTS = "cybersecurity_incidents"
    MACROECONOMIC_EVENTS = "macroeconomic_events"
    CORPORATE_ACTIONS = "corporate_actions"


@dataclass(frozen=True, slots=True)
class EventTaxonomyRule:
    """Deterministic keyword, phrase, and GKG theme matching rule for one category."""

    category: EventCategory
    label: str
    phrases: tuple[str, ...]
    gkg_themes: tuple[str, ...] = ()
    default_role: str = "subject"


EVENT_TAXONOMY_RULES: tuple[EventTaxonomyRule, ...] = (
    EventTaxonomyRule(
        category=EventCategory.EARNINGS_FINANCIAL_RESULTS,
        label="Earnings and financial results",
        phrases=(
            "financial results",
            "quarterly results",
            "first quarter",
            "second quarter",
            "third quarter",
            "fourth quarter",
            "q1 results",
            "q2 results",
            "q3 results",
            "q4 results",
            "unaudited",
            "audited",
            "net profit",
            "ebitda",
            "quarterly earnings",
            "earnings report",
            "annual results",
            "revenue rose",
            "revenue fell",
            "guidance",
        ),
        gkg_themes=("ECON_EARNINGSREPORT",),
    ),
    EventTaxonomyRule(
        category=EventCategory.MERGERS_ACQUISITIONS,
        label="Mergers and acquisitions",
        phrases=(
            "share purchase agreement",
            "acquisition",
            "acquires",
            "acquired",
            "acquire stake",
            "merger",
            "amalgamation",
            "demerger",
            "divestment",
            "sale of equity shares",
            "buyout",
            "takeover",
            "joint venture",
            "slump sale",
        ),
        gkg_themes=("ECON_MERGER",),
        default_role="acquirer_or_target",
    ),
    EventTaxonomyRule(
        category=EventCategory.REGULATORY_POLICY,
        label="Regulatory and policy changes",
        phrases=(
            "regulation",
            "regulations",
            "directions,",
            "directions 20",
            "rbi circular",
            "sebi",
            "regulatory board",
            "amendment",
            "notification",
            "compliance directive",
            "policy framework",
            "statutory approval",
            "gazette",
            "foreign exchange management",
        ),
        gkg_themes=("EPU_POLICY", "GOV_REGULATION"),
        default_role="affected_or_regulator",
    ),
    EventTaxonomyRule(
        category=EventCategory.LITIGATION_INVESTIGATIONS,
        label="Litigation and investigations",
        phrases=(
            "lawsuit",
            "litigation",
            "investigation",
            "probe",
            "penalty",
            "show cause notice",
            "adjudication",
            "tribunal",
            "nclt",
            "supreme court",
            "high court",
            "arbitration",
            "enforcement directorate",
            "fraud",
            "subpoena",
        ),
        gkg_themes=("TRIAL", "CORRUPTION"),
    ),
    EventTaxonomyRule(
        category=EventCategory.MANAGEMENT_CHANGES,
        label="Management changes",
        phrases=(
            "change in directors",
            "change in director",
            "kmp",
            "chief executive officer",
            "ceo",
            "cfo",
            "managing director",
            "resignation of",
            "appointment of",
            "board of directors",
            "key managerial personnel",
            "auditor",
            "company secretary",
        ),
    ),
    EventTaxonomyRule(
        category=EventCategory.CONTRACTS_ORDERS,
        label="Contracts and business orders",
        phrases=(
            "bagged order",
            "awarded contract",
            "purchase order",
            "work order",
            "letter of award",
            "multi-year contract",
            "supply agreement",
            "mou signed",
            "memorandum of understanding",
            "tender won",
            "contract win",
            "order worth",
        ),
    ),
    EventTaxonomyRule(
        category=EventCategory.PRODUCT_BUSINESS_DEVELOPMENTS,
        label="Product and business developments",
        phrases=(
            "product launch",
            "launches",
            "new plant",
            "capacity expansion",
            "commercial production",
            "commissioning",
            "strategic partnership",
            "cloud partnership",
            "patent granted",
            "fda approval",
            "clinical trial",
            "r&d center",
        ),
    ),
    EventTaxonomyRule(
        category=EventCategory.FINANCING_CREDIT,
        label="Financing and credit events",
        phrases=(
            "credit rating",
            "rating upgrade",
            "rating downgrade",
            "non-convertible debentures",
            "ncd",
            "bond issue",
            "debt instruments",
            "qip",
            "qualified institutional placement",
            "rights issue",
            "fundraising",
            "term loan",
            "refinancing",
            "sovereign gold bond",
            "premature redemption",
        ),
        gkg_themes=("ECON_DEBT", "ECON_CREDIT"),
    ),
    EventTaxonomyRule(
        category=EventCategory.OPERATIONS_SUPPLY_CHAIN,
        label="Operations and supply-chain disruptions",
        phrases=(
            "plant shutdown",
            "factory closure",
            "supply chain disruption",
            "strike",
            "lockout",
            "outage",
            "force majeure",
            "production halt",
            "fire incident",
            "export ban",
            "port congestion",
            "shortage of",
        ),
    ),
    EventTaxonomyRule(
        category=EventCategory.CYBERSECURITY_INCIDENTS,
        label="Cybersecurity incidents",
        phrases=(
            "cybersecurity incident",
            "cyber attack",
            "cyberattack",
            "ransomware",
            "data breach",
            "unauthorized access",
            "security breach",
            "phishing",
            "it systems outage",
        ),
        gkg_themes=("CYBER_ATTACK",),
    ),
    EventTaxonomyRule(
        category=EventCategory.MACROECONOMIC_EVENTS,
        label="Macroeconomic events",
        phrases=(
            "repo rate",
            "monetary policy",
            "mpc",
            "inflation",
            "cpi",
            "gdp growth",
            "interest rate",
            "rate hike",
            "rate cut",
            "fiscal deficit",
            "forex reserves",
            "current account",
            "central bank",
        ),
        gkg_themes=("ECON_INFLATION", "ECON_INTEREST_RATE", "ECON_CENTRALBANK"),
    ),
    EventTaxonomyRule(
        category=EventCategory.CORPORATE_ACTIONS,
        label="Corporate actions",
        phrases=(
            "dividend",
            "interim dividend",
            "bonus issue",
            "stock split",
            "sub-division of shares",
            "buyback",
            "buy back",
            "record date",
            "ex-date",
            "agm",
            "annual general meeting",
            "postal ballot",
        ),
    ),
)
