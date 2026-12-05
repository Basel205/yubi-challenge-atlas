"""Coupon schedule generation and business-day adjustment (Section 7.4)."""

import calendar
from dataclasses import dataclass
from datetime import date, timedelta

from atlas.core.calendar import BusinessCalendar
from atlas.core.errors import ContractViolation


@dataclass(frozen=True, slots=True)
class CouponPeriod:
    """Single unadjusted accrual period paired with adjusted payment date."""

    accrual_start: date
    accrual_end: date
    payment_date: date


def _subtract_months(d: date, months: int) -> date:
    total_months = d.year * 12 + (d.month - 1) - months
    year = total_months // 12
    month = (total_months % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def adjust_following(d: date, business_calendar: BusinessCalendar | None = None) -> date:
    """Adjust d to the following business day using calendar or weekday fallback."""
    cur = d
    one_day = timedelta(days=1)
    if business_calendar is not None:
        if business_calendar.start_date <= cur <= business_calendar.end_date:
            while cur <= business_calendar.end_date:
                if business_calendar.is_session(cur):
                    return cur
                cur += one_day
        # Beyond calendar bounds: adjust past weekends and known holidays
        while cur.weekday() >= 5 or cur in business_calendar.holidays:
            cur += one_day
        return cur

    while cur.weekday() >= 5:
        cur += one_day
    return cur


def generate_coupon_schedule(
    issue_date: date,
    maturity_date: date,
    coupon_frequency: int,
    business_calendar: BusinessCalendar | None = None,
) -> tuple[CouponPeriod, ...]:
    """Generate coupon periods backward from maturity_date (handles irregular first period)."""
    if maturity_date <= issue_date:
        raise ContractViolation(
            f"maturity_date ({maturity_date}) must be > issue_date ({issue_date})"
        )
    if coupon_frequency == 0:
        return ()
    if coupon_frequency not in {1, 2, 4, 12}:
        raise ContractViolation(f"Invalid coupon_frequency: {coupon_frequency}")

    step_months = 12 // coupon_frequency
    unadjusted_dates: list[date] = [maturity_date]
    step_idx = 1
    while True:
        prev = _subtract_months(maturity_date, step_months * step_idx)
        if prev <= issue_date:
            unadjusted_dates.append(issue_date)
            break
        unadjusted_dates.append(prev)
        step_idx += 1

    unadjusted_dates.reverse()
    periods: list[CouponPeriod] = []
    for idx in range(len(unadjusted_dates) - 1):
        start = unadjusted_dates[idx]
        end = unadjusted_dates[idx + 1]
        pay = adjust_following(end, business_calendar)
        periods.append(CouponPeriod(accrual_start=start, accrual_end=end, payment_date=pay))
    return tuple(periods)
