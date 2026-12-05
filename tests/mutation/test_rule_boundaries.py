"""Exact-boundary tests for the compliance rules (spec 6.5), written against mutation survivors.

Each test pins one comparison, window or measure at the value where it changes outcome, so a
``<``/``<=`` swap, an off-by-one constant or a dropped condition in ``atlas.compliance.rules``
changes a result here. Where possible both the production engine and the clean-room reference
are run (``_run_both_*`` asserts they agree) and the expected value is stated explicitly.
"""

import importlib
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from atlas.compliance.rules.lifecycle_rules import (
    breach_deadline_for_profile,
    evaluate_r25_escalation,
)
from atlas.compliance.rules.risk_rules import (
    evaluate_r21_cvar_soft,
    evaluate_r22_cost_budget_soft,
)
from atlas.contracts.clients import ScheduledWithdrawal
from atlas.contracts.enums import BreachOrigin, ComplianceState, OnChange, RuleStatus, Side
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeLeg

# The differential suite's builders and its prod-versus-reference runner (imported by name so
# mypy does not see the test file under two module names).
_DIFF = importlib.import_module("tests.differential.test_compliance_differential")
_load_configs = _DIFF._load_configs
_make_account = _DIFF._make_account
_make_book = _DIFF._make_book
_make_profile = _DIFF._make_profile
_make_snapshot = _DIFF._make_snapshot
_run_both_state = _DIFF._run_both_state
_run_both_basket = _DIFF._run_both_basket
_make_basket = _DIFF._make_basket

RS1, RS2, COSTS = _load_configs()
BOOK = _make_book()


def _with_rule(ruleset: RuleSetDef, rule_id: str, **update: Any) -> RuleSetDef:
    rules = tuple(r.model_copy(update=update) if r.id == rule_id else r for r in ruleset.rules)
    return ruleset.model_copy(update={"rules": rules})


# R25 escalation timer ----------------------------------------------------------------------


def _r25(
    *,
    session: int,
    since: int | None,
    ruleset: RuleSetDef = RS1,
    failing: tuple[str, ...] = ("R14",),
    origin: BreachOrigin | None = BreachOrigin.MARKET_INDUCED,
    state: ComplianceState = ComplianceState.BREACH_DETECTED,
    in_breach: bool = True,
    cure_window: int = 10,
    exit_deadline: int = 20,
) -> tuple[RuleStatus, object, object, int]:
    profile = _make_profile(cure_window_sessions=cure_window, exit_deadline_sessions=exit_deadline)
    account = _make_account(profile, compliance_state=state, breach_since_session=since)
    r = evaluate_r25_escalation(
        account=account,
        ruleset=ruleset,
        session=session,
        in_breach_states=in_breach,
        failing_rule_ids=failing,
        origin=origin,
    )
    return r.status, r.measure, r.limit, r.violation


@pytest.mark.parametrize(
    ("elapsed", "status", "violation"),
    [(9, RuleStatus.PASS, 0), (10, RuleStatus.PASS, 0), (11, RuleStatus.BREACH, 1)],
)
def test_r25_escalates_only_when_elapsed_strictly_exceeds_the_window(
    elapsed: int, status: RuleStatus, violation: int
) -> None:
    got = _r25(session=100 + elapsed, since=100)
    assert got == (status, elapsed, 10, violation)


def test_r25_counts_from_breach_start_and_never_negative() -> None:
    assert _r25(session=100, since=None) == (RuleStatus.PASS, 0, 10, 0)
    assert _r25(session=100, since=105) == (RuleStatus.PASS, 0, 10, 0)
    assert _r25(session=125, since=110)[0:2] == (RuleStatus.BREACH, 15)


@pytest.mark.parametrize(
    "state",
    [ComplianceState.COMPLIANT, ComplianceState.AT_RISK],
)
def test_r25_passes_outside_breach_states(state: ComplianceState) -> None:
    status, measure, limit, violation = _r25(session=200, since=100, state=state)
    assert (status, measure, limit, violation) == (RuleStatus.PASS, 0, 10, 0)


def test_r25_passes_when_the_sweep_says_not_in_breach() -> None:
    assert _r25(session=200, since=100, in_breach=False) == (RuleStatus.PASS, 0, 10, 0)


