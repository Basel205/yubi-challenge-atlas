"""Deterministic yield-from-price bisection solver (Section 7.4)."""

from datetime import date
from decimal import Decimal

from atlas.contracts.instruments import Instrument
from atlas.core.calendar import BusinessCalendar
from atlas.core.decimal_ctx import ATLAS_CONTEXT, to_decimal
from atlas.core.errors import ContractViolation
from atlas.pricing.bond import bond_price_from_yield
from atlas.pricing.discount import discount_price_from_yield


def _dirty_for_yield(
    instrument: Instrument,
    y: Decimal,
    settlement_date: date,
    business_calendar: BusinessCalendar | None,
) -> Decimal:
    if instrument.coupon_frequency == 0 or instrument.coupon_rate is None:
        if instrument.maturity_date is None:
            raise ContractViolation(
                f"Discount instrument {instrument.instrument_id} missing maturity"
            )
        dirty, _, _ = discount_price_from_yield(instrument.maturity_date, y, settlement_date)
        return dirty
    dirty, _, _ = bond_price_from_yield(instrument, y, settlement_date, business_calendar)
    return dirty


def solve_yield_from_price(
    instrument: Instrument,
    target_dirty_price: Decimal,
    settlement_date: date,
    business_calendar: BusinessCalendar | None = None,
    *,
    tol: Decimal = Decimal("1e-10"),
    max_iter: int = 120,
) -> Decimal:
    """Solve annualized yield in [0, 1] for target_dirty_price via bisection (Section 7.4)."""
    target = to_decimal(target_dirty_price)
    lo = Decimal("0")
    hi = Decimal("1")

    f_lo = ATLAS_CONTEXT.subtract(
        _dirty_for_yield(instrument, lo, settlement_date, business_calendar), target
    )
    f_hi = ATLAS_CONTEXT.subtract(
        _dirty_for_yield(instrument, hi, settlement_date, business_calendar), target
    )
    if abs(f_lo) <= tol:
        return lo
    if abs(f_hi) <= tol:
        return hi
    if f_lo < 0 or f_hi > 0:
        raise ContractViolation(
            f"Target dirty price {target} outside bracket [0, 1] for {instrument.instrument_id}"
        )

    mid = Decimal("0.5")
    for _ in range(max_iter):
        mid = ATLAS_CONTEXT.divide(ATLAS_CONTEXT.add(lo, hi), Decimal(2))
        f_mid = ATLAS_CONTEXT.subtract(
            _dirty_for_yield(instrument, mid, settlement_date, business_calendar), target
        )
        if abs(f_mid) <= tol or ATLAS_CONTEXT.subtract(hi, lo) <= tol:
            return mid
        if f_mid > 0:
            lo = mid
        else:
            hi = mid
    return mid
