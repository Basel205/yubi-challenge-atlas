"""Lifecycle escalation timer rule R25 (Sections 6.5, 6.6, 6.7)."""

from collections.abc import Iterable

from atlas.compliance.results import make_result
from atlas.compliance.ruleset import rule_enabled, rule_lookup
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import BreachOrigin, ComplianceState, OnChange, RuleStatus
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.domain.account import AccountState


def effective_breach_deadline(
    *,
    account: AccountState,
    ruleset: RuleSetDef,
    failing_rule_ids: Iterable[str],
    origin: BreachOrigin | None,
) -> int:
    """Resolve deadline (cure_window_sessions vs exit_deadline_sessions) for breach timer."""
    return breach_deadline_for_profile(
        profile=account.profile,
        ruleset=ruleset,
        failing_rule_ids=failing_rule_ids,
        origin=origin,
    )


def breach_deadline_for_profile(
    *,
    profile: ClientProfile,
    ruleset: RuleSetDef,
    failing_rule_ids: Iterable[str],
    origin: BreachOrigin | None,
) -> int:
    """R25 deadline from a profile (used by the sweep and by the run-summary counters)."""
    use_exit = False
    cure_windows: list[int] = []
    exit_windows: list[int] = []

    for rid in failing_rule_ids:
        rdef = rule_lookup(ruleset, rid)
        if rdef is None:
            continue
        if rdef.on_change == OnChange.EXIT and (
            origin == BreachOrigin.RULE_INDUCED or rid in ("R06", "R07")
        ):
            use_exit = True
        if rdef.cure_window_sessions is not None:
            cure_windows.append(rdef.cure_window_sessions)
        if rdef.exit_deadline_sessions is not None:
            exit_windows.append(rdef.exit_deadline_sessions)

    if use_exit:
        return min(exit_windows) if exit_windows else profile.exit_deadline_sessions
    return min(cure_windows) if cure_windows else profile.cure_window_sessions


def evaluate_r25_escalation(
    *,
    account: AccountState,
    ruleset: RuleSetDef,
    session: int,
    in_breach_states: bool,
    failing_rule_ids: Iterable[str],
    origin: BreachOrigin | None,
) -> RuleResult:
    """R25: Escalate if breach duration strictly exceeds cure or exit deadline (6.5, 6.6)."""
    r25 = rule_enabled(ruleset, "R25")
    ver = r25.version if r25 is not None else ruleset.version
    if r25 is None:
        return make_result(
            rule_id="R25",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="sessions",
            reason_code="R25.PASS",
        )

    if not in_breach_states or account.compliance_state in (
        ComplianceState.COMPLIANT,
        ComplianceState.AT_RISK,
    ):
        return make_result(
            rule_id="R25",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=True,
            measure=0,
            limit=account.profile.cure_window_sessions,
            violation=0,
            unit="sessions",
            reason_code="R25.PASS",
        )

    since = account.breach_since_session if account.breach_since_session is not None else session
    elapsed = max(0, session - since)
    deadline = effective_breach_deadline(
        account=account,
        ruleset=ruleset,
        failing_rule_ids=failing_rule_ids,
        origin=origin,
    )
    if elapsed > deadline:
        return make_result(
            rule_id="R25",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=elapsed,
            limit=deadline,
            violation=elapsed - deadline,
            unit="sessions",
            reason_code="R25.ESCALATED",
        )
    return make_result(
        rule_id="R25",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=elapsed,
        limit=deadline,
        violation=0,
        unit="sessions",
        reason_code="R25.PASS",
    )
