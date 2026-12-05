"""Cure criterion (Section 6.4) and R24 cure-only evaluation (Sections 6.4, 6.5, 19.1)."""

from collections.abc import Iterable

from atlas.compliance.results import component_id, make_result
from atlas.compliance.ruleset import rule_enabled
from atlas.contracts.enums import ComplianceState, Purpose, RuleStatus, Side
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket
from atlas.domain.account import AccountState

_BREACH_STATES: frozenset[ComplianceState] = frozenset(
    {
        ComplianceState.BREACH_DETECTED,
        ComplianceState.CURING,
        ComplianceState.INFEASIBLE,
        ComplianceState.ESCALATED,
    }
)


def is_cure_mode(account: AccountState, basket: TradeBasket | None = None) -> bool:
    """Return True if account is in breach/cure/infeasible/escalated OR basket is CURE/EXIT."""
    if account.compliance_state in _BREACH_STATES:
        return True
    return basket is not None and basket.purpose in (Purpose.CURE, Purpose.EXIT)


def evaluate_r24_cure_criterion(
    *,
    account: AccountState,
    basket: TradeBasket,
    before_results: Iterable[RuleResult],
    after_results: Iterable[RuleResult],
    ruleset: RuleSetDef,
) -> RuleResult:
    """Evaluate R24 and the non-netting cure criterion (Sections 6.4 & 19.1 GAP-003)."""
    r24 = rule_enabled(ruleset, "R24")
    ver = r24.version if r24 is not None else ruleset.version
    if r24 is None:
        return make_result(
            rule_id="R24",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="count",
            reason_code="R24.PASS",
        )

    before_map = {component_id(r.rule_id, r.key): r for r in before_results}
    after_map = {component_id(r.rule_id, r.key): r for r in after_results}
    all_keys = sorted(set(before_map) | set(after_map))

    if not is_cure_mode(account, basket):
        # Normal mode requires every hard state component on S' to PASS (no BREACH, no UNKNOWN)
        bad = [r for r in after_map.values() if r.status in (RuleStatus.BREACH, RuleStatus.UNKNOWN)]
        if bad:
            return make_result(
                rule_id="R24",
                rule_version=ver,
                key="",
                status=RuleStatus.BREACH,
                applicable=True,
                measure=len(bad),
                limit=0,
                violation=len(bad),
                unit="count",
                reason_code="R24.WORSENED",
            )
        return make_result(
            rule_id="R24",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=True,
            measure=0,
            limit=0,
            violation=0,
            unit="count",
            reason_code="R24.PASS",
        )

    # Cure mode: if state is in breach and basket purpose isn't CURE/EXIT while buying -> reject
    has_buy = any(leg.side == Side.BUY for leg in basket.legs)
    if (
        account.compliance_state in _BREACH_STATES
        and basket.purpose not in (Purpose.CURE, Purpose.EXIT)
        and has_buy
    ):
        return make_result(
            rule_id="R24",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=1,
            limit=0,
            violation=1,
            unit="count",
            reason_code="R24.PURPOSE_REQUIRED",
        )

    before_has_unknown = any(r.status == RuleStatus.UNKNOWN for r in before_map.values())
    if before_has_unknown and has_buy:
        return make_result(
            rule_id="R24",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=1,
            limit=0,
            violation=1,
            unit="count",
            reason_code="R24.BUY_NOT_ALLOWED_WITH_UNKNOWN",
        )

    # Check (4): no component is UNKNOWN in S' that was not UNKNOWN in S
    for cid in all_keys:
        rb = before_map.get(cid)
        ra = after_map.get(cid)
        b_unk = rb is not None and rb.status == RuleStatus.UNKNOWN
        a_unk = ra is not None and ra.status == RuleStatus.UNKNOWN
        if a_unk and not b_unk:
            return make_result(
                rule_id="R24",
                rule_version=ver,
                key="",
                status=RuleStatus.BREACH,
                applicable=True,
                measure=1,
                limit=0,
                violation=1,
                unit="count",
                reason_code="R24.NEW_UNKNOWN",
            )

    # Check (2): no component worsens anywhere: v_c(S') <= v_c(S)
    worsened = 0
    for cid in all_keys:
        rb = before_map.get(cid)
        ra = after_map.get(cid)
        vb = rb.violation if (rb is not None and rb.status == RuleStatus.BREACH) else 0
        va = ra.violation if (ra is not None and ra.status == RuleStatus.BREACH) else 0
        if va > vb:
            worsened += 1
    if worsened > 0:
        return make_result(
            rule_id="R24",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=worsened,
            limit=0,
            violation=worsened,
            unit="count",
            reason_code="R24.WORSENED",
        )

    # Check (3): strict improvement on >=1 violated component OR UNKNOWN resolved to PASS
    improved = False
    for cid in all_keys:
        rb = before_map.get(cid)
        ra = after_map.get(cid)
        vb = rb.violation if (rb is not None and rb.status == RuleStatus.BREACH) else 0
        va = ra.violation if (ra is not None and ra.status == RuleStatus.BREACH) else 0
        if vb > 0 and va < vb:
            improved = True
            break
        if (
            rb is not None
            and rb.status == RuleStatus.UNKNOWN
            and (ra is None or ra.status == RuleStatus.PASS)
        ):
            improved = True
            break

    if not improved:
        return make_result(
            rule_id="R24",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=1,
            limit=0,
            violation=1,
            unit="count",
            reason_code="R24.NO_IMPROVEMENT",
        )

    return make_result(
        rule_id="R24",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=0,
        limit=0,
        violation=0,
        unit="count",
        reason_code="R24.PASS",
    )
