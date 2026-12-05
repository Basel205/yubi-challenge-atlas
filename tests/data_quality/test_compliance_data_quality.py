"""Data quality UNKNOWN semantics and directional NAV bounds tests (6.9, GAP-003)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from atlas.compliance.engine import ComplianceEngine
from atlas.compliance.ruleset import load_ruleset
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import (
    AssetClass,
    ComplianceState,
    InstrumentStatus,
    PriceState,
    Purpose,
    RuleStatus,
    Side,
)
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.crypto.keys import RunSigner
from atlas.domain.account import AccountState, Position
from atlas.domain.market import InstrumentQuote
from atlas.simulation.snapshot_builder import build_market_snapshot

ROOT = Path(__file__).resolve().parents[2]


def _book() -> InstrumentBook:
    unrated = Instrument(
        instrument_id="INS001",
        name="Unrated Corp",
        asset_class=AssetClass.CORP_BOND,
        issuer_id="ISS01",
        sector="ENERGY",
        rating_applicable=True,
        initial_rating_ord=3,
        risk_level=2,
        liquidity_tier=3,
        is_growth=False,
        issuer_exempt=False,
        instrument_exempt=False,
        face_value_paise=100_000,
        lot_size=1,
        min_ticket_paise=2_000_000,
        issue_date=date(2024, 4, 1),
        maturity_date=date(2028, 4, 1),
        coupon_rate=Decimal("0.080000"),
        coupon_frequency=2,
        day_count="ACT/365F",
        fd_rate=None,
        fd_premature_penalty_bps=None,
        fund_model=None,
    )
    sov = Instrument(
        instrument_id="INS002",
        name="Sov GSec",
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
        coupon_rate=Decimal("0.070000"),
        coupon_frequency=2,
        day_count="30/360",
        fd_rate=None,
        fd_premature_penalty_bps=None,
        fund_model=None,
    )
    return InstrumentBook(instruments={"INS001": unrated, "INS002": sov})


def test_unknown_rating_allows_sell_cure_and_blocks_buy() -> None:
    """GAP-003: Rating=None with fresh price allows sell-only resolution, blocks BUY."""
    book = _book()
    rs = load_ruleset(ROOT / "policies" / "ruleset_v1.yaml")
    signer = RunSigner.from_test_seed(b"\x04" * 32)
    engine = ComplianceEngine(book=book, signer=signer, master_seed=42)

    prof = ClientProfile(
        client_id="C001",
        profile_version=1,
        archetype="INCOME_GENERATION",
        effective_from_session=0,
        valid_until_session=None,
        risk_tier=3,
        horizon_months=60,
        initial_cash_paise=90_000_000,
        initial_holdings=(("INS001", 100),),
        permitted_asset_classes=(AssetClass.GSEC, AssetClass.CORP_BOND),
        excluded_issuers=(),
        excluded_sectors=(),
        min_rating_ord=6,
        max_tenor_months=120,
        max_issuer_bps=2500,
        max_sector_bps=4000,
        max_instrument_bps=2500,
        max_growth_bps=0,
        max_lowrated_bps=2000,
        max_illiquid_bps=2000,
        min_liquid_bps=1000,
        max_duration_milli=6000,
        liquidity_coverage_sessions=21,
        scheduled_withdrawals=(),
        monthly_income_target_paise=0,
        cvar_limit_bps=400,
        cost_budget_bps_per_year=75,
        cure_window_sessions=10,
        exit_deadline_sessions=20,
        notes="",
    )
    acct = AccountState(
        account_id="C001",
        version=1,
        profile=prof,
        cash_paise=90_000_000,
        positions={
            "INS001": Position(
                instrument_id="INS001",
                quantity=100,
                carrying_value_paise=10_000_000,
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
    )
    q1 = InstrumentQuote(
        instrument_id="INS001",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.FRESH,
        price_as_of_session=5,
        dirty_price=q6("100.000000"),
        clean_price=q6("100.000000"),
        accrued_per_100=q6("0.000000"),
        yield_=q6("0.080000"),
        mod_duration_milli=2500,
        rating_ord=None,  # Missing rating!
        rating_available_session=0,
        half_spread_bps=20,
        capacity_buy_units=1000,
        capacity_sell_units=1000,
    )
    q2 = InstrumentQuote(
        instrument_id="INS002",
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
        capacity_buy_units=10000,
        capacity_sell_units=10000,
    )
    snap = build_market_snapshot(5, date(2025, 4, 8), [q1, q2])

    ev, trans = engine.evaluate_state(
        account=acct, snapshot=snap, ruleset=rs, session=5, session_date=date(2025, 4, 8)
    )
    assert ev.state == ComplianceState.BREACH_DETECTED
    assert "R08|INS001" in ev.unknown
    assert "R15|" in ev.unknown
    acct.compliance_state = trans.new_state
    acct.breach_origin = trans.origin
    acct.breach_since_session = trans.breach_since_session

    # BUY leg disallowed with UNKNOWN present
    buy_gsec = TradeBasket(
        basket_id="BSK-0005-C001-001",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.CURE,
        legs=(
            TradeLeg(
                instrument_id="INS002",
                side=Side.BUY,
                quantity=200,
                limit_price=q6("100.500000"),
            ),
        ),
        based_on_account_version=1,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="BSK-0005-C001-001",
        trigger_codes=("CURE",),
    )
    v_buy, _ = engine.evaluate_basket(
        account=acct,
        basket=buy_gsec,
        snapshot=snap,
        ruleset=rs,
        session=5,
        session_date=date(2025, 4, 8),
    )
    assert v_buy.decision == "REJECT"
    assert any(
        r.rule_id == "R24" and r.reason_code == "R24.BUY_NOT_ALLOWED_WITH_UNKNOWN"
        for r in v_buy.after
    )

    # Full SELL of unrated holding resolves UNKNOWN -> PASS (accepted in cure mode)
    sell_unrated = TradeBasket(
        basket_id="BSK-0005-C001-002",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.CURE,
        legs=(
            TradeLeg(
                instrument_id="INS001",
                side=Side.SELL,
                quantity=100,
                limit_price=q6("99.500000"),
            ),
        ),
        based_on_account_version=1,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="BSK-0005-C001-002",
        trigger_codes=("CURE",),
    )
    v_sell, app_sell = engine.evaluate_basket(
        account=acct,
        basket=sell_unrated,
        snapshot=snap,
        ruleset=rs,
        session=5,
        session_date=date(2025, 4, 8),
    )
    assert v_sell.decision == "APPROVE"
    assert app_sell is not None
    r08_after = [r for r in v_sell.after if r.rule_id == "R08" and r.key == "INS001"]
    assert r08_after and r08_after[0].status == RuleStatus.PASS
