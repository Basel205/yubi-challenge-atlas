"""Compliance results, state evaluations, cases, and reason codes (5.8, 6.10, 8.10, 19.3)."""

from enum import StrEnum
from typing import Final, Literal, Self

from pydantic import Field, model_validator

from atlas.contracts.base import (
    AtlasBool,
    AtlasInt,
    AtlasStr,
    BigInt,
    Frozen,
    NonEmptyStr,
    NonNegativeBigInt,
)
from atlas.contracts.enums import BreachOrigin, ComplianceState, RuleStatus

RuleUnit = Literal["paise", "paise_bps", "paise_milli_years", "count", "bps", "sessions"]

REASON_CODES: Final[dict[str, str]] = {
    "STRUCT.INVALID": "Basket structure invalid (legs, uniqueness, or idempotency)",
    "NO_ALLOCATION": "Shared liquidity clearing allocated zero units to all legs",
    "R01.PASS": "No short sales; resulting holdings non-negative",
    "R01.SHORT_SELL": "Sell quantity exceeds held position quantity",
    "R01.DATA_UNKNOWN": "Position quantity unavailable",
    "R02.PASS": "Post-trade cash non-negative",
    "R02.INSUFFICIENT_CASH": "Post-trade cash negative after buys and fees",
    "R03.PASS": "Lot size and minimum ticket satisfied",
    "R03.LOT_SIZE": "Quantity is not a multiple of lot_size",
    "R03.MIN_TICKET": "Leg value is below min_ticket_paise",
    "R03.DATA_UNKNOWN": "Invalid or missing instrument attributes",
    "R04.PASS": "Instrument active with fresh positive dirty price",
    "R04.INSTRUMENT_NOT_TRADABLE": "Instrument status is not ACTIVE or is quarantined",
    "R04.PRICE_UNUSABLE": "Price missing, invalid, stale, or non-positive",
    "R04.DATA_UNKNOWN": "Quote unavailable",
    "R05.PASS": "Approval valid, signed, bound, and unused",
    "R05.INVALID": "Approval failed R05 validation check",
    "R06.PASS": "Asset class permitted",
    "R06.NOT_APPLICABLE": "Permitted asset classes not configured",
    "R06.ASSET_CLASS_PROHIBITED": "Instrument asset_class not in permitted_asset_classes",
    "R07.PASS": "Issuer and sector permitted",
    "R07.EXCLUDED_ISSUER": "Instrument issuer is in excluded_issuers",
    "R07.EXCLUDED_SECTOR": "Instrument sector is in excluded_sectors",
    "R08.PASS": "Credit rating meets floor",
    "R08.NOT_APPLICABLE": "No rating floor configured",
    "R08.BELOW_MIN_RATING": "Rating ordinal exceeds effective rating floor",
    "R08.DATA_UNKNOWN": "Rating is None on a rating-applicable instrument",
    "R09.PASS": "Remaining tenor within limit",
    "R09.NOT_APPLICABLE": "No maximum tenor limit configured",
    "R09.TENOR_EXCEEDED": "Remaining tenor exceeds max_tenor_months",
    "R09.DATA_UNKNOWN": "Maturity date invalid or unavailable",
    "R10.PASS": "Instrument risk level within client tier",
    "R10.RISK_LEVEL_EXCEEDED": "Instrument risk_level exceeds client risk_tier",
    "R11.PASS": "Growth-asset exposure within limit",
    "R11.NOT_APPLICABLE": "No growth exposure cap configured",
    "R11.GROWTH_EXCEEDED": "Growth exposure exceeds cap",
    "R11.DATA_UNKNOWN": "Growth position price unavailable",
    "R12.PASS": "Issuer exposure within limit",
    "R12.NOT_APPLICABLE": "No issuer exposure cap configured",
    "R12.ISSUER_EXCEEDED": "Issuer exposure exceeds cap",
    "R12.DATA_UNKNOWN": "Position price unavailable for issuer",
    "R13.PASS": "Sector exposure within limit",
    "R13.NOT_APPLICABLE": "No sector exposure cap configured",
    "R13.SECTOR_EXCEEDED": "Sector exposure exceeds cap",
    "R13.DATA_UNKNOWN": "Position price unavailable for sector",
    "R14.PASS": "Single-instrument exposure within limit",
    "R14.NOT_APPLICABLE": "No single-instrument cap configured",
    "R14.INSTRUMENT_EXCEEDED": "Single-instrument exposure exceeds cap",
    "R14.DATA_UNKNOWN": "Position price unavailable for instrument",
    "R15.PASS": "Low-rated bucket exposure within limit",
    "R15.NOT_APPLICABLE": "No low-rated cap configured",
    "R15.LOWRATED_EXCEEDED": "Low-rated exposure exceeds cap",
    "R15.DATA_UNKNOWN": "Rating or price unavailable for rating-applicable holding",
    "R16.PASS": "Liquid buffer meets minimum",
    "R16.NOT_APPLICABLE": "No minimum liquid buffer configured",
    "R16.LIQUID_BUFFER_BELOW_MIN": "Liquid buffer below minimum bps of NAV",
    "R16.DATA_UNKNOWN": "Position price unavailable for liquid buffer",
    "R17.PASS": "Liquid buffer covers near-term withdrawals",
    "R17.LIQUIDITY_COVERAGE_SHORTFALL": "Available withdrawal obligations exceed liquid buffer",
    "R18.PASS": "Illiquid exposure within limit",
    "R18.NOT_APPLICABLE": "No illiquid exposure cap configured",
    "R18.ILLIQUID_EXCEEDED": "Illiquid exposure exceeds cap",
    "R18.DATA_UNKNOWN": "Illiquid position price unavailable",
    "R19.PASS": "Allocated quantities within shared capacity and reservation",
    "R19.CAPACITY_EXCEEDED": "Leg quantity exceeds reserved/available capacity",
    "R19.DATA_UNKNOWN": "Market capacity missing",
    "R20.PASS": "Portfolio modified duration within limit",
    "R20.NOT_APPLICABLE": "No maximum duration configured",
    "R20.DURATION_EXCEEDED": "Portfolio modified duration exceeds cap",
    "R20.DATA_UNKNOWN": "Duration or price unavailable for position",
    "R21.PASS": "Scenario CVaR within advisory limit",
    "R21.NOT_APPLICABLE": "No CVaR limit configured",
    "R21.CVAR_EXCEEDED": "Scenario CVaR exceeds cvar_limit_bps (soft)",
    "R22.PASS": "Cumulative transaction costs within advisory budget",
    "R22.NOT_APPLICABLE": "No cost budget configured",
    "R22.COST_BUDGET_EXCEEDED": "Cumulative cost exceeds annualized budget (soft)",
    "R23.PASS": "Active client profile valid for session",
    "R23.PROFILE_INVALID": "Profile effective window does not cover current session",
    "R24.PASS": "Cure criterion satisfied",
    "R24.NO_IMPROVEMENT": "Cure basket did not strictly improve any violated component",
    "R24.WORSENED": "Cure basket worsened an effective component violation",
    "R24.NEW_UNKNOWN": "Cure basket introduced an UNKNOWN component",
    "R24.BUY_NOT_ALLOWED_WITH_UNKNOWN": "Buy leg disallowed while account has UNKNOWN component",
    "R24.PURPOSE_REQUIRED": "Non-CURE/EXIT buy basket disallowed in cure mode",
    "R25.PASS": "Cure window not exceeded",
    "R25.ESCALATED": "Time in breach exceeded cure_window_sessions or exit_deadline_sessions",
}


