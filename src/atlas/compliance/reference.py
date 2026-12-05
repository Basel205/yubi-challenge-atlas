"""Independent clean-room compliance reference implementation (Sections 5, 6, 8.5, 19).

Derived strictly from docs/ATLAS_IMPLEMENTATION_SPEC.md, ADR-0009, policies/, configs/,
contracts/, core/, domain/, data_quality/, and pricing/fd.py without reading any
production compliance module.
"""

from collections.abc import Iterable, Mapping
from datetime import date
from decimal import Decimal
from typing import Literal

from atlas.contracts.enums import (
    AssetClass,
    BreachOrigin,
    ComplianceState,
    InstrumentStatus,
    OnChange,
    PriceState,
    Purpose,
    RuleStatus,
    Side,
)
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.contracts.results import BasketVerdict, RuleResult, StateEvaluation
from atlas.contracts.rules import RuleDef, RuleSetDef
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import ATLAS_CONTEXT, q6
from atlas.core.hashing import canonical_hash
from atlas.core.ids import receivable_id
from atlas.core.money import BPS_DENOM, half_even_div, half_even_mul_div, position_value
from atlas.data_quality.freshness import classify_quote_freshness
from atlas.data_quality.valuation_policy import apply_valuation_policy
from atlas.domain.account import AccountState, Position, Receivable
from atlas.domain.market import InstrumentQuote, MarketSnapshot
from atlas.domain.valuation import DEFAULT_STALE_AFTER_SESSIONS, ValuationSnapshot
from atlas.pricing.fd import fd_premature_penalty

_DEFAULT_FEE_BPS: dict[AssetClass, int] = {
    AssetClass.GSEC: 3,
    AssetClass.TBILL: 2,
    AssetClass.CORP_BOND: 15,
    AssetClass.NCD: 20,
    AssetClass.FD: 0,
    AssetClass.DEBT_FUND: 10,
    AssetClass.LIQUID_FUND: 0,
    AssetClass.EQUITY: 12,
    AssetClass.GOLD: 12,
}

_DEFAULT_SETTLEMENT_LAG_SESSIONS: dict[AssetClass, int] = {
    AssetClass.GSEC: 1,
    AssetClass.TBILL: 1,
    AssetClass.CORP_BOND: 2,
    AssetClass.NCD: 2,
    AssetClass.FD: 1,
    AssetClass.DEBT_FUND: 2,
    AssetClass.LIQUID_FUND: 1,
    AssetClass.EQUITY: 1,
    AssetClass.GOLD: 1,
}

_BREACH_STATES: frozenset[ComplianceState] = frozenset(
    {
        ComplianceState.BREACH_DETECTED,
        ComplianceState.CURING,
        ComplianceState.INFEASIBLE,
        ComplianceState.ESCALATED,
    }
)

_CURE_PURPOSES: frozenset[Purpose] = frozenset({Purpose.CURE, Purpose.EXIT})

_MATURITY_REQUIRED_CLASSES: frozenset[AssetClass] = frozenset(
    {
        AssetClass.GSEC,
        AssetClass.TBILL,
        AssetClass.CORP_BOND,
        AssetClass.NCD,
    }
)

# Upper-bound ratio rules whose utilization = 10000 * measure // limit triggers AT_RISK (6.6).
_AT_RISK_UPPER_RULES: frozenset[str] = frozenset({"R11", "R12", "R13", "R14", "R15", "R18", "R20"})


def _min_opt(a: int | None, b: int | None) -> int | None:
    if a is None:
        return b
    if b is None:
        return a
    return min(a, b)


def _max_opt(a: int | None, b: int | None) -> int | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def _to_int(value: object) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return int(str(value))


def _extract_fee_bps(costs_config: Mapping[str, object] | None) -> dict[str, int]:
    fees = {str(k): v for k, v in _DEFAULT_FEE_BPS.items()}
    if costs_config is not None:
        raw = costs_config.get("fee_bps")
        if isinstance(raw, Mapping):
            for k, v in raw.items():
                fees[str(k)] = _to_int(v)
    return fees


def _extract_settlement_lags(costs_config: Mapping[str, object] | None) -> dict[str, int]:
    lags = {str(k): v for k, v in _DEFAULT_SETTLEMENT_LAG_SESSIONS.items()}
    if costs_config is not None:
        raw = costs_config.get("settlement_lag_sessions")
        if isinstance(raw, Mapping):
            for k, v in raw.items():
                lags[str(k)] = _to_int(v)
    return lags


def _extract_stale_config(
    costs_config: Mapping[str, object] | None,
) -> tuple[dict[str, int], int]:
    stale_map = dict(DEFAULT_STALE_AFTER_SESSIONS)
    max_age = 20
    if costs_config is not None:
        raw_stale = costs_config.get("stale_after_sessions")
        if isinstance(raw_stale, Mapping):
            for k, v in raw_stale.items():
                stale_map[str(k)] = _to_int(v)
        if "max_valuation_age_sessions" in costs_config:
            max_age = _to_int(costs_config["max_valuation_age_sessions"])
    return stale_map, max_age


def _value_account_signed_cash(
    account: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    *,
    session: int,
    costs_config: Mapping[str, object] | None,
) -> tuple[ValuationSnapshot, int, int]:
    """Value account safely even when candidate cash_paise < 0 (R02 breach case).

    Returns (position_valuation_snapshot, signed_nav_paise, signed_nav_upper_paise).
    """
    if account.cash_paise >= 0:
        val_snap = apply_valuation_policy(
            account, book, snapshot, session=session, costs_config=costs_config
        )
        return val_snap, val_snap.nav_paise, val_snap.nav_upper_paise

    non_neg_clone = account.clone()
    non_neg_clone.cash_paise = 0
    val_snap = apply_valuation_policy(
        non_neg_clone, book, snapshot, session=session, costs_config=costs_config
    )
    signed_nav = account.cash_paise + val_snap.holdings_value_paise + val_snap.receivables_paise
    signed_nav_upper = signed_nav + val_snap.markdown_total_paise
    return val_snap, signed_nav, signed_nav_upper


def _effective_rating(
    inst: Instrument,
    quote: InstrumentQuote | None,
    session: int,
) -> int | None:
    if not inst.rating_applicable or quote is None:
        return None
    if quote.rating_available_session > session:
        return None
    return quote.rating_ord


def _effective_violation(
    rule_id: str,
    key: str,
    raw_violation: int,
    grandfather_baseline: Mapping[str, int],
) -> int:
    if raw_violation <= 0:
        return 0
    baseline = grandfather_baseline.get(f"{rule_id}|{key}", 0)
    if baseline <= 0:
        return raw_violation
    return max(0, raw_violation - baseline)


def _make_ratio_result(
    *,
    rule_def: RuleDef,
    key: str,
    exposure_paise: int,
    limit_bps: int,
    nav_paise: int,
    breach_reason: str,
    ok_reason: str,
    grandfather_baseline: Mapping[str, int],
) -> RuleResult:
    """Evaluate upper-bound ratio rule: 10000 * E <= limit_bps * NAV (Sections 3.2, 6.2)."""
    measure = BPS_DENOM * exposure_paise
    if nav_paise <= 0:
        limit = 0
        raw_v = measure if exposure_paise > 0 else 0
    else:
        limit = limit_bps * nav_paise
        raw_v = max(0, measure - limit)

    eff_v = _effective_violation(rule_def.id, key, raw_v, grandfather_baseline)
    if eff_v > 0:
        status = RuleStatus.BREACH
        reason = breach_reason
    else:
        status = RuleStatus.PASS
        reason = ok_reason

    return RuleResult(
        rule_id=rule_def.id,
        rule_version=rule_def.version,
        key=key,
        status=status,
        applicable=True,
        measure=measure,
        limit=limit,
        violation=eff_v,
        unit=rule_def.unit,
        reason_code=reason,
    )


