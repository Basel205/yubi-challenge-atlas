"""Edge cases of single rule functions, called directly.

Written to kill mutants that scenario tests leave alive: a NAV of exactly 0 or 1 paise, a
missing threshold, a missing quote, a one-paise shortfall, a zero-quantity position, a
grandfather baseline of 1, and the default valuation-age settings.
"""

import importlib
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest

from atlas.compliance.metrics import compute_account_metrics
from atlas.compliance.rules.exposure_rules import _eval_upper_ratio
from atlas.compliance.rules.liquidity_rules import evaluate_liquidity_rules
from atlas.compliance.rules.registry import apply_grandfather_baselines
from atlas.compliance.rules.risk_rules import (
    evaluate_r20_duration,
    evaluate_r21_cvar_soft,
    evaluate_r22_cost_budget_soft,
)
from atlas.compliance.rules.trade_rules import (
    _resolve_stale_config,
    evaluate_r01_no_shorting,
    evaluate_r02_cash_non_negative,
    evaluate_r03_lot_and_ticket,
    evaluate_r04_tradable_and_price,
    evaluate_r19_capacity,
)
from atlas.contracts.enums import RuleStatus, Side
from atlas.contracts.results import RuleResult
from atlas.contracts.trades import TradeLeg
from atlas.domain.valuation import DEFAULT_STALE_AFTER_SESSIONS

_DIFF = importlib.import_module("tests.differential.test_compliance_differential")
RS1, _RS2, COSTS = _DIFF._load_configs()
BOOK = _DIFF._make_book()
SNAP = _DIFF._make_snapshot(BOOK, session=10)


def _with_globals(**update: Any) -> Any:
    return RS1.model_copy(update={"globals": RS1.globals.model_copy(update=update)})


def _account(cash: int = 1_000_000, positions: dict[str, int] | None = None, **prof: Any) -> Any:
    return _DIFF._make_account(_DIFF._make_profile(**prof), cash_paise=cash, positions=positions)


def _metrics(account: Any, **update: Any) -> Any:
    m = compute_account_metrics(account, BOOK, SNAP, RS1, session=10, costs_config=COSTS)
    return replace(m, **update)


def _fields(r: RuleResult) -> tuple[Any, ...]:
    return r.status, r.measure, r.limit, r.violation


# Exposure helper: NAV boundaries and unknown data --------------------------------------


def _ratio(exposure: int, nav: int, *, unknown: bool = False) -> RuleResult:
    return _eval_upper_ratio(
        rule_id="R14",
        rule_version=1,
        key="K",
        exposure_paise=exposure,
        limit_bps=2_000,
        nav_paise=nav,
        data_unknown=unknown,
        ok_reason="R14.PASS",
        not_app_reason="R14.NOT_APPLICABLE",
        breach_reason="R14.INSTRUMENT_EXCEEDED",
        unknown_reason="R14.DATA_UNKNOWN",
    )


def test_exposure_unknown_limit_scales_with_positive_nav_only() -> None:
    assert _fields(_ratio(5, 1, unknown=True)) == (RuleStatus.UNKNOWN, None, 2_000, 0)
    assert _fields(_ratio(5, 0, unknown=True)) == (RuleStatus.UNKNOWN, None, 0, 0)
    assert _fields(_ratio(5, -7, unknown=True)) == (RuleStatus.UNKNOWN, None, 0, 0)


def test_exposure_with_non_positive_nav() -> None:
    assert _fields(_ratio(1, -7)) == (RuleStatus.BREACH, 10_000, 0, 10_000)
    assert _fields(_ratio(0, -7)) == (RuleStatus.PASS, 0, 0, 0)
    assert _fields(_ratio(1, 0)) == (RuleStatus.BREACH, 10_000, 0, 10_000)
    # One paise of NAV and above: the normal ratio path applies.
    assert _fields(_ratio(1, 5)) == (RuleStatus.PASS, 10_000, 10_000, 0)
    assert _fields(_ratio(1, 4)) == (RuleStatus.BREACH, 10_000, 8_000, 2_000)


