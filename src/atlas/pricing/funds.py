"""NAV-based valuation for funds, equity, and gold (Sections 7.4, 7.5)."""

from decimal import Decimal

from atlas.contracts.enums import AssetClass
from atlas.contracts.instruments import Instrument
from atlas.core.decimal_ctx import ATLAS_CONTEXT, q6, to_decimal


def fund_next_price(prev_price: Decimal, daily_return: Decimal) -> Decimal:
    """Update PER_UNIT_PAISE price from daily return factor, quantized to 6 dp."""
    prev = to_decimal(prev_price)
    ret = to_decimal(daily_return)
    updated = ATLAS_CONTEXT.multiply(prev, ATLAS_CONTEXT.add(Decimal(1), ret))
    return q6(max(Decimal("0.000001"), updated))


def instrument_modeled_duration_milli(
    instrument: Instrument,
    liquid_fund_duration_milli: int = 100,
) -> int:
    """Return modeled modified duration in milli-years for funds, equity, gold, and FDs."""
    if instrument.asset_class == AssetClass.DEBT_FUND:
        if instrument.fund_model is not None:
            return instrument.fund_model.modeled_duration_milli
        return 0
    if instrument.asset_class == AssetClass.LIQUID_FUND:
        if instrument.fund_model is not None:
            return instrument.fund_model.modeled_duration_milli
        return liquid_fund_duration_milli
    return 0
