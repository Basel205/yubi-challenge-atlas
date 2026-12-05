"""Liquid buffer (R16) and liquidity coverage (R17) rules (Sections 6.2, 6.5, 19.1)."""

from atlas.compliance.metrics import AccountMetrics
from atlas.compliance.results import make_result, sorted_rule_results
from atlas.compliance.ruleset import effective_rule_limit, rule_enabled
from atlas.contracts.enums import RuleStatus
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.domain.account import AccountState


def evaluate_liquidity_rules(
    *,
    account: AccountState,
    metrics: AccountMetrics,
    ruleset: RuleSetDef,
    session: int,
) -> tuple[RuleResult, ...]:
    """Evaluate R16 (liquid buffer lower bound) and R17 (scheduled withdrawal coverage)."""
    results: list[RuleResult] = []
    profile = account.profile
    # GAP-003: lower-bound rules use NAV_upper = NAV + markdown_total
    nav_upper = metrics.valuation.nav_upper_paise
    liquid = metrics.liquid_paise

    # R16: 10_000 * liquid >= min_liquid_bps * NAV_upper
    r16 = rule_enabled(ruleset, "R16")
    r16_lim = effective_rule_limit(r16, profile, ruleset) if r16 is not None else None
    if r16 is None or r16_lim is None:
        results.append(
            make_result(
                rule_id="R16",
                rule_version=r16.version if r16 is not None else ruleset.version,
                key="",
                status=RuleStatus.PASS,
                applicable=False,
                measure=None,
                limit=None,
                violation=0,
                unit="paise_bps",
                reason_code="R16.NOT_APPLICABLE",
            )
        )
    elif metrics.liquid_unknown:
        results.append(
            make_result(
                rule_id="R16",
                rule_version=r16.version,
                key="",
                status=RuleStatus.UNKNOWN,
                applicable=True,
                measure=None,
                limit=r16_lim * nav_upper if nav_upper > 0 else 0,
                violation=0,
                unit="paise_bps",
                reason_code="R16.DATA_UNKNOWN",
            )
        )
    elif nav_upper <= 0:
        results.append(
            make_result(
                rule_id="R16",
                rule_version=r16.version,
                key="",
                status=RuleStatus.PASS,
                applicable=True,
                measure=10_000 * liquid,
                limit=0,
                violation=0,
                unit="paise_bps",
                reason_code="R16.PASS",
            )
        )
    else:
        lhs = 10_000 * liquid
        rhs = r16_lim * nav_upper
        if lhs < rhs:
            results.append(
                make_result(
                    rule_id="R16",
                    rule_version=r16.version,
                    key="",
                    status=RuleStatus.BREACH,
                    applicable=True,
                    measure=lhs,
                    limit=rhs,
                    violation=rhs - lhs,
                    unit="paise_bps",
                    reason_code="R16.LIQUID_BUFFER_BELOW_MIN",
                )
            )
        else:
            results.append(
                make_result(
                    rule_id="R16",
                    rule_version=r16.version,
                    key="",
                    status=RuleStatus.PASS,
                    applicable=True,
                    measure=lhs,
                    limit=rhs,
                    violation=0,
                    unit="paise_bps",
                    reason_code="R16.PASS",
                )
            )

    # R17: OBL <= liquid for available upcoming withdrawals within coverage window
    r17 = rule_enabled(ruleset, "R17")
    if r17 is None:
        results.append(
            make_result(
                rule_id="R17",
                rule_version=ruleset.version,
                key="",
                status=RuleStatus.PASS,
                applicable=False,
                measure=None,
                limit=None,
                violation=0,
                unit="paise",
                reason_code="R17.PASS",
            )
        )
    else:
        cov = profile.liquidity_coverage_sessions
        obl = sum(
            w.amount_paise
            for w in profile.scheduled_withdrawals
            if w.available_session <= session < w.session <= session + cov
        )
        if obl > liquid:
            results.append(
                make_result(
                    rule_id="R17",
                    rule_version=r17.version,
                    key="",
                    status=RuleStatus.BREACH,
                    applicable=True,
                    measure=obl,
                    limit=liquid,
                    violation=obl - liquid,
                    unit="paise",
                    reason_code="R17.LIQUIDITY_COVERAGE_SHORTFALL",
                )
            )
        else:
            results.append(
                make_result(
                    rule_id="R17",
                    rule_version=r17.version,
                    key="",
                    status=RuleStatus.PASS,
                    applicable=True,
                    measure=obl,
                    limit=liquid,
                    violation=0,
                    unit="paise",
                    reason_code="R17.PASS",
                )
            )

    return sorted_rule_results(results)
