"""Trade-phase and execution pre-check compliance rules: R01, R02, R03, R04, R19, R23."""

from collections.abc import Mapping

from atlas.compliance.results import make_result, sorted_rule_results
from atlas.compliance.ruleset import rule_enabled
from atlas.contracts.enums import InstrumentStatus, PriceState, RuleStatus, Side
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.results import RuleResult
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket
from atlas.data_quality.price_validation import effective_price_state
from atlas.domain.account import AccountState
from atlas.domain.market import MarketSnapshot
from atlas.domain.valuation import DEFAULT_STALE_AFTER_SESSIONS


def _resolve_stale_config(
    costs_config: Mapping[str, object] | None,
) -> tuple[dict[str, int], int]:
    if costs_config is None:
        return dict(DEFAULT_STALE_AFTER_SESSIONS), 20
    raw_stale = costs_config.get("stale_after_sessions")
    stale_map = (
        {str(k): int(str(v)) for k, v in raw_stale.items()}
        if isinstance(raw_stale, Mapping)
        else dict(DEFAULT_STALE_AFTER_SESSIONS)
    )
    max_age = int(str(costs_config.get("max_valuation_age_sessions", 20)))
    return stale_map, max_age


def evaluate_r01_no_shorting(
    *,
    before_state: AccountState,
    after_state: AccountState,
    basket: TradeBasket,
    ruleset: RuleSetDef,
) -> RuleResult:
    """R01: No shorting; every SELL <= held quantity and post-trade holdings >= 0."""
    rdef = rule_enabled(ruleset, "R01")
    ver = rdef.version if rdef is not None else ruleset.version
    if rdef is None:
        return make_result(
            rule_id="R01",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="count",
            reason_code="R01.PASS",
        )

    short_legs = 0
    for leg in basket.legs:
        if leg.side == Side.SELL:
            held_pos = before_state.positions.get(leg.instrument_id)
            held_qty = held_pos.quantity if held_pos is not None else 0
            if leg.quantity > held_qty:
                short_legs += 1
    for pos in after_state.positions.values():
        if pos.quantity < 0:
            short_legs += 1

    if short_legs > 0:
        return make_result(
            rule_id="R01",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=short_legs,
            limit=0,
            violation=short_legs,
            unit="count",
            reason_code="R01.SHORT_SELL",
        )
    return make_result(
        rule_id="R01",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=0,
        limit=0,
        violation=0,
        unit="count",
        reason_code="R01.PASS",
    )


def evaluate_r02_cash_non_negative(
    *,
    after_state: AccountState,
    ruleset: RuleSetDef,
) -> RuleResult:
    """R02: Candidate post-trade cash_paise must be >= 0."""
    rdef = rule_enabled(ruleset, "R02")
    ver = rdef.version if rdef is not None else ruleset.version
    if rdef is None:
        return make_result(
            rule_id="R02",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="paise",
            reason_code="R02.PASS",
        )

    cash = after_state.cash_paise
    if cash < 0:
        return make_result(
            rule_id="R02",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=cash,
            limit=0,
            violation=-cash,
            unit="paise",
            reason_code="R02.INSUFFICIENT_CASH",
        )
    return make_result(
        rule_id="R02",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=cash,
        limit=0,
        violation=0,
        unit="paise",
        reason_code="R02.PASS",
    )