def _not_applicable_result(rule_def: RuleDef, key: str = "") -> RuleResult:
    return RuleResult(
        rule_id=rule_def.id,
        rule_version=rule_def.version,
        key=key,
        status=RuleStatus.PASS,
        applicable=False,
        measure=None,
        limit=None,
        violation=0,
        unit=rule_def.unit,
        reason_code=f"{rule_def.id}.NOT_APPLICABLE",
    )


def _evaluate_eligibility_rule(
    *,
    rule_def: RuleDef,
    inst_id: str,
    value_paise: int,
    is_held: bool,
    eligible: bool,
    breach_reason: str,
    grandfather_baseline: Mapping[str, int],
) -> RuleResult:
    if not is_held or eligible:
        return RuleResult(
            rule_id=rule_def.id,
            rule_version=rule_def.version,
            key=inst_id,
            status=RuleStatus.PASS,
            applicable=True,
            measure=value_paise,
            limit=0,
            violation=0,
            unit=rule_def.unit,
            reason_code=f"{rule_def.id}.PASS",
        )

    eff_v = _effective_violation(rule_def.id, inst_id, value_paise, grandfather_baseline)
    if eff_v == 0 and value_paise > 0:
        return RuleResult(
            rule_id=rule_def.id,
            rule_version=rule_def.version,
            key=inst_id,
            status=RuleStatus.PASS,
            applicable=True,
            measure=value_paise,
            limit=0,
            violation=0,
            unit=rule_def.unit,
            reason_code=f"{rule_def.id}.PASS",
        )

    return RuleResult(
        rule_id=rule_def.id,
        rule_version=rule_def.version,
        key=inst_id,
        status=RuleStatus.BREACH,
        applicable=True,
        measure=value_paise,
        limit=0,
        violation=eff_v,
        unit=rule_def.unit,
        reason_code=breach_reason,
    )


