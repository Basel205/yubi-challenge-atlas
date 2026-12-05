"""Zero-coupon bond and T-bill discount pricing (Section 7.4)."""

from datetime import date
from decimal import Decimal

from atlas.core.decimal_ctx import ATLAS_CONTEXT, q6, to_decimal
from atlas.core.errors import ContractViolation
from atlas.pricing.daycount import year_fraction


def discount_price_from_yield(
    maturity_date: date,
    yield_rate: Decimal,
    settlement_date: date,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return (dirty_price, clean_price, accrued=0) for zero-coupon/T-bill (Section 7.4)."""
    y = to_decimal(yield_rate)
    if settlement_date >= maturity_date:
        par = q6(Decimal(100))
        return par, par, q6(Decimal(0))

    t = year_fraction(settlement_date, maturity_date, "ACT/365F")
    denom = ATLAS_CONTEXT.add(Decimal(1), ATLAS_CONTEXT.multiply(y, t))
    if denom <= 0:
        raise ContractViolation(f"Invalid yield {y} produces non-positive denominator")
    dirty = q6(ATLAS_CONTEXT.divide(Decimal(100), denom))
    return dirty, dirty, q6(Decimal(0))