# R16 liquidity and R20 duration: unknown data and NAV boundaries -------------------------


def _r16(account: Any, **metrics: Any) -> RuleResult:
    m = _metrics(account, **metrics)
    rs = _with_globals(global_min_liquid_bps=None)
    return next(
        r
        for r in evaluate_liquidity_rules(account=account, metrics=m, ruleset=rs, session=10)
        if r.rule_id == "R16"
    )


def test_r16_unknown_limit_and_non_positive_nav_upper() -> None:
    acct = _account(min_liquid_bps=1_000)
    assert _fields(_r16(acct, liquid_unknown=True, nav_upper_paise=1)) == (
        RuleStatus.UNKNOWN,
        None,
        1_000,
        0,
    )
    assert _r16(acct, liquid_unknown=True, nav_upper_paise=0).limit == 0
    assert _r16(acct, liquid_unknown=True, nav_upper_paise=-3).limit == 0
    low = _r16(acct, liquid_paise=0, nav_upper_paise=1)
    assert _fields(low) == (RuleStatus.BREACH, 0, 1_000, 1_000)
    assert _fields(_r16(acct, liquid_paise=2, nav_upper_paise=-3)) == (
        RuleStatus.PASS,
        20_000,
        0,
        0,
    )


def _r20(account: Any, **metrics: Any) -> RuleResult:
    rs = _with_globals(global_max_duration_milli=None)
    return evaluate_r20_duration(account=account, metrics=_metrics(account, **metrics), ruleset=rs)


def test_r20_unknown_limit_and_non_positive_nav() -> None:
    acct = _account(max_duration_milli=4_000)
    assert _fields(_r20(acct, duration_unknown=True, nav_paise=1)) == (
        RuleStatus.UNKNOWN,
        None,
        4_000,
        0,
    )
    assert _r20(acct, duration_unknown=True, nav_paise=0).limit == 0
    assert _r20(acct, duration_unknown=True, nav_paise=-3).limit == 0
    assert _fields(_r20(acct, durnum_paise_milli=1, nav_paise=-3)) == (RuleStatus.BREACH, 1, 0, 1)
    assert _fields(_r20(acct, durnum_paise_milli=0, nav_paise=-3)) == (RuleStatus.PASS, 0, 0, 0)
    assert _fields(_r20(acct, durnum_paise_milli=4_000, nav_paise=1)) == (
        RuleStatus.PASS,
        4_000,
        4_000,
        0,
    )


# Missing thresholds: an enabled rule with no limit anywhere is not applicable ------------


def test_r20_r21_r22_without_a_threshold_are_not_applicable() -> None:
    acct = _account(max_duration_milli=None, cvar_limit_bps=None, cost_budget_bps_per_year=None)
    rs = _with_globals(
        global_max_duration_milli=None, global_max_cvar_bps=None, global_cost_budget_bps=None
    )
    r20 = evaluate_r20_duration(account=acct, metrics=_metrics(acct), ruleset=rs)
    r21 = evaluate_r21_cvar_soft(account=acct, cvar_bps=10_000, ruleset=rs)
    acct.cum_cost_paise = 10**9
    r22 = evaluate_r22_cost_budget_soft(account=acct, ruleset=rs)
    for r in (r20, r21, r22):
        assert (r.status, r.applicable, r.limit) == (RuleStatus.PASS, False, None), r.rule_id


def test_r22_one_paise_of_nav_sum_uses_the_budget() -> None:
    acct = _account(cost_budget_bps_per_year=100)
    acct.cum_cost_paise = 0
    acct.nav_sum_paise = 1
    r = evaluate_r22_cost_budget_soft(account=acct, ruleset=RS1)
    assert _fields(r) == (RuleStatus.PASS, 0, 100, 0)


# Grandfather baselines --------------------------------------------------------------------