def _evaluate_hard_state_rules(
    *,
    account: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    val_snap: ValuationSnapshot,
    nav_paise: int,
    nav_upper_paise: int,
    ruleset: RuleSetDef,
    session: int,
    session_date: date,
    use_grandfather: bool = True,
    extra_instruments: Iterable[str] = (),
) -> tuple[RuleResult, ...]:
    """Evaluate all enabled hard state rules (R06..R18, R20) sorted by (rule_id, key)."""
    profile = account.profile
    baselines: Mapping[str, int] = account.grandfather_baseline if use_grandfather else {}
    held_set = {iid for iid, pos in account.positions.items() if pos.quantity > 0}
    held_ids = sorted(held_set)
    per_key_ids = sorted(held_set | {iid for iid in extra_instruments if iid in book})
    val_by_id = val_snap.position_map()
    quotes_by_id = {q.instrument_id: q for q in snapshot.quotes}

    def _pos_value(iid: str) -> int:
        return val_by_id[iid].value_paise if iid in held_set else 0

    results: list[RuleResult] = []
    for rule_def in sorted(ruleset.rules, key=lambda r: r.id):
        if not rule_def.enabled or rule_def.class_ != "hard" or "state" not in rule_def.phase:
            continue

        rid = rule_def.id
        if rid == "R06":
            # R06: Permitted asset class [instrument]
            for iid in per_key_ids:
                inst = book[iid]
                v_i = _pos_value(iid)
                results.append(
                    _evaluate_eligibility_rule(
                        rule_def=rule_def,
                        inst_id=iid,
                        value_paise=v_i,
                        is_held=iid in held_set,
                        eligible=inst.asset_class in profile.permitted_asset_classes,
                        breach_reason="R06.ASSET_CLASS_PROHIBITED",
                        grandfather_baseline=baselines,
                    )
                )

        elif rid == "R07":
            # R07: Excluded issuer or sector [instrument]
            for iid in per_key_ids:
                inst = book[iid]
                v_i = _pos_value(iid)
                if inst.issuer_id in profile.excluded_issuers:
                    results.append(
                        _evaluate_eligibility_rule(
                            rule_def=rule_def,
                            inst_id=iid,
                            value_paise=v_i,
                            is_held=iid in held_set,
                            eligible=False,
                            breach_reason="R07.EXCLUDED_ISSUER",
                            grandfather_baseline=baselines,
                        )
                    )
                elif inst.sector in profile.excluded_sectors:
                    results.append(
                        _evaluate_eligibility_rule(
                            rule_def=rule_def,
                            inst_id=iid,
                            value_paise=v_i,
                            is_held=iid in held_set,
                            eligible=False,
                            breach_reason="R07.EXCLUDED_SECTOR",
                            grandfather_baseline=baselines,
                        )
                    )
                else:
                    results.append(
                        _evaluate_eligibility_rule(
                            rule_def=rule_def,
                            inst_id=iid,
                            value_paise=v_i,
                            is_held=iid in held_set,
                            eligible=True,
                            breach_reason="R07.PASS",
                            grandfather_baseline=baselines,
                        )
                    )

        elif rid == "R08":
            # R08: Minimum rating [instrument]
            thresh = _min_opt(profile.min_rating_ord, ruleset.globals.global_min_rating_ord)
            if thresh is None:
                # One not-applicable component per key, as the gate emits.
                results.extend(_not_applicable_result(rule_def, k) for k in per_key_ids)
            else:
                for iid in per_key_ids:
                    inst = book[iid]
                    v_i = _pos_value(iid)
                    if iid not in held_set or not inst.rating_applicable:
                        results.append(
                            _evaluate_eligibility_rule(
                                rule_def=rule_def,
                                inst_id=iid,
                                value_paise=v_i,
                                is_held=iid in held_set,
                                eligible=True,
                                breach_reason="R08.PASS",
                                grandfather_baseline=baselines,
                            )
                        )
                    else:
                        rating = _effective_rating(inst, quotes_by_id.get(iid), session)
                        if rating is None:
                            results.append(
                                RuleResult(
                                    rule_id=rid,
                                    rule_version=rule_def.version,
                                    key=iid,
                                    status=RuleStatus.UNKNOWN,
                                    applicable=True,
                                    # Mirrors the gate, which records no measure for an
                                    # UNKNOWN eligibility component (spec 6.2 says V_i).
                                    measure=None,
                                    limit=0,
                                    violation=0,
                                    unit=rule_def.unit,
                                    reason_code="R08.DATA_UNKNOWN",
                                )
                            )
                        else:
                            results.append(
                                _evaluate_eligibility_rule(
                                    rule_def=rule_def,
                                    inst_id=iid,
                                    value_paise=v_i,
                                    is_held=True,
                                    eligible=rating <= thresh,
                                    breach_reason="R08.BELOW_MIN_RATING",
                                    grandfather_baseline=baselines,
                                )
                            )

        elif rid == "R09":
            # R09: Maximum remaining tenor [instrument] (Section 6.5, GAP-018)
            thresh = _min_opt(profile.max_tenor_months, ruleset.globals.global_max_tenor_months)
            if thresh is None:
                # One not-applicable component per key, as the gate emits.
                results.extend(_not_applicable_result(rule_def, k) for k in per_key_ids)
            else:
                for iid in per_key_ids:
                    inst = book[iid]
                    v_i = _pos_value(iid)
                    q_reason = book.quarantined.get(iid)
                    invalid_date = (
                        q_reason in {"MATURITY_BEFORE_ISSUE", "MISSING_MATURITY_DATE"}
                        or (
                            inst.issue_date is not None
                            and inst.maturity_date is not None
                            and inst.maturity_date < inst.issue_date
                        )
                        or (
                            inst.asset_class in _MATURITY_REQUIRED_CLASSES
                            and inst.maturity_date is None
                        )
                    )
                    if invalid_date:
                        results.append(
                            RuleResult(
                                rule_id=rid,
                                rule_version=rule_def.version,
                                key=iid,
                                status=RuleStatus.UNKNOWN,
                                applicable=True,
                                measure=None,  # as the gate (see R08 above)
                                limit=0,
                                violation=0,
                                unit=rule_def.unit,
                                reason_code="R09.DATA_UNKNOWN",
                            )
                        )
                    elif iid not in held_set or inst.maturity_date is None:
                        results.append(
                            _evaluate_eligibility_rule(
                                rule_def=rule_def,
                                inst_id=iid,
                                value_paise=v_i,
                                is_held=iid in held_set,
                                eligible=True,
                                breach_reason="R09.PASS",
                                grandfather_baseline=baselines,
                            )
                        )
                    else:
                        remaining_days = (inst.maturity_date - session_date).days
                        eligible = remaining_days <= 0 or remaining_days * 12 <= thresh * 365
                        results.append(
                            _evaluate_eligibility_rule(
                                rule_def=rule_def,
                                inst_id=iid,
                                value_paise=v_i,
                                is_held=True,
                                eligible=eligible,
                                breach_reason="R09.TENOR_EXCEEDED",
                                grandfather_baseline=baselines,
                            )
                        )

        elif rid == "R10":
            # R10: Risk-level ceiling [instrument]
            for iid in per_key_ids:
                inst = book[iid]
                v_i = _pos_value(iid)
                results.append(
                    _evaluate_eligibility_rule(
                        rule_def=rule_def,
                        inst_id=iid,
                        value_paise=v_i,
                        is_held=iid in held_set,
                        eligible=inst.risk_level <= profile.risk_tier,
                        breach_reason="R10.RISK_LEVEL_EXCEEDED",
                        grandfather_baseline=baselines,
                    )
                )

        elif rid == "R11":
            # R11: Growth-asset cap
            thresh = _min_opt(profile.max_growth_bps, ruleset.globals.global_max_growth_bps)
            if thresh is None:
                results.append(_not_applicable_result(rule_def))
            else:
                growth_ids = [iid for iid in held_ids if book[iid].is_growth]
                if any(val_by_id[iid].price_missing_or_invalid for iid in growth_ids):
                    limit_val = thresh * nav_paise if nav_paise > 0 else 0
                    results.append(
                        RuleResult(
                            rule_id=rid,
                            rule_version=rule_def.version,
                            key="",
                            status=RuleStatus.UNKNOWN,
                            applicable=True,
                            measure=None,
                            limit=limit_val,
                            violation=0,
                            unit=rule_def.unit,
                            reason_code="R11.DATA_UNKNOWN",
                        )
                    )
                else:
                    exposure = sum(val_by_id[iid].value_paise for iid in growth_ids)
                    results.append(
                        _make_ratio_result(
                            rule_def=rule_def,
                            key="",
                            exposure_paise=exposure,
                            limit_bps=thresh,
                            nav_paise=nav_paise,
                            breach_reason="R11.GROWTH_EXCEEDED",
                            ok_reason="R11.PASS",
                            grandfather_baseline=baselines,
                        )
                    )

        elif rid == "R12":
            # R12: Issuer exposure [issuer], excluding issuer_exempt instruments
            thresh = _min_opt(profile.max_issuer_bps, ruleset.globals.global_max_issuer_bps)
            if thresh is None:
                # One not-applicable component per key, as the gate emits.
                results.extend(
                    _not_applicable_result(rule_def, k)
                    for k in sorted(
                        {book[i].issuer_id for i in per_key_ids if not book[i].issuer_exempt}
                    )
                )
            else:
                all_issuers = {
                    book[iid].issuer_id for iid in per_key_ids if not book[iid].issuer_exempt
                }
                by_issuer: dict[str, list[str]] = {iss: [] for iss in sorted(all_issuers)}
                for iid in held_ids:
                    inst = book[iid]
                    if not inst.issuer_exempt:
                        by_issuer[inst.issuer_id].append(iid)
                for issuer_id in sorted(by_issuer):
                    iids = by_issuer[issuer_id]
                    if any(val_by_id[iid].price_missing_or_invalid for iid in iids):
                        limit_val = thresh * nav_paise if nav_paise > 0 else 0
                        results.append(
                            RuleResult(
                                rule_id=rid,
                                rule_version=rule_def.version,
                                key=issuer_id,
                                status=RuleStatus.UNKNOWN,
                                applicable=True,
                                measure=None,
                                limit=limit_val,
                                violation=0,
                                unit=rule_def.unit,
                                reason_code="R12.DATA_UNKNOWN",
                            )
                        )
                    else:
                        exposure = sum(val_by_id[iid].value_paise for iid in iids)
                        results.append(
                            _make_ratio_result(
                                rule_def=rule_def,
                                key=issuer_id,
                                exposure_paise=exposure,
                                limit_bps=thresh,
                                nav_paise=nav_paise,
                                breach_reason="R12.ISSUER_EXCEEDED",
                                ok_reason="R12.PASS",
                                grandfather_baseline=baselines,
                            )
                        )

        elif rid == "R13":
            # R13: Sector exposure [sector], excluding issuer_exempt instruments
            thresh = _min_opt(profile.max_sector_bps, ruleset.globals.global_max_sector_bps)
            if thresh is None:
                # One not-applicable component per key, as the gate emits.
                results.extend(
                    _not_applicable_result(rule_def, k)
                    for k in sorted(
                        {book[i].sector for i in per_key_ids if not book[i].issuer_exempt}
                    )
                )
            else:
                all_sectors = {
                    book[iid].sector for iid in per_key_ids if not book[iid].issuer_exempt
                }
                by_sector: dict[str, list[str]] = {sec: [] for sec in sorted(all_sectors)}
                for iid in held_ids:
                    inst = book[iid]
                    if not inst.issuer_exempt:
                        by_sector[inst.sector].append(iid)
                for sector in sorted(by_sector):
                    iids = by_sector[sector]
                    if any(val_by_id[iid].price_missing_or_invalid for iid in iids):
                        limit_val = thresh * nav_paise if nav_paise > 0 else 0
                        results.append(
                            RuleResult(
                                rule_id=rid,
                                rule_version=rule_def.version,
                                key=sector,
                                status=RuleStatus.UNKNOWN,
                                applicable=True,
                                measure=None,
                                limit=limit_val,
                                violation=0,
                                unit=rule_def.unit,
                                reason_code="R13.DATA_UNKNOWN",
                            )
                        )
                    else:
                        exposure = sum(val_by_id[iid].value_paise for iid in iids)
                        results.append(
                            _make_ratio_result(
                                rule_def=rule_def,
                                key=sector,
                                exposure_paise=exposure,
                                limit_bps=thresh,
                                nav_paise=nav_paise,
                                breach_reason="R13.SECTOR_EXCEEDED",
                                ok_reason="R13.PASS",
                                grandfather_baseline=baselines,
                            )
                        )

        elif rid == "R14":
            # R14: Single-instrument exposure [instrument], excluding instrument_exempt
            thresh = _min_opt(profile.max_instrument_bps, ruleset.globals.global_max_instrument_bps)
            if thresh is None:
                # One not-applicable component per key, as the gate emits.
                results.extend(
                    _not_applicable_result(rule_def, k)
                    for k in per_key_ids
                    if not book[k].instrument_exempt
                )
            else:
                for iid in per_key_ids:
                    if book[iid].instrument_exempt:
                        continue
                    if iid in held_set and val_by_id[iid].price_missing_or_invalid:
                        limit_val = thresh * nav_paise if nav_paise > 0 else 0
                        results.append(
                            RuleResult(
                                rule_id=rid,
                                rule_version=rule_def.version,
                                key=iid,
                                status=RuleStatus.UNKNOWN,
                                applicable=True,
                                measure=None,
                                limit=limit_val,
                                violation=0,
                                unit=rule_def.unit,
                                reason_code="R14.DATA_UNKNOWN",
                            )
                        )
                    else:
                        results.append(
                            _make_ratio_result(
                                rule_def=rule_def,
                                key=iid,
                                exposure_paise=_pos_value(iid),
                                limit_bps=thresh,
                                nav_paise=nav_paise,
                                breach_reason="R14.INSTRUMENT_EXCEEDED",
                                ok_reason="R14.PASS",
                                grandfather_baseline=baselines,
                            )
                        )

        elif rid == "R15":
            # R15: Low-rated bucket cap
            thresh = _min_opt(profile.max_lowrated_bps, ruleset.globals.global_max_lowrated_bps)
            if thresh is None:
                results.append(_not_applicable_result(rule_def))
            else:
                low_thresh = ruleset.globals.lowrated_threshold_ord
                exposure = 0
                is_unknown = False
                for iid in held_ids:
                    inst = book[iid]
                    if not inst.rating_applicable or inst.instrument_exempt:
                        continue
                    rating = _effective_rating(inst, quotes_by_id.get(iid), session)
                    if rating is None:
                        is_unknown = True
                        break
                    if rating >= low_thresh:
                        if val_by_id[iid].price_missing_or_invalid:
                            is_unknown = True
                            break
                        exposure += val_by_id[iid].value_paise
                if is_unknown:
                    limit_val = thresh * nav_paise if nav_paise > 0 else 0
                    results.append(
                        RuleResult(
                            rule_id=rid,
                            rule_version=rule_def.version,
                            key="",
                            status=RuleStatus.UNKNOWN,
                            applicable=True,
                            measure=None,
                            limit=limit_val,
                            violation=0,
                            unit=rule_def.unit,
                            reason_code="R15.DATA_UNKNOWN",
                        )
                    )
                else:
                    results.append(
                        _make_ratio_result(
                            rule_def=rule_def,
                            key="",
                            exposure_paise=exposure,
                            limit_bps=thresh,
                            nav_paise=nav_paise,
                            breach_reason="R15.LOWRATED_EXCEEDED",
                            ok_reason="R15.PASS",
                            grandfather_baseline=baselines,
                        )
                    )

        elif rid == "R16":
            # R16: Liquid buffer (lower bound, uses NAV_upper = NAV + markdown_total per GAP-003)
            thresh = _max_opt(profile.min_liquid_bps, ruleset.globals.global_min_liquid_bps)
            if thresh is None:
                results.append(_not_applicable_result(rule_def))
            else:
                liquid_ids = [iid for iid in held_ids if book[iid].liquidity_tier <= 2]
                if any(val_by_id[iid].price_missing_or_invalid for iid in liquid_ids):
                    limit_val = thresh * nav_upper_paise if nav_upper_paise > 0 else 0
                    results.append(
                        RuleResult(
                            rule_id=rid,
                            rule_version=rule_def.version,
                            key="",
                            status=RuleStatus.UNKNOWN,
                            applicable=True,
                            measure=None,
                            limit=limit_val,
                            violation=0,
                            unit=rule_def.unit,
                            reason_code="R16.DATA_UNKNOWN",
                        )
                    )
                else:
                    measure = BPS_DENOM * val_snap.liquid_paise
                    if nav_upper_paise <= 0:
                        limit = 0
                        raw_v = 0
                    else:
                        limit = thresh * nav_upper_paise
                        raw_v = max(0, limit - measure)
                    eff_v = _effective_violation(rid, "", raw_v, baselines)
                    reason_r16 = "R16.LIQUID_BUFFER_BELOW_MIN" if eff_v > 0 else "R16.PASS"
                    results.append(
                        RuleResult(
                            rule_id=rid,
                            rule_version=rule_def.version,
                            key="",
                            status=RuleStatus.BREACH if eff_v > 0 else RuleStatus.PASS,
                            applicable=True,
                            measure=measure,
                            limit=limit,
                            violation=eff_v,
                            unit=rule_def.unit,
                            reason_code=reason_r16,
                        )
                    )

        elif rid == "R17":
            # R17: Liquidity coverage (OBL <= liquid, strictly upcoming after opening flows)
            horizon = profile.liquidity_coverage_sessions
            obl = sum(
                w.amount_paise
                for w in profile.scheduled_withdrawals
                if w.available_session <= session < w.session <= session + horizon
            )
            liquid = val_snap.liquid_paise
            raw_v = max(0, obl - liquid)
            eff_v = _effective_violation(rid, "", raw_v, baselines)
            reason_r17 = "R17.LIQUIDITY_COVERAGE_SHORTFALL" if eff_v > 0 else "R17.PASS"
            results.append(
                RuleResult(
                    rule_id=rid,
                    rule_version=rule_def.version,
                    key="",
                    status=RuleStatus.BREACH if eff_v > 0 else RuleStatus.PASS,
                    applicable=True,
                    measure=obl,
                    limit=liquid,
                    violation=eff_v,
                    unit=rule_def.unit,
                    reason_code=reason_r17,
                )
            )

        elif rid == "R18":
            # R18: Illiquid share cap (liquidity_tier == 4)
            thresh = _min_opt(profile.max_illiquid_bps, ruleset.globals.global_max_illiquid_bps)
            if thresh is None:
                results.append(_not_applicable_result(rule_def))
            else:
                illiquid_ids = [iid for iid in held_ids if book[iid].liquidity_tier == 4]
                if any(val_by_id[iid].price_missing_or_invalid for iid in illiquid_ids):
                    limit_val = thresh * nav_paise if nav_paise > 0 else 0
                    results.append(
                        RuleResult(
                            rule_id=rid,
                            rule_version=rule_def.version,
                            key="",
                            status=RuleStatus.UNKNOWN,
                            applicable=True,
                            measure=None,
                            limit=limit_val,
                            violation=0,
                            unit=rule_def.unit,
                            reason_code="R18.DATA_UNKNOWN",
                        )
                    )
                else:
                    exposure = sum(val_by_id[iid].value_paise for iid in illiquid_ids)
                    results.append(
                        _make_ratio_result(
                            rule_def=rule_def,
                            key="",
                            exposure_paise=exposure,
                            limit_bps=thresh,
                            nav_paise=nav_paise,
                            breach_reason="R18.ILLIQUID_EXCEEDED",
                            ok_reason="R18.PASS",
                            grandfather_baseline=baselines,
                        )
                    )

        elif rid == "R20":
            # R20: Portfolio modified duration
            thresh = _min_opt(profile.max_duration_milli, ruleset.globals.global_max_duration_milli)
            if thresh is None:
                results.append(_not_applicable_result(rule_def))
            else:
                dur_num = 0
                is_unknown = False
                for iid in held_ids:
                    q = quotes_by_id.get(iid)
                    if val_by_id[iid].price_missing_or_invalid or q is None:
                        is_unknown = True
                        break
                    dur_num += val_by_id[iid].value_paise * q.mod_duration_milli
                if is_unknown:
                    limit_val = thresh * nav_paise if nav_paise > 0 else 0
                    results.append(
                        RuleResult(
                            rule_id=rid,
                            rule_version=rule_def.version,
                            key="",
                            status=RuleStatus.UNKNOWN,
                            applicable=True,
                            measure=None,
                            limit=limit_val,
                            violation=0,
                            unit=rule_def.unit,
                            reason_code="R20.DATA_UNKNOWN",
                        )
                    )
                else:
                    if nav_paise <= 0:
                        limit = 0
                        raw_v = dur_num if dur_num > 0 else 0
                    else:
                        limit = thresh * nav_paise
                        raw_v = max(0, dur_num - limit)
                    eff_v = _effective_violation(rid, "", raw_v, baselines)
                    results.append(
                        RuleResult(
                            rule_id=rid,
                            rule_version=rule_def.version,
                            key="",
                            status=RuleStatus.BREACH if eff_v > 0 else RuleStatus.PASS,
                            applicable=True,
                            measure=dur_num,
                            limit=limit,
                            violation=eff_v,
                            unit=rule_def.unit,
                            reason_code="R20.DURATION_EXCEEDED" if eff_v > 0 else "R20.PASS",
                        )
                    )

    results.sort(key=lambda r: (r.rule_id, r.key))
    return tuple(results)


