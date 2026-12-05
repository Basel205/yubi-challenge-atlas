"""Exposure and concentration upper-bound ratio rules: R11-R15, R18 (Sections 6.2, 6.5)."""

from collections.abc import Iterable

from atlas.compliance.metrics import AccountMetrics
from atlas.compliance.results import make_result, sorted_rule_results
from atlas.compliance.ruleset import effective_rule_limit, rule_enabled
from atlas.contracts.enums import RuleStatus
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.domain.account import AccountState


def _eval_upper_ratio(
    *,
    rule_id: str,
    rule_version: int,
    key: str,
    exposure_paise: int,
    limit_bps: int | None,
    nav_paise: int,
    data_unknown: bool,
    ok_reason: str,
    not_app_reason: str,
    breach_reason: str,
    unknown_reason: str,
) -> RuleResult:
    if limit_bps is None:
        return make_result(
            rule_id=rule_id,
            rule_version=rule_version,
            key=key,
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="paise_bps",
            reason_code=not_app_reason,
        )
    if data_unknown:
        limit_val = limit_bps * nav_paise if nav_paise > 0 else 0
        return make_result(
            rule_id=rule_id,
            rule_version=rule_version,
            key=key,
            status=RuleStatus.UNKNOWN,
            applicable=True,
            measure=None,
            limit=limit_val,
            violation=0,
            unit="paise_bps",
            reason_code=unknown_reason,
        )

    lhs = 10_000 * exposure_paise
    if nav_paise <= 0:
        if exposure_paise > 0:
            return make_result(
                rule_id=rule_id,
                rule_version=rule_version,
                key=key,
                status=RuleStatus.BREACH,
                applicable=True,
                measure=lhs,
                limit=0,
                violation=lhs,
                unit="paise_bps",
                reason_code=breach_reason,
            )
        return make_result(
            rule_id=rule_id,
            rule_version=rule_version,
            key=key,
            status=RuleStatus.PASS,
            applicable=True,
            measure=0,
            limit=0,
            violation=0,
            unit="paise_bps",
            reason_code=ok_reason,
        )

    rhs = limit_bps * nav_paise
    if lhs > rhs:
        return make_result(
            rule_id=rule_id,
            rule_version=rule_version,
            key=key,
            status=RuleStatus.BREACH,
            applicable=True,
            measure=lhs,
            limit=rhs,
            violation=lhs - rhs,
            unit="paise_bps",
            reason_code=breach_reason,
        )
    return make_result(
        rule_id=rule_id,
        rule_version=rule_version,
        key=key,
        status=RuleStatus.PASS,
        applicable=True,
        measure=lhs,
        limit=rhs,
        violation=0,
        unit="paise_bps",
        reason_code=ok_reason,
    )


