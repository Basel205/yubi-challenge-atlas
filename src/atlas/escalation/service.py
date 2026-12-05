"""Escalation service tracking active/resolved cases per account and type (6.6, 6.9, 8.10)."""

from collections.abc import Iterable

from atlas.contracts.enums import BreachOrigin, ComplianceState
from atlas.contracts.results import Case, CaseStatus, CaseType
from atlas.escalation.cases import new_case, update_case


class EscalationService:
    """Manages opening, updating, and resolving compliance and operational cases."""

    def __init__(self) -> None:
        self._active_by_key: dict[tuple[str, CaseType], Case] = {}
        self._all_cases: dict[str, Case] = {}
        self._seq_by_session_account: dict[tuple[int, str], int] = {}
        self._unknown_streak: dict[str, int] = {}

    def _next_seq(self, session: int, account_id: str) -> int:
        k = (session, account_id)
        s = self._seq_by_session_account.get(k, 0) + 1
        self._seq_by_session_account[k] = s
        return s

    def open_or_update(
        self,
        *,
        session: int,
        account_id: str,
        case_type: CaseType,
        components: Iterable[str],
        state_hash: str,
        nav_paise: int,
        attempted_basket_ids: Iterable[str] = (),
        note: str = "",
    ) -> tuple[Case, bool]:
        """Open a new active case or update existing one. Returns (case, is_new)."""
        key = (account_id, case_type)
        existing = self._active_by_key.get(key)
        notes = (note,) if note else ()
        if existing is None:
            created = new_case(
                session=session,
                account_id=account_id,
                seq_for_account=self._next_seq(session, account_id),
                case_type=case_type,
                components=components,
                state_hash=state_hash,
                nav_paise=nav_paise,
                attempted_basket_ids=attempted_basket_ids,
                notes=notes,
            )
            self._active_by_key[key] = created
            self._all_cases[created.case_id] = created
            return created, True

        updated = update_case(
            existing,
            session=session,
            status=CaseStatus.UPDATED,
            components=components,
            state_hash=state_hash,
            nav_paise=nav_paise,
            attempted_basket_ids=attempted_basket_ids,
            notes=notes,
        )
        self._active_by_key[key] = updated
        self._all_cases[updated.case_id] = updated
        return updated, False

    def resolve_if_open(
        self,
        *,
        session: int,
        account_id: str,
        case_type: CaseType,
        state_hash: str,
        nav_paise: int,
        note: str = "Resolved",
    ) -> Case | None:
        """Resolve an open case of type case_type for account_id if currently active."""
        key = (account_id, case_type)
        existing = self._active_by_key.pop(key, None)
        if existing is None:
            return None
        resolved = update_case(
            existing,
            session=session,
            status=CaseStatus.RESOLVED,
            components=(),
            state_hash=state_hash,
            nav_paise=nav_paise,
            notes=(note,),
        )
        self._all_cases[resolved.case_id] = resolved
        return resolved

    def handle_sweep_result(
        self,
        *,
        session: int,
        account_id: str,
        state: ComplianceState,
        origin: BreachOrigin | None,
        failing: tuple[str, ...],
        unknown: tuple[str, ...],
        state_hash: str,
        nav_paise: int,
        attempted_basket_ids: tuple[str, ...] = (),
        has_exit_breach: bool = False,
    ) -> tuple[list[Case], list[Case]]:
        """Update cases after Step 4 sweep (returns (opened_cases, updated_cases))."""
        opened: list[Case] = []
        updated_list: list[Case] = []
        comps = [*failing, *unknown]

        # Track data-quality UNKNOWN streak (open DATA_QUALITY case after >= 3 sessions per 6.9)
        if unknown:
            self._unknown_streak[account_id] = self._unknown_streak.get(account_id, 0) + 1
            if self._unknown_streak[account_id] >= 3:
                c, is_new = self.open_or_update(
                    session=session,
                    account_id=account_id,
                    case_type=CaseType.DATA_QUALITY,
                    components=unknown,
                    state_hash=state_hash,
                    nav_paise=nav_paise,
                    note=(
                        f"Data UNKNOWN for {self._unknown_streak[account_id]} consecutive sessions"
                    ),
                )
                (opened if is_new else updated_list).append(c)
        else:
            self._unknown_streak[account_id] = 0
            res_dq = self.resolve_if_open(
                session=session,
                account_id=account_id,
                case_type=CaseType.DATA_QUALITY,
                state_hash=state_hash,
                nav_paise=nav_paise,
                note="Market data quality restored",
            )
            if res_dq is not None:
                updated_list.append(res_dq)

        if state in (ComplianceState.COMPLIANT, ComplianceState.AT_RISK):
            for ct in (
                CaseType.INFEASIBLE_CURE,
                CaseType.UNRESOLVED_BREACH,
                CaseType.EXIT_OVERDUE,
            ):
                res = self.resolve_if_open(
                    session=session,
                    account_id=account_id,
                    case_type=ct,
                    state_hash=state_hash,
                    nav_paise=nav_paise,
                    note="Account returned to compliant state",
                )
                if res is not None:
                    updated_list.append(res)
            return opened, updated_list

        if state == ComplianceState.INFEASIBLE:
            c, is_new = self.open_or_update(
                session=session,
                account_id=account_id,
                case_type=CaseType.INFEASIBLE_CURE,
                components=comps,
                state_hash=state_hash,
                nav_paise=nav_paise,
                attempted_basket_ids=attempted_basket_ids,
                note="No feasible cure basket satisfies criterion 6.4",
            )
            (opened if is_new else updated_list).append(c)
        elif state == ComplianceState.ESCALATED:
            ct = (
                CaseType.EXIT_OVERDUE
                if (has_exit_breach and origin == BreachOrigin.RULE_INDUCED)
                else CaseType.UNRESOLVED_BREACH
            )
            c, is_new = self.open_or_update(
                session=session,
                account_id=account_id,
                case_type=ct,
                components=comps,
                state_hash=state_hash,
                nav_paise=nav_paise,
                attempted_basket_ids=attempted_basket_ids,
                note="Breach exceeded configured deadline (R25)",
            )
            (opened if is_new else updated_list).append(c)

        return opened, updated_list

    def all_cases(self) -> tuple[Case, ...]:
        """Return all opened/updated/resolved cases sorted deterministically by case_id."""
        return tuple(self._all_cases[k] for k in sorted(self._all_cases))

    def restore_case(self, case: Case) -> None:
        """Restore a retained ledger case during deterministic resume reconstruction."""
        self._all_cases[case.case_id] = case
        key = (case.account_id, case.type)
        if case.status == CaseStatus.RESOLVED:
            self._active_by_key.pop(key, None)
        else:
            self._active_by_key[key] = case