class RuleResult(Frozen):
    """Tri-state evaluation result for a single (rule_id, key) component (Section 5.8, 19.2)."""

    rule_id: NonEmptyStr
    rule_version: AtlasInt = Field(ge=1)
    key: AtlasStr
    status: RuleStatus
    applicable: AtlasBool
    measure: BigInt | None
    limit: BigInt | None
    violation: NonNegativeBigInt
    unit: RuleUnit
    reason_code: NonEmptyStr

    @model_validator(mode="after")
    def _validate_invariants(self) -> Self:
        if not self.applicable and self.status != RuleStatus.PASS:
            raise ValueError(
                f"Inapplicable rule {self.rule_id} must have status PASS, got {self.status}"
            )
        if self.status in (RuleStatus.PASS, RuleStatus.UNKNOWN) and self.violation != 0:
            raise ValueError(
                f"RuleResult with status {self.status} must have violation == 0, "
                f"got {self.violation}"
            )
        return self


class BasketVerdict(Frozen):
    """Authoritative compliance gate verdict for a TradeBasket (Section 5.8)."""

    basket_id: NonEmptyStr
    decision: Literal["APPROVE", "REJECT"]
    cure_mode: AtlasBool
    before: tuple[RuleResult, ...]
    after: tuple[RuleResult, ...]
    failed: tuple[NonEmptyStr, ...]
    evidence_hash: NonEmptyStr

    @model_validator(mode="after")
    def _validate_sorted_results(self) -> Self:
        before_keys = [(r.rule_id, r.key) for r in self.before]
        if before_keys != sorted(before_keys):
            raise ValueError("BasketVerdict.before must be sorted by (rule_id, key)")
        after_keys = [(r.rule_id, r.key) for r in self.after]
        if after_keys != sorted(after_keys):
            raise ValueError("BasketVerdict.after must be sorted by (rule_id, key)")
        return self


