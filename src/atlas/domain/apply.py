"""Pure record-application functions mutating AccountState overlays (Sections 8.2, 8.8)."""

from collections.abc import Mapping

from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import ComplianceState, Side
from atlas.contracts.events import EventType
from atlas.contracts.ledger_records import (
    CorporateActionCashPayload,
    EventAppliedPayload,
    LedgerRecord,
    LedgerRecordType,
    Posting,
    RulesetActivatedPayload,
    SettlementPayload,
    StateTransitionPayload,
    SweepPayload,
    TxnPayload,
    ValuationPayload,
)
from atlas.core.errors import ContractViolation, LedgerCorrupt
from atlas.core.ids import receivable_id
from atlas.core.money import half_even_div
from atlas.domain.account import AccountState, Position, Receivable

_DEBIT_NORMAL_ACCOUNTS = frozenset({"CASH", "HOLDINGS_MV", "RECEIVABLES", "FEES_EXPENSE"})
_CREDIT_NORMAL_ACCOUNTS = frozenset({"CLIENT_CAPITAL", "PNL"})
_BREACH_STATES = frozenset(
    {
        ComplianceState.BREACH_DETECTED,
        ComplianceState.CURING,
        ComplianceState.INFEASIBLE,
        ComplianceState.ESCALATED,
    }
)


def apply_posting(journal: dict[str, int], posting: Posting) -> None:
    """Apply a balanced Posting to a mutable journal map in normal-balance convention."""
    for entry in posting.entries:
        current = journal.get(entry.name, 0)
        if entry.name in _DEBIT_NORMAL_ACCOUNTS:
            delta = entry.amount_paise if entry.side == "DR" else -entry.amount_paise
        elif entry.name in _CREDIT_NORMAL_ACCOUNTS:
            delta = entry.amount_paise if entry.side == "CR" else -entry.amount_paise
        else:
            raise ContractViolation(f"Unknown ledger account name: {entry.name!r}")
        journal[entry.name] = current + delta


