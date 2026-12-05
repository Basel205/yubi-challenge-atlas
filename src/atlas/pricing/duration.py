"""Analytic modified duration calculations (Section 7.4)."""

from datetime import date
from decimal import Decimal

from atlas.contracts.enums import AssetClass
from atlas.contracts.instruments import Instrument
from atlas.core.calendar import BusinessCalendar
from atlas.core.decimal_ctx import ATLAS_CONTEXT, to_decimal
from atlas.core.errors import ContractViolation
from atlas.core.money import duration_years_to_milli
from atlas.pricing.bond import bond_cashflows
from atlas.pricing.daycount import year_fraction
from atlas.pricing.funds import instrument_modeled_duration_milli


def modified_duration_milli(
    instrument: Instrument,
    yield_rate: Decimal | None,
    settlement_date: date,
    business_calendar: BusinessCalendar | None = None,
    liquid_fund_duration_milli: int = 100,
) -> int:
    """Compute modified duration in integer milli-years (half-even rounded)."""
    if instrument.asset_class in (
        AssetClass.DEBT_FUND,
        AssetClass.LIQUID_FUND,
        AssetClass.EQUITY,
        AssetClass.GOLD,
        AssetClass.FD,
    ):
        return instrument_modeled_duration_milli(
            instrument, liquid_fund_duration_milli=liquid_fund_duration_milli
        )

    if instrument.maturity_date is None or settlement_date >= instrument.maturity_date:
        return 0
    if yield_rate is None:
        raise ContractViolation(
            f"yield_rate required for fixed-income duration of {instrument.instrument_id}"
        )

    y = to_decimal(yield_rate)
    if instrument.coupon_frequency == 0 or instrument.coupon_rate is None:
        t = year_fraction(settlement_date, instrument.maturity_date, "ACT/365F")
        denom = ATLAS_CONTEXT.add(Decimal(1), ATLAS_CONTEXT.multiply(y, t))
        if denom <= 0:
            raise ContractViolation(f"Invalid yield {y} for discount duration")
        d_mod = ATLAS_CONTEXT.divide(t, denom)
        return duration_years_to_milli(d_mod)

    freq = Decimal(instrument.coupon_frequency)
    one_plus_y_over_f = ATLAS_CONTEXT.add(Decimal(1), ATLAS_CONTEXT.divide(y, freq))
    if one_plus_y_over_f <= 0:
        raise ContractViolation(f"Invalid yield {y} for coupon bond duration")

    flows = bond_cashflows(instrument, settlement_date, business_calendar)
    pv_total = Decimal(0)
    weighted_t = Decimal(0)
    for t_k, cf in flows:
        disc = ATLAS_CONTEXT.power(one_plus_y_over_f, ATLAS_CONTEXT.multiply(freq, t_k))
        pv = ATLAS_CONTEXT.divide(cf, disc)
        pv_total = ATLAS_CONTEXT.add(pv_total, pv)
        weighted_t = ATLAS_CONTEXT.add(weighted_t, ATLAS_CONTEXT.multiply(t_k, pv))

    if pv_total <= 0:
        return 0
    d_mac = ATLAS_CONTEXT.divide(weighted_t, pv_total)
    d_mod = ATLAS_CONTEXT.divide(d_mac, one_plus_y_over_f)
    return duration_years_to_milli(d_mod)