@pytest.mark.parametrize(
    "state",
    [
        ComplianceState.BREACH_DETECTED,
        ComplianceState.CURING,
        ComplianceState.INFEASIBLE,
        ComplianceState.ESCALATED,
    ],
)
def test_r25_runs_in_every_breach_state(state: ComplianceState) -> None:
    assert _r25(session=111, since=100, state=state)[0] == RuleStatus.BREACH


def test_r25_disabled_is_not_applicable() -> None:
    rs = _with_rule(RS1, "R25", enabled=False)
    profile = _make_profile()
    account = _make_account(
        profile, compliance_state=ComplianceState.BREACH_DETECTED, breach_since_session=0
    )
    r = evaluate_r25_escalation(
        account=account,
        ruleset=rs,
        session=500,
        in_breach_states=True,
        failing_rule_ids=("R14",),
        origin=BreachOrigin.MARKET_INDUCED,
    )
    assert (r.status, r.applicable, r.measure, r.limit) == (RuleStatus.PASS, False, None, None)


def test_exit_deadline_applies_to_exit_rules_when_rule_induced_or_r06_r07() -> None:
    profile = _make_profile(cure_window_sessions=10, exit_deadline_sessions=20)

    def deadline(rs: RuleSetDef, failing: tuple[str, ...], origin: BreachOrigin | None) -> int:
        return breach_deadline_for_profile(
            profile=profile, ruleset=rs, failing_rule_ids=failing, origin=origin
        )

    # R06 and R07 are EXIT rules: the exit deadline applies whatever the origin.
    assert deadline(RS1, ("R06",), BreachOrigin.MARKET_INDUCED) == 20
    assert deadline(RS1, ("R07",), None) == 20
    # R14 is GRANDFATHER: the cure window applies, even when rule-induced.
    assert deadline(RS1, ("R14",), BreachOrigin.RULE_INDUCED) == 10
    # An EXIT rule other than R06/R07 needs a rule-induced origin.
    rs = _with_rule(RS1, "R14", on_change=OnChange.EXIT)
    assert deadline(rs, ("R14",), BreachOrigin.MARKET_INDUCED) == 10
    assert deadline(rs, ("R14",), BreachOrigin.RULE_INDUCED) == 20
    # A rule id the ruleset does not know is ignored.
    assert deadline(RS1, ("R99",), BreachOrigin.RULE_INDUCED) == 10


def test_rule_level_windows_override_the_profile_and_the_shortest_wins() -> None:
    profile = _make_profile(cure_window_sessions=10, exit_deadline_sessions=20)
    rs = _with_rule(_with_rule(RS1, "R14", cure_window_sessions=4), "R13", cure_window_sessions=6)
    got = breach_deadline_for_profile(
        profile=profile, ruleset=rs, failing_rule_ids=("R13", "R14"), origin=None
    )
    assert got == 4
    rs = _with_rule(
        _with_rule(RS1, "R06", exit_deadline_sessions=7), "R07", exit_deadline_sessions=3
    )
    got = breach_deadline_for_profile(
        profile=profile, ruleset=rs, failing_rule_ids=("R06", "R07"), origin=None
    )
    assert got == 3
    # Exit windows are not used for a cure deadline, and cure windows not for an exit deadline.
    rs = _with_rule(RS1, "R14", exit_deadline_sessions=2)
    assert (
        breach_deadline_for_profile(
            profile=profile, ruleset=rs, failing_rule_ids=("R14",), origin=None
        )
        == 10
    )
    rs = _with_rule(RS1, "R06", cure_window_sessions=2)
    assert (
        breach_deadline_for_profile(
            profile=profile, ruleset=rs, failing_rule_ids=("R06",), origin=None
        )
        == 20
    )


# R17 liquidity coverage --------------------------------------------------------------------


def _r17(withdrawals: tuple[tuple[int, int, int], ...], cash: int = 1_000_000) -> tuple[Any, ...]:
    """R17 (status, measure, limit) for a cash-only account at session 10, coverage 21."""
    profile = _make_profile(
        liquidity_coverage_sessions=21,
        scheduled_withdrawals=tuple(
            ScheduledWithdrawal(session=s, amount_paise=a, available_session=av)
            for s, a, av in withdrawals
        ),
    )
    account = _make_account(profile, cash_paise=cash)
    prod, _ = _run_both_state(BOOK, account, _make_snapshot(BOOK, session=10), RS1, COSTS)
    r = next(x for x in prod.results if x.rule_id == "R17")
    return r.status, r.measure, r.limit


