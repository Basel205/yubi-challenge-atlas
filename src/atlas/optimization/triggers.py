"""Optimization and rebalancing trigger detectors (Section 8.7)."""

from collections.abc import Iterable, Mapping

from atlas.contracts.enums import ComplianceState
from atlas.contracts.events import Event, EventType
from atlas.domain.account import AccountState


def evaluate_optimization_triggers(
    *,
    session: int,
    account_index: int,
    account: AccountState,
    held_issuers: Iterable[str],
    events: Iterable[Event],
    current_weights_bps: Mapping[str, int],
    target_weights_bps: Mapping[str, int] | None,
    nav_paise: int,
    r21_breached: bool = False,
    max_utilization_bps: int = 0,
    at_risk_bps: int = 0,
    has_pending_cash_purpose: bool = False,
    cash_inflow_or_settlement: bool = False,
    optimizer_cfg: Mapping[str, object] | None = None,
    issuer_of: Mapping[str, str] | None = None,
) -> list[str]:
    """Return sorted list of active Section 8.7 trigger codes for account on session."""
    if account.compliance_state in (
        ComplianceState.BREACH_DETECTED,
        ComplianceState.CURING,
        ComplianceState.INFEASIBLE,
        ComplianceState.ESCALATED,
    ):
        return []

    every_n = (
        int(str(optimizer_cfg.get("rebalance_every_sessions", 21)))
        if optimizer_cfg is not None
        else 21
    )
    drift_bps = (
        int(str(optimizer_cfg.get("drift_trigger_bps", 200))) if optimizer_cfg is not None else 200
    )
    inflow_bps = (
        int(str(optimizer_cfg.get("inflow_trigger_bps_of_nav", 500)))
        if optimizer_cfg is not None
        else 500
    )

    level_every = (
        int(str(optimizer_cfg.get("level_trigger_every_sessions", 5)))
        if optimizer_cfg is not None
        else 5
    )

    triggers: set[str] = set()
    if session == 0 or (every_n > 0 and (session % every_n) == (account_index % every_n)):
        triggers.add("SCHEDULED_REBALANCE")

    if r21_breached:
        triggers.add("R21_CVAR_BREACH")

    if has_pending_cash_purpose:
        triggers.add("PENDING_CASH_PURPOSE")
    if cash_inflow_or_settlement:
        triggers.add("CASH_SETTLED")

    # Level conditions (drift, AT_RISK, utilization) persist across sessions. Re-solving
    # every session while they hold returns the same target and breaks the 3,000-solve
    # budget (8.11), so they are re-checked every `level_trigger_every_sessions`, staggered
    # by account index (spec 20.2, item T). The optimizer caps sit at 99% of each limit
    # (safety margin), so a portfolio on target is routinely >= at_risk_bps (90%);
    # utilization only triggers when the holdings have drifted from the target.
    level_check = level_every <= 1 or (session % level_every) == (account_index % level_every)
    drifted = False
    if target_weights_bps is not None:
        all_keys = set(current_weights_bps) | {k for k in target_weights_bps if k != "CASH"}
        max_drift = max(
            (abs(current_weights_bps.get(k, 0) - target_weights_bps.get(k, 0)) for k in all_keys),
            default=0,
        )
        drifted = max_drift >= drift_bps
    else:
        triggers.add("NO_TARGET")

    if level_check and (drifted or target_weights_bps is None):
        if drifted:
            triggers.add("DRIFT")
        if account.compliance_state == ComplianceState.AT_RISK:
            triggers.add("AT_RISK")
        if at_risk_bps > 0 and max_utilization_bps >= at_risk_bps:
            triggers.add("UTILIZATION_AT_RISK")

    held_iss_set = set(held_issuers)
    # The view carries every event seen so far. An event is new information in the session
    # it is both applied (event_session) and visible (available_session); a pre-announced
    # event therefore triggers when it takes effect, a delayed one when it becomes visible.
    # Older events already triggered then.
    for ev in events:
        if max(ev.event_session, ev.available_session) != session:
            continue
        if ev.type == EventType.PROFILE_UPDATED and ev.account_id == account.account_id:
            triggers.add("PROFILE_UPDATED")
        elif ev.type in (EventType.RULESET_ANNOUNCED, EventType.RULESET_EFFECTIVE):
            triggers.add("RULESET_CHANGE")
        elif ev.type in (EventType.RATING_CHANGED, EventType.DEFAULT_DECLARED):
            # 8.7: only a rating change or default on a *held* issuer triggers re-optimization.
            # Without an issuer map, fall back conservatively to "any held issuer".
            if ev.instrument_id is not None and issuer_of is not None:
                if issuer_of.get(ev.instrument_id) in held_iss_set:
                    triggers.add("CREDIT_EVENT")
            elif held_iss_set:
                triggers.add("CREDIT_EVENT")
        elif ev.type == EventType.CLIENT_DEPOSIT and ev.account_id == account.account_id:
            amt = int(str(ev.payload.get("amount_paise", 0)))
            if nav_paise > 0 and amt * 10_000 >= inflow_bps * nav_paise:
                triggers.add("INFLOW")
        elif ev.type == EventType.RECOVERY_PAID and ev.instrument_id is not None:
            triggers.add("CASH_SETTLED")

    # Cash build-up check for DEPLOY_CASH trigger
    cash_bps = (account.cash_paise * 10_000) // nav_paise if nav_paise > 0 else 10_000
    if target_weights_bps is None and cash_bps >= 5000 and session > 0:
        triggers.add("CASH_DEPLOY")

    return sorted(triggers)
