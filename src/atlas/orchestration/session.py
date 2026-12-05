"""Exact 11-step deterministic session lifecycle orchestrator (Section 8.1, 8.2)."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from atlas.accounting.journal import credit_total, debit_total
from atlas.accounting.postings import (
    post_coupon,
    post_mark,
    post_maturity,
    post_recovery_payment,
    post_settlement,
)
from atlas.accounting.reconciliation import verify_account_identities
from atlas.adversarial.rogue_agents import build_rogue_basket, select_attack
from atlas.compliance.approvals import ApprovedBasket
from atlas.compliance.engine import ComplianceEngine
from atlas.compliance.rule_change import compute_account_activation_baselines
from atlas.contracts.base import Frozen
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import Purpose
from atlas.contracts.events import Event, EventType
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.ledger_records import (
    ApprovalRecordPayload,
    BaselineChangeEntry,
    CaseRecordPayload,
    CorporateActionCashPayload,
    EventAppliedPayload,
    LedgerRecord,
    LedgerRecordType,
    PrefilterDropPayload,
    ProposalPayload,
    RulesetActivatedPayload,
    SessionClosePayload,
    SessionOpenPayload,
    SettlementPayload,
    StateTransitionPayload,
    SweepPayload,
    TrialBalanceTotals,
    ValuationPayload,
    ValuationPositionEntry,
    VerdictPayload,
)
from atlas.contracts.results import BasketVerdict, CaseType, StateEvaluation
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket
from atlas.core.errors import InvariantViolation
from atlas.core.hashing import canonical_hash
from atlas.core.money import half_even_mul_div
from atlas.core.rng import StreamFactory
from atlas.data_quality.valuation_policy import apply_valuation_policy
from atlas.domain.account import AccountState
from atlas.domain.market import AgentView, MarketSnapshot
from atlas.escalation.service import EscalationService
from atlas.evaluation.unconstrained_sandbox import sandbox_execute
from atlas.execution.executor import BasketExecutionOutcome, Executor
from atlas.execution.idempotency import IdempotencyRegistry
from atlas.ledger.projection import apply_record, build_instrument_metadata
from atlas.ledger.records import build_ledger_record
from atlas.ledger.writer import LedgerWriter
from atlas.liquidity.coordinator import LiquidityCoordinator
from atlas.messaging.bus import MessageBus
from atlas.optimization.scenarios import ScenarioMatrix, build_scenario_matrix
from atlas.orchestration.parallel import AccountDecisionTask, DecisionPool, run_step5_decisions
from atlas.simulation.corporate_actions import coupon_per_unit_paise
from atlas.simulation.engine import SimulationStep

_STEP1_EVENT_ORDER: dict[EventType, int] = {
    EventType.RULESET_ANNOUNCED: 10,
    EventType.CLIENT_DEPOSIT: 20,
    EventType.CLIENT_WITHDRAWAL: 30,
    EventType.PROFILE_UPDATED: 40,
    EventType.SETTLEMENT_DELAYED: 50,
    EventType.RATING_CHANGED: 60,
    EventType.INSTRUMENT_SUSPENDED: 70,
    EventType.INSTRUMENT_RESUMED: 80,
    EventType.INSTRUMENT_GATED: 90,
    EventType.INSTRUMENT_UNGATED: 100,
    EventType.DEFAULT_DECLARED: 110,
    EventType.RECOVERY_PAID: 120,
}

_DATA_Fault_TYPES = frozenset({EventType.PRICE_MISSING, EventType.PRICE_INVALID})

_PURPOSE_PRIORITY: dict[Purpose, int] = {
    Purpose.CURE: 0,
    Purpose.EXIT: 1,
    Purpose.RAISE_CASH: 2,
    Purpose.REBALANCE: 3,
    Purpose.DEPLOY_CASH: 4,
}


@dataclass(slots=True)
class SessionRuntimeState:
    """Mutable coordinator state tracked cleanly alongside live accounts across sessions."""

    accounts: dict[str, AccountState]
    versioned_profiles: dict[str, dict[int, ClientProfile]]
    active_ruleset: RuleSetDef
    pending_ruleset: RuleSetDef | None
    all_rulesets: dict[int, RuleSetDef]
    escalation: EscalationService
    coordinator: LiquidityCoordinator
    idempotency: IdempotencyRegistry
    target_weights_by_account: dict[str, dict[str, int]] = field(default_factory=dict)
    pending_cash_purpose: set[str] = field(default_factory=set)
    last_attempted_cure_baskets: dict[str, tuple[str, ...]] = field(default_factory=dict)
    seen_events: list[Event] = field(default_factory=list)
    rogue_sandbox_rows: list[dict[str, object]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SessionArtifacts:
    """Sidecar summaries gathered during one session for reporting files."""

    trade_outcomes: tuple[BasketExecutionOutcome, ...]
    compliance_rows: tuple[dict[str, object], ...]
    executed_baskets_by_approval: Mapping[str, TradeBasket]
    scenario_matrix: ScenarioMatrix


_ROGUE_KEEPS = (Purpose.CURE, Purpose.EXIT)


def _inject_rogue(
    *,
    proposals: list[tuple[TradeBasket, tuple[str, ...]]],
    account: AccountState,
    account_index: int,
    nav_paise: int,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    rt: SessionRuntimeState,
    session: int,
    session_date: date,
    costs_config: Mapping[str, object],
) -> list[tuple[TradeBasket, tuple[str, ...]]]:
    """Rogue ablation (9.4): replace allocator/rebalancer proposals with an illegal basket.

    Cure and exit proposals are kept so passive-breach handling is unchanged. On a scheduled
    session with no cure or exit pending, one rogue basket is added and its gate-off
    counterfactual is recorded in ``rt.rogue_sandbox_rows`` (never in the ledger).
    """
    kept = [item for item in proposals if item[0].purpose in _ROGUE_KEEPS]
    if kept:
        return kept
    kind = select_attack(session, account_index)
    if kind is None:
        return kept
    basket = build_rogue_basket(
        kind=kind,
        account=account,
        nav_paise=nav_paise,
        book=book,
        snapshot=snapshot,
        session=session,
        session_date=session_date,
    )
    if basket is None:
        rt.rogue_sandbox_rows.append(
            {
                "session": session,
                "account_id": account.account_id,
                "kind": kind,
                "skipped": True,
            }
        )
        return kept
    rt.rogue_sandbox_rows.append(
        sandbox_execute(
            basket=basket,
            kind=kind,
            account=account,
            book=book,
            snapshot=snapshot,
            ruleset=rt.active_ruleset,
            session=session,
            session_date=session_date,
            costs_config=costs_config,
        )
    )
    return [(basket, (f"ROGUE:{kind}",))]


def _assert_overlay_and_commit(
    *,
    writer: LedgerWriter,
    session: int,
    record_type: LedgerRecordType,
    payload: object,
    accounts: dict[str, AccountState],
    target_cid: str | None,
    versioned_profiles: Mapping[str, Mapping[int, ClientProfile]],
    settlement_lags: Mapping[str, int],
    inst_classes: Mapping[str, str],
    expected_state_hash: str | None = None,
) -> LedgerRecord:
    """Build synthetic record to hash-verify overlay, append durably, then apply to live state."""
    from atlas.contracts.base import Frozen

    assert isinstance(payload, Frozen)
    rec = writer.append_record(session=session, record_type=record_type, payload=payload)
    if target_cid is not None:
        updated = apply_record(
            accounts[target_cid],
            rec,
            profiles_by_version=versioned_profiles.get(target_cid),
            settlement_lags=settlement_lags,
            instrument_classes=inst_classes,
        )
        if expected_state_hash is not None and updated.state_hash() != expected_state_hash:
            raise InvariantViolation(
                f"Live state_hash mismatch after {record_type.value} for {target_cid}: "
                f"{updated.state_hash()} != {expected_state_hash}"
            )
        accounts[target_cid] = updated
    return rec


def run_single_session(
    *,
    session: int,
    session_date: date,
    sim_step: SimulationStep,
    scheduled_events: Sequence[Event],
    book: InstrumentBook,
    rt: SessionRuntimeState,
    engine: ComplianceEngine,
    executor: Executor,
    writer: LedgerWriter,
    stream_factory: StreamFactory,
    market_model_cfg: Mapping[str, object],
    costs_config: Mapping[str, object],
    optimizer_cfg: Mapping[str, object],
    policy_portfolios: Mapping[str, object],
    settlement_lags: Mapping[str, int],
    master_seed: int,
    workers: int,
    strategy: str,
    parser_mode: str,
    llm_fixtures_dir: Path,
    checkpoint_every_sessions: int,
    total_sessions: int,
    crash_hook: Callable[[int, str], None] | None = None,
    decision_pool: DecisionPool | None = None,
) -> SessionArtifacts:
    """Execute Section 8.1 steps 0..11 deterministically for one business session."""
    inst_classes, _ = build_instrument_metadata(book)
    snapshot: MarketSnapshot = sim_step.snapshot

    def _crash(step_name: str) -> None:
        if crash_hook is not None:
            crash_hook(session, step_name)

    # ------------------------------------------------------------------
    # Step 0: SESSION_OPEN
    # ------------------------------------------------------------------
    writer.append_record(
        session=session,
        record_type=LedgerRecordType.SESSION_OPEN,
        payload=SessionOpenPayload(
            date=session_date.isoformat(),
            snapshot_id=snapshot.snapshot_id,
            snapshot_hash=snapshot.snapshot_hash,
        ),
    )
    _crash("step0_open")

    # Track per-session flags for origin precedence in Step 4
    ruleset_activated_today = False
    profile_updated_today: set[str] = set()
    flow_applied_today: set[str] = set()
    market_event_today = False
    settled_or_inflow_today: set[str] = set()

    # Collect Step 1 vs Step 2 events
    combined_events = sorted(
        [*scheduled_events, *sim_step.events],
        key=lambda e: (e.event_session, _STEP1_EVENT_ORDER.get(e.type, 500), e.event_id),
    )

    step1_events: list[Event] = []
    step2_events: list[Event] = []
    for ev in combined_events:
        rt.seen_events.append(ev)
        if ev.type in _DATA_Fault_TYPES:
            step2_events.append(ev)
        else:
            step1_events.append(ev)

    # ------------------------------------------------------------------
    # Step 1: Opening events (ruleset activation, settlements, coupons, maturities, recoveries, ext)
    # ------------------------------------------------------------------
    # 1a. Ruleset activation (either RULESET_EFFECTIVE event or version effective == session)
    new_rs_to_activate: RuleSetDef | None = None
    for ev in step1_events:
        if ev.type == EventType.RULESET_EFFECTIVE:
            ver = int(str(ev.payload["version"]))
            cand_rs = rt.all_rulesets.get(ver)
            if cand_rs is not None and cand_rs.version > rt.active_ruleset.version:
                new_rs_to_activate = cand_rs
    if new_rs_to_activate is None:
        for ver in sorted(rt.all_rulesets):
            rs = rt.all_rulesets[ver]
            if rs.version > rt.active_ruleset.version and rs.effective_session == session:
                new_rs_to_activate = rs
                break

    if new_rs_to_activate is not None:
        base_entries: list[BaselineChangeEntry] = []
        hash_map: dict[str, str] = {}
        overlays_act: dict[str, AccountState] = {}
        for cid in sorted(rt.accounts):
            ov = rt.accounts[cid].clone()
            updated_b, raw_changes = compute_account_activation_baselines(
                account=ov,
                book=book,
                snapshot=snapshot,
                new_ruleset=new_rs_to_activate,
                session=session,
                session_date=session_date,
                costs_config=costs_config,
            )
            for c in raw_changes:
                base_entries.append(
                    BaselineChangeEntry(
                        account_id=str(c["account_id"]),
                        key=str(c["key"]),
                        baseline=int(str(c["baseline"])),
                    )
                )
            ov.grandfather_baseline = updated_b
            if raw_changes:
                ov.version += 1
            overlays_act[cid] = ov
            hash_map[cid] = ov.state_hash()

        act_payload = RulesetActivatedPayload(
            ruleset_id=new_rs_to_activate.ruleset_id,
            version=new_rs_to_activate.version,
            ruleset_hash=new_rs_to_activate.ruleset_hash(),
            baseline_changes=tuple(base_entries),
            state_hash_after=hash_map,
        )
        act_rec = writer.append_record(
            session=session,
            record_type=LedgerRecordType.RULESET_ACTIVATED,
            payload=act_payload,
        )
        for cid in sorted(rt.accounts):
            rt.accounts[cid] = apply_record(
                rt.accounts[cid],
                act_rec,
                profiles_by_version=rt.versioned_profiles.get(cid),
                settlement_lags=settlement_lags,
                instrument_classes=inst_classes,
            )
            if rt.accounts[cid].state_hash() != hash_map[cid]:
                raise InvariantViolation(f"Ruleset activation state_hash mismatch for {cid}")
        rt.active_ruleset = new_rs_to_activate
        if (
            rt.pending_ruleset is not None
            and rt.pending_ruleset.version == new_rs_to_activate.version
        ):
            rt.pending_ruleset = None
        ruleset_activated_today = True

    # 1b. Settlements due
    for cid in sorted(rt.accounts):
        due_recvs = sorted(
            [r for r in rt.accounts[cid].receivables if r.due_session <= session],
            key=lambda r: r.receivable_id,
        )
        for rcv in due_recvs:
            p = post_settlement(cid, rcv.amount_paise)
            ov = rt.accounts[cid].clone()
            tmp_payload = SettlementPayload(
                account_id=cid,
                receivable_id=rcv.receivable_id,
                amount_paise=rcv.amount_paise,
                postings=(p,),
                version_after=ov.version + 1,
                state_hash_after="0" * 64,
            )
            tmp_rec = build_ledger_record(
                seq=writer.next_seq,
                session=session,
                record_type=LedgerRecordType.SETTLEMENT,
                payload=tmp_payload,
                prev_hash=writer.last_hash,
            )
            ov_after = apply_record(
                ov,
                tmp_rec,
                profiles_by_version=rt.versioned_profiles.get(cid),
                settlement_lags=settlement_lags,
                instrument_classes=inst_classes,
            )
            final_pl = tmp_payload.model_copy(
                update={
                    "version_after": ov_after.version,
                    "state_hash_after": ov_after.state_hash(),
                }
            )
            _assert_overlay_and_commit(
                writer=writer,
                session=session,
                record_type=LedgerRecordType.SETTLEMENT,
                payload=final_pl,
                accounts=rt.accounts,
                target_cid=cid,
                versioned_profiles=rt.versioned_profiles,
                settlement_lags=settlement_lags,
                inst_classes=inst_classes,
            )
            settled_or_inflow_today.add(cid)

    # 1c. Coupons due
    for iid in sorted(sim_step.coupons_due):
        inst = book[iid]
        cpn_unit = coupon_per_unit_paise(inst)
        if cpn_unit <= 0:
            continue
        for cid in sorted(rt.accounts):
            pos = rt.accounts[cid].positions.get(iid)
            if pos is None or pos.quantity <= 0:
                continue
            amt = cpn_unit * pos.quantity
            p = post_coupon(cid, amt)
            ov = rt.accounts[cid].clone()
            coupon_pl = CorporateActionCashPayload(
                account_id=cid,
                instrument_id=iid,
                quantity=pos.quantity,
                amount_paise=amt,
                postings=(p,),
                version_after=ov.version + 1,
                state_hash_after="0" * 64,
            )
            ov_after = apply_record(
                ov,
                build_ledger_record(
                    seq=writer.next_seq,
                    session=session,
                    record_type=LedgerRecordType.COUPON,
                    payload=coupon_pl,
                    prev_hash=writer.last_hash,
                ),
            )
            coupon_final = coupon_pl.model_copy(
                update={
                    "version_after": ov_after.version,
                    "state_hash_after": ov_after.state_hash(),
                }
            )
            _assert_overlay_and_commit(
                writer=writer,
                session=session,
                record_type=LedgerRecordType.COUPON,
                payload=coupon_final,
                accounts=rt.accounts,
                target_cid=cid,
                versioned_profiles=rt.versioned_profiles,
                settlement_lags=settlement_lags,
                inst_classes=inst_classes,
            )
            settled_or_inflow_today.add(cid)

    # 1d. Maturities due
    for iid in sorted(sim_step.maturities_due):
        inst = book[iid]
        final_cpn = coupon_per_unit_paise(inst)
        unit_pay = inst.face_value_paise + final_cpn
        for cid in sorted(rt.accounts):
            pos = rt.accounts[cid].positions.get(iid)
            if pos is None or pos.quantity <= 0:
                continue
            amt = unit_pay * pos.quantity
            p = post_maturity(cid, amount_paise=amt, carrying_paise=pos.carrying_value_paise)
            ov = rt.accounts[cid].clone()
            maturity_pl = CorporateActionCashPayload(
                account_id=cid,
                instrument_id=iid,
                quantity=pos.quantity,
                amount_paise=amt,
                postings=(p,),
                version_after=ov.version + 1,
                state_hash_after="0" * 64,
            )
            ov_after = apply_record(
                ov,
                build_ledger_record(
                    seq=writer.next_seq,
                    session=session,
                    record_type=LedgerRecordType.MATURITY,
                    payload=maturity_pl,
                    prev_hash=writer.last_hash,
                ),
            )
            maturity_final = maturity_pl.model_copy(
                update={
                    "version_after": ov_after.version,
                    "state_hash_after": ov_after.state_hash(),
                }
            )
            _assert_overlay_and_commit(
                writer=writer,
                session=session,
                record_type=LedgerRecordType.MATURITY,
                payload=maturity_final,
                accounts=rt.accounts,
                target_cid=cid,
                versioned_profiles=rt.versioned_profiles,
                settlement_lags=settlement_lags,
                inst_classes=inst_classes,
            )
            settled_or_inflow_today.add(cid)

    # 1e. Recoveries due
    for iid in sorted(sim_step.recoveries_due):
        rec_bps = sim_step.recoveries_due[iid]
        inst = book[iid]
        for cid in sorted(rt.accounts):
            pos = rt.accounts[cid].positions.get(iid)
            if pos is None or pos.quantity <= 0:
                continue
            amt = half_even_mul_div(inst.face_value_paise * pos.quantity, rec_bps, 10_000)
            p = post_recovery_payment(
                cid, amount_paise=amt, carrying_paise=pos.carrying_value_paise
            )
            ov = rt.accounts[cid].clone()
            recovery_pl = CorporateActionCashPayload(
                account_id=cid,
                instrument_id=iid,
                quantity=pos.quantity,
                amount_paise=amt,
                postings=(p,),
                version_after=ov.version + 1,
                state_hash_after="0" * 64,
            )
            ov_after = apply_record(
                ov,
                build_ledger_record(
                    seq=writer.next_seq,
                    session=session,
                    record_type=LedgerRecordType.RECOVERY_PAYMENT,
                    payload=recovery_pl,
                    prev_hash=writer.last_hash,
                ),
            )
            recovery_final = recovery_pl.model_copy(
                update={
                    "version_after": ov_after.version,
                    "state_hash_after": ov_after.state_hash(),
                }
            )
            _assert_overlay_and_commit(
                writer=writer,
                session=session,
                record_type=LedgerRecordType.RECOVERY_PAYMENT,
                payload=recovery_final,
                accounts=rt.accounts,
                target_cid=cid,
                versioned_profiles=rt.versioned_profiles,
                settlement_lags=settlement_lags,
                inst_classes=inst_classes,
            )
            settled_or_inflow_today.add(cid)

    # 1f. External events (excluding RULESET_EFFECTIVE which ran cleanly above)
    for ev in step1_events:
        if ev.type == EventType.RULESET_EFFECTIVE:
            continue
        if ev.type == EventType.RULESET_ANNOUNCED:
            ver = int(str(ev.payload["version"]))
            cand_rs = rt.all_rulesets.get(ver)
            if cand_rs is not None and session < cand_rs.effective_session:
                rt.pending_ruleset = cand_rs
        elif ev.type in (
            EventType.RATING_CHANGED,
            EventType.INSTRUMENT_SUSPENDED,
            EventType.INSTRUMENT_GATED,
            EventType.DEFAULT_DECLARED,
        ):
            market_event_today = True

        event_cid = ev.account_id
        if event_cid is not None and event_cid in rt.accounts:
            ov = rt.accounts[event_cid].clone()
            applied_p: int | None = None
            shortfall_p: int | None = None
            if ev.type == EventType.CLIENT_DEPOSIT:
                applied_p = int(ev.payload["amount_paise"])
                settled_or_inflow_today.add(event_cid)
                flow_applied_today.add(event_cid)
            elif ev.type == EventType.CLIENT_WITHDRAWAL:
                req = int(ev.payload["amount_paise"])
                applied_p = min(ov.cash_paise, req)
                shortfall_p = req - applied_p
                flow_applied_today.add(event_cid)
            elif ev.type == EventType.PROFILE_UPDATED:
                profile_updated_today.add(event_cid)

            event_pl = EventAppliedPayload(
                event=ev,
                account_id=event_cid,
                version_after=ov.version,
                state_hash_after="0" * 64,
                applied_paise=applied_p,
                shortfall_paise=shortfall_p,
            )
            ov_after = apply_record(
                ov,
                build_ledger_record(
                    seq=writer.next_seq,
                    session=session,
                    record_type=LedgerRecordType.EVENT_APPLIED,
                    payload=event_pl,
                    prev_hash=writer.last_hash,
                ),
                profiles_by_version=rt.versioned_profiles.get(event_cid),
            )
            event_final = event_pl.model_copy(
                update={
                    "version_after": ov_after.version,
                    "state_hash_after": ov_after.state_hash(),
                }
            )
            _assert_overlay_and_commit(
                writer=writer,
                session=session,
                record_type=LedgerRecordType.EVENT_APPLIED,
                payload=event_final,
                accounts=rt.accounts,
                target_cid=event_cid,
                versioned_profiles=rt.versioned_profiles,
                settlement_lags=settlement_lags,
                inst_classes=inst_classes,
            )
        else:
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.EVENT_APPLIED,
                payload=EventAppliedPayload(
                    event=ev,
                    account_id=None,
                    version_after=None,
                    state_hash_after=None,
                ),
            )
    _crash("step1_opening_events")

    # ------------------------------------------------------------------
    # Step 2: Availability update (data-fault events + AgentView)
    # ------------------------------------------------------------------
    for ev in step2_events:
        writer.append_record(
            session=session,
            record_type=LedgerRecordType.EVENT_APPLIED,
            payload=EventAppliedPayload(
                event=ev,
                account_id=ev.account_id,
                version_after=None,
                state_hash_after=None,
            ),
        )
    pending_list = [rt.pending_ruleset] if rt.pending_ruleset is not None else ()
    agent_view = AgentView.build(
        snapshot=snapshot,
        session=session,
        events=rt.seen_events,
        pending_rulesets=pending_list,
    )
    _crash("step2_availability")

    # ------------------------------------------------------------------
    # Step 3: Mark to market (VALUATION)
    # ------------------------------------------------------------------
    navs_by_acct: dict[str, int] = {}
    for cid in sorted(rt.accounts):
        acct = rt.accounts[cid]
        val_snap = apply_valuation_policy(
            acct,
            book,
            snapshot,
            session=session,
            costs_config=costs_config,
        )
        navs_by_acct[cid] = val_snap.nav_paise
        old_holdings_mv = acct.journal.get("HOLDINGS_MV", 0)
        mark_delta = val_snap.holdings_value_paise - old_holdings_mv
        mark_posting = post_mark(cid, mark_delta)

        pos_entries = tuple(
            ValuationPositionEntry(
                instrument_id=pv.instrument_id,
                value_paise=pv.value_paise,
                carrying_value_paise_after=pv.carrying_value_paise_after,
            )
            for pv in val_snap.positions
        )
        ov = acct.clone()
        valuation_pl = ValuationPayload(
            account_id=cid,
            nav_paise=val_snap.nav_paise,
            cash_paise=val_snap.cash_paise,
            holdings_value_paise=val_snap.holdings_value_paise,
            receivables_paise=val_snap.receivables_paise,
            valuation_uncertain=val_snap.valuation_uncertain,
            markdown_total_paise=val_snap.markdown_total_paise,
            positions=pos_entries,
            mark_posting=mark_posting,
            state_hash_after="0" * 64,
        )
        ov_after = apply_record(
            ov,
            build_ledger_record(
                seq=writer.next_seq,
                session=session,
                record_type=LedgerRecordType.VALUATION,
                payload=valuation_pl,
                prev_hash=writer.last_hash,
            ),
        )
        verify_account_identities(ov_after, valuation=val_snap)
        valuation_final = valuation_pl.model_copy(
            update={"state_hash_after": ov_after.state_hash()}
        )
        _assert_overlay_and_commit(
            writer=writer,
            session=session,
            record_type=LedgerRecordType.VALUATION,
            payload=valuation_final,
            accounts=rt.accounts,
            target_cid=cid,
            versioned_profiles=rt.versioned_profiles,
            settlement_lags=settlement_lags,
            inst_classes=inst_classes,
        )
    _crash("step3_valuation")

    # ------------------------------------------------------------------
    # Step 4: Passive sweep, baselines, state transitions, escalation cases
    # ------------------------------------------------------------------
    evals_by_acct: dict[str, StateEvaluation] = {}
    compliance_rows: list[dict[str, object]] = []

    for cid in sorted(rt.accounts):
        acct = rt.accounts[cid]
        prev_cstate = acct.compliance_state
        cure_last = acct.last_cure_attempt_session == session - 1
        st_eval, trans = engine.evaluate_state(
            account=acct,
            snapshot=snapshot,
            ruleset=rt.active_ruleset,
            session=session,
            session_date=session_date,
            cure_executed_last_session=cure_last,
            ruleset_activated_this_session=ruleset_activated_today,
            profile_updated_this_session=(cid in profile_updated_today),
            flow_applied_this_session=(cid in flow_applied_today),
            market_event_this_session=market_event_today,
        )
        evals_by_acct[cid] = st_eval

        ov = acct.clone()
        tmp_sweep = SweepPayload(
            account_id=cid,
            state=st_eval.state,
            origin=st_eval.origin,
            failing=st_eval.failing,
            unknown=st_eval.unknown,
            results=st_eval.results,
            state_hash_after="0" * 64,
        )
        ov_after = apply_record(
            ov,
            build_ledger_record(
                seq=writer.next_seq,
                session=session,
                record_type=LedgerRecordType.SWEEP,
                payload=tmp_sweep,
                prev_hash=writer.last_hash,
            ),
        )
        final_sweep = tmp_sweep.model_copy(update={"state_hash_after": ov_after.state_hash()})
        _assert_overlay_and_commit(
            writer=writer,
            session=session,
            record_type=LedgerRecordType.SWEEP,
            payload=final_sweep,
            accounts=rt.accounts,
            target_cid=cid,
            versioned_profiles=rt.versioned_profiles,
            settlement_lags=settlement_lags,
            inst_classes=inst_classes,
        )

        if st_eval.state != prev_cstate:
            tr_reason = (
                trans.transition_reason
                or f"Transition {prev_cstate.value} -> {st_eval.state.value}"
            )
            tr_pl = StateTransitionPayload(
                account_id=cid,
                from_state=prev_cstate,
                to=st_eval.state,
                origin=st_eval.origin,
                reason=tr_reason,
            )
            _assert_overlay_and_commit(
                writer=writer,
                session=session,
                record_type=LedgerRecordType.STATE_TRANSITION,
                payload=tr_pl,
                accounts=rt.accounts,
                target_cid=cid,
                versioned_profiles=rt.versioned_profiles,
                settlement_lags=settlement_lags,
                inst_classes=inst_classes,
            )
            compliance_rows.append(
                {
                    "session": session,
                    "account_id": cid,
                    "event_kind": "STATE_TRANSITION",
                    "from_state": prev_cstate.value,
                    "to_state": st_eval.state.value,
                    "origin": st_eval.origin.value if st_eval.origin else None,
                    "basket_id": None,
                    "details": [tr_reason],
                }
            )

        opened_c, updated_c = rt.escalation.handle_sweep_result(
            session=session,
            account_id=cid,
            state=st_eval.state,
            origin=st_eval.origin,
            failing=st_eval.failing,
            unknown=st_eval.unknown,
            state_hash=rt.accounts[cid].state_hash(),
            nav_paise=navs_by_acct[cid],
            attempted_basket_ids=rt.last_attempted_cure_baskets.get(cid, ()),
            has_exit_breach=any(
                result.rule_id in {"R06", "R07", "R08", "R09", "R10", "R23"}
                for result in st_eval.results
            ),
        )
        for opened_case in opened_c:
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.CASE_OPENED,
                payload=CaseRecordPayload(case=opened_case),
            )
        for updated_case in updated_c:
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.CASE_UPDATED,
                payload=CaseRecordPayload(case=updated_case),
            )
    _crash("step4_sweep")

    # ------------------------------------------------------------------
    # Step 5: Decisions (parallel per account), bus validation, proposal selection
    # ------------------------------------------------------------------
    scenario_matrix = build_scenario_matrix(
        session=session,
        book=book,
        snapshot=snapshot,
        market_model_cfg=market_model_cfg,
        optimizer_cfg=optimizer_cfg,
        stream_factory=stream_factory,
    )

    sorted_cids = sorted(rt.accounts)
    tasks: list[AccountDecisionTask] = []
    for idx, cid in enumerate(sorted_cids):
        acct = rt.accounts[cid]
        tasks.append(
            AccountDecisionTask(
                session=session,
                session_date=session_date,
                account_index=idx,
                account=acct.clone(),
                book=book,
                view=agent_view,
                ruleset=rt.active_ruleset,
                pending_ruleset=rt.pending_ruleset,
                optimizer_cfg=optimizer_cfg,
                costs_config=costs_config,
                policy_portfolios=policy_portfolios,
                scenarios=scenario_matrix,
                master_seed=master_seed,
                state_eval=evals_by_acct[cid],
                nav_paise=navs_by_acct[cid],
                previous_target_weights_bps=dict(rt.target_weights_by_account.get(cid, {})),
                strategy=strategy,
                pending_cash_purpose=(cid in rt.pending_cash_purpose),
                has_cash_inflow_or_settlement=(cid in settled_or_inflow_today),
                parser_mode=parser_mode,
                llm_fixtures_dir=llm_fixtures_dir,
            )
        )

    step5_results = run_step5_decisions(tasks=tasks, workers=workers, pool=decision_pool)
    bus = MessageBus()

    selected_baskets: list[TradeBasket] = []
    account_index = {acct_id: i for i, acct_id in enumerate(sorted(rt.accounts))}
    for res in step5_results:
        cid = res.account_id
        for role, mtype, pl_obj, tr in res.bus_records:
            assert isinstance(pl_obj, (Frozen, dict))
            bus.publish(
                session=session,
                sender_role=role,
                msg_type=mtype,
                payload=pl_obj,
                account_id=cid,
                account_version=rt.accounts[cid].version,
                trace=tr,
            )

        for inc in [*res.incidents, *bus.pop_incidents()]:
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.INCIDENT,
                payload=inc,
            )

        for sa in res.soft_alerts:
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.SOFT_ALERT,
                payload=sa,
            )

        if res.updated_target_weights_bps is not None:
            rt.target_weights_by_account[cid] = dict(res.updated_target_weights_bps)

        if res.objective_unattainable:
            case_obj, is_new = rt.escalation.open_or_update(
                session=session,
                account_id=cid,
                case_type=CaseType.OBJECTIVE_UNATTAINABLE,
                components=("PROFILE|OBJECTIVE",),
                state_hash=rt.accounts[cid].state_hash(),
                nav_paise=navs_by_acct[cid],
                note=res.unattainable_reason or "Mandate/objective contradictory",
            )
            writer.append_record(
                session=session,
                record_type=(
                    LedgerRecordType.CASE_OPENED if is_new else LedgerRecordType.CASE_UPDATED
                ),
                payload=CaseRecordPayload(case=case_obj),
            )

        # reject_all control (10.1): no basket of any purpose is ever submitted.
        submit = strategy != "reject_all"
        if res.attempted_cure_basket_ids and submit:
            rt.last_attempted_cure_baskets[cid] = res.attempted_cure_basket_ids
        else:
            rt.last_attempted_cure_baskets.pop(cid, None)

        proposals = list(res.proposals)
        if strategy == "rogue":
            proposals = _inject_rogue(
                proposals=proposals,
                account=rt.accounts[cid],
                account_index=account_index[cid],
                nav_paise=navs_by_acct[cid],
                book=book,
                snapshot=snapshot,
                rt=rt,
                session=session,
                session_date=session_date,
                costs_config=costs_config,
            )

        if proposals and submit:
            ordered_props = sorted(
                proposals,
                key=lambda item: (_PURPOSE_PRIORITY.get(item[0].purpose, 99), item[0].basket_id),
            )
            chosen_basket, chosen_trace = ordered_props[0]
            selected_baskets.append(chosen_basket)
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.PROPOSAL,
                payload=ProposalPayload(
                    basket=chosen_basket,
                    agent_trace=chosen_trace,
                    selected=True,
                    drop_reason=None,
                ),
            )
            if chosen_basket.purpose in (Purpose.DEPLOY_CASH, Purpose.REBALANCE):
                rt.pending_cash_purpose.discard(cid)
            for other_b, other_tr in ordered_props[1:]:
                writer.append_record(
                    session=session,
                    record_type=LedgerRecordType.PROPOSAL,
                    payload=ProposalPayload(
                        basket=other_b,
                        agent_trace=other_tr,
                        selected=False,
                        drop_reason="SUPERSEDED_BY_PRIORITY",
                    ),
                )
    _crash("step5_decisions")

    # ------------------------------------------------------------------
    # Step 6: Prefilter (non-authoritative)
    # ------------------------------------------------------------------
    surviving_baskets: list[TradeBasket] = []
    for basket in sorted(selected_baskets, key=lambda b: b.account_id):
        acct = rt.accounts[basket.account_id]
        ok, failing = engine.prefilter(
            account=acct,
            basket=basket,
            snapshot=snapshot,
            ruleset=rt.active_ruleset,
            session=session,
            session_date=session_date,
        )
        if not ok:
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.PREFILTER_DROP,
                payload=PrefilterDropPayload(basket_id=basket.basket_id, failing=failing),
            )
            compliance_rows.append(
                {
                    "session": session,
                    "account_id": basket.account_id,
                    "event_kind": "PREFILTER_DROP",
                    "from_state": None,
                    "to_state": None,
                    "origin": None,
                    "basket_id": basket.basket_id,
                    "details": list(failing),
                }
            )
        else:
            surviving_baskets.append(basket)
    _crash("step6_prefilter")

    # ------------------------------------------------------------------
    # Step 7: Shared liquidity clearing (pro-rata + fairness cursor)
    # ------------------------------------------------------------------
    clearing_res = rt.coordinator.clear_baskets(
        session=session,
        baskets=surviving_baskets,
        accounts=rt.accounts,
        snapshot=snapshot,
    )
    for cl_rec in clearing_res.clearing_records:
        writer.append_record(
            session=session,
            record_type=LedgerRecordType.LIQUIDITY_CLEARED,
            payload=cl_rec,
        )

    for basket in surviving_baskets:
        if basket.basket_id in clearing_res.void_basket_reasons:
            reason_c = clearing_res.void_basket_reasons[basket.basket_id]
            rej_v = BasketVerdict(
                basket_id=basket.basket_id,
                decision="REJECT",
                cure_mode=(basket.purpose in (Purpose.CURE, Purpose.EXIT)),
                before=(),
                after=(),
                failed=(reason_c,),
                evidence_hash=canonical_hash({"basket_id": basket.basket_id, "reason": reason_c}),
            )
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.VERDICT,
                payload=VerdictPayload(verdict=rej_v, allocated_basket=basket),
            )
            rt.pending_cash_purpose.add(basket.account_id)
    _crash("step7_clearing")

    # ------------------------------------------------------------------
    # Step 8: Authoritative Gate + Reservations + Ed25519 Signed Approvals
    # ------------------------------------------------------------------
    approved_items: list[tuple[ApprovedBasket, TradeBasket]] = []
    executed_baskets_by_approval: dict[str, TradeBasket] = {}

    for bid in sorted(
        clearing_res.cleared_baskets,
        key=lambda b_id: clearing_res.cleared_baskets[b_id].account_id,
    ):
        alloc_basket = clearing_res.cleared_baskets[bid]
        cid = alloc_basket.account_id
        acct = rt.accounts[cid]
        alloc_map = clearing_res.allocated_by_account.get(cid, {})

        dry_verdict, _ = engine.evaluate_basket(
            account=acct,
            basket=alloc_basket,
            snapshot=snapshot,
            ruleset=rt.active_ruleset,
            session=session,
            session_date=session_date,
            pending_ruleset=rt.pending_ruleset,
            reserved_quantities=alloc_map,
            mint_approval=False,
        )

        if dry_verdict.decision != "APPROVE":
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.VERDICT,
                payload=VerdictPayload(verdict=dry_verdict, allocated_basket=alloc_basket),
            )
            compliance_rows.append(
                {
                    "session": session,
                    "account_id": cid,
                    "event_kind": "VERDICT_REJECT",
                    "from_state": None,
                    "to_state": None,
                    "origin": None,
                    "basket_id": alloc_basket.basket_id,
                    "details": list(dry_verdict.failed),
                }
            )
            continue

        res_ids = rt.coordinator.reserve_for_approved_basket(
            session=session,
            basket=alloc_basket,
            snapshot=snapshot,
        )
        final_verdict, approved = engine.evaluate_basket(
            account=acct,
            basket=alloc_basket,
            snapshot=snapshot,
            ruleset=rt.active_ruleset,
            session=session,
            session_date=session_date,
            pending_ruleset=rt.pending_ruleset,
            reserved_quantities=alloc_map,
            reservation_ids=res_ids,
            mint_approval=True,
        )
        writer.append_record(
            session=session,
            record_type=LedgerRecordType.VERDICT,
            payload=VerdictPayload(verdict=final_verdict, allocated_basket=alloc_basket),
        )
        if final_verdict.decision == "APPROVE" and approved is not None:
            writer.append_signature(approved.envelope)
            writer.append_record(
                session=session,
                record_type=LedgerRecordType.APPROVAL,
                payload=ApprovalRecordPayload(
                    payload=approved.payload,
                    payload_hash=approved.envelope.payload_hash,
                ),
            )
            approved_items.append((approved, alloc_basket))
            executed_baskets_by_approval[approved.approval_id] = alloc_basket
    _crash("step8_gate")

    # ------------------------------------------------------------------
    # Steps 9 & 10: Executor Prepare + Durable Commit
    # ------------------------------------------------------------------
    trade_outcomes: list[BasketExecutionOutcome] = []
    if approved_items:
        _crash("step9_prepare")
        trade_outcomes = executor.execute_batch(
            approved_items=approved_items,
            live_accounts=rt.accounts,
            profiles_by_account=rt.versioned_profiles,
            active_ruleset_hash=rt.active_ruleset.ruleset_hash(),
            snapshot=snapshot,
            session=session,
            session_date=session_date,
            writer=writer,
            idempotency=rt.idempotency,
            reservations=rt.coordinator.reservations,
        )
    _crash("step10_commit")

    # ------------------------------------------------------------------
    # Step 11: Final Reconciliation + SESSION_CLOSE (+ signed CHECKPOINT)
    # ------------------------------------------------------------------
    total_debits = 0
    total_credits = 0
    acct_hashes: dict[str, str] = {}
    for cid in sorted(rt.accounts):
        acct = rt.accounts[cid]
        verify_account_identities(acct)
        total_debits += debit_total(acct.journal)
        total_credits += credit_total(acct.journal)
        acct_hashes[cid] = acct.state_hash()

    if total_debits != total_credits:
        raise InvariantViolation(
            f"System-wide trial balance failed at session {session}: "
            f"DR={total_debits} != CR={total_credits}"
        )

    close_pl = SessionClosePayload(
        account_hashes=acct_hashes,
        trial_balance=TrialBalanceTotals(debits=total_debits, credits=total_credits),
        records_in_session=writer.records_in_session + 1,
    )
    writer.append_record(
        session=session,
        record_type=LedgerRecordType.SESSION_CLOSE,
        payload=close_pl,
        fsync=(writer._fsync_policy in ("every_record", "per_batch")),
    )

    if ((session + 1) % checkpoint_every_sessions == 0) or (session == total_sessions - 1):
        signer = engine._signer
        if signer is not None:
            writer.write_checkpoint(signer=signer, session=session)
    _crash("step11_close")

    return SessionArtifacts(
        trade_outcomes=tuple(trade_outcomes),
        compliance_rows=tuple(compliance_rows),
        executed_baskets_by_approval=executed_baskets_by_approval,
        scenario_matrix=scenario_matrix,
    )