def test_r17_counts_only_withdrawals_inside_the_coverage_window() -> None:
    # Due after this session and no later than session + coverage; already announced.
    assert _r17(((11, 5, 10),))[1] == 5
    assert _r17(((31, 5, 10),))[1] == 5
    assert _r17(((32, 5, 10),))[1] == 0  # beyond the window
    assert _r17(((10, 5, 10),))[1] == 0  # due this session: already a flow, not an obligation
    assert _r17(((31, 5, 11),))[1] == 0  # not yet announced
    assert _r17(((31, 5, 0),))[1] == 5


def test_r17_breaches_only_when_obligations_exceed_liquid_assets() -> None:
    assert _r17(((20, 1_000_000, 10),)) == (RuleStatus.PASS, 1_000_000, 1_000_000)
    status, measure, limit = _r17(((20, 1_000_001, 10),))
    assert (status, measure, limit) == (RuleStatus.BREACH, 1_000_001, 1_000_000)
    assert _r17(((20, 600_000, 10), (25, 400_001, 5)))[0] == RuleStatus.BREACH


# Helpers for state-rule components --------------------------------------------------------


def _component(results: Any, rule_id: str, key: str = "") -> Any:
    return next(r for r in results if r.rule_id == rule_id and r.key == key)


def _state(
    account: Any, *, ruleset: RuleSetDef = RS1, session_date: Any = None, **snap: Any
) -> Any:
    kwargs: dict[str, Any] = {}
    if session_date is not None:
        kwargs["session_date"] = session_date
    prod, _ = _run_both_state(
        BOOK, account, _make_snapshot(BOOK, session=10, **snap), ruleset, COSTS, **kwargs
    )
    return prod


def _with_globals(ruleset: RuleSetDef, **update: Any) -> RuleSetDef:
    return ruleset.model_copy(update={"globals": ruleset.globals.model_copy(update=update)})


# R09 remaining tenor: breach iff remaining_days * 12 > max_tenor_months * 365 ---------------


@pytest.mark.parametrize(("extra_days", "status"), [(-1, "PASS"), (0, "PASS"), (1, "BREACH")])
def test_r09_tenor_boundary_is_exact(extra_days: int, status: str) -> None:
    # INS_BOND_A matures 2029-06-01. 1095 remaining days * 12 == 36 months * 365.
    maturity = date(2029, 6, 1)
    session_date = maturity - timedelta(days=1095 + extra_days)
    profile = _make_profile(max_tenor_months=36)
    account = _make_account(profile, cash_paise=9_000_000, positions={"INS_BOND_A": 10})
    r = _component(_state(account, session_date=session_date).results, "R09", "INS_BOND_A")
    assert r.status == RuleStatus(status)
    assert r.violation == (r.measure if status == "BREACH" else 0)


def test_r09_ignores_a_holding_on_or_after_its_maturity_date() -> None:
    profile = _make_profile(max_tenor_months=1)
    account = _make_account(profile, cash_paise=9_000_000, positions={"INS_BOND_A": 10})
    for d in (date(2029, 6, 1), date(2029, 6, 2)):
        r = _component(_state(account, session_date=d).results, "R09", "INS_BOND_A")
        assert r.status == RuleStatus.PASS
    r = _component(_state(account, session_date=date(2029, 5, 31)).results, "R09", "INS_BOND_A")
    assert r.status == RuleStatus.PASS  # 1 day * 12 <= 1 month * 365
    r = _component(_state(account, session_date=date(2029, 4, 1)).results, "R09", "INS_BOND_A")
    assert r.status == RuleStatus.BREACH


def test_rules_without_any_threshold_are_not_applicable_per_key() -> None:
    """No profile or global threshold: every component is PASS, not applicable, keyed as usual."""
    rs = _with_globals(
        RS1,
        global_min_rating_ord=None,
        global_max_tenor_months=None,
        global_min_liquid_bps=None,
        global_max_issuer_bps=None,
        global_max_sector_bps=None,
        global_max_instrument_bps=None,
    )
    profile = _make_profile(
        min_rating_ord=None,
        max_tenor_months=None,
        min_liquid_bps=None,
        max_issuer_bps=None,
        max_sector_bps=None,
        max_instrument_bps=None,
    )
    account = _make_account(profile, cash_paise=1_000_000, positions={"INS_NCD_BBB": 90})
    results = _state(account, ruleset=rs).results
    for rid in ("R08", "R09", "R12", "R13", "R14", "R16"):
        comps = [r for r in results if r.rule_id == rid]
        assert comps, rid
        for r in comps:
            assert (r.status, r.applicable, r.violation) == (RuleStatus.PASS, False, 0), r
    assert _component(results, "R08", "INS_NCD_BBB").reason_code == "R08.NOT_APPLICABLE"


