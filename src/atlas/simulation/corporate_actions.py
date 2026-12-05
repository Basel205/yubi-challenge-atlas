"""Corporate actions tracking: coupons, maturities, and recovery payments (Section 7.5)."""

from datetime import date

from atlas.contracts.enums import AssetClass, InstrumentStatus
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.core.calendar import BusinessCalendar
from atlas.pricing.schedule import adjust_following, generate_coupon_schedule


def compute_coupon_and_maturity_dates(
    book: InstrumentBook,
    calendar: BusinessCalendar,
) -> tuple[dict[date, list[str]], dict[date, list[str]]]:
    """Precompute adjusted coupon payment dates and maturity dates keyed by session date."""
    coupons_by_date: dict[date, list[str]] = {}
    maturities_by_date: dict[date, list[str]] = {}

    for inst_id in book.ids():
        inst = book[inst_id]
        if inst.maturity_date is None:
            continue
        adj_mat = adjust_following(inst.maturity_date, calendar)
        if calendar.start_date <= adj_mat <= calendar.end_date:
            maturities_by_date.setdefault(adj_mat, []).append(inst_id)

        if (
            inst.asset_class in (AssetClass.GSEC, AssetClass.CORP_BOND, AssetClass.NCD)
            and inst.issue_date is not None
            and inst.coupon_frequency > 0
            and inst.coupon_rate is not None
        ):
            periods = generate_coupon_schedule(
                inst.issue_date,
                inst.maturity_date,
                inst.coupon_frequency,
                business_calendar=calendar,
            )
            # Final coupon on maturity is settled together with principal in MATURITY.
            for period in periods[:-1]:
                if calendar.start_date <= period.payment_date <= calendar.end_date:
                    coupons_by_date.setdefault(period.payment_date, []).append(inst_id)

    for dt in coupons_by_date:
        coupons_by_date[dt].sort()
    for dt in maturities_by_date:
        maturities_by_date[dt].sort()
    return coupons_by_date, maturities_by_date


def is_coupon_paying_status(status: InstrumentStatus) -> bool:
    """Return True iff instrument status permits coupon accrual/payment (not DEFAULTED/MATURED)."""
    return status not in (InstrumentStatus.DEFAULTED, InstrumentStatus.MATURED)


def coupon_per_unit_paise(inst: Instrument) -> int:
    """Exact half-even coupon per unit in paise: half_even(face * rate / frequency)."""
    if inst.coupon_rate is None or inst.coupon_frequency == 0:
        return 0
    from decimal import Decimal

    from atlas.core.decimal_ctx import ATLAS_CONTEXT, quantize_int_half_even

    exact = ATLAS_CONTEXT.divide(
        ATLAS_CONTEXT.multiply(Decimal(inst.face_value_paise), inst.coupon_rate),
        Decimal(inst.coupon_frequency),
    )
    return quantize_int_half_even(exact)
