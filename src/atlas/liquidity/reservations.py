"""Session-scoped liquidity capacity reservations created at approval (Sections 8.3, 8.4)."""

from dataclasses import dataclass

from atlas.contracts.enums import Side
from atlas.core.errors import InvariantViolation
from atlas.core.ids import reservation_id


@dataclass(slots=True)
class CapacityReservation:
    """Single reservation record bound to (session, instrument, side, account)."""

    reservation_id: str
    session: int
    instrument_id: str
    side: Side
    account_id: str
    reserved_units: int
    consumed: bool = False


class ReservationStore:
    """Tracks per-session reservations and remaining aggregate capacity bounds (R19)."""

    def __init__(self) -> None:
        self._by_id: dict[str, CapacityReservation] = {}
        self._total_reserved_by_key: dict[tuple[int, str, Side], int] = {}

    def reserve(
        self,
        *,
        session: int,
        instrument_id: str,
        side: Side,
        account_id: str,
        quantity: int,
        session_capacity_units: int,
    ) -> CapacityReservation:
        """Create and register a reservation, asserting total reserved <= capacity."""
        rid = reservation_id(session, instrument_id, side.value, account_id)
        if rid in self._by_id:
            raise InvariantViolation(f"Duplicate reservation_id issued: {rid}")
        cap_key = (session, instrument_id, side)
        used = self._total_reserved_by_key.get(cap_key, 0)
        if used + quantity > session_capacity_units:
            raise InvariantViolation(
                f"Capacity exceeded reserving {used + quantity} > {session_capacity_units} "
                f"for {instrument_id} {side.value} at session {session}"
            )
        self._total_reserved_by_key[cap_key] = used + quantity
        res = CapacityReservation(
            reservation_id=rid,
            session=session,
            instrument_id=instrument_id,
            side=side,
            account_id=account_id,
            reserved_units=quantity,
        )
        self._by_id[rid] = res
        return res

    def get(self, res_id: str) -> CapacityReservation | None:
        """Retrieve reservation by ID if it exists."""
        return self._by_id.get(res_id)

    def check_unconsumed(
        self,
        *,
        session: int,
        res_id: str,
        instrument_id: str,
        side: Side,
        account_id: str,
        quantity: int,
    ) -> bool:
        """Verify reservation matches parameters, session, unconsumed status, and qty."""
        res = self._by_id.get(res_id)
        if res is None or res.consumed:
            return False
        if (
            res.session != session
            or res.instrument_id != instrument_id
            or res.side != side
            or res.account_id != account_id
        ):
            return False
        return res.reserved_units >= quantity

    def consume(self, res_id: str) -> None:
        """Mark a verified reservation as consumed upon atomic basket execution."""
        res = self._by_id.get(res_id)
        if res is None or res.consumed:
            raise InvariantViolation(
                f"Cannot consume invalid or already-consumed reservation {res_id}"
            )
        res.consumed = True

    def expire_session(self, session: int) -> None:
        """Expire all reservations created prior to or in session (at SESSION_CLOSE)."""
        to_del = [rid for rid, r in self._by_id.items() if r.session <= session]
        for rid in to_del:
            del self._by_id[rid]
        cap_del = [k for k in self._total_reserved_by_key if k[0] <= session]
        for k in cap_del:
            del self._total_reserved_by_key[k]