# R08 rating: a rating is used only from the session it is published ----------------------


def test_r08_uses_a_rating_only_once_it_is_published() -> None:
    profile = _make_profile(min_rating_ord=6)
    account = _make_account(profile, cash_paise=9_000_000, positions={"INS_BOND_AAA": 10})
    worse = {"rating_ord": 9}
    published = _state(
        account, overrides={"INS_BOND_AAA": {**worse, "rating_available_session": 10}}
    )
    assert _component(published.results, "R08", "INS_BOND_AAA").status == RuleStatus.BREACH
    later = _state(account, overrides={"INS_BOND_AAA": {**worse, "rating_available_session": 11}})
    # Not yet published: no usable rating, so the component is UNKNOWN (fail closed).
    assert _component(later.results, "R08", "INS_BOND_AAA").status == RuleStatus.UNKNOWN


# NAV exactly zero: cap rules with exposure and a non-positive NAV ------------------------


def test_exposure_and_duration_rules_with_nav_exactly_zero() -> None:
    profile = _make_profile()
    value = 10 * 100_000  # 10 units of INS_BOND_A at 100 per 100 face
    account = _make_account(profile, cash_paise=-value, positions={"INS_BOND_A": 10})
    results = _state(account).results
    for rid, key in (("R12", "ISS_A"), ("R13", "FINANCE"), ("R14", "INS_BOND_A"), ("R20", "")):
        r = _component(results, rid, key)
        assert r.status == RuleStatus.BREACH, rid
        assert r.violation > 0, rid
    empty = _make_account(profile, cash_paise=0)
    results = _state(empty).results
    assert _component(results, "R16", "").status == RuleStatus.PASS
    assert _component(results, "R20", "").status == RuleStatus.PASS


# R20 duration: DURNUM <= max_duration_milli * NAV ----------------------------------------


@pytest.mark.parametrize(("limit", "status"), [(4001, "PASS"), (4000, "PASS"), (3999, "BREACH")])
def test_r20_duration_boundary_is_exact(limit: int, status: str) -> None:
    # All in INS_GSEC (modified duration 4000 milli-years): DURNUM == 4000 * NAV.
    profile = _make_profile(max_duration_milli=limit)
    rs = _with_globals(RS1, global_max_duration_milli=None)
    account = _make_account(profile, cash_paise=0, positions={"INS_GSEC": 100})
    r = _component(_state(account, ruleset=rs).results, "R20")
    assert r.status == RuleStatus(status)
    assert r.violation == max(0, r.measure - r.limit)
    if status == "BREACH":
        assert r.violation == r.measure // 4000


# R21 CVaR and R22 cost budget (soft, evaluated by the risk agent) ------------------------


def test_r21_cvar_boundary_is_exact() -> None:
    account = _make_account(_make_profile(cvar_limit_bps=600))
    rs = _with_globals(RS1, global_max_cvar_bps=None)

    def r21(cvar: int | None) -> tuple[Any, ...]:
        r = evaluate_r21_cvar_soft(account=account, cvar_bps=cvar, ruleset=rs)
        return r.status, r.measure, r.limit, r.violation

    assert r21(599) == (RuleStatus.PASS, 599, 600, 0)
    assert r21(600) == (RuleStatus.PASS, 600, 600, 0)
    assert r21(601) == (RuleStatus.BREACH, 601, 600, 1)
    assert r21(None) == (RuleStatus.UNKNOWN, None, 600, 0)
    stricter = _with_globals(RS1, global_max_cvar_bps=500)
    assert evaluate_r21_cvar_soft(account=account, cvar_bps=550, ruleset=stricter).violation == 50
    off = evaluate_r21_cvar_soft(
        account=account, cvar_bps=900, ruleset=_with_rule(RS1, "R21", enabled=False)
    )
    assert (off.status, off.applicable, off.measure) == (RuleStatus.PASS, False, None)


