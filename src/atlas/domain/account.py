"""Runtime account state dataclasses and deterministic state_hash (5.5, 19.2)."""

from copy import deepcopy
from dataclasses import dataclass

from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import BreachOrigin, ComplianceState
from atlas.core.hashing import PREFIX_STATE, domain_hash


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
    """Mutable runtime snapshot of a client account (Sections 5.5 and 19.2)."""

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
    nav_sum_paise: int = 0

    @classmethod
    def from_profile(cls, profile: ClientProfile) -> "AccountState":
        """Initialize opening AccountState from ClientProfile prior to session 0 valuation."""
        init_journal: dict[str, int] = {}
        if profile.initial_cash_paise > 0:
            init_journal["CASH"] = profile.initial_cash_paise
            init_journal["CLIENT_CAPITAL"] = profile.initial_cash_paise
        return cls(
            account_id=profile.client_id,
            version=1,
            profile=profile,
            cash_paise=profile.initial_cash_paise,
            positions={
                iid: Position(
                    instrument_id=iid,
                    quantity=qty,
                    carrying_value_paise=0,
                    acquired_session=0,
                )
                for iid, qty in profile.initial_holdings
            },
            receivables=[],
            journal=init_journal,
            compliance_state=ComplianceState.COMPLIANT,
            breach_origin=None,
            breach_since_session=None,
            grandfather_baseline={},
            last_cure_attempt_session=None,
            infeasible_streak=0,
            cum_cost_paise=0,
            nav_sum_paise=0,
        )

    def clone(self) -> "AccountState":
        """Return an isolated deep copy suitable for copy-on-write overlays."""
        return AccountState(
            account_id=self.account_id,
            version=self.version,
            profile=self.profile,
            cash_paise=self.cash_paise,
            positions={
                k: Position(
                    instrument_id=p.instrument_id,
                    quantity=p.quantity,
                    carrying_value_paise=p.carrying_value_paise,
                    acquired_session=p.acquired_session,
                )
                for k, p in sorted(self.positions.items())
            },
            receivables=[
                Receivable(
                    receivable_id=r.receivable_id,
                    kind=r.kind,
                    amount_paise=r.amount_paise,
                    due_session=r.due_session,
                    instrument_id=r.instrument_id,
                )
                for r in self.receivables
            ],
            journal=deepcopy(self.journal),
            compliance_state=self.compliance_state,
            breach_origin=self.breach_origin,
            breach_since_session=self.breach_since_session,
            grandfather_baseline=deepcopy(self.grandfather_baseline),
            last_cure_attempt_session=self.last_cure_attempt_session,
            infeasible_streak=self.infeasible_streak,
            cum_cost_paise=self.cum_cost_paise,
            nav_sum_paise=self.nav_sum_paise,
        )

    def state_for_hash(self) -> dict[str, object]:
        """Build the canonical dictionary hashed by state_hash (Section 5.5, 5.0)."""
        sorted_positions = [
            {
                "instrument_id": self.positions[k].instrument_id,
                "quantity": self.positions[k].quantity,
                "carrying_value_paise": self.positions[k].carrying_value_paise,
                "acquired_session": self.positions[k].acquired_session,
            }
            for k in sorted(self.positions)
        ]
        sorted_receivables = [
            {
                "receivable_id": r.receivable_id,
                "kind": r.kind,
                "amount_paise": r.amount_paise,
                "due_session": r.due_session,
                "instrument_id": r.instrument_id,
            }
            for r in sorted(
                self.receivables, key=lambda item: (item.due_session, item.receivable_id)
            )
        ]
        sorted_journal = {k: self.journal[k] for k in sorted(self.journal)}
        sorted_baselines = {
            k: str(self.grandfather_baseline[k]) for k in sorted(self.grandfather_baseline)
        }
        return {
            "account_id": self.account_id,
            "version": self.version,
            "profile": [self.profile.client_id, self.profile.profile_version],
            "cash_paise": self.cash_paise,
            "positions": sorted_positions,
            "receivables": sorted_receivables,
            "journal": sorted_journal,
            "compliance_state": str(self.compliance_state),
            "breach_origin": (str(self.breach_origin) if self.breach_origin is not None else None),
            "breach_since_session": self.breach_since_session,
            "grandfather_baseline": sorted_baselines,
            "last_cure_attempt_session": self.last_cure_attempt_session,
            "infeasible_streak": self.infeasible_streak,
            "cum_cost_paise": self.cum_cost_paise,
            "nav_sum_paise": self.nav_sum_paise,
        }

    def state_hash(self) -> str:
        """Compute sha256(PREFIX_STATE || canonical_bytes(state_for_hash)) (Section 5.5)."""
        return domain_hash(PREFIX_STATE, self.state_for_hash())
