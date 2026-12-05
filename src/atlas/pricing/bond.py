"""Fixed-rate coupon bond valuation and accrued interest (Section 7.4)."""

from datetime import date
from decimal import Decimal

from atlas.contracts.instruments import Instrument
from atlas.core.calendar import BusinessCalendar
from atlas.core.decimal_ctx import ATLAS_CONTEXT, q6, to_decimal
from atlas.core.errors import ContractViolation
from atlas.pricing.daycount import year_fraction
from atlas.pricing.schedule import CouponPeriod, generate_coupon_schedule


def _bond_periods(
    instrument: Instrument,
    business_calendar: BusinessCalendar | None = None,
) -> tuple[CouponPeriod, ...]:
    if instrument.issue_date is None or instrument.maturity_date is None:
        raise ContractViolation(
            f"Instrument {instrument.instrument_id} missing issue_date or maturity_date"
        )
    return generate_coupon_schedule(
        instrument.issue_date,
        instrument.maturity_date,
        instrument.coupon_frequency,
        business_calendar=business_calendar,
    )


def accrued_interest_per_100(
    instrument: Instrument,
    settlement_date: date,
    business_calendar: BusinessCalendar | None = None,
) -> Decimal:
    """Compute accrued interest per 100 face value at settlement_date (Section 7.4)."""
    if instrument.coupon_frequency == 0 or instrument.coupon_rate is None:
        return q6(Decimal(0))
    if instrument.day_count is None:
        raise ContractViolation(f"Instrument {instrument.instrument_id} missing day_count")
    if instrument.maturity_date is not None and settlement_date > instrument.maturity_date:
        return q6(Decimal(0))

    periods = _bond_periods(instrument, business_calendar)
    if not periods:
        return q6(Decimal(0))
    if settlement_date <= periods[0].accrual_start:
        return q6(Decimal(0))

    for period in periods:
        if period.accrual_start <= settlement_date < period.accrual_end:
            yf = year_fraction(period.accrual_start, settlement_date, instrument.day_count)
            raw = ATLAS_CONTEXT.multiply(
                ATLAS_CONTEXT.multiply(Decimal(100), instrument.coupon_rate),
                yf,
            )
            return q6(raw)

    # On maturity_date (settlement_date == last accrual_end)
    last_period = periods[-1]
    yf = year_fraction(last_period.accrual_start, last_period.accrual_end, instrument.day_count)
    raw = ATLAS_CONTEXT.multiply(
        ATLAS_CONTEXT.multiply(Decimal(100), instrument.coupon_rate),
        yf,
    )
    return q6(raw)


def bond_cashflows(
    instrument: Instrument,
    settlement_date: date,
    business_calendar: BusinessCalendar | None = None,
) -> list[tuple[Decimal, Decimal]]:
    """Return list of (t_years, cashflow_per_100) for future/maturity cashflows."""
    if instrument.coupon_frequency == 0 or instrument.coupon_rate is None:
        raise ContractViolation(
            f"bond_cashflows requires coupon bond, got {instrument.instrument_id}"
        )
    if instrument.day_count is None or instrument.maturity_date is None:
        raise ContractViolation(f"Bond {instrument.instrument_id} missing day_count/maturity")

    periods = _bond_periods(instrument, business_calendar)
    freq = Decimal(instrument.coupon_frequency)
    coupon_cf = ATLAS_CONTEXT.divide(
        ATLAS_CONTEXT.multiply(Decimal(100), instrument.coupon_rate),
        freq,
    )

    if settlement_date == instrument.maturity_date:
        return [(Decimal(0), ATLAS_CONTEXT.add(Decimal(100), coupon_cf))]

    flows: list[tuple[Decimal, Decimal]] = []
    for idx, period in enumerate(periods):
        if period.accrual_end <= settlement_date:
            continue
        t_k = year_fraction(settlement_date, period.accrual_end, instrument.day_count)
        cf = coupon_cf
        if idx == len(periods) - 1:
            cf = ATLAS_CONTEXT.add(cf, Decimal(100))
        flows.append((t_k, cf))
    return flows


def bond_price_from_yield(
    instrument: Instrument,
    yield_rate: Decimal,
    settlement_date: date,
    business_calendar: BusinessCalendar | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return (dirty_price, clean_price, accrued_per_100) quantized to 6 dp (Section 7.4)."""
    y = to_decimal(yield_rate)
    if instrument.coupon_frequency == 0 or instrument.coupon_rate is None:
        raise ContractViolation(
            f"bond_price_from_yield requires coupon bond, got {instrument.instrument_id}"
        )
    if instrument.maturity_date is None:
        raise ContractViolation(f"Bond {instrument.instrument_id} missing maturity_date")

    accrued = accrued_interest_per_100(instrument, settlement_date, business_calendar)
    freq = Decimal(instrument.coupon_frequency)
    one_plus_y_over_f = ATLAS_CONTEXT.add(Decimal(1), ATLAS_CONTEXT.divide(y, freq))
    if one_plus_y_over_f <= 0:
        raise ContractViolation(f"Invalid yield {y} causes non-positive discount factor")

    if settlement_date >= instrument.maturity_date:
        coupon_cf = ATLAS_CONTEXT.divide(
            ATLAS_CONTEXT.multiply(Decimal(100), instrument.coupon_rate), freq
        )
        dirty = q6(ATLAS_CONTEXT.add(Decimal(100), coupon_cf))
        clean = q6(ATLAS_CONTEXT.subtract(dirty, accrued))
        return dirty, clean, accrued

    flows = bond_cashflows(instrument, settlement_date, business_calendar)
    pv_sum = Decimal(0)
    for t_k, cf in flows:
        exponent = ATLAS_CONTEXT.multiply(freq, t_k)
        disc = ATLAS_CONTEXT.power(one_plus_y_over_f, exponent)
        pv = ATLAS_CONTEXT.divide(cf, disc)
        pv_sum = ATLAS_CONTEXT.add(pv_sum, pv)

    dirty = q6(pv_sum)
    clean = q6(max(Decimal(0), ATLAS_CONTEXT.subtract(dirty, accrued)))
    return dirty, clean, accrued
