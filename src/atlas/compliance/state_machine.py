"""Compliance state machine, origin precedence, baseline ratcheting, and transitions (6.6)."""

from collections.abc import Iterable
from dataclasses import dataclass

from atlas.compliance.metrics import AccountMetrics
from atlas.compliance.results import component_id
from atlas.compliance.rules.lifecycle_rules import evaluate_r25_escalation
from atlas.compliance.ruleset import rule_lookup
from atlas.contracts.enums import BreachOrigin, ComplianceState, OnChange, RuleStatus
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.domain.account import AccountState


@dataclass(frozen=True, slots=True)
class SweepTransition:
    """Outputs of evaluating Section 6.6 state machine on hard state sweep results."""

    new_state: ComplianceState
    origin: BreachOrigin | None
    breach_since_session: int | None
    infeasible_streak: int
    ratcheted_baselines: dict[str, int]
    transition_reason: str | None


def compute_max_ratio_utilization_bps(
    results: Iterable[RuleResult],
    metrics: AccountMetrics,
) -> int:
    """Compute highest utilization in bps across upper-bound ratio and duration rules (6.6)."""
    nav = metrics.valuation.nav_paise
    if nav <= 0:
        return 0
    max_util = 0
    ratio_ids = frozenset({"R11", "R12", "R13", "R14", "R15", "R18", "R20"})
    for res in results:
        if (
            res.rule_id not in ratio_ids
            or not res.applicable
            or res.status != RuleStatus.PASS
            or res.measure is None
            or res.limit is None
            or res.limit <= 0
        ):
            continue
        # Section 6.6 exact integer formula: 10000 * 10000 * E // (L * N)
        # Note measure == 10000 * E (for R11..R18) or DURNUM (for R20), limit == L * N
        util = (10_000 * res.measure) // res.limit
        if util > max_util:
            max_util = util
    return max_util


def determine_breach_origin(
    *,
    session: int,
    has_unknown: bool,
    ruleset_activated_this_session: bool = False,
    profile_updated_this_session: bool = False,
    flow_applied_this_session: bool = False,
    market_event_this_session: bool = False,
    triggered_by_txn: bool = False,
) -> BreachOrigin:
    """Determine BreachOrigin by strict precedence (Sections 6.6 and 19.1)."""
    if ruleset_activated_this_session:
        return BreachOrigin.RULE_INDUCED
    if profile_updated_this_session or session == 0:
        return BreachOrigin.PROFILE_INDUCED
    if flow_applied_this_session:
        return BreachOrigin.FLOW_INDUCED
    if market_event_this_session:
        return BreachOrigin.MARKET_INDUCED
    if has_unknown:
        return BreachOrigin.OPERATIONAL
    if triggered_by_txn:
        return BreachOrigin.TRADE_INDUCED
    return BreachOrigin.MARKET_INDUCED


def ratchet_baselines(
    current_baselines: dict[str, int],
    raw_results: Iterable[RuleResult],
    ruleset: RuleSetDef,
) -> dict[str, int]:
    """Ratchet grandfather baselines downward after a sweep: b_c = min(b_c, v_c) (6.7)."""
    if not current_baselines:
        return {}
    updated = dict(current_baselines)
    raw_by_cid = {component_id(r.rule_id, r.key): r for r in raw_results}
    for cid, old_base in list(updated.items()):
        rid = cid.split("|", 1)[0]
        rdef = rule_lookup(ruleset, rid)
        if rdef is None or rdef.on_change != OnChange.GRANDFATHER:
            del updated[cid]
            continue
        res = raw_by_cid.get(cid)
        if res is None or (res.status == RuleStatus.PASS and res.violation == 0):
            new_v = 0
        elif res.status == RuleStatus.BREACH:
            new_v = res.violation
        else:
            # Keep existing baseline when component datum is UNKNOWN
            continue
        new_base = min(old_base, new_v)
        if new_base <= 0:
            del updated[cid]
        else:
            updated[cid] = new_base
    return updated


