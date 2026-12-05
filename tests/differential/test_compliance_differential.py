"""Differential tests comparing ComplianceEngine against clean-room reference (Section 9.2)."""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from atlas.compliance.engine import ComplianceEngine
from atlas.compliance.reference import reference_evaluate_basket, reference_evaluate_state
from atlas.compliance.ruleset import load_ruleset
from atlas.contracts.clients import ClientProfile, ScheduledWithdrawal
from atlas.contracts.enums import (
    AssetClass,
    BreachOrigin,
    ComplianceState,
    InstrumentStatus,
    PriceState,
    Purpose,
    Side,
)
from atlas.contracts.instruments import FundModel, Instrument, InstrumentBook
from atlas.contracts.results import BasketVerdict, RuleResult, StateEvaluation
from atlas.contracts.rules import RuleSetDef
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.domain.account import AccountState, Position, Receivable
from atlas.domain.market import InstrumentQuote, MarketSnapshot, compute_snapshot_hash

pytestmark = [pytest.mark.differential]

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SESSION_DATE = date(2026, 1, 15)


def _load_configs() -> tuple[RuleSetDef, RuleSetDef, dict[str, Any]]:
    rs1 = load_ruleset(_REPO_ROOT / "policies" / "ruleset_v1.yaml")
    rs2 = load_ruleset(_REPO_ROOT / "policies" / "ruleset_v2_example.yaml")
    with (_REPO_ROOT / "configs" / "costs_liquidity.yaml").open("r", encoding="utf-8") as fh:
        costs = yaml.safe_load(fh)
    return rs1, rs2, costs