def _breach(violation: int) -> RuleResult:
    return RuleResult(
        rule_id="R14",
        rule_version=1,
        key="INS_GSEC",
        status=RuleStatus.BREACH,
        applicable=True,
        measure=10,
        limit=5,
        violation=violation,
        unit="paise_bps",
        reason_code="R14.INSTRUMENT_EXCEEDED",
    )


@pytest.mark.parametrize(
    ("base", "violation", "expected"),
    [
        (1, 3, (RuleStatus.BREACH, 2)),
        (1, 1, (RuleStatus.PASS, 0)),
        (0, 3, (RuleStatus.BREACH, 3)),
        # A zero baseline leaves even a zero-violation breach untouched.
        (0, 0, (RuleStatus.BREACH, 0)),
    ],
)
def test_grandfather_baseline_of_one_paise_is_subtracted(
    base: int, violation: int, expected: tuple[RuleStatus, int]
) -> None:
    (r,) = apply_grandfather_baselines([_breach(violation)], {"R14|INS_GSEC": base}, ruleset=RS1)
    assert (r.status, r.violation) == expected


# Trade rules --------------------------------------------------------------------------------


def _basket(*legs: TradeLeg, account: Any = None) -> Any:
    return _DIFF._make_basket(account or _account(), SNAP, legs)


def _leg(iid: str, qty: int, side: Side = Side.BUY) -> TradeLeg:
    return TradeLeg(instrument_id=iid, side=side, quantity=qty, limit_price=Decimal("100"))


def test_stale_config_defaults() -> None:
    assert _resolve_stale_config(None) == (dict(DEFAULT_STALE_AFTER_SESSIONS), 20)
    assert _resolve_stale_config({}) == (dict(DEFAULT_STALE_AFTER_SESSIONS), 20)
    assert _resolve_stale_config({"max_valuation_age_sessions": 7})[1] == 7


def test_r01_zero_and_negative_positions_after_the_trade() -> None:
    before = _account(positions={"INS_GSEC": 10})
    after = before.clone()
    basket = _basket(_leg("INS_GSEC", 10, Side.SELL), account=before)
    after.positions["INS_GSEC"].quantity = 0
    ok = evaluate_r01_no_shorting(
        before_state=before, after_state=after, basket=basket, ruleset=RS1
    )
    assert ok.status == RuleStatus.PASS
    after.positions["INS_GSEC"].quantity = -1
    bad = evaluate_r01_no_shorting(
        before_state=before, after_state=after, basket=basket, ruleset=RS1
    )
    assert bad.status == RuleStatus.BREACH


def test_r02_one_paise_overdraft_breaches() -> None:
    acct = _account(cash=-1)
    r = evaluate_r02_cash_non_negative(after_state=acct, ruleset=RS1)
    assert (r.status, r.violation) == (RuleStatus.BREACH, 1)
    assert evaluate_r02_cash_non_negative(after_state=_account(cash=0), ruleset=RS1).status == (
        RuleStatus.PASS
    )


def _r03(*legs: TradeLeg, values: dict[str, int], book: Any = BOOK) -> RuleResult:
    before = _account()
    return evaluate_r03_lot_and_ticket(
        before_state=before,
        basket=_basket(*legs, account=before),
        leg_values_paise=values,
        book=book,
        ruleset=RS1,
    )


def test_r03_unknown_instrument_fails_closed() -> None:
    r = _r03(_leg("INS_NOPE", 1), values={})
    assert (r.status, r.reason_code) == (RuleStatus.BREACH, "R03.DATA_UNKNOWN")
    assert (r.measure, r.limit, r.violation) == (0, 0, 1)


def test_r03_lot_breach_with_a_one_paise_ticket_shortfall() -> None:
    # Two off-lot legs (lot size 10) and one leg one paise short of its minimum ticket.
    values = {"INS_GSEC": 99_999, "INS_TBILL": 200_000}
    r = _r03(_leg("INS_GSEC", 5), _leg("INS_TBILL", 5), values=values)
    assert (r.reason_code, r.measure, r.violation) == ("R03.LOT_SIZE", 2, 1)


