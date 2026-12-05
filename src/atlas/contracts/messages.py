"""Inter-agent message contracts, typed payloads, and sender permissions (5.10, 8.10)."""

from enum import StrEnum
from typing import Final, Literal, Self

from pydantic import Field, model_validator

from atlas.contracts.base import (
    AtlasInt,
    AtlasStr,
    BigInt,
    Frozen,
    NonEmptyStr,
    validate_no_floats_or_unsafe_types,
)
from atlas.contracts.enums import Purpose, Side
from atlas.contracts.results import Case, RuleResult
from atlas.contracts.trades import TradeBasket
from atlas.core.errors import UnauthorizedMessage


class Role(StrEnum):
    """System agent and infrastructure roles (Section 5.10)."""

    PROFILING = "PROFILING"
    ALLOCATION = "ALLOCATION"
    RISK = "RISK"
    REBALANCING = "REBALANCING"
    CURE_PLANNER = "CURE_PLANNER"
    GATE = "GATE"
    EXECUTOR = "EXECUTOR"
    ESCALATION = "ESCALATION"
    ORCHESTRATOR = "ORCHESTRATOR"


class MessageType(StrEnum):
    """Typed message names on the in-process message bus (Section 5.10)."""

    CONSTRAINT_SET_PUBLISHED = "ConstraintSetPublished"
    TARGET_PORTFOLIO_PROPOSED = "TargetPortfolioProposed"
    RISK_ASSESSMENT_PUBLISHED = "RiskAssessmentPublished"
    TRADE_BASKET_PROPOSED = "TradeBasketProposed"
    HEADROOM_RESPONSE = "HeadroomResponse"
    APPROVAL_DECISION_MADE = "ApprovalDecisionMade"
    EXECUTION_REPORTED = "ExecutionReported"
    CASE_OPENED = "CaseOpened"
    CASE_UPDATED = "CaseUpdated"


ALLOWED_SENDERS: Final[dict[MessageType, frozenset[Role]]] = {
    MessageType.CONSTRAINT_SET_PUBLISHED: frozenset({Role.PROFILING}),
    MessageType.TARGET_PORTFOLIO_PROPOSED: frozenset({Role.ALLOCATION}),
    MessageType.RISK_ASSESSMENT_PUBLISHED: frozenset({Role.RISK}),
    MessageType.TRADE_BASKET_PROPOSED: frozenset({Role.REBALANCING, Role.CURE_PLANNER}),
    MessageType.HEADROOM_RESPONSE: frozenset({Role.GATE}),
    MessageType.APPROVAL_DECISION_MADE: frozenset({Role.GATE}),
    MessageType.EXECUTION_REPORTED: frozenset({Role.EXECUTOR}),
    MessageType.CASE_OPENED: frozenset({Role.ESCALATION}),
    MessageType.CASE_UPDATED: frozenset({Role.ESCALATION}),
}

_REBALANCING_PURPOSES: Final[frozenset[Purpose]] = frozenset(
    {Purpose.REBALANCE, Purpose.DEPLOY_CASH, Purpose.RAISE_CASH}
)
_CURE_PURPOSES: Final[frozenset[Purpose]] = frozenset({Purpose.CURE, Purpose.EXIT})


class ConstraintSetPublishedPayload(Frozen):
    """Payload for ConstraintSetPublished (Section 8.10)."""

    constraint_set: dict[NonEmptyStr, object]


class TargetPortfolioProposedPayload(Frozen):
    """Payload for TargetPortfolioProposed (Section 8.10)."""

    weights_bps: dict[NonEmptyStr, AtlasInt]
    objective: NonEmptyStr
    solver_status: NonEmptyStr
    trigger_codes: tuple[NonEmptyStr, ...]


class RiskAssessmentPublishedPayload(Frozen):
    """Payload for RiskAssessmentPublished (Section 8.10)."""

    nav_paise: AtlasInt
    utilization_bps: dict[NonEmptyStr, AtlasInt]
    dv01_paise: AtlasInt
    cvar_bps: BigInt
    triggers: tuple[NonEmptyStr, ...]
    soft_results: tuple[RuleResult, ...]


class TradeBasketProposedPayload(Frozen):
    """Payload for TradeBasketProposed (Section 8.10)."""

    basket: TradeBasket


