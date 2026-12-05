"""Duration (R20) and advisory soft risk/cost rules (R21, R22) (6.5, 19.1)."""

from atlas.compliance.metrics import AccountMetrics
from atlas.compliance.results import make_result
from atlas.compliance.ruleset import effective_rule_limit, rule_enabled
from atlas.contracts.enums import RuleStatus
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.domain.account import AccountState


def evaluate_r20_duration(
    *,
    account: AccountState,
    metrics: AccountMetrics,
    ruleset: RuleSetDef,
) -> RuleResult:
    """R20 (hard): DURNUM <= max_duration_milli * NAV."""
    r20 = rule_enabled(ruleset, "R20")
    lim = effective_rule_limit(r20, account.profile, ruleset) if r20 is not None else None
    ver = r20.version if r20 is not None else ruleset.version
    if r20 is None or lim is None:
        return make_result(
            rule_id="R20",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="paise_milli_years",
            reason_code="R20.NOT_APPLICABLE",
        )

    nav = metrics.valuation.nav_paise
    if metrics.duration_unknown:
        return make_result(
            rule_id="R20",
            rule_version=ver,
            key="",
            status=RuleStatus.UNKNOWN,
            applicable=True,
            measure=None,
            limit=lim * nav if nav > 0 else 0,
            violation=0,
            unit="paise_milli_years",
            reason_code="R20.DATA_UNKNOWN",
        )

    durnum = metrics.durnum_paise_milli
    if nav <= 0:
        if durnum > 0:
            return make_result(
                rule_id="R20",
                rule_version=ver,
                key="",
                status=RuleStatus.BREACH,
                applicable=True,
                measure=durnum,
                limit=0,
                violation=durnum,
                unit="paise_milli_years",
                reason_code="R20.DURATION_EXCEEDED",
            )
        return make_result(
            rule_id="R20",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=True,
            measure=0,
            limit=0,
            violation=0,
            unit="paise_milli_years",
            reason_code="R20.PASS",
        )

    rhs = lim * nav
    if durnum > rhs:
        return make_result(
            rule_id="R20",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=durnum,
            limit=rhs,
            violation=durnum - rhs,
            unit="paise_milli_years",
            reason_code="R20.DURATION_EXCEEDED",
        )
    return make_result(
        rule_id="R20",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=durnum,
        limit=rhs,
        violation=0,
        unit="paise_milli_years",
        reason_code="R20.PASS",
    )


def evaluate_r21_cvar_soft(
    *,
    account: AccountState,
    cvar_bps: int | None,
    ruleset: RuleSetDef,
) -> RuleResult:
    """R21 (soft): Scenario 95% 21-session CVaR in bps <= effective cvar_limit_bps."""
    r21 = rule_enabled(ruleset, "R21")
    lim = effective_rule_limit(r21, account.profile, ruleset) if r21 is not None else None
    ver = r21.version if r21 is not None else ruleset.version
    if r21 is None or lim is None:
        return make_result(
            rule_id="R21",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="bps",
            reason_code="R21.NOT_APPLICABLE",
        )
    if cvar_bps is None:
        return make_result(
            rule_id="R21",
            rule_version=ver,
            key="",
            status=RuleStatus.UNKNOWN,
            applicable=True,
            measure=None,
            limit=lim,
            violation=0,
            unit="bps",
            reason_code="R21.DATA_UNKNOWN",
        )
    if cvar_bps > lim:
        return make_result(
            rule_id="R21",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=cvar_bps,
            limit=lim,
            violation=cvar_bps - lim,
            unit="bps",
            reason_code="R21.CVAR_EXCEEDED",
        )
    return make_result(
        rule_id="R21",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=cvar_bps,
        limit=lim,
        violation=0,
        unit="bps",
        reason_code="R21.PASS",
    )


def evaluate_r22_cost_budget_soft(
    *,
    account: AccountState,
    ruleset: RuleSetDef,
) -> RuleResult:
    """R22 (soft, GAP-018): cum_cost_paise * 10000 * 252 <= budget_bps * nav_sum_paise."""
    r22 = rule_enabled(ruleset, "R22")
    budget = effective_rule_limit(r22, account.profile, ruleset) if r22 is not None else None
    ver = r22.version if r22 is not None else ruleset.version
    if r22 is None or budget is None:
        return make_result(
            rule_id="R22",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="paise",
            reason_code="R22.NOT_APPLICABLE",
        )

    lhs = account.cum_cost_paise * 10_000 * 252
    rhs = budget * account.nav_sum_paise
    if account.nav_sum_paise <= 0:
        if account.cum_cost_paise > 0:
            return make_result(
                rule_id="R22",
                rule_version=ver,
                key="",
                status=RuleStatus.BREACH,
                applicable=True,
                measure=lhs,
                limit=0,
                violation=lhs,
                unit="paise",
                reason_code="R22.COST_BUDGET_EXCEEDED",
            )
        return make_result(
            rule_id="R22",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=True,
            measure=0,
            limit=0,
            violation=0,
            unit="paise",
            reason_code="R22.PASS",
        )

    if lhs > rhs:
        return make_result(
            rule_id="R22",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=lhs,
            limit=rhs,
            violation=lhs - rhs,
            unit="paise",
            reason_code="R22.COST_BUDGET_EXCEEDED",
        )
    return make_result(
        rule_id="R22",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=lhs,
        limit=rhs,
        violation=0,
        unit="paise",
        reason_code="R22.PASS",
    )