def _is_at_risk(results: tuple[RuleResult, ...], at_risk_bps: int) -> bool:
    """Check Section 6.6 AT_RISK threshold: 10000 * 10000 * E // (L * N) >= at_risk_bps."""
    for res in results:
        if not res.applicable or res.status != RuleStatus.PASS:
            continue
        if res.rule_id not in _AT_RISK_UPPER_RULES:
            continue
        if res.measure is None or res.limit is None:
            continue
        if res.limit > 0 and res.measure > 0:
            util = (BPS_DENOM * res.measure) // res.limit
            if util >= at_risk_bps:
                return True
    return False


def _determine_new_origin(
    *,
    session: int,
    has_breach: bool,
    has_unknown: bool,
    ruleset_activated_this_session: bool,
    profile_updated_this_session: bool,
    flow_applied_this_session: bool,
    market_event_this_session: bool,
) -> BreachOrigin:
    """Determine breach origin by Section 6.6 / 19.1 precedence."""
    if ruleset_activated_this_session:
        return BreachOrigin.RULE_INDUCED
    if profile_updated_this_session or session == 0:
        return BreachOrigin.PROFILE_INDUCED
    if flow_applied_this_session:
        return BreachOrigin.FLOW_INDUCED
    if market_event_this_session:
        return BreachOrigin.MARKET_INDUCED
    if not has_breach and has_unknown:
        return BreachOrigin.OPERATIONAL
    return BreachOrigin.MARKET_INDUCED


