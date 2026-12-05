"""Deterministic pro-rata capacity allocation and cursor lot rotation (Section 8.4)."""

from dataclasses import dataclass
from decimal import Decimal

from atlas.contracts.enums import Side
from atlas.contracts.instruments import Instrument
from atlas.core.decimal_ctx import q6
from atlas.core.money import position_value


@dataclass(frozen=True, slots=True)
class DemandSpec:
    """Single account demand for an (instrument_id, Side) clearing bucket."""

    account_id: str
    basket_id: str
    requested: int
    held_quantity: int = 0


def allocate_pro_rata(
    *,
    instrument: Instrument,
    side: Side,
    capacity_units: int,
    demands: list[DemandSpec],
    cursor_before: str,
    dirty_price: Decimal | None,
    half_spread_bps: int,
) -> tuple[dict[str, int], str]:
    """Allocate capacity across sorted demands per exact Section 8.4 integer algorithm.

    Returns (allocations_by_account_id, cursor_after).
    """
    ordered = sorted(demands, key=lambda d: d.account_id)
    if not ordered:
        return {}, cursor_before

    if capacity_units <= 0 or dirty_price is None or dirty_price <= 0:
        return {d.account_id: 0 for d in ordered}, cursor_before

    lot = max(1, instrument.lot_size)
    total_q = sum(d.requested for d in ordered)
    allocs: dict[str, int] = {}

    if total_q <= capacity_units:
        for d in ordered:
            allocs[d.account_id] = d.requested
        cursor_after = cursor_before
    else:
        for d in ordered:
            base = ((d.requested * capacity_units // total_q) // lot) * lot
            allocs[d.account_id] = base

        allocated_sum = sum(allocs.values())
        leftover = capacity_units - allocated_sum

        # Rotate starting strictly after cursor_before in sorted account_id order
        ids = [d.account_id for d in ordered]
        req_map = {d.account_id: d.requested for d in ordered}
        start_idx = 0
        if cursor_before:
            for idx, aid in enumerate(ids):
                if aid > cursor_before:
                    start_idx = idx
                    break
        rotated = ids[start_idx:] + ids[:start_idx]

        last_recipient = cursor_before
        while leftover >= lot:
            given_any = False
            for aid in rotated:
                if leftover < lot:
                    break
                if allocs[aid] + lot <= req_map[aid]:
                    allocs[aid] += lot
                    leftover -= lot
                    last_recipient = aid
                    given_any = True
            if not given_any:
                break
        cursor_after = last_recipient

    # Step 4: zero any allocation below min_ticket_paise (unless whole-position SELL exit)
    mult = (
        Decimal(10_000 + half_spread_bps) if side == Side.BUY else Decimal(10_000 - half_spread_bps)
    )
    exec_price = q6(dirty_price * mult / Decimal(10_000))
    for d in ordered:
        qty = allocs[d.account_id]
        if qty <= 0:
            continue
        is_full_sell = side == Side.SELL and qty == d.held_quantity and d.held_quantity > 0
        if is_full_sell:
            continue
        val = position_value(instrument, qty, exec_price)
        if val < instrument.min_ticket_paise:
            allocs[d.account_id] = 0

    return allocs, cursor_after