def test_r22_cost_budget_boundary_is_exact() -> None:
    profile = _make_profile(cost_budget_bps_per_year=100)

    def r22(cost: int, nav_sum: int) -> tuple[Any, ...]:
        account = _make_account(profile)
        account.cum_cost_paise = cost
        account.nav_sum_paise = nav_sum
        r = evaluate_r22_cost_budget_soft(account=account, ruleset=RS1)
        return r.status, r.measure, r.limit, r.violation

    # cost * 10000 * 252 <= 100 * nav_sum; nav_sum = 25_200 * cost is the exact boundary.
    assert r22(10, 252_000) == (RuleStatus.PASS, 25_200_000, 25_200_000, 0)
    assert r22(10, 252_001)[0] == RuleStatus.PASS
    assert r22(10, 251_999) == (RuleStatus.BREACH, 25_200_000, 25_199_900, 100)
    assert r22(0, 0) == (RuleStatus.PASS, 0, 0, 0)
    assert r22(1, 0) == (RuleStatus.BREACH, 2_520_000, 0, 2_520_000)
    assert r22(0, 1)[0] == RuleStatus.PASS
    off = _with_rule(RS1, "R22", enabled=False)
    account = _make_account(profile)
    account.cum_cost_paise = 10**9
    account.nav_sum_paise = 1
    r = evaluate_r22_cost_budget_soft(account=account, ruleset=off)
    assert (r.status, r.applicable) == (RuleStatus.PASS, False)


# Trade rules: R03 minimum ticket and R23 profile window ----------------------------------


def _book_with(iid: str, **update: Any) -> Any:
    insts = [i.model_copy(update=update) if k == iid else i for k, i in BOOK.instruments.items()]
    return type(BOOK).from_instruments(insts)


def _buy(iid: str, quantity: int, price: str = "105.000000") -> TradeLeg:
    return TradeLeg(instrument_id=iid, side=Side.BUY, quantity=quantity, limit_price=Decimal(price))


def _verdict(
    book: Any, leg: TradeLeg, *, profile: Any = None, session: int = 10
) -> tuple[Any, Any]:
    account = _make_account(profile or _make_profile(), cash_paise=50_000_000)
    snap = _make_snapshot(book, session=10)
    basket = _make_basket(account, snap, (leg,))
    prod, _ = _run_both_basket(book, account, basket, snap, RS1, COSTS, session=session)
    r03 = next(r for r in prod.after if r.rule_id == "R03")
    return prod, r03


def test_r03_min_ticket_boundary_is_exact() -> None:
    # Find the leg's gross value with an unreachable ticket, then sit the ticket on it.
    _, probe = _verdict(_book_with("INS_GSEC", min_ticket_paise=10**12), _buy("INS_GSEC", 10))
    assert probe.reason_code == "R03.MIN_TICKET"
    gross = probe.measure
    assert gross > 0
    _, at = _verdict(_book_with("INS_GSEC", min_ticket_paise=gross), _buy("INS_GSEC", 10))
    assert at.status == RuleStatus.PASS
    _, above = _verdict(_book_with("INS_GSEC", min_ticket_paise=gross + 1), _buy("INS_GSEC", 10))
    assert (above.status, above.violation, above.limit) == (RuleStatus.BREACH, 1, gross + 1)


def test_r03_lot_size_counts_bad_legs() -> None:
    prod, r03 = _verdict(BOOK, _buy("INS_GSEC", 15))  # lot size 10
    assert (r03.status, r03.reason_code, r03.measure, r03.limit) == (
        RuleStatus.BREACH,
        "R03.LOT_SIZE",
        1,
        0,
    )
    assert prod.decision == "REJECT"


@pytest.mark.parametrize(
    ("session", "ok"), [(4, False), (5, True), (10, True), (15, True), (16, False)]
)
def test_r23_profile_window_is_inclusive(session: int, ok: bool) -> None:
    profile = _make_profile(effective_from_session=5, valid_until_session=15)
    prod, _ = _verdict(BOOK, _buy("INS_GSEC", 20), profile=profile, session=session)
    r23 = next(r for r in prod.after if r.rule_id == "R23")
    assert r23.status == (RuleStatus.PASS if ok else RuleStatus.BREACH)
    assert (r23.measure, r23.violation) == ((0, 0) if ok else (1, 1))