def evaluate_r03_lot_and_ticket(
    *,
    before_state: AccountState,
    basket: TradeBasket,
    leg_values_paise: Mapping[str, int],
    book: InstrumentBook,
    ruleset: RuleSetDef,
) -> RuleResult:
    """R03: Lot size and minimum ticket; full-position SELL is exempt from both (6.5)."""
    rdef = rule_enabled(ruleset, "R03")
    ver = rdef.version if rdef is not None else ruleset.version
    if rdef is None:
        return make_result(
            rule_id="R03",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="paise",
            reason_code="R03.PASS",
        )

    for leg in basket.legs:
        if leg.instrument_id not in book:
            return make_result(
                rule_id="R03",
                rule_version=ver,
                key="",
                status=RuleStatus.BREACH,
                applicable=True,
                measure=0,
                limit=0,
                violation=1,
                unit="paise",
                reason_code="R03.DATA_UNKNOWN",
            )
        inst = book[leg.instrument_id]
        if leg.side == Side.SELL:
            pos = before_state.positions.get(leg.instrument_id)
            if pos is not None and leg.quantity == pos.quantity:
                continue  # Whole-position SELL liquidation exempt from both

        if inst.lot_size <= 0:
            return make_result(
                rule_id="R03",
                rule_version=ver,
                key="",
                status=RuleStatus.BREACH,
                applicable=True,
                measure=leg.quantity,
                limit=inst.lot_size,
                violation=1,
                unit="paise",
                reason_code="R03.DATA_UNKNOWN",
            )
        if leg.quantity % inst.lot_size != 0:
            return make_result(
                rule_id="R03",
                rule_version=ver,
                key="",
                status=RuleStatus.BREACH,
                applicable=True,
                measure=leg.quantity,
                limit=inst.lot_size,
                violation=leg.quantity % inst.lot_size,
                unit="paise",
                reason_code="R03.LOT_SIZE",
            )
        if leg.instrument_id in leg_values_paise:
            lval = leg_values_paise[leg.instrument_id]
            if lval < inst.min_ticket_paise:
                return make_result(
                    rule_id="R03",
                    rule_version=ver,
                    key="",
                    status=RuleStatus.BREACH,
                    applicable=True,
                    measure=lval,
                    limit=inst.min_ticket_paise,
                    violation=inst.min_ticket_paise - lval,
                    unit="paise",
                    reason_code="R03.MIN_TICKET",
                )

    return make_result(
        rule_id="R03",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=0,
        limit=0,
        violation=0,
        unit="paise",
        reason_code="R03.PASS",
    )


def evaluate_r04_tradable_and_price(
    *,
    basket: TradeBasket,
    book: InstrumentBook,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    session: int,
    costs_config: Mapping[str, object] | None = None,
) -> tuple[RuleResult, ...]:
    """R04 [instrument]: Status must be ACTIVE on both sides; FRESH positive dirty_price."""
    rdef = rule_enabled(ruleset, "R04")
    ver = rdef.version if rdef is not None else ruleset.version
    stale_map, max_age = _resolve_stale_config(costs_config)
    quotes = {q.instrument_id: q for q in snapshot.quotes}

    results: list[RuleResult] = []
    for leg in sorted(basket.legs, key=lambda entry: entry.instrument_id):
        iid = leg.instrument_id
        if rdef is None:
            results.append(
                make_result(
                    rule_id="R04",
                    rule_version=ver,
                    key=iid,
                    status=RuleStatus.PASS,
                    applicable=False,
                    measure=None,
                    limit=None,
                    violation=0,
                    unit="count",
                    reason_code="R04.PASS",
                )
            )
            continue

        if iid not in book or book.is_quarantined(iid):
            results.append(
                make_result(
                    rule_id="R04",
                    rule_version=ver,
                    key=iid,
                    status=RuleStatus.BREACH,
                    applicable=True,
                    measure=1,
                    limit=0,
                    violation=1,
                    unit="count",
                    reason_code="R04.INSTRUMENT_NOT_TRADABLE",
                )
            )
            continue

        inst = book[iid]
        quote = quotes.get(iid)
        if quote is None:
            results.append(
                make_result(
                    rule_id="R04",
                    rule_version=ver,
                    key=iid,
                    status=RuleStatus.UNKNOWN,
                    applicable=True,
                    measure=None,
                    limit=0,
                    violation=0,
                    unit="count",
                    reason_code="R04.PRICE_UNUSABLE",
                )
            )
            continue

        if quote.status != InstrumentStatus.ACTIVE:
            results.append(
                make_result(
                    rule_id="R04",
                    rule_version=ver,
                    key=iid,
                    status=RuleStatus.BREACH,
                    applicable=True,
                    measure=1,
                    limit=0,
                    violation=1,
                    unit="count",
                    reason_code="R04.INSTRUMENT_NOT_TRADABLE",
                )
            )
            continue

        stale_after = stale_map.get(str(inst.asset_class), max_age)
        eff_pstate = effective_price_state(
            quote,
            session=session,
            stale_after_sessions=stale_after,
            max_valuation_age_sessions=max_age,
        )
        if eff_pstate != PriceState.FRESH or quote.dirty_price is None or quote.dirty_price <= 0:
            results.append(
                make_result(
                    rule_id="R04",
                    rule_version=ver,
                    key=iid,
                    status=RuleStatus.UNKNOWN,
                    applicable=True,
                    measure=None,
                    limit=0,
                    violation=0,
                    unit="count",
                    reason_code="R04.PRICE_UNUSABLE",
                )
            )
            continue

        results.append(
            make_result(
                rule_id="R04",
                rule_version=ver,
                key=iid,
                status=RuleStatus.PASS,
                applicable=True,
                measure=0,
                limit=0,
                violation=0,
                unit="count",
                reason_code="R04.PASS",
            )
        )

    return sorted_rule_results(results)


