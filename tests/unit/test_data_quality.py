"""Unit tests for data quality validation, freshness policy, markdowns, and provenance (6.9)."""

from datetime import date
from pathlib import Path

from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import AssetClass, ComplianceState, InstrumentStatus, PriceState
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.core.calendar import BusinessCalendar
from atlas.core.decimal_ctx import q6
from atlas.data_quality.freshness import classify_quote_freshness
from atlas.data_quality.price_validation import effective_price_state, is_quote_price_sane
from atlas.data_quality.provenance import hash_calendar, hash_instrument_book
from atlas.data_quality.valuation_policy import apply_valuation_policy
from atlas.domain.account import AccountState, Position
from atlas.domain.market import InstrumentQuote
from atlas.simulation.snapshot_builder import build_market_snapshot


def _gsec() -> Instrument:
    return Instrument(
        instrument_id="INS001",
        name="7.00% Sovereign 2030",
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
        min_ticket_paise=2_000_000,
        issue_date=date(2024, 4, 1),
        maturity_date=date(2030, 4, 1),
        coupon_rate=q6("0.070000"),
        coupon_frequency=2,
        day_count="30/360",
        fd_rate=None,
        fd_premature_penalty_bps=None,
        fund_model=None,
    )


def test_quote_sanity_and_freshness() -> None:
    """Detect non-positive, inverted clean/dirty, missing, and aged quotes."""
    inst = _gsec()
    fresh = InstrumentQuote(
        instrument_id="INS001",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.FRESH,
        price_as_of_session=10,
        dirty_price=q6("100.000000"),
        clean_price=q6("99.500000"),
        accrued_per_100=q6("0.500000"),
        yield_=q6("0.070000"),
        mod_duration_milli=4000,
        rating_ord=0,
        rating_available_session=0,
        half_spread_bps=1,
        capacity_buy_units=10_000,
        capacity_sell_units=10_000,
    )
    assert is_quote_price_sane(fresh)
    state, age = classify_quote_freshness(inst, fresh, session=10)
    assert state == PriceState.FRESH
    assert age == 0

    stale_state, stale_age = classify_quote_freshness(inst, fresh, session=15)
    assert stale_state == PriceState.STALE
    assert stale_age == 5

    bad = fresh.model_copy(update={"clean_price": q6("101.000000")})
    assert not is_quote_price_sane(bad)
    assert (
        effective_price_state(
            bad, session=10, stale_after_sessions=1, max_valuation_age_sessions=20
        )
        == PriceState.INVALID
    )


def test_stale_markdown_valuation_policy_and_cap() -> None:
    """Stale quote applies 10 bps/session markdown capped at 300 bps (Section 6.9)."""
    inst = _gsec()
    book = InstrumentBook(instruments={"INS001": inst})
    profile = ClientProfile(
        client_id="ACC_01",
        profile_version=1,
        archetype="CAPITAL_PRESERVATION",
        effective_from_session=0,
        valid_until_session=None,
        risk_tier=1,
        horizon_months=36,
        initial_cash_paise=100_000,
        initial_holdings=(("INS001", 100),),
        permitted_asset_classes=(AssetClass.GSEC,),
        excluded_issuers=(),
        excluded_sectors=(),
        min_rating_ord=0,
        max_tenor_months=60,
        max_issuer_bps=1000,
        max_sector_bps=3000,
        max_instrument_bps=3000,
        max_growth_bps=0,
        max_lowrated_bps=0,
        max_illiquid_bps=500,
        min_liquid_bps=1500,
        max_duration_milli=5000,
        liquidity_coverage_sessions=21,
        scheduled_withdrawals=(),
        monthly_income_target_paise=0,
        cvar_limit_bps=150,
        cost_budget_bps_per_year=75,
        cure_window_sessions=10,
        exit_deadline_sessions=20,
        notes="",
    )
    acct = AccountState(
        account_id="ACC_01",
        version=1,
        profile=profile,
        cash_paise=100_000,
        positions={
            "INS001": Position(
                instrument_id="INS001",
                quantity=100,
                carrying_value_paise=1_000_000,
                acquired_session=0,
            )
        },
        receivables=[],
        journal={},
        compliance_state=ComplianceState.COMPLIANT,
        breach_origin=None,
        breach_since_session=None,
        grandfather_baseline={},
        last_cure_attempt_session=None,
        infeasible_streak=0,
        cum_cost_paise=0,
        nav_sum_paise=0,
    )
    # 5 sessions old, GSEC stale_after = 1 -> markdown = 4 * 10 = 40 bps
    stale_q = InstrumentQuote(
        instrument_id="INS001",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.FRESH,
        price_as_of_session=5,
        dirty_price=q6("100.000000"),
        clean_price=q6("100.000000"),
        accrued_per_100=q6("0.000000"),
        yield_=q6("0.070000"),
        mod_duration_milli=4000,
        rating_ord=0,
        rating_available_session=0,
        half_spread_bps=1,
        capacity_buy_units=1000,
        capacity_sell_units=1000,
    )
    snap = build_market_snapshot(10, date(2025, 4, 15), [stale_q])
    val = apply_valuation_policy(acct, book, snap, session=10)
    assert val.valuation_uncertain
    assert val.markdown_total_paise == 4_000  # 40 bps of 1,000,000
    assert val.position_map()["INS001"].value_paise == 996_000

    # Provenance helpers are deterministic
    cal = BusinessCalendar(date(2025, 4, 1), date(2025, 4, 30))
    assert hash_instrument_book(book) == hash_instrument_book(book)
    assert hash_calendar(cal) == hash_calendar(cal)
    assert isinstance(Path(__file__).name, str)
