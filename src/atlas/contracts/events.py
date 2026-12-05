"""External and lifecycle event contracts with typed payloads (Sections 5.4, 7.5, 8.10)."""

from enum import StrEnum
from typing import Final, Self

from pydantic import Field, model_validator

from atlas.contracts.base import (
    AtlasInt,
    AtlasStr,
    Frozen,
    NonEmptyStr,
    validate_no_floats_or_unsafe_types,
)


class EventType(StrEnum):
    """External and scheduled event types (Section 5.4)."""

    CLIENT_DEPOSIT = "CLIENT_DEPOSIT"
    CLIENT_WITHDRAWAL = "CLIENT_WITHDRAWAL"
    PROFILE_UPDATED = "PROFILE_UPDATED"
    RULESET_ANNOUNCED = "RULESET_ANNOUNCED"
    RULESET_EFFECTIVE = "RULESET_EFFECTIVE"
    RATING_CHANGED = "RATING_CHANGED"
    INSTRUMENT_SUSPENDED = "INSTRUMENT_SUSPENDED"
    INSTRUMENT_RESUMED = "INSTRUMENT_RESUMED"
    INSTRUMENT_GATED = "INSTRUMENT_GATED"
    INSTRUMENT_UNGATED = "INSTRUMENT_UNGATED"
    DEFAULT_DECLARED = "DEFAULT_DECLARED"
    RECOVERY_PAID = "RECOVERY_PAID"
    SETTLEMENT_DELAYED = "SETTLEMENT_DELAYED"
    PRICE_MISSING = "PRICE_MISSING"
    PRICE_INVALID = "PRICE_INVALID"


class CashFlowEventPayload(Frozen):
    """Payload for CLIENT_DEPOSIT and CLIENT_WITHDRAWAL."""

    amount_paise: AtlasInt = Field(gt=0)


class ProfileUpdatedPayload(Frozen):
    """Payload for PROFILE_UPDATED (Sections 5.4 and 8.10)."""

    profile_version: AtlasInt = Field(ge=1)
    source: NonEmptyStr | None = None
    parser_id: NonEmptyStr | None = None
    input_hash: NonEmptyStr | None = None
    result_hash: NonEmptyStr | None = None


class RulesetAnnouncedPayload(Frozen):
    """Payload for RULESET_ANNOUNCED."""

    version: AtlasInt = Field(ge=1)
    effective_session: AtlasInt = Field(ge=0)
    ruleset_id: NonEmptyStr | None = None


class RulesetEffectivePayload(Frozen):
    """Payload for RULESET_EFFECTIVE."""

    version: AtlasInt = Field(ge=1)
    ruleset_id: NonEmptyStr | None = None


class RatingChangedPayload(Frozen):
    """Payload for RATING_CHANGED."""

    new_rating_ord: AtlasInt = Field(ge=0, le=14)


class EmptyInstrumentStatusPayload(Frozen):
    """Payload for INSTRUMENT_SUSPENDED / RESUMED / GATED / UNGATED."""

    duration_sessions: AtlasInt | None = Field(default=None, ge=1)
    reason: AtlasStr | None = None


class DefaultDeclaredPayload(Frozen):
    """Payload for DEFAULT_DECLARED (Section 7.5)."""

    recovery_bps: AtlasInt = Field(ge=0, le=10_000)
    recovery_session: AtlasInt = Field(ge=0)


class RecoveryPaidPayload(Frozen):
    """Payload for RECOVERY_PAID (Section 7.5)."""

    recovery_bps: AtlasInt = Field(ge=0, le=10_000)


class SettlementDelayedPayload(Frozen):
    """Payload for SETTLEMENT_DELAYED (Section 5.4)."""

    receivable_filter: NonEmptyStr
    extra_sessions: AtlasInt = Field(ge=1)


class PriceFaultPayload(Frozen):
    """Payload for PRICE_MISSING and PRICE_INVALID (Section 7.5)."""

    duration_sessions: AtlasInt = Field(ge=1)


EVENT_PAYLOAD_MODELS: Final[dict[EventType, type[Frozen]]] = {
    EventType.CLIENT_DEPOSIT: CashFlowEventPayload,
    EventType.CLIENT_WITHDRAWAL: CashFlowEventPayload,
    EventType.PROFILE_UPDATED: ProfileUpdatedPayload,
    EventType.RULESET_ANNOUNCED: RulesetAnnouncedPayload,
    EventType.RULESET_EFFECTIVE: RulesetEffectivePayload,
    EventType.RATING_CHANGED: RatingChangedPayload,
    EventType.INSTRUMENT_SUSPENDED: EmptyInstrumentStatusPayload,
    EventType.INSTRUMENT_RESUMED: EmptyInstrumentStatusPayload,
    EventType.INSTRUMENT_GATED: EmptyInstrumentStatusPayload,
    EventType.INSTRUMENT_UNGATED: EmptyInstrumentStatusPayload,
    EventType.DEFAULT_DECLARED: DefaultDeclaredPayload,
    EventType.RECOVERY_PAID: RecoveryPaidPayload,
    EventType.SETTLEMENT_DELAYED: SettlementDelayedPayload,
    EventType.PRICE_MISSING: PriceFaultPayload,
    EventType.PRICE_INVALID: PriceFaultPayload,
}


class Event(Frozen):
    """Frozen external event envelope with typed payload validation (Section 5.4)."""

    event_id: NonEmptyStr
    type: EventType
    event_session: AtlasInt = Field(ge=0)
    available_session: AtlasInt
    account_id: NonEmptyStr | None
    instrument_id: NonEmptyStr | None
    payload: dict[NonEmptyStr, AtlasInt | AtlasStr]

    @model_validator(mode="after")
    def _validate_payload(self) -> Self:
        validate_no_floats_or_unsafe_types(self.payload, path="event.payload")
        model_cls = EVENT_PAYLOAD_MODELS[self.type]
        model_cls.model_validate(self.payload)
        return self

    def typed_payload(self) -> Frozen:
        """Parse and return the strongly-typed event payload model."""
        return EVENT_PAYLOAD_MODELS[self.type].model_validate(self.payload)
