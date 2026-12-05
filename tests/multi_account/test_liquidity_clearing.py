"""Multi-account shared liquidity clearing, reservation, and fairness tests (Section 8.4)."""

from datetime import date
from decimal import Decimal

import pytest

from atlas.contracts.enums import AssetClass, Side
from atlas.contracts.instruments import Instrument
from atlas.core.decimal_ctx import q6
from atlas.core.errors import InvariantViolation
from atlas.liquidity.fairness import FairnessCursorMap
from atlas.liquidity.pro_rata import DemandSpec, allocate_pro_rata
from atlas.liquidity.reservations import ReservationStore


def _corp() -> Instrument:
    return Instrument(
        instrument_id="INS001",
        name="8% Corp",
        asset_class=AssetClass.CORP_BOND,
        issuer_id="ISS01",
        sector="ENERGY",
        rating_applicable=True,
        initial_rating_ord=3,
        risk_level=2,
        liquidity_tier=3,
        is_growth=False,
        issuer_exempt=False,
        instrument_exempt=False,
        face_value_paise=100_000,
        lot_size=10,
        min_ticket_paise=1_000_000,
        issue_date=date(2024, 4, 1),
        maturity_date=date(2028, 4, 1),
        coupon_rate=Decimal("0.080000"),
        coupon_frequency=2,
        day_count="ACT/365F",
        fd_rate=None,
        fd_premature_penalty_bps=None,
        fund_model=None,
    )


def test_pro_rata_clearing_fairness_rotation_and_capacity_bounds() -> None:
    """Repeated identical excess demand rotates leftover lots fairly within 1 lot (8.4)."""
    inst = _corp()
    cursors = FairnessCursorMap()
    totals = {"C001": 0, "C002": 0, "C003": 0}
    rounds = 30
    cap = 40  # 4 lots total across 3 equal accounts asking for 30 units (3 lots) each

    for _ in range(rounds):
        demands = [
            DemandSpec(account_id="C001", basket_id="B1", requested=30),
            DemandSpec(account_id="C002", basket_id="B2", requested=30),
            DemandSpec(account_id="C003", basket_id="B3", requested=30),
        ]
        cur_before = cursors.get("INS001", Side.BUY)
        allocs, cur_after = allocate_pro_rata(
            instrument=inst,
            side=Side.BUY,
            capacity_units=cap,
            demands=demands,
            cursor_before=cur_before,
            dirty_price=q6("100.000000"),
            half_spread_bps=10,
        )
        assert sum(allocs.values()) <= cap
        for aid, qty in allocs.items():
            assert qty <= 30
            assert qty % inst.lot_size == 0
            totals[aid] += qty
        cursors.set("INS001", Side.BUY, cur_after)

    assert totals["C001"] == totals["C002"] == totals["C003"] == 400


def test_reservation_store_forbids_over_capacity_and_double_consume() -> None:
    """Reservations prevent double allocation and enforce aggregate session capacity."""
    store = ReservationStore()
    r1 = store.reserve(
        session=1,
        instrument_id="INS001",
        side=Side.BUY,
        account_id="C001",
        quantity=60,
        session_capacity_units=100,
    )
    with pytest.raises(InvariantViolation):
        store.reserve(
            session=1,
            instrument_id="INS001",
            side=Side.BUY,
            account_id="C002",
            quantity=50,
            session_capacity_units=100,
        )

    store.consume(r1.reservation_id)
    assert not store.check_unconsumed(
        session=1,
        res_id=r1.reservation_id,
        instrument_id="INS001",
        side=Side.BUY,
        account_id="C001",
        quantity=60,
    )
    with pytest.raises(InvariantViolation):
        store.consume(r1.reservation_id)
