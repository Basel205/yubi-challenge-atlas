"""Inter-agent message contracts and sender permissions (Section 5.10, FROZEN)."""

from enum import StrEnum
from typing import Final, Self

from pydantic import Field, model_validator

from atlas.contracts.base import (
    AtlasInt,
    Frozen,
    NonEmptyStr,
    validate_no_floats_or_unsafe_types,
)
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
        return self


def validate_sender_permission(message: AgentMessage) -> None:
    """Enforce Section 5.10 sender role authorization, raising UnauthorizedMessage on failure."""
    allowed = ALLOWED_SENDERS.get(message.type, frozenset())
    if message.sender_role not in allowed:
        raise UnauthorizedMessage(
            f"Role {message.sender_role} is not permitted to send {message.type}"
        )
