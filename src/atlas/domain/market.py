"""Market quote and snapshot contracts (Section 5.6, FROZEN).

Note: AgentView filtering semantics await full specification of pending rule changes
and quote availability masking (see docs/SPEC_GAPS.md).
"""

from datetime import date
from typing import Self

from pydantic import Field, model_validator

from atlas.contracts.base import (
    AtlasDate,
    AtlasInt,
    Frozen,
    NonEmptyStr,
    NonNegativePriceDecimal,
    RateDecimal,
)
from atlas.contracts.enums import InstrumentStatus, PriceState
from atlas.core.hashing import canonical_hash


class InstrumentQuote(Frozen):
    """Public per-instrument market observation for a session (Section 5.6)."""

    instrument_id: NonEmptyStr
    status: InstrumentStatus
    price_state: PriceState
    price_as_of_session: AtlasInt = Field(ge=0)
    dirty_price: NonNegativePriceDecimal | None
    clean_price: NonNegativePriceDecimal | None
    accrued_per_100: NonNegativePriceDecimal | None
    yield_: RateDecimal | None
    mod_duration_milli: AtlasInt = Field(ge=0)
    rating_ord: AtlasInt | None = Field(ge=0, le=14)
    rating_available_session: AtlasInt
    half_spread_bps: AtlasInt = Field(ge=0)
    capacity_buy_units: AtlasInt = Field(ge=0)
    capacity_sell_units: AtlasInt = Field(ge=0)


class MarketSnapshot(Frozen):
    """Public market snapshot for one session, sorted by instrument_id (Section 5.6)."""

    snapshot_id: NonEmptyStr
    session: AtlasInt = Field(ge=0)
    date: AtlasDate
    quotes: tuple[InstrumentQuote, ...]
    snapshot_hash: NonEmptyStr

    @model_validator(mode="after")
    def _validate_sorted_unique_quotes(self) -> Self:
        ids = [q.instrument_id for q in self.quotes]
        if ids != sorted(ids):
            raise ValueError("MarketSnapshot.quotes must be sorted by instrument_id")
        if len(set(ids)) != len(ids):
            raise ValueError("MarketSnapshot.quotes must have unique instrument_id values")
        return self


def compute_snapshot_hash(
    snapshot_id: str,
    session: int,
    market_date: date,
    quotes: tuple[InstrumentQuote, ...],
) -> str:
    """Compute SHA-256 hash of the canonical public MarketSnapshot payload."""
    return canonical_hash(
        {
            "snapshot_id": snapshot_id,
            "session": session,
            "date": market_date,
            "quotes": quotes,
        }
    )
