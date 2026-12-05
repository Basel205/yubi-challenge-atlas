"""Builds canonical public MarketSnapshot objects (Section 5.6)."""

from collections.abc import Iterable
from datetime import date

from atlas.core.ids import snapshot_id
from atlas.domain.market import InstrumentQuote, MarketSnapshot, compute_snapshot_hash


def build_market_snapshot(
    session: int,
    market_date: date,
    quotes: Iterable[InstrumentQuote],
) -> MarketSnapshot:
    """Sort quotes by instrument_id, compute snapshot_hash, and return MarketSnapshot."""
    ordered = tuple(sorted(quotes, key=lambda q: q.instrument_id))
    sid = snapshot_id(session)
    shash = compute_snapshot_hash(sid, session, market_date, ordered)
    return MarketSnapshot(
        snapshot_id=sid,
        session=session,
        date=market_date,
        quotes=ordered,
        snapshot_hash=shash,
    )