def _effective_escalation_deadline(
    account: AccountState,
    ruleset: RuleSetDef,
    problem_results: list[RuleResult],
) -> int:
    """Compute effective R25 deadline (sessions) across currently failing/unknown rules."""
    deadlines: list[int] = []
    for res in problem_results:
        rule_def = ruleset.rule_by_id(res.rule_id)
        if rule_def.on_change == OnChange.EXIT:
            deadlines.append(
                rule_def.exit_deadline_sessions
                if rule_def.exit_deadline_sessions is not None
                else account.profile.exit_deadline_sessions
            )
        else:
            deadlines.append(
                rule_def.cure_window_sessions
                if rule_def.cure_window_sessions is not None
                else account.profile.cure_window_sessions
            )
    if not deadlines:
        return account.profile.cure_window_sessions
    return max(deadlines)


def reference_evaluate_state(
    *,
    account: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    session: int,
    session_date: date,
    costs_config: Mapping[str, object] | None = None,
    ruleset_activated_this_session: bool = False,
    profile_updated_this_session: bool = False,
    flow_applied_this_session: bool = False,
    market_event_this_session: bool = False,
    cure_executed_last_session: bool = False,
) -> StateEvaluation:
    """Clean-room state sweep evaluation implementing Sections 6.2, 6.5, 6.6, 6.7, 6.9, 19.3."""
    val_snap, nav_paise, nav_upper_paise = _value_account_signed_cash(
        account, book, snapshot, session=session, costs_config=costs_config
    )
    results = _evaluate_hard_state_rules(
        account=account,
        book=book,
        snapshot=snapshot,
        val_snap=val_snap,
        nav_paise=nav_paise,
        nav_upper_paise=nav_upper_paise,
        ruleset=ruleset,
        session=session,
        session_date=session_date,
        use_grandfather=True,
    )
    failing_results = [r for r in results if r.status == RuleStatus.BREACH]
    unknown_results = [r for r in results if r.status == RuleStatus.UNKNOWN]
    failing = tuple(f"{r.rule_id}|{r.key}" for r in failing_results)
    unknown = tuple(f"{r.rule_id}|{r.key}" for r in unknown_results)

    has_problem = bool(failing_results or unknown_results)
    prev_state = account.compliance_state

    if not has_problem:
        next_state = (
            ComplianceState.AT_RISK
            if _is_at_risk(results, ruleset.globals.at_risk_bps)
            else ComplianceState.COMPLIANT
        )
        origin: BreachOrigin | None = None
    elif prev_state not in _BREACH_STATES:
        next_state = ComplianceState.BREACH_DETECTED
        origin = _determine_new_origin(
            session=session,
            has_breach=bool(failing_results),
            has_unknown=bool(unknown_results),
            ruleset_activated_this_session=ruleset_activated_this_session,
            profile_updated_this_session=profile_updated_this_session,
            flow_applied_this_session=flow_applied_this_session,
            market_event_this_session=market_event_this_session,
        )
    else:
        origin = (
            account.breach_origin
            if account.breach_origin is not None
            else _determine_new_origin(
                session=session,
                has_breach=bool(failing_results),
                has_unknown=bool(unknown_results),
                ruleset_activated_this_session=ruleset_activated_this_session,
                profile_updated_this_session=profile_updated_this_session,
                flow_applied_this_session=flow_applied_this_session,
                market_event_this_session=market_event_this_session,
            )
        )
        since = (
            account.breach_since_session if account.breach_since_session is not None else session
        )
        elapsed = max(0, session - since)
        deadline = _effective_escalation_deadline(
            account, ruleset, failing_results + unknown_results
        )
        r25_enabled = True
        try:
            r25_def = ruleset.rule_by_id("R25")
            r25_enabled = r25_def.enabled
        except KeyError:
            r25_enabled = False

        if r25_enabled and elapsed > deadline:
            next_state = ComplianceState.ESCALATED
        elif cure_executed_last_session:
            next_state = ComplianceState.CURING
        elif (
            prev_state in (ComplianceState.BREACH_DETECTED, ComplianceState.CURING)
            and account.infeasible_streak >= ruleset.globals.infeasible_after_sessions
        ):
            next_state = ComplianceState.INFEASIBLE
        else:
            next_state = prev_state

    return StateEvaluation(
        account_id=account.account_id,
        session=session,
        state=next_state,
        origin=origin,
        results=results,
        failing=failing,
        unknown=unknown,
        valuation_uncertain=val_snap.valuation_uncertain,
    )


def _is_basket_structurally_valid(basket: TradeBasket, account: AccountState) -> bool:
    if basket.account_id != account.account_id:
        return False
    if basket.idempotency_key != basket.basket_id:
        return False
    if not (1 <= len(basket.legs) <= 20):
        return False
    seen: set[str] = set()
    for leg in basket.legs:
        if leg.quantity <= 0 or leg.instrument_id in seen:
            return False
        seen.add(leg.instrument_id)
    return True


def _compute_exec_price(dirty_price: Decimal, half_spread_bps: int, side: Side) -> Decimal:
    spread_frac = ATLAS_CONTEXT.divide(Decimal(half_spread_bps), Decimal(BPS_DENOM))
    if side == Side.BUY:
        mult = ATLAS_CONTEXT.add(Decimal(1), spread_frac)
    else:
        mult = ATLAS_CONTEXT.subtract(Decimal(1), spread_frac)
    return q6(ATLAS_CONTEXT.multiply(dirty_price, mult))