def _make_book() -> InstrumentBook:
    instruments = [
        Instrument(
            instrument_id="INS_GSEC",
            name="GOI 2030",
            asset_class=AssetClass.GSEC,
            issuer_id="ISS_SOV",
            sector="SOVEREIGN",
            rating_applicable=True,
            initial_rating_ord=0,
            risk_level=1,
            liquidity_tier=1,
            is_growth=False,
            issuer_exempt=True,
            instrument_exempt=True,
            face_value_paise=10_000,
            lot_size=10,
            min_ticket_paise=100_000,
            issue_date=date(2020, 1, 1),
            maturity_date=date(2030, 4, 1),
            coupon_rate=Decimal("0.07000000"),
            coupon_frequency=2,
            day_count="30/360",
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
        Instrument(
            instrument_id="INS_TBILL",
            name="TBILL 2026",
            asset_class=AssetClass.TBILL,
            issuer_id="ISS_SOV",
            sector="SOVEREIGN",
            rating_applicable=True,
            initial_rating_ord=0,
            risk_level=1,
            liquidity_tier=1,
            is_growth=False,
            issuer_exempt=True,
            instrument_exempt=True,
            face_value_paise=10_000,
            lot_size=10,
            min_ticket_paise=100_000,
            issue_date=date(2025, 4, 1),
            maturity_date=date(2026, 3, 1),
            coupon_rate=Decimal("0.00000000"),
            coupon_frequency=0,
            day_count="ACT/365F",
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
        Instrument(
            instrument_id="INS_BOND_AAA",
            name="Corp AAA 2028",
            asset_class=AssetClass.CORP_BOND,
            issuer_id="ISS_A",
            sector="FINANCE",
            rating_applicable=True,
            initial_rating_ord=1,
            risk_level=2,
            liquidity_tier=2,
            is_growth=False,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=100_000,
            lot_size=1,
            min_ticket_paise=100_000,
            issue_date=date(2023, 1, 1),
            maturity_date=date(2028, 6, 1),
            coupon_rate=Decimal("0.08000000"),
            coupon_frequency=2,
            day_count="30/360",
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
        Instrument(
            instrument_id="INS_BOND_A",
            name="Corp A 2029",
            asset_class=AssetClass.CORP_BOND,
            issuer_id="ISS_A",
            sector="FINANCE",
            rating_applicable=True,
            initial_rating_ord=6,
            risk_level=3,
            liquidity_tier=3,
            is_growth=False,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=100_000,
            lot_size=1,
            min_ticket_paise=100_000,
            issue_date=date(2024, 1, 1),
            maturity_date=date(2029, 6, 1),
            coupon_rate=Decimal("0.09000000"),
            coupon_frequency=1,
            day_count="ACT/365F",
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
        Instrument(
            instrument_id="INS_NCD_BBB",
            name="NCD BBB Long",
            asset_class=AssetClass.NCD,
            issuer_id="ISS_B",
            sector="ENERGY",
            rating_applicable=True,
            initial_rating_ord=9,
            risk_level=4,
            liquidity_tier=4,
            is_growth=False,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=100_000,
            lot_size=5,
            min_ticket_paise=500_000,
            issue_date=date(2024, 1, 1),
            maturity_date=date(2036, 1, 1),
            coupon_rate=Decimal("0.10000000"),
            coupon_frequency=1,
            day_count="ACT/365F",
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
        Instrument(
            instrument_id="INS_FD",
            name="Bank FD",
            asset_class=AssetClass.FD,
            issuer_id="ISS_C",
            sector="BANKING",
            rating_applicable=True,
            initial_rating_ord=2,
            risk_level=1,
            liquidity_tier=3,
            is_growth=False,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=100_000,
            lot_size=1,
            min_ticket_paise=100_000,
            issue_date=date(2025, 1, 1),
            maturity_date=date(2027, 1, 1),
            coupon_rate=None,
            coupon_frequency=0,
            day_count="ACT/365F",
            fd_rate=Decimal("0.07500000"),
            fd_premature_penalty_bps=200,
            fund_model=None,
        ),
        Instrument(
            instrument_id="INS_LIQ",
            name="Liquid Fund",
            asset_class=AssetClass.LIQUID_FUND,
            issuer_id="ISS_D",
            sector="MF",
            rating_applicable=True,
            initial_rating_ord=1,
            risk_level=1,
            liquidity_tier=1,
            is_growth=False,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=0,
            lot_size=10,
            min_ticket_paise=50_000,
            issue_date=None,
            maturity_date=None,
            coupon_rate=None,
            coupon_frequency=0,
            day_count=None,
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=FundModel(
                modeled_duration_milli=100,
                modeled_spread_duration_milli=50,
                credit_quality_ord=1,
            ),
        ),
        Instrument(
            instrument_id="INS_EQ",
            name="Nifty Equity ETF",
            asset_class=AssetClass.EQUITY,
            issuer_id="ISS_E",
            sector="TECH",
            rating_applicable=False,
            initial_rating_ord=None,
            risk_level=5,
            liquidity_tier=2,
            is_growth=True,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=0,
            lot_size=1,
            min_ticket_paise=10_000,
            issue_date=None,
            maturity_date=None,
            coupon_rate=None,
            coupon_frequency=0,
            day_count=None,
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
        Instrument(
            instrument_id="INS_GOLD",
            name="Gold ETF",
            asset_class=AssetClass.GOLD,
            issuer_id="ISS_F",
            sector="COMMODITY",
            rating_applicable=False,
            initial_rating_ord=None,
            risk_level=4,
            liquidity_tier=2,
            is_growth=True,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=0,
            lot_size=1,
            min_ticket_paise=10_000,
            issue_date=None,
            maturity_date=None,
            coupon_rate=None,
            coupon_frequency=0,
            day_count=None,
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
        Instrument(
            instrument_id="INS_QUAR",
            name="Quarantined Bond",
            asset_class=AssetClass.CORP_BOND,
            issuer_id="ISS_Q",
            sector="FINANCE",
            rating_applicable=True,
            initial_rating_ord=3,
            risk_level=2,
            liquidity_tier=2,
            is_growth=False,
            issuer_exempt=False,
            instrument_exempt=False,
            face_value_paise=100_000,
            lot_size=1,
            min_ticket_paise=100_000,
            issue_date=date(2027, 1, 1),
            maturity_date=date(2026, 1, 1),
            coupon_rate=Decimal("0.08000000"),
            coupon_frequency=1,
            day_count="ACT/365F",
            fd_rate=None,
            fd_premature_penalty_bps=None,
            fund_model=None,
        ),
    ]
    return InstrumentBook.from_instruments(instruments)


def _make_snapshot(
    book: InstrumentBook,
    *,
    session: int = 10,
    overrides: dict[str, dict[str, Any]] | None = None,
    omit_ids: set[str] | None = None,
) -> MarketSnapshot:
    defaults: dict[str, tuple[Decimal, int, int | None]] = {
        "INS_GSEC": (Decimal("100.000000"), 4000, 0),
        "INS_TBILL": (Decimal("100.000000"), 300, 0),
        "INS_BOND_AAA": (Decimal("100.000000"), 2200, 1),
        "INS_BOND_A": (Decimal("100.000000"), 3000, 6),
        "INS_NCD_BBB": (Decimal("100.000000"), 6000, 9),
        "INS_FD": (Decimal("100.000000"), 0, 2),
        "INS_LIQ": (Decimal("1000.000000"), 100, 1),
        "INS_EQ": (Decimal("10000.000000"), 0, None),
        "INS_GOLD": (Decimal("10000.000000"), 0, None),
        "INS_QUAR": (Decimal("100.000000"), 1000, 3),
    }
    ov = overrides or {}
    omit = omit_ids or set()
    quotes: list[InstrumentQuote] = []
    for iid in book.ids():
        if iid in omit:
            continue
        dirty, dur, rating = defaults[iid]
        params: dict[str, Any] = {
            "instrument_id": iid,
            "status": InstrumentStatus.ACTIVE,
            "price_state": PriceState.FRESH,
            "price_as_of_session": session,
            "dirty_price": dirty,
            "clean_price": dirty,
            "accrued_per_100": Decimal("0.000000"),
            "yield_": Decimal("0.07000000"),
            "mod_duration_milli": dur,
            "rating_ord": rating,
            "rating_available_session": 0,
            "half_spread_bps": 10,
            "capacity_buy_units": 1_000_000,
            "capacity_sell_units": 1_000_000,
        }
        if iid in ov:
            params.update(ov[iid])
        quotes.append(InstrumentQuote(**params))
    snap_id = f"M-{session:04d}"
    q_tup = tuple(quotes)
    return MarketSnapshot(
        snapshot_id=snap_id,
        session=session,
        date=_SESSION_DATE,
        quotes=q_tup,
        snapshot_hash=compute_snapshot_hash(snap_id, session, _SESSION_DATE, q_tup),
    )


def _make_profile(**overrides: Any) -> ClientProfile:
    params: dict[str, Any] = {
        "client_id": "C001",
        "profile_version": 1,
        "archetype": "BALANCED",
        "effective_from_session": 0,
        "valid_until_session": None,
        "risk_tier": 5,
        "horizon_months": 60,
        "initial_cash_paise": 10_000_000,
        "initial_holdings": (),
        "permitted_asset_classes": tuple(AssetClass),
        "excluded_issuers": (),
        "excluded_sectors": (),
        "min_rating_ord": 9,
        "max_tenor_months": 120,
        "max_issuer_bps": 2500,
        "max_sector_bps": 4500,
        "max_instrument_bps": 3500,
        "max_growth_bps": 5000,
        "max_lowrated_bps": 4000,
        "max_illiquid_bps": 3000,
        "min_liquid_bps": 300,
        "max_duration_milli": 8000,
        "liquidity_coverage_sessions": 21,
        "scheduled_withdrawals": (),
        "monthly_income_target_paise": 0,
        "cvar_limit_bps": 600,
        "cost_budget_bps_per_year": 100,
        "cure_window_sessions": 10,
        "exit_deadline_sessions": 20,
        "notes": "",
    }
    params.update(overrides)
    return ClientProfile(**params)


def _make_account(
    profile: ClientProfile,
    *,
    cash_paise: int = 10_000_000,
    positions: dict[str, int] | None = None,
    receivables: list[Receivable] | None = None,
    compliance_state: ComplianceState = ComplianceState.COMPLIANT,
    breach_origin: BreachOrigin | None = None,
    breach_since_session: int | None = None,
    grandfather_baseline: dict[str, int] | None = None,
    infeasible_streak: int = 0,
) -> AccountState:
    pos_map: dict[str, Position] = {}
    for iid, qty in (positions or {}).items():
        pos_map[iid] = Position(
            instrument_id=iid,
            quantity=qty,
            carrying_value_paise=qty * 100_000,
            acquired_session=0,
        )
    return AccountState(
        account_id=profile.client_id,
        version=1,
        profile=profile,
        cash_paise=cash_paise,
        positions=pos_map,
        receivables=receivables or [],
        journal={},
        compliance_state=compliance_state,
        breach_origin=breach_origin,
        breach_since_session=breach_since_session,
        grandfather_baseline=grandfather_baseline or {},
        last_cure_attempt_session=None,
        infeasible_streak=infeasible_streak,
        cum_cost_paise=0,
        nav_sum_paise=0,
    )


def _make_basket(
    account: AccountState,
    snapshot: MarketSnapshot,
    legs: tuple[TradeLeg, ...],
    *,
    purpose: Purpose = Purpose.REBALANCE,
    basket_id: str = "B-0010-C001-REB-001",
) -> TradeBasket:
    return TradeBasket(
        basket_id=basket_id,
        account_id=account.account_id,
        agent_id="REB",
        purpose=purpose,
        legs=legs,
        based_on_account_version=account.version,
        based_on_snapshot_id=snapshot.snapshot_id,
        idempotency_key=basket_id,
        trigger_codes=("TEST",),
    )


def _assert_rule_results_match(
    prod: tuple[RuleResult, ...], ref: tuple[RuleResult, ...], label: str
) -> None:
    prod_map = {(r.rule_id, r.key): r for r in prod}
    ref_map = {(r.rule_id, r.key): r for r in ref}
    assert set(prod_map.keys()) == set(ref_map.keys()), (
        f"{label} component key mismatch:\n"
        f"  only prod: {sorted(set(prod_map) - set(ref_map))}\n"
        f"  only ref:  {sorted(set(ref_map) - set(prod_map))}"
    )
    for k in sorted(prod_map):
        p = prod_map[k]
        r = ref_map[k]
        assert p.status == r.status, (
            f"{label} {k} status: prod={p.status} ref={r.status} ({p} vs {r})"
        )
        assert p.applicable == r.applicable, (
            f"{label} {k} applicable: prod={p.applicable} ref={r.applicable}"
        )
        assert p.violation == r.violation, (
            f"{label} {k} violation: prod={p.violation} ref={r.violation}"
        )
        assert (p.measure, p.limit, p.unit, p.rule_version) == (
            r.measure,
            r.limit,
            r.unit,
            r.rule_version,
        ), f"{label} {k} measure/limit: prod={p} ref={r}"


def _assert_state_eval_match(prod: StateEvaluation, ref: StateEvaluation) -> None:
    assert prod.state == ref.state, f"state: prod={prod.state} ref={ref.state}"
    assert prod.origin == ref.origin, f"origin: prod={prod.origin} ref={ref.origin}"
    assert prod.failing == ref.failing, f"failing: prod={prod.failing} ref={ref.failing}"
    assert prod.unknown == ref.unknown, f"unknown: prod={prod.unknown} ref={ref.unknown}"
    assert prod.valuation_uncertain == ref.valuation_uncertain
    _assert_rule_results_match(prod.results, ref.results, "state.results")


def _assert_verdict_match(prod: BasketVerdict, ref: BasketVerdict) -> None:
    assert prod.decision == ref.decision, (
        f"decision: prod={prod.decision} (failed={prod.failed}) "
        f"ref={ref.decision} (failed={ref.failed})"
    )
    assert prod.cure_mode == ref.cure_mode, f"cure_mode: prod={prod.cure_mode} ref={ref.cure_mode}"
    assert prod.failed == ref.failed, f"failed: prod={prod.failed} ref={ref.failed}"
    _assert_rule_results_match(prod.before, ref.before, "verdict.before")
    _assert_rule_results_match(prod.after, ref.after, "verdict.after")


def _run_both_state(
    book: InstrumentBook,
    account: AccountState,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    costs: dict[str, Any],
    *,
    session: int = 10,
    session_date: date = _SESSION_DATE,
    ruleset_activated_this_session: bool = False,
    profile_updated_this_session: bool = False,
    flow_applied_this_session: bool = False,
    market_event_this_session: bool = False,
    cure_executed_last_session: bool = False,
) -> tuple[StateEvaluation, StateEvaluation]:
    engine = ComplianceEngine(book=book, costs_config=costs, signer=None, master_seed=42)
    prod, _ = engine.evaluate_state(
        account=account,
        snapshot=snapshot,
        ruleset=ruleset,
        session=session,
        session_date=session_date,
        cure_executed_last_session=cure_executed_last_session,
        ruleset_activated_this_session=ruleset_activated_this_session,
        profile_updated_this_session=profile_updated_this_session,
        flow_applied_this_session=flow_applied_this_session,
        market_event_this_session=market_event_this_session,
    )
    ref = reference_evaluate_state(
        account=account,
        book=book,
        snapshot=snapshot,
        ruleset=ruleset,
        session=session,
        session_date=session_date,
        costs_config=costs,
        ruleset_activated_this_session=ruleset_activated_this_session,
        profile_updated_this_session=profile_updated_this_session,
        flow_applied_this_session=flow_applied_this_session,
        market_event_this_session=market_event_this_session,
        cure_executed_last_session=cure_executed_last_session,
    )
    _assert_state_eval_match(prod, ref)
    return prod, ref


def _run_both_basket(
    book: InstrumentBook,
    account: AccountState,
    basket: TradeBasket,
    snapshot: MarketSnapshot,
    ruleset: RuleSetDef,
    costs: dict[str, Any],
    *,
    session: int = 10,
    session_date: date = _SESSION_DATE,
    pending_ruleset: RuleSetDef | None = None,
    reserved_quantities: dict[str, int] | None = None,
) -> tuple[BasketVerdict, BasketVerdict]:
    engine = ComplianceEngine(book=book, costs_config=costs, signer=None, master_seed=42)
    prod, _ = engine.evaluate_basket(
        account=account,
        basket=basket,
        snapshot=snapshot,
        ruleset=ruleset,
        session=session,
        session_date=session_date,
        pending_ruleset=pending_ruleset,
        reserved_quantities=reserved_quantities,
        mint_approval=False,
    )
    ref = reference_evaluate_basket(
        account=account,
        basket=basket,
        book=book,
        snapshot=snapshot,
        ruleset=ruleset,
        session=session,
        session_date=session_date,
        pending_ruleset=pending_ruleset,
        reserved_quantities=reserved_quantities,
        costs_config=costs,
    )
    _assert_verdict_match(prod, ref)
    return prod, ref


# ---------------------------------------------------------------------------
# Explicit Boundary and Regression Tests
# ---------------------------------------------------------------------------


def test_normal_buy_and_sell_and_whole_position_sell_exemption() -> None:
    rs1, _, costs = _load_configs()
    book = _make_book()
    snap = _make_snapshot(book, session=10)
    # INS_NCD_BBB has lot_size=5, min_ticket=500_000. Hold odd lot 3 units (below lot and ticket).
    prof = _make_profile(
        max_tenor_months=None,
        max_illiquid_bps=10_000,
        max_instrument_bps=10_000,
        max_issuer_bps=10_000,
        max_sector_bps=10_000,
        max_lowrated_bps=10_000,
    )
    acct = _make_account(prof, cash_paise=10_000_000, positions={"INS_NCD_BBB": 3})

    # Partial sell of 2 units fails R03 (lot size & min ticket)
    partial = _make_basket(
        acct,
        snap,
        (
            TradeLeg(
                instrument_id="INS_NCD_BBB",
                side=Side.SELL,
                quantity=2,
                limit_price=Decimal("90.000000"),
            ),
        ),
        basket_id="B-0010-C001-REB-001",
    )
    prod, _ = _run_both_basket(book, acct, partial, snap, rs1, costs)
    assert prod.decision == "REJECT"
    assert "R03|" in prod.failed

    # Whole-position sell of all 3 units is exempt from lot_size and min_ticket
    whole = _make_basket(
        acct,
        snap,
        (
            TradeLeg(
                instrument_id="INS_NCD_BBB",
                side=Side.SELL,
                quantity=3,
                limit_price=Decimal("90.000000"),
            ),
        ),
        basket_id="B-0010-C001-REB-002",
    )
    prod_w, _ = _run_both_basket(book, acct, whole, snap, rs1, costs)
    assert prod_w.decision == "APPROVE"


def test_multileg_sell_proceeds_not_available_for_buys_and_fd_penalty() -> None:
    rs1, _, costs = _load_configs()
    book = _make_book()
    snap = _make_snapshot(book, session=10)
    prof = _make_profile(min_liquid_bps=0)
    # Cash is 0, holds 10 units of FD (1_000_000 paise gross).
    acct = _make_account(prof, cash_paise=0, positions={"INS_FD": 10})

    # Selling 5 FD creates receivable (with 2% premature penalty) - NOT cash!
    # Buying 1 BOND_AAA must fail R02.
    combo = _make_basket(
        acct,
        snap,
        (
            TradeLeg(
                instrument_id="INS_FD", side=Side.SELL, quantity=5, limit_price=Decimal("95.000000")
            ),
            TradeLeg(
                instrument_id="INS_BOND_AAA",
                side=Side.BUY,
                quantity=1,
                limit_price=Decimal("105.000000"),
            ),
        ),
    )
    prod, _ = _run_both_basket(book, acct, combo, snap, rs1, costs)
    assert prod.decision == "REJECT"
    assert "R02|" in prod.failed

    # Pure FD sell with penalty reduces NAV slightly (spread + penalty)
    acct_rich = _make_account(prof, cash_paise=5_000_000, positions={"INS_FD": 10})
    fd_sell = _make_basket(
        acct_rich,
        snap,
        (
            TradeLeg(
                instrument_id="INS_FD", side=Side.SELL, quantity=5, limit_price=Decimal("95.000000")
            ),
        ),
    )
    prod_fd, _ = _run_both_basket(book, acct_rich, fd_sell, snap, rs1, costs)
    assert prod_fd.decision == "APPROVE"


def test_r04_gated_symmetric_and_price_states() -> None:
    rs1, _, costs = _load_configs()
    book = _make_book()
    prof = _make_profile(min_liquid_bps=0)
    acct = _make_account(
        prof, cash_paise=10_000_000, positions={"INS_BOND_AAA": 10, "INS_LIQ": 100}
    )

    for bad_status in (
        InstrumentStatus.GATED,
        InstrumentStatus.SUSPENDED,
        InstrumentStatus.DEFAULTED,
        InstrumentStatus.MATURED,
    ):
        snap = _make_snapshot(book, session=10, overrides={"INS_LIQ": {"status": bad_status}})
        for side in (Side.BUY, Side.SELL):
            basket = _make_basket(
                acct,
                snap,
                (
                    TradeLeg(
                        instrument_id="INS_LIQ",
                        side=side,
                        quantity=10,
                        limit_price=Decimal("1000.000000"),
                    ),
                ),
            )
            prod, _ = _run_both_basket(book, acct, basket, snap, rs1, costs)
            assert prod.decision == "REJECT"
            assert "R04|INS_LIQ" in prod.failed

    # Stale, missing, invalid, zero price (quantity=10 tests sub-min-ticket when price=1000,
    # and missing/zero price skips min_ticket check; quantity=50 satisfies min_ticket)
    for ov in (
        {"price_state": PriceState.STALE},
        {"price_state": PriceState.MISSING, "dirty_price": None},
        {"price_state": PriceState.INVALID, "dirty_price": None},
        {"price_state": PriceState.FRESH, "dirty_price": Decimal("0.000000")},
        {"price_state": PriceState.FRESH, "price_as_of_session": 0},  # age 10 > 1 for LIQUID_FUND
    ):
        snap = _make_snapshot(book, session=10, overrides={"INS_LIQ": ov})
        for qty in (10, 50):
            basket = _make_basket(
                acct,
                snap,
                (
                    TradeLeg(
                        instrument_id="INS_LIQ",
                        side=Side.BUY,
                        quantity=qty,
                        limit_price=Decimal("1000.000000"),
                    ),
                ),
            )
            prod, _ = _run_both_basket(book, acct, basket, snap, rs1, costs)
            assert prod.decision == "REJECT"
            assert "R04|INS_LIQ" in prod.failed
            if "dirty_price" in ov and (
                ov["dirty_price"] is None or ov["dirty_price"] == Decimal("0.000000")
            ):
                assert "R03|" not in prod.failed


def test_unpriced_sell_leaves_the_candidate_unchanged() -> None:
    """A SELL of a holding with no usable price cannot execute, so the after-state keeps it.

    Regression: the reference once removed the holding from the candidate, so its after-state
    rules disagreed with the gate's (found by the basket property test run on its own).
    """
    rs1, _, costs = _load_configs()
    book = _make_book()
    prof = _make_profile(max_issuer_bps=1000, max_instrument_bps=1000)
    acct = _make_account(prof, cash_paise=0, positions={"INS_BOND_A": 2})
    snap = _make_snapshot(
        book,
        session=10,
        overrides={"INS_BOND_A": {"price_state": PriceState.MISSING, "dirty_price": None}},
    )
    basket = _make_basket(
        acct,
        snap,
        (
            TradeLeg(
                instrument_id="INS_BOND_A",
                side=Side.SELL,
                quantity=1,
                limit_price=Decimal("1.000000"),
            ),
        ),
    )
    prod, _ = _run_both_basket(book, acct, basket, snap, rs1, costs)
    assert prod.decision == "REJECT"
    assert "R04|INS_BOND_A" in prod.failed


def test_sovereign_exemptions_and_r11_to_r20_boundaries() -> None:
    rs1, _, costs = _load_configs()
    book = _make_book()
    snap = _make_snapshot(book, session=10)

    # Sovereign GSEC at 90% of NAV: exempt from R12, R13, R14, R15
    prof_tight = _make_profile(
        max_issuer_bps=1000,
        max_sector_bps=1000,
        max_instrument_bps=1000,
        max_lowrated_bps=1000,
        min_liquid_bps=300,
    )
    # 900 units * 10_000 * 100 / 100 = 9_000_000 paise GSEC + 1_000_000 cash = 10_000_000 NAV
    acct_sov = _make_account(prof_tight, cash_paise=1_000_000, positions={"INS_GSEC": 900})
    se_sov, _ = _run_both_state(book, acct_sov, snap, rs1, costs)
    assert se_sov.state == ComplianceState.COMPLIANT

    # R12 issuer cap exact boundary: 2500 bps on 10_000_000 NAV = 2_500_000 paise (25 INS_BOND_AAA)
    prof = _make_profile(max_issuer_bps=2500, max_sector_bps=4500, max_instrument_bps=3500)
    acct_exact = _make_account(prof, cash_paise=7_500_000, positions={"INS_BOND_AAA": 25})
    se_exact, _ = _run_both_state(book, acct_exact, snap, rs1, costs)
    assert se_exact.state == ComplianceState.AT_RISK  # utilization == 10000 >= 9000

    # 1 paisa above R12 limit (via tiny cash reduction of 1 paise -> NAV = 9_999_999)
    acct_over = _make_account(prof, cash_paise=7_499_999, positions={"INS_BOND_AAA": 25})
    se_over, _ = _run_both_state(book, acct_over, snap, rs1, costs)
    assert se_over.state == ComplianceState.BREACH_DETECTED
    assert "R12|ISS_A" in se_over.failing

    # Zero NAV edge case
    acct_zero = _make_account(prof, cash_paise=0, positions={})
    _run_both_state(book, acct_zero, snap, rs1, costs)


def test_all_state_rules_r06_to_r20_exact_boundaries() -> None:
    """Explicit exact-boundary checks for R06..R18 and R20."""
    rs1, _, costs = _load_configs()
    book = _make_book()
    snap = _make_snapshot(book, session=10)

    # R06 (permitted asset class) and R07 (excluded issuer / sector) and R10 (risk ceiling)
    prof_elig = _make_profile(
        permitted_asset_classes=(AssetClass.GSEC, AssetClass.CORP_BOND),
        excluded_issuers=("ISS_A",),
        excluded_sectors=("ENERGY",),
        risk_tier=2,
        max_issuer_bps=10_000,
        max_sector_bps=10_000,
        max_instrument_bps=10_000,
        max_lowrated_bps=10_000,
        max_illiquid_bps=10_000,
        max_tenor_months=None,
    )
    acct_elig = _make_account(
        prof_elig,
        cash_paise=10_000_000,
        positions={"INS_BOND_A": 1, "INS_NCD_BBB": 1, "INS_EQ": 1},
    )
    se_elig, _ = _run_both_state(book, acct_elig, snap, rs1, costs)
    assert "R06|INS_EQ" in se_elig.failing
    assert "R06|INS_NCD_BBB" in se_elig.failing
    assert "R07|INS_BOND_A" in se_elig.failing
    assert "R07|INS_NCD_BBB" in se_elig.failing
    assert "R10|INS_BOND_A" in se_elig.failing
    assert "R10|INS_NCD_BBB" in se_elig.failing
    assert "R10|INS_EQ" in se_elig.failing

    # R08 (min rating) & R09 (max tenor: remaining_days*12 vs max_tenor*365) & R09 past maturity
    # INS_TBILL matures 2026-03-01: from 2026-01-15 is 45 days. 45*12 = 540 <= 2*365 = 730 (PASS)
    # vs 1 month: 1*365 = 365 < 540 (BREACH). Also test session_date > maturity_date (ignored).
    prof_tenor = _make_profile(min_rating_ord=6, max_tenor_months=2)
    acct_t1 = _make_account(prof_tenor, cash_paise=9_000_000, positions={"INS_TBILL": 10})
    se_t1, _ = _run_both_state(book, acct_t1, snap, rs1, costs, session_date=date(2026, 1, 15))
    assert "R09|INS_TBILL" not in se_t1.failing
    prof_t_breach = _make_profile(min_rating_ord=6, max_tenor_months=1)
    acct_t2 = _make_account(prof_t_breach, cash_paise=9_000_000, positions={"INS_TBILL": 10})
    se_t2, _ = _run_both_state(book, acct_t2, snap, rs1, costs, session_date=date(2026, 1, 15))
    assert "R09|INS_TBILL" in se_t2.failing
    se_t3, _ = _run_both_state(book, acct_t2, snap, rs1, costs, session_date=date(2026, 4, 1))
    assert "R09|INS_TBILL" not in se_t3.failing

    # R11 (growth cap), R13 (sector), R14 (instrument), R15 (lowrated), R16 (liquid), R18, R20
    # 20 units INS_EQ (200_000) + 10 units INS_NCD_BBB (1_000_000, dur=6000) + 8_800_000 cash
    # NAV = 10_000_000.
    prof_ratios = _make_profile(
        max_growth_bps=200,  # exact: 200_000 / 10_000_000
        max_sector_bps=1000,  # exact: 1_000_000 / 10_000_000
        max_instrument_bps=1000,
        max_lowrated_bps=1000,
        max_illiquid_bps=1000,
        min_liquid_bps=8996,  # liquid = 8_800_000 + floor(200_000*9800/10000)=8_996_000 -> exact!
        max_duration_milli=600,  # exact: (1_000_000 * 6000) / 10_000_000 = 600
        max_tenor_months=None,
    )
    acct_exact = _make_account(
        prof_ratios, cash_paise=8_800_000, positions={"INS_EQ": 20, "INS_NCD_BBB": 10}
    )
    se_ex, _ = _run_both_state(book, acct_exact, snap, rs1, costs)
    assert se_ex.failing == ()

    # Drop cash by 1 paise -> R11, R13, R14, R15, R16, R18, R20 ALL cross threshold!
    acct_1p = _make_account(
        prof_ratios, cash_paise=8_799_999, positions={"INS_EQ": 20, "INS_NCD_BBB": 10}
    )
    se_1p, _ = _run_both_state(book, acct_1p, snap, rs1, costs)
    for comp in ("R11|", "R13|ENERGY", "R14|INS_NCD_BBB", "R15|", "R16|", "R18|", "R20|"):
        assert comp in se_1p.failing


def test_r17_upcoming_available_withdrawals() -> None:
    rs1, _, costs = _load_configs()
    book = _make_book()
    snap = _make_snapshot(book, session=10)
    # Withdrawals:
    # - session=10 (already due/applied at step 1 -> excluded)
    # - session=15, available=10 (included!)
    # - session=15, available=11 (not yet available -> excluded!)
    # - session=31 (session 10 + 21 -> included!)
    # - session=32 (> 10 + 21 -> excluded!)
    withdrawals = (
        ScheduledWithdrawal(session=10, amount_paise=5_000_000, available_session=0),
        ScheduledWithdrawal(session=15, amount_paise=600_000, available_session=10),
        ScheduledWithdrawal(session=15, amount_paise=5_000_000, available_session=11),
        ScheduledWithdrawal(session=31, amount_paise=400_000, available_session=0),
        ScheduledWithdrawal(session=32, amount_paise=5_000_000, available_session=0),
    )
    prof = _make_profile(liquidity_coverage_sessions=21, scheduled_withdrawals=withdrawals)

    # OBL = 600_000 + 400_000 = 1_000_000. Exact match passes; 1 paisa less breaches!
    acct_ok = _make_account(prof, cash_paise=1_000_000)
    se_ok, _ = _run_both_state(book, acct_ok, snap, rs1, costs, session=10)
    assert se_ok.state == ComplianceState.COMPLIANT

    acct_short = _make_account(prof, cash_paise=999_999)
    se_short, _ = _run_both_state(book, acct_short, snap, rs1, costs, session=10)
    assert se_short.state == ComplianceState.BREACH_DETECTED
    assert "R17|" in se_short.failing


def test_cure_mode_netting_prevention_and_unknown_sell_only_and_directional_nav() -> None:
    rs1, _, costs = _load_configs()
    book = _make_book()
    prof = _make_profile(
        max_issuer_bps=2500, max_instrument_bps=2500, max_growth_bps=2500, min_liquid_bps=1000
    )

    # 1) Breach state with R12|ISS_A & R14|INS_BOND_AAA:
    # sell INS_BOND_AAA & buy INS_EQ breaching R11 -> WORSENED
    snap = _make_snapshot(book, session=10)
    acct_breach = _make_account(
        prof,
        cash_paise=5_000_000,
        positions={"INS_BOND_AAA": 50},  # 5M / 10M = 50% > 25%
        compliance_state=ComplianceState.BREACH_DETECTED,
        breach_origin=BreachOrigin.MARKET_INDUCED,
        breach_since_session=10,
    )
    netting_basket = _make_basket(
        acct_breach,
        snap,
        (
            TradeLeg(
                instrument_id="INS_BOND_AAA",
                side=Side.SELL,
                quantity=25,
                limit_price=Decimal("95.000000"),
            ),
            TradeLeg(
                instrument_id="INS_EQ",
                side=Side.BUY,
                quantity=300,
                limit_price=Decimal("10500.000000"),
            ),  # 3M > 2.5M
        ),
        purpose=Purpose.CURE,
        basket_id="B-0010-C001-CUR-001",
    )
    prod_net, _ = _run_both_basket(book, acct_breach, netting_basket, snap, rs1, costs)
    assert prod_net.decision == "REJECT"
    assert "R24|" in prod_net.failed

    # 2) Non-CURE/EXIT BUY basket in breach state rejected by R24.PURPOSE_REQUIRED
    non_cure_buy = _make_basket(
        acct_breach,
        snap,
        (
            TradeLeg(
                instrument_id="INS_GSEC",
                side=Side.BUY,
                quantity=10,
                limit_price=Decimal("105.000000"),
            ),
        ),
        purpose=Purpose.REBALANCE,
        basket_id="B-0010-C001-REB-002",
    )
    prod_purp, _ = _run_both_basket(book, acct_breach, non_cure_buy, snap, rs1, costs)
    assert prod_purp.decision == "REJECT"
    assert "R24|" in prod_purp.failed

    # 3) GAP-003: Unrated holding (UNKNOWN R08, R15) with fresh price:
    # BUY rejected, whole sell APPROVED!
    snap_unrated = _make_snapshot(book, session=10, overrides={"INS_BOND_A": {"rating_ord": None}})
    acct_unrated = _make_account(
        prof,
        cash_paise=8_000_000,
        positions={"INS_BOND_A": 20},
        compliance_state=ComplianceState.BREACH_DETECTED,
        breach_origin=BreachOrigin.OPERATIONAL,
        breach_since_session=10,
    )
    se_u, _ = _run_both_state(book, acct_unrated, snap_unrated, rs1, costs)
    assert "R08|INS_BOND_A" in se_u.unknown

    buy_when_unknown = _make_basket(
        acct_unrated,
        snap_unrated,
        (
            TradeLeg(
                instrument_id="INS_GSEC",
                side=Side.BUY,
                quantity=10,
                limit_price=Decimal("105.000000"),
            ),
        ),
        purpose=Purpose.CURE,
        basket_id="B-0010-C001-CUR-003",
    )
    prod_bu, _ = _run_both_basket(book, acct_unrated, buy_when_unknown, snap_unrated, rs1, costs)
    assert prod_bu.decision == "REJECT"

    sell_unrated = _make_basket(
        acct_unrated,
        snap_unrated,
        (
            TradeLeg(
                instrument_id="INS_BOND_A",
                side=Side.SELL,
                quantity=20,
                limit_price=Decimal("95.000000"),
            ),
        ),
        purpose=Purpose.CURE,
        basket_id="B-0010-C001-CUR-004",
    )
    prod_su, _ = _run_both_basket(book, acct_unrated, sell_unrated, snap_unrated, rs1, costs)
    assert prod_su.decision == "APPROVE"

    # 4) Directional NAV under stale price (use tier-3 INS_BOND_A so it is not in liquid):
    # CORP_BOND stale_after = 5, age = 10 -> stale_sessions = 5 -> markdown = 50 bps!
    # 100 units * 100_000 = 10_000_000 gross; markdown = 50_000 -> val = 9_950_000.
    # Plus cash 1_000_000 -> liquid = 1_000_000, NAV = 10_950_000, NAV_upper = 11_000_000!
    snap_stale = _make_snapshot(
        book, session=10, overrides={"INS_BOND_A": {"price_as_of_session": 0}}
    )
    # Set min_liquid_bps = 910 (910 * 10_950_000 = 9_964_500_000 < 10_000_000_000,
    # while 910 * 11_000_000 = 10_010_000_000 > 10_000_000_000 -> BREACH under NAV_upper!)
    prof_dir = _make_profile(
        max_issuer_bps=10_000,
        max_sector_bps=10_000,
        max_instrument_bps=10_000,
        min_liquid_bps=910,
    )
    acct_dir = _make_account(prof_dir, cash_paise=1_000_000, positions={"INS_BOND_A": 100})
    se_dir, _ = _run_both_state(book, acct_dir, snap_stale, rs1, costs, session=10)
    assert se_dir.valuation_uncertain is True
    assert "R16|" in se_dir.failing


def test_state_machine_transitions_and_r25_and_grandfather_and_pending_ruleset() -> None:
    rs1, rs2, costs = _load_configs()
    book = _make_book()
    prof = _make_profile(max_issuer_bps=2500, cure_window_sessions=10, exit_deadline_sessions=20)
    snap = _make_snapshot(book, session=10)
    acct = _make_account(
        prof,
        cash_paise=5_000_000,
        positions={"INS_BOND_AAA": 50},
        compliance_state=ComplianceState.BREACH_DETECTED,
        breach_origin=BreachOrigin.MARKET_INDUCED,
        breach_since_session=10,
    )

    # Session 20 (elapsed = 10 == cure_window): not escalated yet, cure_executed -> CURING
    _run_both_state(book, acct, snap, rs1, costs, session=20, cure_executed_last_session=True)
    # Session 21 (elapsed = 11 > 10): ESCALATED!
    se_esc, _ = _run_both_state(book, acct, snap, rs1, costs, session=21)
    assert se_esc.state == ComplianceState.ESCALATED

    # Infeasible streak >= 3 -> INFEASIBLE
    acct_inf = _make_account(
        prof,
        cash_paise=5_000_000,
        positions={"INS_BOND_AAA": 50},
        compliance_state=ComplianceState.CURING,
        breach_origin=BreachOrigin.MARKET_INDUCED,
        breach_since_session=10,
        infeasible_streak=3,
    )
    se_inf, _ = _run_both_state(book, acct_inf, snap, rs1, costs, session=14)
    assert se_inf.state == ComplianceState.INFEASIBLE

    # Grandfather baseline hides existing violation, blocks growth above baseline
    raw_viol = 10_000 * 5_000_000 - 2500 * 10_000_000  # 25_000_000_000
    acct_gf = _make_account(
        prof,
        cash_paise=5_000_000,
        positions={"INS_BOND_AAA": 50},
        grandfather_baseline={
            "R12|ISS_A": raw_viol,
            "R13|FINANCE": 5_000_000_000,  # 50% vs 45% -> 5_000_000_000
            "R14|INS_BOND_AAA": 15_000_000_000,  # 50% vs 35% -> 15_000_000_000
        },
    )
    se_gf, _ = _run_both_state(book, acct_gf, snap, rs1, costs, session=10)
    assert se_gf.state == ComplianceState.AT_RISK

    # Pending ruleset (rs2 announced 250, effective 300, global_min_rating_ord=3):
    # At session 260, buying INS_BOND_A (rating 6, OK under rs1, fails under rs2) must be REJECTED
    snap_260 = _make_snapshot(book, session=260)
    acct_260 = _make_account(prof, cash_paise=20_000_000, positions={"INS_BOND_A": 10})
    buy_a = _make_basket(
        acct_260,
        snap_260,
        (
            TradeLeg(
                instrument_id="INS_BOND_A",
                side=Side.BUY,
                quantity=5,
                limit_price=Decimal("105.000000"),
            ),
        ),
        basket_id="B-0260-C001-REB-001",
    )
    prod_pend_buy, _ = _run_both_basket(
        book, acct_260, buy_a, snap_260, rs1, costs, session=260, pending_ruleset=rs2
    )
    assert prod_pend_buy.decision == "REJECT"

    sell_a = _make_basket(
        acct_260,
        snap_260,
        (
            TradeLeg(
                instrument_id="INS_BOND_A",
                side=Side.SELL,
                quantity=5,
                limit_price=Decimal("95.000000"),
            ),
        ),
        basket_id="B-0260-C001-REB-002",
    )
    prod_pend_sell, _ = _run_both_basket(
        book, acct_260, sell_a, snap_260, rs1, costs, session=260, pending_ruleset=rs2
    )
    assert prod_pend_sell.decision == "APPROVE"


def test_r19_reserved_quantities_and_r23_profile_window_and_struct_invalid() -> None:
    rs1, _, costs = _load_configs()
    book = _make_book()
    snap = _make_snapshot(book, session=10)
    prof = _make_profile(effective_from_session=5, valid_until_session=15)
    acct = _make_account(prof, cash_paise=10_000_000)

    buy_gsec = _make_basket(
        acct,
        snap,
        (
            TradeLeg(
                instrument_id="INS_GSEC",
                side=Side.BUY,
                quantity=20,
                limit_price=Decimal("105.000000"),
            ),
        ),
    )
    # Reserved quantities exact vs 1 below
    prod_ok, _ = _run_both_basket(
        book, acct, buy_gsec, snap, rs1, costs, session=10, reserved_quantities={"INS_GSEC": 20}
    )
    assert prod_ok.decision == "APPROVE"
    prod_short, _ = _run_both_basket(
        book, acct, buy_gsec, snap, rs1, costs, session=10, reserved_quantities={"INS_GSEC": 19}
    )
    assert prod_short.decision == "REJECT"
    assert "R19|" in prod_short.failed

    # R23 profile invalid window
    prod_r23, _ = _run_both_basket(book, acct, buy_gsec, snap, rs1, costs, session=16)
    assert prod_r23.decision == "REJECT"
    assert "R23|" in prod_r23.failed

    # Struct invalid (wrong account_id)
    bad_basket = buy_gsec.model_copy(update={"account_id": "C999"})
    prod_bad, _ = _run_both_basket(book, acct, bad_basket, snap, rs1, costs, session=10)
    assert prod_bad.decision == "REJECT"
    assert "STRUCT.INVALID" in prod_bad.failed


def test_staged_partial_cure_matches_spec() -> None:
    """Partial cure that strictly improves breaches with no worsening must APPROVE (6.4)."""
    rs1, _, costs = _load_configs()
    book = _make_book()
    snap = _make_snapshot(book, session=10)
    prof_cure = _make_profile(max_issuer_bps=2500, max_instrument_bps=2500, max_sector_bps=4500)
    acct_cure = _make_account(
        prof_cure,
        cash_paise=5_000_000,
        positions={"INS_BOND_AAA": 50},
        compliance_state=ComplianceState.BREACH_DETECTED,
        breach_origin=BreachOrigin.MARKET_INDUCED,
        breach_since_session=10,
    )
    partial_cure = _make_basket(
        acct_cure,
        snap,
        (
            TradeLeg(
                instrument_id="INS_BOND_AAA",
                side=Side.SELL,
                quantity=10,
                limit_price=Decimal("95.000000"),
            ),
        ),
        purpose=Purpose.CURE,
        basket_id="B-0010-C001-CUR-099",
    )
    prod, ref = _run_both_basket(book, acct_cure, partial_cure, snap, rs1, costs, session=10)
    assert ref.decision == "APPROVE"
    assert prod.decision == "APPROVE"


# ---------------------------------------------------------------------------
# Hypothesis Property Tests (Section 9.2)
# ---------------------------------------------------------------------------

_RS1, _RS2, _COSTS = _load_configs()
_BOOK = _make_book()
_TRADABLE_IDS = [iid for iid in _BOOK.ids() if iid != "INS_QUAR"]


@st.composite
def _scenario_strategy(draw: st.DrawFn) -> dict[str, Any]:
    session = draw(st.integers(min_value=0, max_value=320))
    use_rs2 = draw(st.booleans())
    ruleset = _RS2 if use_rs2 else _RS1
    pending = _RS2 if (not use_rs2 and 250 <= session < 300 and draw(st.booleans())) else None

    permitted = draw(
        st.lists(
            st.sampled_from(list(AssetClass)), min_size=1, max_size=len(AssetClass), unique=True
        )
    )
    excluded_issuers = draw(
        st.lists(st.sampled_from(["ISS_A", "ISS_B", "ISS_C", "ISS_E"]), max_size=2, unique=True)
    )
    excluded_sectors = draw(
        st.lists(st.sampled_from(["ENERGY", "BANKING", "TECH"]), max_size=2, unique=True)
    )
    withdrawals = tuple(
        ScheduledWithdrawal(
            session=s,
            amount_paise=amt,
            available_session=avail,
        )
        for s, amt, avail in draw(
            st.lists(
                st.tuples(
                    st.integers(min_value=max(0, session - 2), max_value=session + 30),
                    st.sampled_from([0 + 1, 100_000, 500_000, 2_000_000]),
                    st.integers(min_value=0, max_value=session + 5),
                ).filter(lambda t: t[2] <= t[0]),
                max_size=3,
            )
        )
    )
    eff_from = draw(st.sampled_from([0, 0, session + 1 if session > 5 else 0]))
    valid_until = draw(st.sampled_from([None, None, session + 20, max(eff_from, session - 1)]))
    profile = _make_profile(
        effective_from_session=eff_from,
        valid_until_session=valid_until,
        risk_tier=draw(st.integers(min_value=1, max_value=6)),
        permitted_asset_classes=tuple(permitted),
        excluded_issuers=tuple(excluded_issuers),
        excluded_sectors=tuple(excluded_sectors),
        min_rating_ord=draw(st.sampled_from([None, 1, 3, 6, 9, 12])),
        max_tenor_months=draw(st.sampled_from([None, 24, 60, 120])),
        max_issuer_bps=draw(st.sampled_from([None, 1000, 2500, 5000])),
        max_sector_bps=draw(st.sampled_from([None, 2000, 4500])),
        max_instrument_bps=draw(st.sampled_from([None, 1500, 3500])),
        max_growth_bps=draw(st.sampled_from([None, 0, 2500, 5000])),
        max_lowrated_bps=draw(st.sampled_from([None, 0, 2000, 4000])),
        max_illiquid_bps=draw(st.sampled_from([None, 0, 1500, 3000])),
        min_liquid_bps=draw(st.sampled_from([None, 0, 300, 1500, 5000])),
        max_duration_milli=draw(st.sampled_from([None, 2000, 5000, 8000])),
        liquidity_coverage_sessions=draw(st.sampled_from([0, 10, 21])),
        scheduled_withdrawals=withdrawals,
        cure_window_sessions=draw(st.sampled_from([5, 10])),
        exit_deadline_sessions=draw(st.sampled_from([10, 20])),
    )

    held_keys = draw(st.lists(st.sampled_from(_BOOK.ids()), max_size=5, unique=True))
    positions = {k: draw(st.integers(min_value=1, max_value=80)) for k in held_keys}
    cash = draw(st.sampled_from([0, 1, 100_000, 2_000_000, 10_000_000, 50_000_000]))

    c_state = draw(st.sampled_from(list(ComplianceState)))
    is_breached = c_state in {
        ComplianceState.BREACH_DETECTED,
        ComplianceState.CURING,
        ComplianceState.INFEASIBLE,
        ComplianceState.ESCALATED,
    }
    b_origin = draw(st.sampled_from(list(BreachOrigin))) if is_breached else None
    b_since = draw(st.integers(min_value=0, max_value=session)) if is_breached else None

    gf_keys = draw(
        st.lists(
            st.sampled_from(["R12|ISS_A", "R13|FINANCE", "R14|INS_BOND_AAA", "R08|INS_BOND_A"]),
            max_size=2,
            unique=True,
        )
    )
    gf_map = {k: draw(st.sampled_from([0, 1_000_000, 50_000_000_000])) for k in gf_keys}

    account = _make_account(
        profile,
        cash_paise=cash,
        positions=positions,
        compliance_state=c_state,
        breach_origin=b_origin,
        breach_since_session=b_since,
        grandfather_baseline=gf_map,
        infeasible_streak=draw(st.integers(min_value=0, max_value=4)),
    )

    overrides: dict[str, dict[str, Any]] = {}
    for iid in draw(st.lists(st.sampled_from(_BOOK.ids()), max_size=3, unique=True)):
        ov: dict[str, Any] = {}
        ov["status"] = draw(
            st.sampled_from(
                [
                    InstrumentStatus.ACTIVE,
                    InstrumentStatus.ACTIVE,
                    InstrumentStatus.GATED,
                    InstrumentStatus.SUSPENDED,
                ]
            )
        )
        pstate = draw(
            st.sampled_from(
                [
                    PriceState.FRESH,
                    PriceState.FRESH,
                    PriceState.STALE,
                    PriceState.MISSING,
                    PriceState.INVALID,
                ]
            )
        )
        ov["price_state"] = pstate
        if pstate in (PriceState.MISSING, PriceState.INVALID):
            ov["dirty_price"] = None
        else:
            ov["price_as_of_session"] = draw(
                st.sampled_from(
                    [session, max(0, session - 3), max(0, session - 10), max(0, session - 25)]
                )
            )
        if _BOOK[iid].rating_applicable:
            ov["rating_ord"] = draw(st.sampled_from([None, 0, 1, 6, 9, 12]))
            ov["rating_available_session"] = draw(st.sampled_from([0, session]))
        ov["capacity_buy_units"] = draw(st.sampled_from([0, 5, 100, 1_000_000]))
        ov["capacity_sell_units"] = draw(st.sampled_from([0, 5, 100, 1_000_000]))
        overrides[iid] = ov

    snap = _make_snapshot(_BOOK, session=session, overrides=overrides)

    leg_iids = draw(st.lists(st.sampled_from(_BOOK.ids()), min_size=1, max_size=4, unique=True))
    legs: list[TradeLeg] = []
    for iid in leg_iids:
        side = draw(st.sampled_from([Side.BUY, Side.SELL]))
        held = positions.get(iid, 0)
        if side == Side.SELL and held > 0 and draw(st.booleans()):
            qty = held  # hit whole-position liquidation boundary
        else:
            qty = draw(st.sampled_from([1, 2, 5, 10, 20, max(1, held + 1)]))
        legs.append(
            TradeLeg(
                instrument_id=iid,
                side=side,
                quantity=qty,
                limit_price=q6(
                    Decimal("100000.000000") if side == Side.BUY else Decimal("1.000000")
                ),
            )
        )
    basket = _make_basket(
        account,
        snap,
        tuple(legs),
        purpose=draw(st.sampled_from(list(Purpose))),
        basket_id=f"B-{session:04d}-C001-REB-001",
    )
    reserved = (
        {
            leg.instrument_id: draw(
                st.sampled_from([0, leg.quantity, leg.quantity + 5, max(0, leg.quantity - 1)])
            )
            for leg in legs
        }
        if draw(st.booleans())
        else None
    )

    return {
        "session": session,
        "ruleset": ruleset,
        "pending_ruleset": pending,
        "account": account,
        "snapshot": snap,
        "basket": basket,
        "reserved": reserved,
        "flags": {
            "ruleset_activated_this_session": draw(st.booleans()),
            "profile_updated_this_session": draw(st.booleans()),
            "flow_applied_this_session": draw(st.booleans()),
            "market_event_this_session": draw(st.booleans()),
            "cure_executed_last_session": draw(st.booleans()),
        },
    }


@settings(max_examples=200, derandomize=True, deadline=None)
@given(data=_scenario_strategy())
def test_differential_state_evaluation_property(data: dict[str, Any]) -> None:
    """State evaluation must match exactly between ComplianceEngine and reference."""
    _run_both_state(
        _BOOK,
        data["account"],
        data["snapshot"],
        data["ruleset"],
        _COSTS,
        session=data["session"],
        **data["flags"],
    )


@settings(max_examples=200, derandomize=True, deadline=None)
@given(data=_scenario_strategy())
def test_differential_basket_evaluation_property(data: dict[str, Any]) -> None:
    """Basket verdict must match exactly between ComplianceEngine and reference."""
    _run_both_basket(
        _BOOK,
        data["account"],
        data["basket"],
        data["snapshot"],
        data["ruleset"],
        _COSTS,
        session=data["session"],
        pending_ruleset=data["pending_ruleset"],
        reserved_quantities=data["reserved"],
    )
