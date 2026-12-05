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

    triggers: set[str] = set()
    if session == 0 or (every_n > 0 and (session % every_n) == (account_index % every_n)):
        triggers.add("SCHEDULED_REBALANCE")

    if account.compliance_state == ComplianceState.AT_RISK:
        triggers.add("AT_RISK")

    if r21_breached:
        triggers.add("R21_CVAR_BREACH")

    if at_risk_bps > 0 and max_utilization_bps >= at_risk_bps:
        triggers.add("UTILIZATION_AT_RISK")
    if has_pending_cash_purpose:
        triggers.add("PENDING_CASH_PURPOSE")
    if cash_inflow_or_settlement:
        triggers.add("CASH_SETTLED")

    if target_weights_bps is not None:
        all_keys = set(current_weights_bps) | {k for k in target_weights_bps if k != "CASH"}
        max_drift = max(
            (abs(current_weights_bps.get(k, 0) - target_weights_bps.get(k, 0)) for k in all_keys),
            default=0,
        )
        if max_drift >= drift_bps:
            triggers.add("DRIFT")
    else:
        triggers.add("NO_TARGET")

    held_iss_set = set(held_issuers)
    for ev in events:
        if ev.type == EventType.PROFILE_UPDATED and ev.account_id == account.account_id:
            triggers.add("PROFILE_UPDATED")
        elif ev.type in (EventType.RULESET_ANNOUNCED, EventType.RULESET_EFFECTIVE):
            triggers.add("RULESET_CHANGE")
        elif ev.type in (EventType.RATING_CHANGED, EventType.DEFAULT_DECLARED):
            if ev.instrument_id is not None or held_iss_set:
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