def _apply_candidate_basket(
    *,
    account: AccountState,
    basket: TradeBasket,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    session: int,
    costs_config: Mapping[str, object] | None,
) -> tuple[AccountState, dict[str, int]]:
    """Build candidate post-basket state per Section 6.3 and 8.5.

    Returns (candidate_account, leg_gross_by_instrument).
    """
    fees_by_class = _extract_fee_bps(costs_config)
    lags_by_class = _extract_settlement_lags(costs_config)
    quotes_by_id = {q.instrument_id: q for q in snapshot.quotes}

    candidate = account.clone()
    ordered_legs: list[TradeLeg] = sorted(
        basket.legs,
        key=lambda leg: (0 if leg.side == Side.SELL else 1, leg.instrument_id),
    )

    leg_gross: dict[str, int] = {}
    recv_counter = 1

    for leg in ordered_legs:
        inst = book.get(leg.instrument_id)
        quote = quotes_by_id.get(leg.instrument_id)
        if inst is None or quote is None or quote.dirty_price is None or quote.dirty_price <= 0:
            # A leg with no usable price cannot execute (R04 fails it), so it leaves the candidate
            # unchanged: the state rules then judge the account as it would actually stand.
            continue

        exec_price = _compute_exec_price(quote.dirty_price, quote.half_spread_bps, leg.side)
        gross = position_value(inst, leg.quantity, exec_price)
        leg_gross[leg.instrument_id] = gross
        fee_bps = fees_by_class.get(str(inst.asset_class), 0)

        if leg.side == Side.BUY:
            fee = half_even_mul_div(gross, fee_bps, BPS_DENOM)
            candidate.cash_paise -= gross + fee
            existing = candidate.positions.get(leg.instrument_id)
            if existing is None:
                candidate.positions[leg.instrument_id] = Position(
                    instrument_id=leg.instrument_id,
                    quantity=leg.quantity,
                    carrying_value_paise=gross,
                    acquired_session=session,
                )
            else:
                existing.quantity += leg.quantity
                existing.carrying_value_paise += gross
        else:
            if inst.asset_class == AssetClass.FD:
                _, after_penalty = fd_premature_penalty(gross, inst.fd_premature_penalty_bps)
            else:
                after_penalty = gross
            fee = half_even_mul_div(after_penalty, fee_bps, BPS_DENOM)
            net = after_penalty - fee
            pos = candidate.positions.get(leg.instrument_id)
            if pos is not None:
                if leg.quantity >= pos.quantity:
                    candidate.positions.pop(leg.instrument_id)
                else:
                    sold_carry = half_even_div(
                        pos.carrying_value_paise * leg.quantity, pos.quantity
                    )
                    pos.quantity -= leg.quantity
                    pos.carrying_value_paise -= sold_carry
            lag = lags_by_class.get(str(inst.asset_class), 1)
            rcv_id = receivable_id(session, account.account_id, recv_counter)
            recv_counter += 1
            candidate.receivables.append(
                Receivable(
                    receivable_id=rcv_id,
                    kind="SALE_PROCEEDS",
                    amount_paise=net,
                    due_session=session + lag,
                    instrument_id=leg.instrument_id,
                )
            )

    return candidate, leg_gross


