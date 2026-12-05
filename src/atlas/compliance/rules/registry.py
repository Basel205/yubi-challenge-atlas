"""Centralized dispatch for hard state rules and trade-phase rules (Sections 6.1, 6.5, 6.7)."""

from collections.abc import Iterable, Mapping
from datetime import date

from atlas.compliance.metrics import AccountMetrics
from atlas.compliance.results import component_id, make_result, sorted_rule_results
from atlas.compliance.rules.eligibility_rules import evaluate_eligibility_rules
from atlas.compliance.rules.exposure_rules import evaluate_exposure_rules
from atlas.compliance.rules.liquidity_rules import evaluate_liquidity_rules
from atlas.compliance.rules.risk_rules import evaluate_r20_duration
from atlas.compliance.rules.trade_rules import (
    evaluate_r01_no_shorting,
    evaluate_r02_cash_non_negative,
    evaluate_r03_lot_and_ticket,
    evaluate_r04_tradable_and_price,
    evaluate_r19_capacity,
    evaluate_r23_profile_validity,
)
from atlas.contracts.enums import RuleStatus
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot


def apply_grandfather_baselines(
    results: Iterable[RuleResult],
    baselines: Mapping[str, int],
    *,
    ruleset: RuleSetDef,
) -> tuple[RuleResult, ...]:
    """Subtract stored grandfather baselines from raw violations (Section 6.7)."""
    if not baselines:
        return sorted_rule_results(results)

    adjusted: list[RuleResult] = []
    for res in results:
        cid = component_id(res.rule_id, res.key)
        base = baselines.get(cid, 0)
        if base <= 0 or res.status != RuleStatus.BREACH:
            adjusted.append(res)
            continue
        eff = max(0, res.violation - base)
        if eff == 0:
            keep_reason = (
                res.reason_code
                if res.rule_id in ("R06", "R07", "R08", "R09", "R10")
                else f"{res.rule_id}.PASS"
            )
            adjusted.append(
                make_result(
                    rule_id=res.rule_id,
                    rule_version=res.rule_version,
                    key=res.key,
                    status=RuleStatus.PASS,
                    applicable=res.applicable,
                    measure=res.measure,
                    limit=res.limit,
                    violation=0,
                    unit=res.unit,
                    reason_code=keep_reason,
                )
            )
        else:
            adjusted.append(
                make_result(
                    rule_id=res.rule_id,
                    rule_version=res.rule_version,
                    key=res.key,
                    status=RuleStatus.BREACH,
                    applicable=res.applicable,
                    measure=res.measure,
                    limit=res.limit,
                    violation=eff,
                    unit=res.unit,
                    reason_code=res.reason_code,
                )
            )
    return sorted_rule_results(adjusted)


def evaluate_state_rules(
    *,
    account: AccountState,
    metrics: AccountMetrics,
    book: InstrumentBook,
    ruleset: RuleSetDef,
    session: int,
    session_date: date,
    instrument_universe: Iterable[str] | None = None,
    issuer_universe: Iterable[str] | None = None,
    sector_universe: Iterable[str] | None = None,
    apply_baselines: bool = True,
) -> tuple[RuleResult, ...]:
    """Evaluate all hard state rules (R06-R18, R20) deterministically sorted by (rule_id, key)."""
    elig = evaluate_eligibility_rules(
        account=account,
        metrics=metrics,
        book=book,
        ruleset=ruleset,
        session_date=session_date,
        key_universe=instrument_universe,
    )
    inst_uni = set(instrument_universe or ())
    non_exempt_instr = [iid for iid in inst_uni if iid in book and not book[iid].instrument_exempt]
    non_exempt_issuers = [
        book[iid].issuer_id for iid in inst_uni if iid in book and not book[iid].issuer_exempt
    ]
    non_exempt_sectors = [
        book[iid].sector for iid in inst_uni if iid in book and not book[iid].issuer_exempt
    ]
    expo = evaluate_exposure_rules(
        account=account,
        metrics=metrics,
        ruleset=ruleset,
        issuer_universe=set(issuer_universe or ()) | set(non_exempt_issuers),
        sector_universe=set(sector_universe or ()) | set(non_exempt_sectors),
        instrument_universe=non_exempt_instr,
    )
    liq = evaluate_liquidity_rules(
        account=account,
        metrics=metrics,
        ruleset=ruleset,
        session=session,
    )
    dur = evaluate_r20_duration(
        account=account,
        metrics=metrics,
        ruleset=ruleset,
    )
    raw = sorted_rule_results([*elig, *expo, *liq, dur])
    if apply_baselines:
        return apply_grandfather_baselines(raw, account.grandfather_baseline, ruleset=ruleset)
    return raw


def evaluate_trade_rules(
    *,
    before_state: AccountState,
    after_state: AccountState,
    basket: TradeBasket,
    leg_values_paise: Mapping[str, int],
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    session: int,
    reserved_quantities: Mapping[str, int] | None = None,
    costs_config: Mapping[str, object] | None = None,
) -> tuple[RuleResult, ...]:
    """Evaluate hard trade rules R01, R02, R03, R04, R19, R23 deterministically."""
    r01 = evaluate_r01_no_shorting(
        before_state=before_state,
        after_state=after_state,
        basket=basket,
        ruleset=ruleset,
    )
    r02 = evaluate_r02_cash_non_negative(
        after_state=after_state,
        ruleset=ruleset,
    )
    r03 = evaluate_r03_lot_and_ticket(
        before_state=before_state,
        basket=basket,
        leg_values_paise=leg_values_paise,
        book=book,
        ruleset=ruleset,
    )
    r04 = evaluate_r04_tradable_and_price(
        basket=basket,
        book=book,
        snapshot=snapshot,
        ruleset=ruleset,
        session=session,
        costs_config=costs_config,
    )
    r19 = evaluate_r19_capacity(
        basket=basket,
        reserved_quantities=reserved_quantities,
        snapshot=snapshot,
        ruleset=ruleset,
    )
    r23 = evaluate_r23_profile_validity(
        account=before_state,
        ruleset=ruleset,
        session=session,
    )
    return sorted_rule_results([r01, r02, r03, *r04, r19, r23])
