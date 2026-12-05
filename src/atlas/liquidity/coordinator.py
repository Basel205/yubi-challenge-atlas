"""Multi-account shared-liquidity clearing coordinator (Sections 8.1 Step 7, 8.4)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from atlas.contracts.enums import Side
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.ledger_records import (
    LiquidityAllocationEntry,
    LiquidityClearedPayload,
    LiquidityDemandEntry,
)
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot
from atlas.liquidity.capacity import instrument_capacity_units
from atlas.liquidity.fairness import FairnessCursorMap
from atlas.liquidity.pro_rata import DemandSpec, allocate_pro_rata
from atlas.liquidity.reservations import ReservationStore


@dataclass(frozen=True, slots=True)
class ClearingResult:
    """Outputs of clearing all surviving selected baskets for one session."""

    clearing_records: tuple[LiquidityClearedPayload, ...]
    cleared_baskets: dict[str, TradeBasket]
    void_basket_reasons: dict[str, str]
    allocated_by_account: dict[str, dict[str, int]]


class LiquidityCoordinator:
    """Clears competing demands per (instrument, Side) in deterministic sorted order."""

    def __init__(
        self,
        *,
        book: InstrumentBook,
        cursors: FairnessCursorMap | None = None,
        reservations: ReservationStore | None = None,
    ) -> None:
        self._book = book
        self.cursors = cursors if cursors is not None else FairnessCursorMap()
        self.reservations = reservations if reservations is not None else ReservationStore()

    def clear_baskets(
        self,
        *,
        session: int,
        baskets: Sequence[TradeBasket],
        accounts: Mapping[str, AccountState],
        snapshot: MarketSnapshot,
    ) -> ClearingResult:
        """Run Section 8.4 pro-rata clearing across all baskets for a session."""
        # Collect per-(instrument_id, Side) demands
        buckets: dict[tuple[str, Side], list[DemandSpec]] = {}
        ordered_baskets = sorted(baskets, key=lambda b: b.account_id)

        for basket in ordered_baskets:
            acct = accounts[basket.account_id]
            for leg in basket.legs:
                pos = acct.positions.get(leg.instrument_id)
                held = pos.quantity if pos is not None else 0
                buckets.setdefault((leg.instrument_id, leg.side), []).append(
                    DemandSpec(
                        account_id=basket.account_id,
                        basket_id=basket.basket_id,
                        requested=leg.quantity,
                        held_quantity=held,
                    )
                )

        clearing_records: list[LiquidityClearedPayload] = []
        alloc_by_acct_leg: dict[tuple[str, str, Side], int] = {}

        for iid, side in sorted(buckets, key=lambda x: (x[0], x[1].value)):
            demands = sorted(buckets[(iid, side)], key=lambda d: d.account_id)
            inst = self._book[iid]
            q = snapshot.quote_for(iid)
            cap = instrument_capacity_units(snapshot, iid, side)
            cursor_before = self.cursors.get(iid, side)

            alloc_map, cursor_after = allocate_pro_rata(
                instrument=inst,
                side=side,
                capacity_units=cap,
                demands=demands,
                cursor_before=cursor_before,
                dirty_price=q.dirty_price if q is not None else None,
                half_spread_bps=q.half_spread_bps if q is not None else 0,
            )
            self.cursors.set(iid, side, cursor_after)

            for d in demands:
                alloc_by_acct_leg[(d.account_id, iid, side)] = alloc_map.get(d.account_id, 0)

            clearing_records.append(
                LiquidityClearedPayload(
                    instrument_id=iid,
                    side=side,
                    session_capacity_units=cap,
                    demands=tuple(
                        LiquidityDemandEntry(
                            account_id=d.account_id,
                            basket_id=d.basket_id,
                            requested=d.requested,
                        )
                        for d in demands
                    ),
                    allocations=tuple(
                        LiquidityAllocationEntry(
                            account_id=d.account_id,
                            basket_id=d.basket_id,
                            allocated=alloc_map.get(d.account_id, 0),
                        )
                        for d in demands
                    ),
                    cursor_before=cursor_before,
                    cursor_after=cursor_after,
                )
            )

        cleared_baskets: dict[str, TradeBasket] = {}
        void_reasons: dict[str, str] = {}
        alloc_by_acct: dict[str, dict[str, int]] = {}

        for basket in ordered_baskets:
            new_legs: list[TradeLeg] = []
            per_inst: dict[str, int] = {}
            for leg in basket.legs:
                qty = alloc_by_acct_leg.get((basket.account_id, leg.instrument_id, leg.side), 0)
                if qty > 0:
                    new_legs.append(leg.model_copy(update={"quantity": qty}))
                    per_inst[leg.instrument_id] = qty
            if not new_legs:
                void_reasons[basket.basket_id] = "NO_ALLOCATION"
                continue
            cleared_baskets[basket.basket_id] = basket.model_copy(update={"legs": tuple(new_legs)})
            alloc_by_acct[basket.account_id] = per_inst

        return ClearingResult(
            clearing_records=tuple(clearing_records),
            cleared_baskets=cleared_baskets,
            void_basket_reasons=void_reasons,
            allocated_by_account=alloc_by_acct,
        )

    def reserve_for_approved_basket(
        self,
        *,
        session: int,
        basket: TradeBasket,
        snapshot: MarketSnapshot,
    ) -> tuple[str, ...]:
        """Reserve allocated units in ReservationStore at gate approval (Section 8.4)."""
        rids: list[str] = []
        for leg in basket.legs:
            cap = instrument_capacity_units(snapshot, leg.instrument_id, leg.side)
            res = self.reservations.reserve(
                session=session,
                instrument_id=leg.instrument_id,
                side=leg.side,
                account_id=basket.account_id,
                quantity=leg.quantity,
                session_capacity_units=cap,
            )
            rids.append(res.reservation_id)
        return tuple(rids)