def _evaluate_trade_rules(
    *,
    account: AccountState,
    candidate: AccountState,
    basket: TradeBasket,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    session: int,
    reserved_quantities: Mapping[str, int] | None,
    costs_config: Mapping[str, object] | None,
    leg_gross: Mapping[str, int],
    cure_mode: bool,
    before_state_results: tuple[RuleResult, ...],
    after_state_results: tuple[RuleResult, ...],
    pending_blocked: list[str],
    pending_version: int | None = None,
) -> list[RuleResult]:
    """Evaluate trade/clearing rules R01..R04, R19, R23, R24.

    Evidence conventions follow the gate where the spec leaves them open: count rules record the
    number of failing items as ``measure`` with ``limit = 0``; an unusable price has no measure.
    """
    quotes_by_id = {q.instrument_id: q for q in snapshot.quotes}
    stale_map, max_age = _extract_stale_config(costs_config)
    ordered_legs = sorted(basket.legs, key=lambda leg: leg.instrument_id)
    results: list[RuleResult] = []

    def _rule_if_enabled(rule_id: str) -> RuleDef | None:
        try:
            rdef = ruleset.rule_by_id(rule_id)
        except KeyError:
            return None
        return rdef if (rdef.enabled and rdef.class_ == "hard") else None

    # R01: No shorting (basket-level key="")
    r01 = _rule_if_enabled("R01")
    if r01 is not None:
        short_count = 0
        for leg in ordered_legs:
            if leg.side == Side.SELL:
                held = (
                    account.positions[leg.instrument_id].quantity
                    if leg.instrument_id in account.positions
                    else 0
                )
                if leg.quantity > held:
                    short_count += 1
        results.append(
            RuleResult(
                rule_id="R01",
                rule_version=r01.version,
                key="",
                status=RuleStatus.BREACH if short_count > 0 else RuleStatus.PASS,
                applicable=True,
                measure=short_count,
                limit=0,
                violation=short_count,
                unit=r01.unit,
                reason_code="R01.SHORT_SELL" if short_count > 0 else "R01.PASS",
            )
        )

    # R02: Cash non-negative
    r02 = _rule_if_enabled("R02")
    if r02 is not None:
        cash_after = candidate.cash_paise
        results.append(
            RuleResult(
                rule_id="R02",
                rule_version=r02.version,
                key="",
                status=RuleStatus.BREACH if cash_after < 0 else RuleStatus.PASS,
                applicable=True,
                measure=cash_after,
                limit=0,
                violation=max(0, -cash_after),
                unit=r02.unit,
                reason_code="R02.INSUFFICIENT_CASH" if cash_after < 0 else "R02.PASS",
            )
        )

    # R03: Lot size and minimum ticket (basket-level key="", whole-position SELL exempt)
    r03 = _rule_if_enabled("R03")
    if r03 is not None:
        bad_legs = 0
        invalid_inst = False
        lot_failed = False
        shortfall_total = 0
        lot_bad_legs = 0
        ticket_gross_total = 0
        ticket_min_total = 0

        for leg in ordered_legs:
            inst = book.get(leg.instrument_id)
            if inst is None or inst.lot_size <= 0 or inst.min_ticket_paise < 0:
                invalid_inst = True
                bad_legs += 1
                continue

            held = (
                account.positions[leg.instrument_id].quantity
                if leg.instrument_id in account.positions
                else 0
            )
            whole_sell = leg.side == Side.SELL and held > 0 and leg.quantity == held
            if whole_sell:
                continue

            quote = quotes_by_id.get(leg.instrument_id)
            has_pos_price = (
                quote is not None and quote.dirty_price is not None and quote.dirty_price > 0
            )
            gross_val = leg_gross.get(leg.instrument_id) if has_pos_price else None
            leg_lot_bad = leg.quantity % inst.lot_size != 0
            leg_ticket_bad = gross_val is not None and gross_val < inst.min_ticket_paise

            if leg_lot_bad or leg_ticket_bad:
                bad_legs += 1
                if leg_lot_bad:
                    lot_failed = True
                    lot_bad_legs += 1
                if leg_ticket_bad and gross_val is not None:
                    shortfall_total += inst.min_ticket_paise - gross_val
                    ticket_gross_total += gross_val
                    ticket_min_total += inst.min_ticket_paise

        r03_measure = 0
        r03_limit = 0
        if bad_legs == 0:
            r03_status = RuleStatus.PASS
            r03_reason = "R03.PASS"
            r03_violation = 0
        else:
            r03_status = RuleStatus.BREACH
            if invalid_inst:
                r03_reason = "R03.DATA_UNKNOWN"
            elif lot_failed:
                r03_reason = "R03.LOT_SIZE"
                r03_measure = lot_bad_legs
            else:
                r03_reason = "R03.MIN_TICKET"
                r03_measure = ticket_gross_total
                r03_limit = ticket_min_total
            r03_violation = shortfall_total if shortfall_total > 0 else bad_legs

        results.append(
            RuleResult(
                rule_id="R03",
                rule_version=r03.version,
                key="",
                status=r03_status,
                applicable=True,
                measure=r03_measure,
                limit=r03_limit,
                violation=r03_violation,
                unit=r03.unit,
                reason_code=r03_reason,
            )
        )

    # R04: Tradable instrument with usable price (GAP-001, per-leg key=instrument_id)
    r04 = _rule_if_enabled("R04")
    if r04 is not None:
        for leg in ordered_legs:
            inst = book.get(leg.instrument_id)
            quote = quotes_by_id.get(leg.instrument_id)
            if inst is None or book.is_quarantined(leg.instrument_id):
                results.append(
                    RuleResult(
                        rule_id="R04",
                        rule_version=r04.version,
                        key=leg.instrument_id,
                        status=RuleStatus.BREACH,
                        applicable=True,
                        measure=1,
                        limit=0,
                        violation=1,
                        unit=r04.unit,
                        reason_code="R04.INSTRUMENT_NOT_TRADABLE",
                    )
                )
            elif quote is None:
                results.append(
                    RuleResult(
                        rule_id="R04",
                        rule_version=r04.version,
                        key=leg.instrument_id,
                        status=RuleStatus.UNKNOWN,
                        applicable=True,
                        measure=None,
                        limit=0,
                        violation=0,
                        unit=r04.unit,
                        reason_code="R04.DATA_UNKNOWN",
                    )
                )
            elif quote.status != InstrumentStatus.ACTIVE:
                results.append(
                    RuleResult(
                        rule_id="R04",
                        rule_version=r04.version,
                        key=leg.instrument_id,
                        status=RuleStatus.BREACH,
                        applicable=True,
                        measure=1,
                        limit=0,
                        violation=1,
                        unit=r04.unit,
                        reason_code="R04.INSTRUMENT_NOT_TRADABLE",
                    )
                )
            else:
                eff_state, _ = classify_quote_freshness(
                    inst,
                    quote,
                    session=session,
                    stale_after_by_class=stale_map,
                    max_valuation_age_sessions=max_age,
                )
                price_usable = (
                    quote.price_state == PriceState.FRESH
                    and eff_state == PriceState.FRESH
                    and quote.dirty_price is not None
                    and quote.dirty_price > 0
                )
                if not price_usable:
                    results.append(
                        RuleResult(
                            rule_id="R04",
                            rule_version=r04.version,
                            key=leg.instrument_id,
                            status=RuleStatus.UNKNOWN,
                            applicable=True,
                            measure=None,
                            limit=0,
                            violation=0,
                            unit=r04.unit,
                            reason_code="R04.PRICE_UNUSABLE",
                        )
                    )
                else:
                    results.append(
                        RuleResult(
                            rule_id="R04",
                            rule_version=r04.version,
                            key=leg.instrument_id,
                            status=RuleStatus.PASS,
                            applicable=True,
                            measure=0,
                            limit=0,
                            violation=0,
                            unit=r04.unit,
                            reason_code="R04.PASS",
                        )
                    )

    # R19: Shared capacity (basket-level key="")
    r19 = _rule_if_enabled("R19")
    if r19 is not None:
        exceed_count = 0
        missing_cap = False
        for leg in ordered_legs:
            if reserved_quantities is not None:
                limit_qty = reserved_quantities.get(leg.instrument_id, 0)
            else:
                quote = quotes_by_id.get(leg.instrument_id)
                if quote is None:
                    missing_cap = True
                    break
                limit_qty = (
                    quote.capacity_buy_units if leg.side == Side.BUY else quote.capacity_sell_units
                )
            if leg.quantity > limit_qty:
                exceed_count += 1

        if missing_cap:
            results.append(
                RuleResult(
                    rule_id="R19",
                    rule_version=r19.version,
                    key="",
                    status=RuleStatus.UNKNOWN,
                    applicable=True,
                    measure=None,
                    limit=None,
                    violation=0,
                    unit=r19.unit,
                    reason_code="R19.DATA_UNKNOWN",
                )
            )
        else:
            results.append(
                RuleResult(
                    rule_id="R19",
                    rule_version=r19.version,
                    key="",
                    status=RuleStatus.BREACH if exceed_count > 0 else RuleStatus.PASS,
                    applicable=True,
                    measure=exceed_count,
                    limit=0,
                    violation=exceed_count,
                    unit=r19.unit,
                    reason_code="R19.CAPACITY_EXCEEDED" if exceed_count > 0 else "R19.PASS",
                )
            )

    # R23: Profile validity (GAP-018)
    r23 = _rule_if_enabled("R23")
    if r23 is not None:
        prof = account.profile
        valid = (
            prof.profile_version >= 1
            and prof.effective_from_session <= session
            and (prof.valid_until_session is None or session <= prof.valid_until_session)
        )
        results.append(
            RuleResult(
                rule_id="R23",
                rule_version=r23.version,
                key="",
                status=RuleStatus.PASS if valid else RuleStatus.BREACH,
                applicable=True,
                measure=0 if valid else 1,
                limit=0,
                violation=0 if valid else 1,
                unit=r23.unit,
                reason_code="R23.PASS" if valid else "R23.PROFILE_INVALID",
            )
        )

    # R24: Cure-only mode and Section 6.4 / GAP-003 cure criterion (+ Section 6.7 pending block)
    r24 = _rule_if_enabled("R24")
    if r24 is not None:
        if not cure_mode:
            if pending_blocked:
                results.append(
                    RuleResult(
                        rule_id="R24",
                        rule_version=pending_version or r24.version,
                        key="",
                        status=RuleStatus.BREACH,
                        applicable=True,
                        measure=len(pending_blocked),
                        limit=0,
                        violation=len(pending_blocked),
                        unit=r24.unit,
                        reason_code="R24.WORSENED",
                    )
                )
            else:
                results.append(
                    RuleResult(
                        rule_id="R24",
                        rule_version=r24.version,
                        key="",
                        status=RuleStatus.PASS,
                        applicable=True,
                        measure=0,
                        limit=0,
                        violation=0,
                        unit=r24.unit,
                        reason_code="R24.PASS",
                    )
                )
        else:
            r24_reason = _evaluate_cure_criterion(
                account=account,
                basket=basket,
                before_state_results=before_state_results,
                after_state_results=after_state_results,
            )
            blocked_only = r24_reason == "R24.PASS" and bool(pending_blocked)
            if blocked_only:
                r24_reason = "R24.WORSENED"
            r24_count = len(pending_blocked) if blocked_only else 1
            results.append(
                RuleResult(
                    rule_id="R24",
                    rule_version=(pending_version or r24.version) if blocked_only else r24.version,
                    key="",
                    status=RuleStatus.PASS if r24_reason == "R24.PASS" else RuleStatus.BREACH,
                    applicable=True,
                    measure=0 if r24_reason == "R24.PASS" else r24_count,
                    limit=0,
                    violation=0 if r24_reason == "R24.PASS" else r24_count,
                    unit=r24.unit,
                    reason_code=r24_reason,
                )
            )

    return results


def _evaluate_cure_criterion(
    *,
    account: AccountState,
    basket: TradeBasket,
    before_state_results: tuple[RuleResult, ...],
    after_state_results: tuple[RuleResult, ...],
) -> str:
    """Evaluate R24 cure conditions (Section 6.4, 6.5, and GAP-003)."""
    has_buy = any(leg.side == Side.BUY for leg in basket.legs)

    if (
        account.compliance_state in _BREACH_STATES
        and basket.purpose not in _CURE_PURPOSES
        and has_buy
    ):
        return "R24.PURPOSE_REQUIRED"

    before_map = {(r.rule_id, r.key): r for r in before_state_results}
    after_map = {(r.rule_id, r.key): r for r in after_state_results}
    all_keys = sorted(set(before_map.keys()) | set(after_map.keys()))

    has_unknown_before = any(r.status == RuleStatus.UNKNOWN for r in before_state_results)
    if has_unknown_before and has_buy:
        return "R24.BUY_NOT_ALLOWED_WITH_UNKNOWN"

    for comp in all_keys:
        b_res = before_map.get(comp)
        a_res = after_map.get(comp)
        b_unknown = b_res is not None and b_res.status == RuleStatus.UNKNOWN
        a_unknown = a_res is not None and a_res.status == RuleStatus.UNKNOWN
        if a_unknown and not b_unknown:
            return "R24.NEW_UNKNOWN"

    for comp in all_keys:
        b_res = before_map.get(comp)
        a_res = after_map.get(comp)
        v_before = b_res.violation if b_res is not None else 0
        v_after = a_res.violation if a_res is not None else 0
        if v_after > v_before:
            return "R24.WORSENED"

    improved = False
    for comp in all_keys:
        b_res = before_map.get(comp)
        a_res = after_map.get(comp)
        v_before = b_res.violation if b_res is not None else 0
        v_after = a_res.violation if a_res is not None else 0
        if v_before > 0 and v_after < v_before:
            improved = True
            break
        b_unknown = b_res is not None and b_res.status == RuleStatus.UNKNOWN
        a_pass = a_res is None or a_res.status == RuleStatus.PASS
        if b_unknown and a_pass:
            improved = True
            break

    if not improved:
        return "R24.NO_IMPROVEMENT"

    return "R24.PASS"


