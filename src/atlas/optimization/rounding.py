"""Deterministic integer floor rounding and no-trade band delta sizing (Section 8.7)."""

import math
from dataclasses import dataclass

from atlas.contracts.enums import Side
from atlas.contracts.instruments import InstrumentBook
from atlas.core.money import position_value
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot


@dataclass(frozen=True, slots=True)
class ProposedDelta:
    """Rounded trade delta ready for rebalancing basket construction."""

    instrument_id: str
    side: Side
    quantity: int
    target_weight_bps: int


def round_target_weights(
    *,
    weights_bps: dict[str, int],
    account: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    nav_paise: int,
    band_bps: int = 200,
    min_trade_bps: int = 50,
) -> list[ProposedDelta]:
    """Convert target weights in bps into lot-aligned SELL/BUY deltas (Section 8.7).

    SELL legs come before BUY legs in deterministic sorted instrument order.
    """
    if nav_paise <= 0:
        return []
    quotes = {q.instrument_id: q for q in snapshot.quotes}
    sells: list[ProposedDelta] = []
    buys: list[ProposedDelta] = []

    all_ids = sorted(set(account.positions) | {k for k in weights_bps if k != "CASH"})
    for iid in all_ids:
        if iid not in book:
            continue
        inst = book[iid]
        q = quotes.get(iid)
        if q is None or q.dirty_price is None or q.dirty_price <= 0:
            continue

        unit_val = position_value(inst, 1, q.dirty_price)
        if unit_val <= 0:
            continue

        pos = account.positions.get(iid)
        held_qty = pos.quantity if pos is not None else 0
        held_val = held_qty * unit_val
        held_bps = (held_val * 10_000) // nav_paise

        tgt_bps = weights_bps.get(iid, 0)
        diff_bps = abs(tgt_bps - held_bps)
        # No-trade band: ignore small drift except full exit to zero target
        if tgt_bps > 0 and diff_bps < max(band_bps, min_trade_bps):
            continue
        if tgt_bps == 0 and held_qty == 0:
            continue

        lot = max(1, inst.lot_size)
        if tgt_bps == 0:
            target_qty = 0
        else:
            target_val = (nav_paise * tgt_bps) // 10_000
            target_qty = ((target_val // unit_val) // lot) * lot

        delta = target_qty - held_qty
        if delta < 0:
            sell_qty = min(held_qty, (-delta // lot) * lot)
            if held_qty > 0 and target_qty == 0:
                sell_qty = held_qty  # full liquidation permitted even if non-lot
            if sell_qty > 0:
                sells.append(
                    ProposedDelta(
                        instrument_id=iid,
                        side=Side.SELL,
                        quantity=sell_qty,
                        target_weight_bps=tgt_bps,
                    )
                )
        elif delta > 0:
            buy_qty = (delta // lot) * lot
            if buy_qty > 0 and buy_qty * unit_val >= inst.min_ticket_paise:
                buys.append(
                    ProposedDelta(
                        instrument_id=iid,
                        side=Side.BUY,
                        quantity=buy_qty,
                        target_weight_bps=tgt_bps,
                    )
                )

    _ = math.floor
    return [*sells, *buys]