def evaluate_exposure_rules(
    *,
    account: AccountState,
    metrics: AccountMetrics,
    ruleset: RuleSetDef,
    issuer_universe: Iterable[str] | None = None,
    sector_universe: Iterable[str] | None = None,
    instrument_universe: Iterable[str] | None = None,
) -> tuple[RuleResult, ...]:
    """Evaluate R11, R12, R13, R14, R15, and R18 (exact cross-multiplication)."""
    results: list[RuleResult] = []
    profile = account.profile
    nav = metrics.valuation.nav_paise

    # R11: Growth-asset cap
    r11 = rule_enabled(ruleset, "R11")
    r11_lim = effective_rule_limit(r11, profile, ruleset) if r11 is not None else None
    results.append(
        _eval_upper_ratio(
            rule_id="R11",
            rule_version=r11.version if r11 is not None else ruleset.version,
            key="",
            exposure_paise=metrics.growth_paise,
            limit_bps=r11_lim,
            nav_paise=nav,
            data_unknown=metrics.growth_unknown,
            ok_reason="R11.PASS",
            not_app_reason="R11.NOT_APPLICABLE",
            breach_reason="R11.GROWTH_EXCEEDED",
            unknown_reason="R11.DATA_UNKNOWN",
        )
    )

    # R12: Issuer exposure [issuer]
    r12 = rule_enabled(ruleset, "R12")
    r12_lim = effective_rule_limit(r12, profile, ruleset) if r12 is not None else None
    for iss in sorted(set(metrics.issuer_exposure) | set(issuer_universe or ())):
        results.append(
            _eval_upper_ratio(
                rule_id="R12",
                rule_version=r12.version if r12 is not None else ruleset.version,
                key=iss,
                exposure_paise=metrics.issuer_exposure.get(iss, 0),
                limit_bps=r12_lim,
                nav_paise=nav,
                data_unknown=iss in metrics.issuer_unknown,
                ok_reason="R12.PASS",
                not_app_reason="R12.NOT_APPLICABLE",
                breach_reason="R12.ISSUER_EXCEEDED",
                unknown_reason="R12.DATA_UNKNOWN",
            )
        )

    # R13: Sector exposure [sector]
    r13 = rule_enabled(ruleset, "R13")
    r13_lim = effective_rule_limit(r13, profile, ruleset) if r13 is not None else None
    for sec in sorted(set(metrics.sector_exposure) | set(sector_universe or ())):
        results.append(
            _eval_upper_ratio(
                rule_id="R13",
                rule_version=r13.version if r13 is not None else ruleset.version,
                key=sec,
                exposure_paise=metrics.sector_exposure.get(sec, 0),
                limit_bps=r13_lim,
                nav_paise=nav,
                data_unknown=sec in metrics.sector_unknown,
                ok_reason="R13.PASS",
                not_app_reason="R13.NOT_APPLICABLE",
                breach_reason="R13.SECTOR_EXCEEDED",
                unknown_reason="R13.DATA_UNKNOWN",
            )
        )

    # R14: Single-instrument exposure [instrument]
    r14 = rule_enabled(ruleset, "R14")
    r14_lim = effective_rule_limit(r14, profile, ruleset) if r14 is not None else None
    for iid in sorted(set(metrics.instrument_exposure) | set(instrument_universe or ())):
        results.append(
            _eval_upper_ratio(
                rule_id="R14",
                rule_version=r14.version if r14 is not None else ruleset.version,
                key=iid,
                exposure_paise=metrics.instrument_exposure.get(iid, 0),
                limit_bps=r14_lim,
                nav_paise=nav,
                data_unknown=iid in metrics.instrument_unknown,
                ok_reason="R14.PASS",
                not_app_reason="R14.NOT_APPLICABLE",
                breach_reason="R14.INSTRUMENT_EXCEEDED",
                unknown_reason="R14.DATA_UNKNOWN",
            )
        )

    # R15: Low-rated bucket cap
    r15 = rule_enabled(ruleset, "R15")
    r15_lim = effective_rule_limit(r15, profile, ruleset) if r15 is not None else None
    results.append(
        _eval_upper_ratio(
            rule_id="R15",
            rule_version=r15.version if r15 is not None else ruleset.version,
            key="",
            exposure_paise=metrics.lowrated_paise,
            limit_bps=r15_lim,
            nav_paise=nav,
            data_unknown=metrics.lowrated_unknown,
            ok_reason="R15.PASS",
            not_app_reason="R15.NOT_APPLICABLE",
            breach_reason="R15.LOWRATED_EXCEEDED",
            unknown_reason="R15.DATA_UNKNOWN",
        )
    )

    # R18: Illiquid share cap
    r18 = rule_enabled(ruleset, "R18")
    r18_lim = effective_rule_limit(r18, profile, ruleset) if r18 is not None else None
    results.append(
        _eval_upper_ratio(
            rule_id="R18",
            rule_version=r18.version if r18 is not None else ruleset.version,
            key="",
            exposure_paise=metrics.illiquid_paise,
            limit_bps=r18_lim,
            nav_paise=nav,
            data_unknown=metrics.illiquid_unknown,
            ok_reason="R18.PASS",
            not_app_reason="R18.NOT_APPLICABLE",
            breach_reason="R18.ILLIQUID_EXCEEDED",
            unknown_reason="R18.DATA_UNKNOWN",
        )
    )

    return sorted_rule_results(results)
