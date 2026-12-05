"""Day-count fraction conventions (Section 7.4)."""

from datetime import date
from decimal import Decimal
from typing import Literal

from atlas.core.decimal_ctx import ATLAS_CONTEXT
from atlas.core.errors import ContractViolation

DayCountConvention = Literal["30/360", "ACT/365F"]


def year_fraction(start: date, end: date, convention: DayCountConvention) -> Decimal:
    """Compute exact Decimal year fraction between start and end under convention."""
    if end < start:
        raise ContractViolation(f"End date {end} precedes start date {start}")
    if end == start:
        return Decimal(0)

    if convention == "ACT/365F":
        return ATLAS_CONTEXT.divide(Decimal((end - start).days), Decimal(365))

    if convention == "30/360":
        # US/NASD style with day counts capped at 30 (Section 7.4)
        d1 = min(start.day, 30)
        d2 = min(end.day, 30)
        days_360 = 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)
        return ATLAS_CONTEXT.divide(Decimal(days_360), Decimal(360))

    raise ContractViolation(f"Unsupported day_count convention: {convention!r}")
