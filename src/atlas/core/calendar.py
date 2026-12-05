"""Synthetic business-day calendar mapping sessions and dates (Section 3.3)."""

from collections.abc import Iterable
from datetime import date, timedelta

from atlas.core.errors import ContractViolation


class BusinessCalendar:
    """Immutable business-day calendar excluding weekends and configured holidays.

    Session indexes are 0-based integers into the ordered sequence of business days
    in [start_date, end_date].
    """

    __slots__ = ("_date_to_session", "_dates", "_end_date", "_holidays", "_start_date")

    def __init__(
        self,
        start_date: date,
        end_date: date,
        holidays: Iterable[date] = (),
    ) -> None:
        if start_date > end_date:
            raise ContractViolation(
                f"Calendar start_date {start_date} must be <= end_date {end_date}"
            )
        sorted_holidays = tuple(sorted(set(holidays)))
        holiday_set = frozenset(sorted_holidays)

        business_days: list[date] = []
        current = start_date
        one_day = timedelta(days=1)
        while current <= end_date:
            if current.weekday() < 5 and current not in holiday_set:
                business_days.append(current)
            current += one_day

        if not business_days:
            raise ContractViolation(
                f"Calendar [{start_date}, {end_date}] has zero business sessions"
            )

        self._start_date: date = start_date
        self._end_date: date = end_date
        self._holidays: frozenset[date] = holiday_set
        self._dates: tuple[date, ...] = tuple(business_days)
        self._date_to_session: dict[date, int] = {d: idx for idx, d in enumerate(self._dates)}

    @property
    def start_date(self) -> date:
        """Configured inclusive calendar start date."""
        return self._start_date

    @property
    def end_date(self) -> date:
        """Configured inclusive calendar end date."""
        return self._end_date

    @property
    def holidays(self) -> frozenset[date]:
        """Configured holiday dates."""
        return self._holidays

    @property
    def dates(self) -> tuple[date, ...]:
        """Ordered tuple of all business session dates."""
        return self._dates

    @property
    def num_sessions(self) -> int:
        """Total number of business sessions in the calendar."""
        return len(self._dates)

    def is_session(self, d: date) -> bool:
        """Return True iff d is a valid business session date in this calendar."""
        return d in self._date_to_session

    def session_for_date(self, d: date) -> int:
        """Return the 0-based session index for a business date."""
        idx = self._date_to_session.get(d)
        if idx is None:
            raise ContractViolation(f"Date {d.isoformat()} is not a valid session in calendar")
        return idx

    def date_for_session(self, session: int) -> date:
        """Return the calendar date for a 0-based session index."""
        if isinstance(session, bool) or not isinstance(session, int):
            raise ContractViolation(f"session must be an int, got {type(session).__name__}")
        if session < 0 or session >= len(self._dates):
            raise ContractViolation(
                f"Session index {session} out of range [0, {len(self._dates) - 1}]"
            )
        return self._dates[session]

    def add_sessions(self, session: int, delta: int) -> int:
        """Return session + delta validated within calendar bounds."""
        if isinstance(session, bool) or not isinstance(session, int):
            raise ContractViolation(f"session must be an int, got {type(session).__name__}")
        if isinstance(delta, bool) or not isinstance(delta, int):
            raise ContractViolation(f"delta must be an int, got {type(delta).__name__}")
        self.date_for_session(session)
        target = session + delta
        self.date_for_session(target)
        return target

    def shift_date(self, d: date, delta: int) -> date:
        """Return the business date shifted by delta sessions from date d."""
        return self.date_for_session(self.add_sessions(self.session_for_date(d), delta))