class HeadroomResponsePayload(Frozen):
    """Payload for HeadroomResponse (Section 8.10)."""

    instrument_id: NonEmptyStr
    side: Side
    max_quantity: AtlasInt = Field(ge=0)
    account_version: AtlasInt = Field(ge=0)
    snapshot_id: NonEmptyStr


class ApprovalDecisionMadePayload(Frozen):
    """Payload for ApprovalDecisionMade (Section 8.10)."""

    basket_id: NonEmptyStr
    decision: Literal["APPROVE", "REJECT"]
    evidence_hash: NonEmptyStr
    approval_id: NonEmptyStr | None


class ExecutionReportedPayload(Frozen):
    """Payload for ExecutionReported (Section 8.10)."""

    basket_id: NonEmptyStr
    approval_id: NonEmptyStr
    status: Literal["EXECUTED", "REJECTED"]
    reason: AtlasStr | None
    state_hash_after: NonEmptyStr | None


class CaseMessagePayload(Frozen):
    """Payload for CaseOpened and CaseUpdated (Section 8.10)."""

    case: Case


MESSAGE_PAYLOAD_MODELS: Final[dict[MessageType, type[Frozen]]] = {
    MessageType.CONSTRAINT_SET_PUBLISHED: ConstraintSetPublishedPayload,
    MessageType.TARGET_PORTFOLIO_PROPOSED: TargetPortfolioProposedPayload,
    MessageType.RISK_ASSESSMENT_PUBLISHED: RiskAssessmentPublishedPayload,
    MessageType.TRADE_BASKET_PROPOSED: TradeBasketProposedPayload,
    MessageType.HEADROOM_RESPONSE: HeadroomResponsePayload,
    MessageType.APPROVAL_DECISION_MADE: ApprovalDecisionMadePayload,
    MessageType.EXECUTION_REPORTED: ExecutionReportedPayload,
    MessageType.CASE_OPENED: CaseMessagePayload,
    MessageType.CASE_UPDATED: CaseMessagePayload,
}


class AgentMessage(Frozen):
    """Immutable message envelope passed across the ATLAS message bus (Section 5.10)."""

    message_id: NonEmptyStr
    causation_id: NonEmptyStr | None
    account_id: NonEmptyStr | None
    account_version: AtlasInt | None = Field(ge=0)
    session: AtlasInt = Field(ge=0)
    sender_role: Role
    type: MessageType
    schema_version: AtlasInt = Field(ge=1)
    payload: dict[NonEmptyStr, object]
    trace: tuple[NonEmptyStr, ...]

    @model_validator(mode="after")
    def _validate_payload(self) -> Self:
        validate_no_floats_or_unsafe_types(self.payload, path="message.payload")
        model_cls = MESSAGE_PAYLOAD_MODELS[self.type]
        parsed = model_cls.model_validate(self.payload)
        normalized = parsed.model_dump(mode="json", by_alias=True)
        object.__setattr__(self, "payload", normalized)
        return self

    def typed_payload(self) -> Frozen:
        """Parse and return the strongly-typed message payload model."""
        return MESSAGE_PAYLOAD_MODELS[self.type].model_validate(self.payload)


def validate_sender_permission(message: AgentMessage) -> None:
    """Enforce Section 5.10 & 8.10 sender role and purpose permissions."""
    if message.sender_role == Role.ORCHESTRATOR:
        raise UnauthorizedMessage("ORCHESTRATOR sends no domain messages")
    allowed = ALLOWED_SENDERS.get(message.type, frozenset())
    if message.sender_role not in allowed:
        raise UnauthorizedMessage(
            f"Role {message.sender_role} is not permitted to send {message.type}"
        )
    if message.type == MessageType.TRADE_BASKET_PROPOSED:
        basket_payload = TradeBasketProposedPayload.model_validate(message.payload)
        purpose = basket_payload.basket.purpose
        if message.sender_role == Role.REBALANCING and purpose not in _REBALANCING_PURPOSES:
            raise UnauthorizedMessage(
                f"Role REBALANCING cannot propose TradeBasket with purpose {purpose}"
            )
        if message.sender_role == Role.CURE_PLANNER and purpose not in _CURE_PURPOSES:
            raise UnauthorizedMessage(
                f"Role CURE_PLANNER cannot propose TradeBasket with purpose {purpose}"
            )