def compute_sweep_transition(
    *,
    account: AccountState,
    effective_results: tuple[RuleResult, ...],
    raw_results: tuple[RuleResult, ...],
    metrics: AccountMetrics,
    ruleset: RuleSetDef,
    session: int,
    cure_executed_last_session: bool = False,
    ruleset_activated_this_session: bool = False,
    profile_updated_this_session: bool = False,
    flow_applied_this_session: bool = False,
    market_event_this_session: bool = False,
) -> SweepTransition:
    """Compute next compliance state and timers from sweep results (Section 6.6)."""
    failing = [r for r in effective_results if r.status == RuleStatus.BREACH]
    unknowns = [r for r in effective_results if r.status == RuleStatus.UNKNOWN]
    any_bad = bool(failing or unknowns)
    prev_state = account.compliance_state
    ratcheted = ratchet_baselines(account.grandfather_baseline, raw_results, ruleset)

    if not any_bad:
        max_util = compute_max_ratio_utilization_bps(effective_results, metrics)
        target = (
            ComplianceState.AT_RISK
            if max_util >= ruleset.globals.at_risk_bps
            else ComplianceState.COMPLIANT
        )
        reason = None
        if prev_state != target:
            reason = (
                f"Utilization {max_util} bps >= {ruleset.globals.at_risk_bps} bps"
                if target == ComplianceState.AT_RISK
                else "All hard compliance rules PASS"
            )
        return SweepTransition(
            new_state=target,
            origin=None,
            breach_since_session=None,
            infeasible_streak=0,
            ratcheted_baselines=ratcheted,
            transition_reason=reason,
        )

    # At least one hard component is BREACH or UNKNOWN
    if prev_state in (ComplianceState.COMPLIANT, ComplianceState.AT_RISK):
        origin = determine_breach_origin(
            session=session,
            has_unknown=bool(unknowns) and not failing,
            ruleset_activated_this_session=ruleset_activated_this_session,
            profile_updated_this_session=profile_updated_this_session,
            flow_applied_this_session=flow_applied_this_session,
            market_event_this_session=market_event_this_session,
        )
        # Note Section 6.6: UNKNOWN treated as breach with origin OPERATIONAL when entering breach
        if (
            unknowns
            and not failing
            and not (
                ruleset_activated_this_session
                or profile_updated_this_session
                or flow_applied_this_session
                or market_event_this_session
            )
        ):
            origin = BreachOrigin.OPERATIONAL
        breach_since = session
        # Immediate escalation check even at breach detection if cure_window == 0 (unlikely)
        r25 = evaluate_r25_escalation(
            account=account,
            ruleset=ruleset,
            session=session,
            in_breach_states=True,
            failing_rule_ids=[r.rule_id for r in (*failing, *unknowns)],
            origin=origin,
        )
        if r25.status == RuleStatus.BREACH:
            return SweepTransition(
                new_state=ComplianceState.ESCALATED,
                origin=origin,
                breach_since_session=breach_since,
                infeasible_streak=account.infeasible_streak,
                ratcheted_baselines=ratcheted,
                transition_reason="R25 breach duration exceeded deadline",
            )
        return SweepTransition(
            new_state=ComplianceState.BREACH_DETECTED,
            origin=origin,
            breach_since_session=breach_since,
            infeasible_streak=0,
            ratcheted_baselines=ratcheted,
            transition_reason=f"Entered BREACH_DETECTED ({origin.value})",
        )

    # Already in breach / curing / infeasible / escalated
    origin = account.breach_origin or BreachOrigin.MARKET_INDUCED
    breach_since = (
        account.breach_since_session if account.breach_since_session is not None else session
    )

    r25 = evaluate_r25_escalation(
        account=account,
        ruleset=ruleset,
        session=session,
        in_breach_states=True,
        failing_rule_ids=[r.rule_id for r in (*failing, *unknowns)],
        origin=origin,
    )
    if r25.status == RuleStatus.BREACH:
        reason = (
            "Breach duration exceeded deadline (R25)"
            if prev_state != ComplianceState.ESCALATED
            else None
        )
        return SweepTransition(
            new_state=ComplianceState.ESCALATED,
            origin=origin,
            breach_since_session=breach_since,
            infeasible_streak=account.infeasible_streak,
            ratcheted_baselines=ratcheted,
            transition_reason=reason,
        )

    if cure_executed_last_session:
        reason = "Cure basket executed; residual breach remaining"
        return SweepTransition(
            new_state=ComplianceState.CURING,
            origin=origin,
            breach_since_session=breach_since,
            infeasible_streak=0,
            ratcheted_baselines=ratcheted,
            transition_reason=reason if prev_state != ComplianceState.CURING else None,
        )

    if (
        prev_state in (ComplianceState.BREACH_DETECTED, ComplianceState.CURING)
        and account.infeasible_streak >= ruleset.globals.infeasible_after_sessions
    ):
        return SweepTransition(
            new_state=ComplianceState.INFEASIBLE,
            origin=origin,
            breach_since_session=breach_since,
            infeasible_streak=account.infeasible_streak,
            ratcheted_baselines=ratcheted,
            transition_reason=(
                f"No feasible cure for {account.infeasible_streak} consecutive sessions"
            ),
        )

    return SweepTransition(
        new_state=prev_state,
        origin=origin,
        breach_since_session=breach_since,
        infeasible_streak=account.infeasible_streak,
        ratcheted_baselines=ratcheted,
        transition_reason=None,
    )
