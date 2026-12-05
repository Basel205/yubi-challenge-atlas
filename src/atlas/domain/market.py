"""Market quote, snapshot, and AgentView contracts (Sections 5.6, 7.11, and 19.2)."""

from collections.abc import Iterable
from datetime import date
from typing import Self

from pydantic import AliasChoices, Field, model_validator

from atlas.contracts.base import (
    AtlasDate,
    AtlasInt,
    Frozen,
    NonEmptyStr,
    NonNegativePriceDecimal,
    RateDecimal,
)
from atlas.contracts.enums import InstrumentStatus, PriceState
from atlas.contracts.events import Event
from atlas.contracts.rules import RuleSetDef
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
    yield_: RateDecimal | None = Field(
        validation_alias=AliasChoices("yield", "yield_"),
        serialization_alias="yield",
    )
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

    def quote_for(self, instrument_id: str) -> InstrumentQuote | None:
        """Return quote for instrument_id if present."""
        for quote in self.quotes:
            if quote.instrument_id == instrument_id:
                return quote
        return None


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


class AgentView(Frozen):
    """Look-ahead-isolated view exposed to agents for a single session (5.6, 7.11)."""

    session: AtlasInt = Field(ge=0)
    snapshot: MarketSnapshot
    events: tuple[Event, ...]
    pending_rulesets: tuple[RuleSetDef, ...]

    @classmethod
    def build(
        cls,
        snapshot: MarketSnapshot,
        session: int,
        events: Iterable[Event] = (),
        pending_rulesets: Iterable[RuleSetDef] = (),
    ) -> Self:
        """Filter quotes, events, and pending rule changes by availability <= session."""
        filtered_quotes: list[InstrumentQuote] = []
        for quote in sorted(snapshot.quotes, key=lambda q: q.instrument_id):
            if quote.rating_available_session > session and quote.rating_ord is not None:
                filtered_quotes.append(quote.model_copy(update={"rating_ord": None}))
            else:
                filtered_quotes.append(quote)

        quotes_tuple = tuple(filtered_quotes)
        filtered_snapshot = MarketSnapshot(
            snapshot_id=snapshot.snapshot_id,
            session=snapshot.session,
            date=snapshot.date,
            quotes=quotes_tuple,
            snapshot_hash=snapshot.snapshot_hash,
        )
        visible_events = tuple(
            sorted(
                (ev for ev in events if ev.available_session <= session),
                key=lambda ev: (ev.event_session, str(ev.type), ev.event_id),
            )
        )
        visible_pending = tuple(
            sorted(
                (
                    rs
                    for rs in pending_rulesets
                    if rs.announced_session <= session < rs.effective_session
                ),
                key=lambda rs: (rs.effective_session, rs.version, rs.ruleset_id),
            )
        )
        return cls(
            session=session,
            snapshot=filtered_snapshot,
            events=visible_events,
            pending_rulesets=visible_pending,
        )

    def quote_for(self, instrument_id: str) -> InstrumentQuote | None:
        """Return quote for instrument_id from the filtered snapshot."""
        return self.snapshot.quote_for(instrument_id)