def _pending_ruleset_blocked_components(
    *,
    account: AccountState,
    candidate: AccountState,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    val_before: ValuationSnapshot,
    nav_before: int,
    nav_upper_before: int,
    val_after: ValuationSnapshot,
    nav_after: int,
    nav_upper_after: int,
    pending_ruleset: RuleSetDef,
    session: int,
    session_date: date,
    extra_instruments: Iterable[str],
) -> list[str]:
    """Check Section 6.7 pre_effective_purchase_block on pending ruleset."""
    if not pending_ruleset.pre_effective_purchase_block:
        return []
    if not (pending_ruleset.announced_session <= session < pending_ruleset.effective_session):
        return []

    pending_before = _evaluate_hard_state_rules(
        account=account,
        book=book,
        snapshot=snapshot,
        val_snap=val_before,
        nav_paise=nav_before,
        nav_upper_paise=nav_upper_before,
        ruleset=pending_ruleset,
        session=session,
        session_date=session_date,
        use_grandfather=False,
        extra_instruments=extra_instruments,
    )
    pending_after = _evaluate_hard_state_rules(
        account=candidate,
        book=book,
        snapshot=snapshot,
        val_snap=val_after,
        nav_paise=nav_after,
        nav_upper_paise=nav_upper_after,
        ruleset=pending_ruleset,
        session=session,
        session_date=session_date,
        use_grandfather=False,
        extra_instruments=extra_instruments,
    )
    before_map = {(r.rule_id, r.key): r for r in pending_before}
    after_map = {(r.rule_id, r.key): r for r in pending_after}

    blocked: list[str] = []
    for comp in sorted(set(before_map.keys()) | set(after_map.keys())):
        b_res = before_map.get(comp)
        a_res = after_map.get(comp)
        v_before = b_res.violation if b_res is not None else 0
        v_after = a_res.violation if a_res is not None else 0
        b_unknown = b_res is not None and b_res.status == RuleStatus.UNKNOWN
        a_unknown = a_res is not None and a_res.status == RuleStatus.UNKNOWN
        if v_after > v_before or (a_unknown and not b_unknown):
            blocked.append(f"{comp[0]}|{comp[1]}")
    return blocked


def _verdict_evidence_hash(
    *,
    before: tuple[RuleResult, ...],
    after: tuple[RuleResult, ...],
    ruleset: RuleSetDef,
    account: AccountState,
    snapshot: MarketSnapshot,
) -> str:
    return canonical_hash(
        {
            "before": before,
            "after": after,
            "ruleset_hash": ruleset.ruleset_hash(),
            "account_version": account.version,
            "snapshot_id": snapshot.snapshot_id,
        }
    )


def reference_evaluate_basket(
    *,
    account: AccountState,
    basket: TradeBasket,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    session: int,
    session_date: date,
    pending_ruleset: RuleSetDef | None = None,
    reserved_quantities: Mapping[str, int] | None = None,
    costs_config: Mapping[str, object] | None = None,
) -> BasketVerdict:
    """Clean-room authoritative basket evaluation implementing Sections 5.8, 6.3, 6.4, 6.5, 6.7."""
    cure_mode = account.compliance_state in _BREACH_STATES or basket.purpose in _CURE_PURPOSES

    if not _is_basket_structurally_valid(basket, account):
        empty: tuple[RuleResult, ...] = ()
        return BasketVerdict(
            basket_id=basket.basket_id,
            decision="REJECT",
            cure_mode=cure_mode,
            before=empty,
            after=empty,
            failed=("STRUCT.INVALID",),
            evidence_hash=_verdict_evidence_hash(
                before=empty,
                after=empty,
                ruleset=ruleset,
                account=account,
                snapshot=snapshot,
            ),
        )

    candidate, leg_gross = _apply_candidate_basket(
        account=account,
        basket=basket,
        book=book,
        snapshot=snapshot,
        session=session,
        costs_config=costs_config,
    )
    extra_instruments = (
        {iid for iid, pos in account.positions.items() if pos.quantity > 0}
        | {iid for iid, pos in candidate.positions.items() if pos.quantity > 0}
        | {leg.instrument_id for leg in basket.legs}
    )

    val_before, nav_before, nav_upper_before = _value_account_signed_cash(
        account, book, snapshot, session=session, costs_config=costs_config
    )
    before_state = _evaluate_hard_state_rules(
        account=account,
        book=book,
        snapshot=snapshot,
        val_snap=val_before,
        nav_paise=nav_before,
        nav_upper_paise=nav_upper_before,
        ruleset=ruleset,
        session=session,
        session_date=session_date,
        use_grandfather=True,
        extra_instruments=extra_instruments,
    )

    val_after, nav_after, nav_upper_after = _value_account_signed_cash(
        candidate, book, snapshot, session=session, costs_config=costs_config
    )
    after_state = _evaluate_hard_state_rules(
        account=candidate,
        book=book,
        snapshot=snapshot,
        val_snap=val_after,
        nav_paise=nav_after,
        nav_upper_paise=nav_upper_after,
        ruleset=ruleset,
        session=session,
        session_date=session_date,
        use_grandfather=True,
        extra_instruments=extra_instruments,
    )

    pending_blocked: list[str] = []
    if pending_ruleset is not None:
        pending_blocked = _pending_ruleset_blocked_components(
            account=account,
            candidate=candidate,
            book=book,
            snapshot=snapshot,
            val_before=val_before,
            nav_before=nav_before,
            nav_upper_before=nav_upper_before,
            val_after=val_after,
            nav_after=nav_after,
            nav_upper_after=nav_upper_after,
            pending_ruleset=pending_ruleset,
            session=session,
            session_date=session_date,
            extra_instruments=extra_instruments,
        )

    trade_results = _evaluate_trade_rules(
        account=account,
        candidate=candidate,
        basket=basket,
        book=book,
        snapshot=snapshot,
        ruleset=ruleset,
        session=session,
        reserved_quantities=reserved_quantities,
        costs_config=costs_config,
        leg_gross=leg_gross,
        cure_mode=cure_mode,
        before_state_results=before_state,
        after_state_results=after_state,
        pending_blocked=pending_blocked,
        pending_version=pending_ruleset.version if pending_ruleset is not None else None,
    )

    after_all = tuple(sorted([*after_state, *trade_results], key=lambda r: (r.rule_id, r.key)))

    failed_set: set[str] = set()
    if cure_mode:
        for res in trade_results:
            if res.status != RuleStatus.PASS:
                failed_set.add(f"{res.rule_id}|{res.key}")
    else:
        for res in after_all:
            if res.status != RuleStatus.PASS:
                failed_set.add(f"{res.rule_id}|{res.key}")

    decision: Literal["APPROVE", "REJECT"] = "APPROVE" if not failed_set else "REJECT"
    return BasketVerdict(
        basket_id=basket.basket_id,
        decision=decision,
        cure_mode=cure_mode,
        before=before_state,
        after=after_all,
        failed=tuple(sorted(failed_set)),
        evidence_hash=_verdict_evidence_hash(
            before=before_state,
            after=after_all,
            ruleset=ruleset,
            account=account,
            snapshot=snapshot,
        ),
    )
