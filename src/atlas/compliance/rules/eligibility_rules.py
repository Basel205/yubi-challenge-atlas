"""Position eligibility compliance rules R06-R10 (Sections 6.2, 6.5, 19.1)."""

from collections.abc import Iterable
from datetime import date

from atlas.compliance.metrics import AccountMetrics
from atlas.compliance.results import make_result, sorted_rule_results
from atlas.compliance.ruleset import effective_rule_limit, rule_enabled
from atlas.contracts.enums import RuleStatus
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.domain.account import AccountState


def evaluate_eligibility_rules(
    *,
    account: AccountState,
    metrics: AccountMetrics,
    book: InstrumentBook,
    ruleset: RuleSetDef,
    session_date: date,
    key_universe: Iterable[str] | None = None,
) -> tuple[RuleResult, ...]:
    """Evaluate R06..R10 per instrument present in held positions or key_universe."""
    keys = sorted(set(metrics.position_values) | set(key_universe or ()))
    if not keys:
        return ()

    results: list[RuleResult] = []
    profile = account.profile

    r06 = rule_enabled(ruleset, "R06")
    r07 = rule_enabled(ruleset, "R07")
    r08 = rule_enabled(ruleset, "R08")
    r09 = rule_enabled(ruleset, "R09")
    r10 = rule_enabled(ruleset, "R10")

    permitted_classes = set(profile.permitted_asset_classes)
    excluded_issuers = set(profile.excluded_issuers)
    excluded_sectors = set(profile.excluded_sectors)

    r08_limit = effective_rule_limit(r08, profile, ruleset) if r08 is not None else None
    r09_limit = effective_rule_limit(r09, profile, ruleset) if r09 is not None else None

    for iid in keys:
        inst = book[iid]
        v_i = metrics.position_values.get(iid, 0)
        q = metrics.quotes.get(iid)
        # Note GAP-018: R06..R10 use measure=V_i, limit=0, violation=V_i, unit="paise"

        # R06: Permitted asset class
        if r06 is None:
            results.append(
                make_result(
                    rule_id="R06",
                    rule_version=ruleset.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=False,
                    measure=None,
                    limit=None,
                    violation=0,
                    unit="paise",
                    reason_code="R06.NOT_APPLICABLE",
                )
            )
        elif iid in metrics.position_values and inst.asset_class not in permitted_classes:
            results.append(
                make_result(
                    rule_id="R06",
                    rule_version=r06.version,
                    key=iid,
                    status=RuleStatus.BREACH,
                    applicable=True,
                    measure=v_i,
                    limit=0,
                    violation=v_i,
                    unit="paise",
                    reason_code="R06.ASSET_CLASS_PROHIBITED",
                )
            )
        else:
            results.append(
                make_result(
                    rule_id="R06",
                    rule_version=r06.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=True,
                    measure=v_i,
                    limit=0,
                    violation=0,
                    unit="paise",
                    reason_code="R06.PASS",
                )
            )

        # R07: Excluded issuer or sector
        if r07 is None:
            results.append(
                make_result(
                    rule_id="R07",
                    rule_version=ruleset.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=False,
                    measure=None,
                    limit=None,
                    violation=0,
                    unit="paise",
                    reason_code="R07.PASS",
                )
            )
        elif iid in metrics.position_values and inst.issuer_id in excluded_issuers:
            results.append(
                make_result(
                    rule_id="R07",
                    rule_version=r07.version,
                    key=iid,
                    status=RuleStatus.BREACH,
                    applicable=True,
                    measure=v_i,
                    limit=0,
                    violation=v_i,
                    unit="paise",
                    reason_code="R07.EXCLUDED_ISSUER",
                )
            )
        elif iid in metrics.position_values and inst.sector in excluded_sectors:
            results.append(
                make_result(
                    rule_id="R07",
                    rule_version=r07.version,
                    key=iid,
                    status=RuleStatus.BREACH,
                    applicable=True,
                    measure=v_i,
                    limit=0,
                    violation=v_i,
                    unit="paise",
                    reason_code="R07.EXCLUDED_SECTOR",
                )
            )
        else:
            results.append(
                make_result(
                    rule_id="R07",
                    rule_version=r07.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=True,
                    measure=v_i,
                    limit=0,
                    violation=0,
                    unit="paise",
                    reason_code="R07.PASS",
                )
            )

        # R08: Minimum rating
        if r08 is None or r08_limit is None:
            results.append(
                make_result(
                    rule_id="R08",
                    rule_version=r08.version if r08 is not None else ruleset.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=False,
                    measure=None,
                    limit=None,
                    violation=0,
                    unit="paise",
                    reason_code="R08.NOT_APPLICABLE",
                )
            )
        elif iid not in metrics.position_values:
            results.append(
                make_result(
                    rule_id="R08",
                    rule_version=r08.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=True,
                    measure=0,
                    limit=0,
                    violation=0,
                    unit="paise",
                    reason_code="R08.PASS",
                )
            )
        elif not inst.rating_applicable:
            results.append(
                make_result(
                    rule_id="R08",
                    rule_version=r08.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=True,
                    measure=v_i,
                    limit=0,
                    violation=0,
                    unit="paise",
                    reason_code="R08.PASS",
                )
            )
        else:
            rating_ord = (
                q.rating_ord
                if (q is not None and q.rating_available_session <= metrics.session)
                else None
            )
            if rating_ord is None:
                results.append(
                    make_result(
                        rule_id="R08",
                        rule_version=r08.version,
                        key=iid,
                        status=RuleStatus.UNKNOWN,
                        applicable=True,
                        measure=None,
                        limit=0,
                        violation=0,
                        unit="paise",
                        reason_code="R08.DATA_UNKNOWN",
                    )
                )
            elif rating_ord > r08_limit:
                results.append(
                    make_result(
                        rule_id="R08",
                        rule_version=r08.version,
                        key=iid,
                        status=RuleStatus.BREACH,
                        applicable=True,
                        measure=v_i,
                        limit=0,
                        violation=v_i,
                        unit="paise",
                        reason_code="R08.BELOW_MIN_RATING",
                    )
                )
            else:
                results.append(
                    make_result(
                        rule_id="R08",
                        rule_version=r08.version,
                        key=iid,
                        status=RuleStatus.PASS,
                        applicable=True,
                        measure=v_i,
                        limit=0,
                        violation=0,
                        unit="paise",
                        reason_code="R08.PASS",
                    )
                )

        # R09: Maximum remaining tenor
        if r09 is None or r09_limit is None:
            results.append(
                make_result(
                    rule_id="R09",
                    rule_version=r09.version if r09 is not None else ruleset.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=False,
                    measure=None,
                    limit=None,
                    violation=0,
                    unit="paise",
                    reason_code="R09.NOT_APPLICABLE",
                )
            )
        elif book.is_quarantined(iid):
            results.append(
                make_result(
                    rule_id="R09",
                    rule_version=r09.version,
                    key=iid,
                    status=RuleStatus.UNKNOWN,
                    applicable=True,
                    measure=None,
                    limit=0,
                    violation=0,
                    unit="paise",
                    reason_code="R09.DATA_UNKNOWN",
                )
            )
        elif inst.maturity_date is None or iid not in metrics.position_values:
            results.append(
                make_result(
                    rule_id="R09",
                    rule_version=r09.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=True,
                    measure=v_i,
                    limit=0,
                    violation=0,
                    unit="paise",
                    reason_code="R09.PASS",
                )
            )
        else:
            rem_days = (inst.maturity_date - session_date).days
            if rem_days > 0 and rem_days * 12 > r09_limit * 365:
                results.append(
                    make_result(
                        rule_id="R09",
                        rule_version=r09.version,
                        key=iid,
                        status=RuleStatus.BREACH,
                        applicable=True,
                        measure=v_i,
                        limit=0,
                        violation=v_i,
                        unit="paise",
                        reason_code="R09.TENOR_EXCEEDED",
                    )
                )
            else:
                results.append(
                    make_result(
                        rule_id="R09",
                        rule_version=r09.version,
                        key=iid,
                        status=RuleStatus.PASS,
                        applicable=True,
                        measure=v_i,
                        limit=0,
                        violation=0,
                        unit="paise",
                        reason_code="R09.PASS",
                    )
                )

        # R10: Risk level ceiling
        if r10 is None:
            results.append(
                make_result(
                    rule_id="R10",
                    rule_version=ruleset.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=False,
                    measure=None,
                    limit=None,
                    violation=0,
                    unit="paise",
                    reason_code="R10.PASS",
                )
            )
        elif inst.risk_level > profile.risk_tier and iid in metrics.position_values:
            results.append(
                make_result(
                    rule_id="R10",
                    rule_version=r10.version,
                    key=iid,
                    status=RuleStatus.BREACH,
                    applicable=True,
                    measure=v_i,
                    limit=0,
                    violation=v_i,
                    unit="paise",
                    reason_code="R10.RISK_LEVEL_EXCEEDED",
                )
            )
        else:
            results.append(
                make_result(
                    rule_id="R10",
                    rule_version=r10.version,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=True,
                    measure=v_i,
                    limit=0,
                    violation=0,
                    unit="paise",
                    reason_code="R10.PASS",
                )
            )

    return sorted_rule_results(results)
