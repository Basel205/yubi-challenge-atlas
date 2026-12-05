"""External and lifecycle event contracts (Section 5.4, FROZEN)."""

from enum import StrEnum
from typing import Self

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


class Event(Frozen):
    """Frozen external event envelope (Section 5.4).

    Note: Typed per-event payload submodels await full Section 7/8/11 specification
    (see docs/SPEC_GAPS.md).
    """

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
        return self