def apply_ledger_record(
    state: AccountState,
    record: LedgerRecord,
    *,
    profiles_by_version: Mapping[int, ClientProfile] | None = None,
    settlement_lags: Mapping[str, int] | None = None,
    instrument_classes: Mapping[str, str] | None = None,
) -> AccountState:
    """Return a new AccountState obtained by applying record to state (Section 8.2).

    Non-account records or records targeting a different account return state unchanged.
    """
    typed = record.typed_payload()
    rec_type = record.type

    if rec_type == LedgerRecordType.EVENT_APPLIED:
        assert isinstance(typed, EventAppliedPayload)
        if typed.account_id != state.account_id:
            return state
        next_state = state.clone()
        ev = typed.event
        if ev.type == EventType.CLIENT_DEPOSIT:
            amount = (
                typed.applied_paise
                if typed.applied_paise is not None
                else int(ev.payload["amount_paise"])
            )
            next_state.cash_paise += amount
            next_state.journal["CASH"] = next_state.journal.get("CASH", 0) + amount
            next_state.journal["CLIENT_CAPITAL"] = (
                next_state.journal.get("CLIENT_CAPITAL", 0) + amount
            )
            next_state.version += 1
        elif ev.type == EventType.CLIENT_WITHDRAWAL:
            amount = (
                typed.applied_paise
                if typed.applied_paise is not None
                else min(next_state.cash_paise, int(ev.payload["amount_paise"]))
            )
            next_state.cash_paise -= amount
            next_state.journal["CASH"] = next_state.journal.get("CASH", 0) - amount
            next_state.journal["CLIENT_CAPITAL"] = (
                next_state.journal.get("CLIENT_CAPITAL", 0) - amount
            )
            next_state.version += 1
        elif ev.type == EventType.PROFILE_UPDATED:
            new_ver = int(ev.payload["profile_version"])
            if profiles_by_version is None or new_ver not in profiles_by_version:
                raise LedgerCorrupt(
                    f"Missing ClientProfile version {new_ver} for account {state.account_id}"
                )
            next_state.profile = profiles_by_version[new_ver]
            next_state.version += 1
        elif ev.type == EventType.SETTLEMENT_DELAYED:
            flt = str(ev.payload["receivable_filter"])
            extra = int(ev.payload["extra_sessions"])
            for rcv in next_state.receivables:
                if flt in ("ALL", rcv.kind, rcv.receivable_id, rcv.instrument_id):
                    rcv.due_session += extra
        return next_state

    if rec_type == LedgerRecordType.RULESET_ACTIVATED:
        assert isinstance(typed, RulesetActivatedPayload)
        relevant = [c for c in typed.baseline_changes if c.account_id == state.account_id]
        if not relevant and state.account_id not in typed.state_hash_after:
            return state
        next_state = state.clone()
        next_state.grandfather_baseline = {}
        for change in relevant:
            next_state.grandfather_baseline[change.key] = change.baseline
        if relevant:
            next_state.version += 1
        return next_state

    if rec_type == LedgerRecordType.VALUATION:
        assert isinstance(typed, ValuationPayload)
        if typed.account_id != state.account_id:
            return state
        next_state = state.clone()
        for entry in typed.positions:
            if entry.instrument_id in next_state.positions:
                next_state.positions[
                    entry.instrument_id
                ].carrying_value_paise = entry.carrying_value_paise_after
        if typed.mark_posting is not None:
            apply_posting(next_state.journal, typed.mark_posting)
        next_state.nav_sum_paise += typed.nav_paise
        return next_state

    if rec_type == LedgerRecordType.SWEEP:
        assert isinstance(typed, SweepPayload)
        if typed.account_id != state.account_id:
            return state
        next_state = state.clone()
        was_breached = next_state.compliance_state in _BREACH_STATES
        now_breached = typed.state in _BREACH_STATES
        next_state.compliance_state = typed.state
        next_state.breach_origin = typed.origin
        if now_breached and not was_breached:
            next_state.breach_since_session = record.session
            next_state.infeasible_streak = 0
        elif now_breached and was_breached:
            if next_state.last_cure_attempt_session == record.session - 1:
                next_state.infeasible_streak = 0
            else:
                next_state.infeasible_streak += 1
        elif not now_breached:
            next_state.breach_since_session = None
            next_state.last_cure_attempt_session = None
            next_state.infeasible_streak = 0

        if next_state.grandfather_baseline:
            res_map = {f"{r.rule_id}|{r.key}": r for r in typed.results}
            for cid, old_base in list(next_state.grandfather_baseline.items()):
                r = res_map.get(cid)
                if r is None:
                    raw_v = 0
                elif r.status.value == "UNKNOWN":
                    continue
                elif r.rule_id in ("R11", "R12", "R13", "R14", "R15", "R17", "R18", "R20"):
                    if r.measure is None or r.limit is None:
                        continue
                    raw_v = max(0, r.measure - r.limit)
                elif r.rule_id == "R16":
                    if r.measure is None or r.limit is None:
                        continue
                    raw_v = max(0, r.limit - r.measure)
                else:
                    if r.reason_code.endswith(".PASS"):
                        raw_v = 0
                    elif r.measure is not None:
                        raw_v = r.measure
                    else:
                        continue
                new_base = min(old_base, raw_v)
                if new_base <= 0:
                    del next_state.grandfather_baseline[cid]
                else:
                    next_state.grandfather_baseline[cid] = new_base
        return next_state

    if rec_type == LedgerRecordType.STATE_TRANSITION:
        assert isinstance(typed, StateTransitionPayload)
        if typed.account_id != state.account_id:
            return state
        next_state = state.clone()
        next_state.compliance_state = typed.to
        next_state.breach_origin = typed.origin
        if typed.to == ComplianceState.INFEASIBLE and next_state.breach_since_session is None:
            next_state.breach_since_session = record.session
        elif typed.to in (ComplianceState.COMPLIANT, ComplianceState.AT_RISK):
            next_state.breach_since_session = None
            next_state.last_cure_attempt_session = None
            next_state.infeasible_streak = 0
        return next_state

    if rec_type == LedgerRecordType.SETTLEMENT:
        assert isinstance(typed, SettlementPayload)
        if typed.account_id != state.account_id:
            return state
        next_state = state.clone()
        next_state.receivables = [
            r for r in next_state.receivables if r.receivable_id != typed.receivable_id
        ]
        next_state.cash_paise += typed.amount_paise
        for posting in typed.postings:
            apply_posting(next_state.journal, posting)
        next_state.version += 1
        return next_state

    if rec_type in (
        LedgerRecordType.COUPON,
        LedgerRecordType.MATURITY,
        LedgerRecordType.RECOVERY_PAYMENT,
    ):
        assert isinstance(typed, CorporateActionCashPayload)
        if typed.account_id != state.account_id:
            return state
        next_state = state.clone()
        next_state.cash_paise += typed.amount_paise
        if rec_type == LedgerRecordType.COUPON:
            if typed.instrument_id in next_state.positions:
                pos = next_state.positions[typed.instrument_id]
                pos.carrying_value_paise = max(0, pos.carrying_value_paise - typed.amount_paise)
        else:
            next_state.positions.pop(typed.instrument_id, None)
        for posting in typed.postings:
            apply_posting(next_state.journal, posting)
        next_state.version += 1
        return next_state

    if rec_type == LedgerRecordType.TXN:
        assert isinstance(typed, TxnPayload)
        if typed.account_id != state.account_id:
            return state
        next_state = state.clone()
        recv_counter = 1
        for leg in typed.legs:
            if leg.side == Side.BUY:
                next_state.cash_paise -= leg.gross_paise + leg.fee_paise
                existing = next_state.positions.get(leg.instrument_id)
                if existing is None:
                    next_state.positions[leg.instrument_id] = Position(
                        instrument_id=leg.instrument_id,
                        quantity=leg.quantity,
                        carrying_value_paise=leg.gross_paise,
                        acquired_session=record.session,
                    )
                else:
                    existing.quantity += leg.quantity
                    existing.carrying_value_paise += leg.gross_paise
            else:
                pos = next_state.positions[leg.instrument_id]
                if leg.quantity == pos.quantity:
                    next_state.positions.pop(leg.instrument_id)
                else:
                    sold_carrying = half_even_div(
                        pos.carrying_value_paise * leg.quantity, pos.quantity
                    )
                    pos.quantity -= leg.quantity
                    pos.carrying_value_paise -= sold_carrying

                lag = 1
                if settlement_lags is not None and instrument_classes is not None:
                    cls_name = instrument_classes.get(leg.instrument_id, "")
                    lag = settlement_lags.get(cls_name, 1)
                rcv_id = receivable_id(record.session, state.account_id, recv_counter)
                recv_counter += 1
                next_state.receivables.append(
                    Receivable(
                        receivable_id=rcv_id,
                        kind="SALE_PROCEEDS",
                        amount_paise=leg.net_paise,
                        due_session=record.session + lag,
                        instrument_id=leg.instrument_id,
                    )
                )
            next_state.cum_cost_paise += leg.fee_paise + leg.penalty_paise

        for posting in typed.postings:
            apply_posting(next_state.journal, posting)
        if next_state.compliance_state in _BREACH_STATES:
            next_state.last_cure_attempt_session = record.session
        next_state.version += 1
        return next_state

    return state
