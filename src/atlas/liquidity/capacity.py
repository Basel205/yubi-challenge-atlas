"""Market snapshot daily capacity extraction (Sections 7.5, 8.4)."""

from atlas.contracts.enums import InstrumentStatus, PriceState, Side
from atlas.domain.market import MarketSnapshot


def instrument_capacity_units(
    snapshot: MarketSnapshot,
    instrument_id: str,
    side: Side,
) -> int:
    """Return remaining single-session capacity in units for (instrument_id, side)."""
    q = snapshot.quote_for(instrument_id)
    if (
        q is None
        or q.status != InstrumentStatus.ACTIVE
        or q.price_state != PriceState.FRESH
        or q.dirty_price is None
        or q.dirty_price <= 0
    ):
        return 0
    return q.capacity_buy_units if side == Side.BUY else q.capacity_sell_units


def snapshot_capacities(snapshot: MarketSnapshot) -> dict[tuple[str, Side], int]:
    """Return mapping (instrument_id, Side) -> available session capacity in units."""
    out: dict[tuple[str, Side], int] = {}
    for q in snapshot.quotes:
        if (
            q.status == InstrumentStatus.ACTIVE
            and q.price_state == PriceState.FRESH
            and q.dirty_price is not None
            and q.dirty_price > 0
        ):
            out[(q.instrument_id, Side.BUY)] = q.capacity_buy_units
            out[(q.instrument_id, Side.SELL)] = q.capacity_sell_units
        else:
            out[(q.instrument_id, Side.BUY)] = 0
            out[(q.instrument_id, Side.SELL)] = 0
    return out
