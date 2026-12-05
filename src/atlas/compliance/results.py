"""Compliance RuleResult construction and sorting helpers (Section 5.8, 19.3)."""

from collections.abc import Iterable

from atlas.contracts.enums import BreachOrigin, ComplianceState, RuleStatus
from atlas.contracts.results import RuleResult, RuleUnit, StateEvaluation


def component_id(rule_id: str, key: str) -> str:
    """Format canonical component string rule_id|key."""
    return f"{rule_id}|{key}"


def sorted_rule_results(results: Iterable[RuleResult]) -> tuple[RuleResult, ...]:
    """Return tuple of RuleResult deterministically sorted by (rule_id, key)."""
    return tuple(sorted(results, key=lambda r: (r.rule_id, r.key)))


def make_result(
    *,
    rule_id: str,
    rule_version: int,
    key: str,
    status: RuleStatus,
    applicable: bool,
    measure: int | None,
    limit: int | None,
    violation: int,
    unit: RuleUnit,
    reason_code: str,
) -> RuleResult:
    """Construct validated RuleResult enforcing violation==0 when PASS/UNKNOWN."""
    v = violation if status == RuleStatus.BREACH else 0
    return RuleResult(
        rule_id=rule_id,
        rule_version=rule_version,
        key=key,
        status=status,
        applicable=applicable,
        measure=measure,
        limit=limit,
        violation=v,
        unit=unit,
        reason_code=reason_code,
    )


def build_state_evaluation(
    *,
    account_id: str,
    session: int,
    state: ComplianceState,
    origin: BreachOrigin | None,
    results: Iterable[RuleResult],
    valuation_uncertain: bool,
) -> StateEvaluation:
    """Assemble sorted StateEvaluation from hard state RuleResults."""
    ordered = sorted_rule_results(results)
    failing = tuple(
        component_id(r.rule_id, r.key) for r in ordered if r.status == RuleStatus.BREACH
    )
    unknown = tuple(
        component_id(r.rule_id, r.key) for r in ordered if r.status == RuleStatus.UNKNOWN
    )
    return StateEvaluation(
        account_id=account_id,
        session=session,
        state=state,
        origin=origin,
        results=ordered,
        failing=failing,
        unknown=unknown,
        valuation_uncertain=valuation_uncertain,
    )