def test_r04_and_r19_without_a_quote_are_unknown() -> None:
    snap = _DIFF._make_snapshot(BOOK, session=10, omit_ids={"INS_GSEC"})
    basket = _basket(_leg("INS_GSEC", 10))
    (r04,) = evaluate_r04_tradable_and_price(
        basket=basket, book=BOOK, snapshot=snap, ruleset=RS1, session=10, costs_config=COSTS
    )
    assert (r04.status, r04.limit, r04.reason_code) == (
        RuleStatus.UNKNOWN,
        0,
        "R04.PRICE_UNUSABLE",
    )
    r19 = evaluate_r19_capacity(basket=basket, reserved_quantities=None, snapshot=snap, ruleset=RS1)
    assert (r19.status, r19.limit, r19.reason_code) == (RuleStatus.UNKNOWN, 0, "R19.DATA_UNKNOWN")


@pytest.mark.parametrize(("price", "usable"), [("0", False), ("1", True), ("0.000001", True)])
def test_r04_price_must_be_strictly_positive(price: str, usable: bool) -> None:
    snap = _DIFF._make_snapshot(
        BOOK,
        session=10,
        overrides={"INS_GSEC": {"dirty_price": Decimal(price), "clean_price": Decimal(price)}},
    )
    (r04,) = evaluate_r04_tradable_and_price(
        basket=_basket(_leg("INS_GSEC", 10)),
        book=BOOK,
        snapshot=snap,
        ruleset=RS1,
        session=10,
        costs_config=COSTS,
    )
    assert (r04.status == RuleStatus.PASS) is usable


def test_r19_unreserved_instrument_allows_nothing() -> None:
    basket = _basket(_leg("INS_BOND_AAA", 1))
    r = evaluate_r19_capacity(basket=basket, reserved_quantities={}, snapshot=SNAP, ruleset=RS1)
    assert (r.status, r.violation) == (RuleStatus.BREACH, 1)
    r = evaluate_r19_capacity(
        basket=basket, reserved_quantities={"INS_BOND_AAA": 1}, snapshot=SNAP, ruleset=RS1
    )
    assert r.status == RuleStatus.PASS


def test_r08_held_instrument_without_a_quote_is_unknown() -> None:
    acct = _account(positions={"INS_BOND_AAA": 10}, min_rating_ord=6)
    snap = _DIFF._make_snapshot(BOOK, session=10, omit_ids={"INS_BOND_AAA"})
    prod, _ = _DIFF._run_both_state(BOOK, acct, snap, RS1, COSTS)
    r08 = next(r for r in prod.results if r.rule_id == "R08" and r.key == "INS_BOND_AAA")
    assert r08.status == RuleStatus.UNKNOWN


def test_r03_ticket_measure_counts_only_legs_below_their_ticket() -> None:
    # Leg A one paise short of its 100_000 ticket, leg B exactly at it: only A is reported.
    values = {"INS_GSEC": 99_999, "INS_TBILL": 100_000}
    r = _r03(_leg("INS_GSEC", 10), _leg("INS_TBILL", 10), values=values)
    assert (r.reason_code, r.measure, r.limit, r.violation) == (
        "R03.MIN_TICKET",
        99_999,
        100_000,
        1,
    )


def test_r03_non_positive_lot_size_fails_closed() -> None:
    # The schema forbids lot_size 0; model_copy skips validation, as corrupted data would.
    insts = [
        i.model_copy(update={"lot_size": 0}) if k == "INS_GSEC" else i
        for k, i in BOOK.instruments.items()
    ]
    book = type(BOOK).from_instruments(insts)
    r = _r03(_leg("INS_GSEC", 10), values={"INS_GSEC": 200_000}, book=book)
    assert (r.status, r.reason_code) == (RuleStatus.BREACH, "R03.DATA_UNKNOWN")