class StateEvaluation(Frozen):
    """Daily passive sweep evaluation result for one account (Section 19.3)."""

    account_id: NonEmptyStr
    session: AtlasInt = Field(ge=0)
    state: ComplianceState
    origin: BreachOrigin | None
    results: tuple[RuleResult, ...]
    failing: tuple[NonEmptyStr, ...]
    unknown: tuple[NonEmptyStr, ...]
    valuation_uncertain: AtlasBool

    @model_validator(mode="after")
    def _validate_sorted_results(self) -> Self:
        keys = [(r.rule_id, r.key) for r in self.results]
        if keys != sorted(keys):
            raise ValueError("StateEvaluation.results must be sorted by (rule_id, key)")
        return self


class CaseType(StrEnum):
    """Escalation case classifications (Section 8.10)."""

    INFEASIBLE_CURE = "INFEASIBLE_CURE"
    UNRESOLVED_BREACH = "UNRESOLVED_BREACH"
    DATA_QUALITY = "DATA_QUALITY"
    OBJECTIVE_UNATTAINABLE = "OBJECTIVE_UNATTAINABLE"
    EXIT_OVERDUE = "EXIT_OVERDUE"
    INCIDENT = "INCIDENT"


class CaseStatus(StrEnum):
    """Escalation case lifecycle statuses (Section 8.10)."""

    OPEN = "OPEN"
    UPDATED = "UPDATED"
    RESOLVED = "RESOLVED"


class CaseEvidence(Frozen):
    """Structured evidence snapshot attached to an escalation Case (Section 8.10)."""

    state_hash: NonEmptyStr
    nav_paise: AtlasInt
    attempted_basket_ids: tuple[NonEmptyStr, ...]
    notes: tuple[AtlasStr, ...]


class Case(Frozen):
    """Escalation case contract (Section 8.10)."""

    case_id: NonEmptyStr
    account_id: NonEmptyStr
    type: CaseType
    opened_session: AtlasInt = Field(ge=0)
    status: CaseStatus
    components: tuple[NonEmptyStr, ...]
    evidence: CaseEvidence
    updates: tuple[AtlasInt, ...]
