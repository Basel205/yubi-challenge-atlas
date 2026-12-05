"""Non-authoritative advisory BUY-leg prefilter before liquidity clearing (Section 6.8)."""

from collections.abc import Mapping
from datetime import date

from atlas.compliance.cure_validation import is_cure_mode
from atlas.compliance.metrics import compute_account_metrics
from atlas.compliance.results import component_id
from atlas.compliance.rules.eligibility_rules import evaluate_eligibility_rules
from atlas.compliance.rules.trade_rules import (
    evaluate_r04_tradable_and_price,
    evaluate_r23_profile_validity,
)
from atlas.compliance.ruleset import effective_rule_limit, rule_enabled
from atlas.contracts.enums import Purpose, RuleStatus, Side
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot


def prefilter_basket(
    *,
    account: AccountState,
    basket: TradeBasket,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    session: int,
    session_date: date,
    costs_config: Mapping[str, object] | None = None,
) -> tuple[bool, tuple[str, ...]]:
    """Run non-authoritative prefilter rules (R04, R06-R10, R23, R24) before clearing (6.8).

    Returns (passed, failing_component_ids). Never mutates account or issues approvals.
    """
    failing: list[str] = []

    # R04 runs on all legs for status & price sanity
    r04_res = evaluate_r04_tradable_and_price(
        basket=basket,
        book=book,
        snapshot=snapshot,
        ruleset=ruleset,
        session=session,
        costs_config=costs_config,
    )
    for res in r04_res:
        if res.status in (RuleStatus.BREACH, RuleStatus.UNKNOWN):
            failing.append(component_id(res.rule_id, res.key))

    r23 = evaluate_r23_profile_validity(account=account, ruleset=ruleset, session=session)
    if r23.status in (RuleStatus.BREACH, RuleStatus.UNKNOWN):
        failing.append(component_id(r23.rule_id, r23.key))

    buy_ids = sorted(
        leg.instrument_id
        for leg in basket.legs
        if leg.side == Side.BUY and leg.instrument_id in book
    )
    if buy_ids:
        if is_cure_mode(account, basket) and basket.purpose not in (Purpose.CURE, Purpose.EXIT):
            failing.append("R24|")

        # Check BUY leg eligibility against R06-R10
        metrics = compute_account_metrics(
            account, book, snapshot, ruleset, session=session, costs_config=costs_config
        )
        # Overlay dummy positive quantities for BUY instruments in eligibility check
        temp_state = account.clone()
        for iid in buy_ids:
            if iid not in metrics.position_values:
                # Provide non-zero synthetic value so R06..R10 evaluate the candidate buy
                pass
        elig_res = evaluate_eligibility_rules(
            account=temp_state,
            metrics=metrics,
            book=book,
            ruleset=ruleset,
            session_date=session_date,
            key_universe=buy_ids,
        )
        # Check eligibility directly for R06..R10 on buy_ids (even when initial holding was 0)
        for res in elig_res:
            if res.key in buy_ids and res.status in (RuleStatus.BREACH, RuleStatus.UNKNOWN):
                failing.append(component_id(res.rule_id, res.key))

        # Check R06, R07, R08, R09, R10 on newly bought zero-held instruments
        prof = account.profile
        quotes = {q.instrument_id: q for q in snapshot.quotes}
        r08_def = rule_enabled(ruleset, "R08")
        r09_def = rule_enabled(ruleset, "R09")
        r08_lim = effective_rule_limit(r08_def, prof, ruleset) if r08_def is not None else None
        r09_lim = effective_rule_limit(r09_def, prof, ruleset) if r09_def is not None else None
        permitted_set = set(prof.permitted_asset_classes)
        excluded_issuers = set(prof.excluded_issuers)
        excluded_sectors = set(prof.excluded_sectors)
        for iid in buy_ids:
            inst = book[iid]
            q = quotes.get(iid)
            if inst.asset_class not in permitted_set:
                failing.append(component_id("R06", iid))
            if inst.issuer_id in excluded_issuers or inst.sector in excluded_sectors:
                failing.append(component_id("R07", iid))
            if inst.risk_level > prof.risk_tier:
                failing.append(component_id("R10", iid))
            if inst.rating_applicable and r08_lim is not None:
                r_ord = (
                    q.rating_ord
                    if (q is not None and q.rating_available_session <= session)
                    else None
                )
                if r_ord is None or r_ord > r08_lim:
                    failing.append(component_id("R08", iid))
            if r09_lim is not None and inst.maturity_date is not None:
                rem_days = (inst.maturity_date - session_date).days
                if rem_days > 0 and rem_days * 12 > r09_lim * 365:
                    failing.append(component_id("R09", iid))

    unique_fail = tuple(sorted(set(failing)))
    return len(unique_fail) == 0, unique_fail
