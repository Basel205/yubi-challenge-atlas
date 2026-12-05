"""Runtime account state dataclasses (Section 5.5, FROZEN).

Note: The canonical state_for_hash encoding and 2^53 overflow strategy for
state_hash are awaiting candidate approval (see docs/SPEC_GAPS.md).
"""

from dataclasses import dataclass

from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import BreachOrigin, ComplianceState


@dataclass(slots=True)
class Position:
    """Single instrument holding in an account (Section 5.5)."""

    instrument_id: str
    quantity: int
    carrying_value_paise: int
    acquired_session: int


@dataclass(slots=True)
class Receivable:
    """Pending cash receivable (sale proceeds, coupon, maturity, recovery)."""

    receivable_id: str
    kind: str
    amount_paise: int
    due_session: int
    instrument_id: str | None


@dataclass(slots=True)
class AccountState:
    """Mutable runtime snapshot of a client account (Section 5.5)."""

    account_id: str
    version: int
    profile: ClientProfile
    cash_paise: int
    positions: dict[str, Position]
    receivables: list[Receivable]
    journal: dict[str, int]
    compliance_state: ComplianceState
    breach_origin: BreachOrigin | None
    breach_since_session: int | None
    grandfather_baseline: dict[str, int]
    last_cure_attempt_session: int | None
    infeasible_streak: int
    cum_cost_paise: int