def evaluate_r19_capacity(
    *,
    basket: TradeBasket,
    reserved_quantities: Mapping[str, int] | None,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
) -> RuleResult:
    """R19: Verify leg quantity <= reserved quantity (or market capacity if unreserved check)."""
    rdef = rule_enabled(ruleset, "R19")
    ver = rdef.version if rdef is not None else ruleset.version
    if rdef is None:
        return make_result(
            rule_id="R19",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="count",
            reason_code="R19.PASS",
        )

    quotes = {q.instrument_id: q for q in snapshot.quotes}
    exceed_legs = 0
    for leg in basket.legs:
        q = quotes.get(leg.instrument_id)
        if q is None:
            return make_result(
                rule_id="R19",
                rule_version=ver,
                key="",
                status=RuleStatus.UNKNOWN,
                applicable=True,
                measure=None,
                limit=0,
                violation=0,
                unit="count",
                reason_code="R19.DATA_UNKNOWN",
            )
        if reserved_quantities is not None:
            allowed = reserved_quantities.get(leg.instrument_id, 0)
        else:
            allowed = q.capacity_buy_units if leg.side == Side.BUY else q.capacity_sell_units
        if leg.quantity > allowed:
            exceed_legs += 1

    if exceed_legs > 0:
        return make_result(
            rule_id="R19",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=exceed_legs,
            limit=0,
            violation=exceed_legs,
            unit="count",
            reason_code="R19.CAPACITY_EXCEEDED",
        )
    return make_result(
        rule_id="R19",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=0,
        limit=0,
        violation=0,
        unit="count",
        reason_code="R19.PASS",
    )


def evaluate_r23_profile_validity(
    *,
    account: AccountState,
    ruleset: RuleSetDef,
    session: int,
) -> RuleResult:
    """R23: Verify active profile effective window covers session (GAP-018)."""
    rdef = rule_enabled(ruleset, "R23")
    ver = rdef.version if rdef is not None else ruleset.version
    if rdef is None:
        return make_result(
            rule_id="R23",
            rule_version=ver,
            key="",
            status=RuleStatus.PASS,
            applicable=False,
            measure=None,
            limit=None,
            violation=0,
            unit="count",
            reason_code="R23.PASS",
        )

    p = account.profile
    valid = p.effective_from_session <= session and (
        p.valid_until_session is None or session <= p.valid_until_session
    )
    if not valid:
        return make_result(
            rule_id="R23",
            rule_version=ver,
            key="",
            status=RuleStatus.BREACH,
            applicable=True,
            measure=1,
            limit=0,
            violation=1,
            unit="count",
            reason_code="R23.PROFILE_INVALID",
        )
    return make_result(
        rule_id="R23",
        rule_version=ver,
        key="",
        status=RuleStatus.PASS,
        applicable=True,
        measure=0,
        limit=0,
        violation=0,
        unit="count",
        reason_code="R23.PASS",
    )
