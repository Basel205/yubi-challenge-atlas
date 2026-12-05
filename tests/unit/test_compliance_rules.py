"""Unit tests for compliance gate rules R01-R25, cure criterion, prefilter, and headroom."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from atlas.compliance.engine import ComplianceEngine
from atlas.compliance.explain import explain_verdict
from atlas.compliance.headroom import max_buy_quantity, max_sell_quantity
from atlas.compliance.ruleset import load_ruleset
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import (
    AssetClass,
    ComplianceState,
    InstrumentStatus,
    PriceState,
    Purpose,
    Side,
)
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.crypto.keys import RunSigner
from atlas.domain.account import AccountState, Position
from atlas.domain.market import InstrumentQuote, MarketSnapshot
from atlas.simulation.snapshot_builder import build_market_snapshot

ROOT = Path(__file__).resolve().parents[2]


def _make_book() -> InstrumentBook:
    gsec = Instrument(
        instrument_id="INS001",
        name="7% GSec 2030",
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
    corp = Instrument(
        instrument_id="INS002",
        name="8% Corp 2028",
        asset_class=AssetClass.CORP_BOND,
        issuer_id="ISS01",
        sector="FINANCIALS",
        rating_applicable=True,
        initial_rating_ord=3,
        risk_level=2,
        liquidity_tier=2,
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
    eq = Instrument(
        instrument_id="INS003",
        name="Growth Eq",
        asset_class=AssetClass.EQUITY,
        issuer_id="ISS02",
        sector="CONSUMER",
        rating_applicable=False,
        initial_rating_ord=None,
        risk_level=5,
        liquidity_tier=1,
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
    )
    return InstrumentBook(instruments={"INS001": gsec, "INS002": corp, "INS003": eq})


def _make_snapshot(session: int = 0) -> MarketSnapshot:
    q1 = InstrumentQuote(
        instrument_id="INS001",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.FRESH,
        price_as_of_session=session,
        dirty_price=q6("100.000000"),
        clean_price=q6("100.000000"),
        accrued_per_100=q6("0.000000"),
        yield_=q6("0.070000"),
        mod_duration_milli=4000,
        rating_ord=0,
        rating_available_session=0,
        half_spread_bps=1,
        capacity_buy_units=100_000,
        capacity_sell_units=100_000,
    )
    q2 = InstrumentQuote(
        instrument_id="INS002",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.FRESH,
        price_as_of_session=session,
        dirty_price=q6("100.000000"),
        clean_price=q6("100.000000"),
        accrued_per_100=q6("0.000000"),
        yield_=q6("0.080000"),
        mod_duration_milli=2500,
        rating_ord=3,
        rating_available_session=0,
        half_spread_bps=4,
        capacity_buy_units=10_000,
        capacity_sell_units=10_000,
    )
    q3 = InstrumentQuote(
        instrument_id="INS003",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.FRESH,
        price_as_of_session=session,
        dirty_price=q6("50000.000000"),
        clean_price=q6("50000.000000"),
        accrued_per_100=q6("0.000000"),
        yield_=None,
        mod_duration_milli=0,
        rating_ord=None,
        rating_available_session=0,
        half_spread_bps=10,
        capacity_buy_units=5000,
        capacity_sell_units=5000,
    )
    return build_market_snapshot(session, date(2025, 4, 1), [q1, q2, q3])


def _make_profile(**overrides: object) -> ClientProfile:
    base: dict[str, object] = dict(
        client_id="C001",
        profile_version=1,
        archetype="INCOME_GENERATION",
        effective_from_session=0,
        valid_until_session=None,
        risk_tier=3,
        horizon_months=60,
        initial_cash_paise=100_000_000,
        initial_holdings=(),
        permitted_asset_classes=(AssetClass.GSEC, AssetClass.CORP_BOND),
        excluded_issuers=(),
        excluded_sectors=(),
        min_rating_ord=6,
        max_tenor_months=84,
        max_issuer_bps=1500,
        max_sector_bps=3000,
        max_instrument_bps=2500,
        max_growth_bps=0,
        max_lowrated_bps=500,
        max_illiquid_bps=1000,
        min_liquid_bps=1000,
        max_duration_milli=5000,
        liquidity_coverage_sessions=21,
        scheduled_withdrawals=(),
        monthly_income_target_paise=0,
        cvar_limit_bps=400,
        cost_budget_bps_per_year=75,
        cure_window_sessions=10,
        exit_deadline_sessions=20,
        notes="",
    )
    base.update(overrides)
    return ClientProfile.model_validate(base)


def test_normal_approve_and_exposure_reject_and_headroom() -> None:
    """Test R12/R14 caps, R03 min ticket, R06 asset class, and max_buy_quantity headroom."""
    book = _make_book()
    rs = load_ruleset(ROOT / "policies" / "ruleset_v1.yaml")
    signer = RunSigner.from_test_seed(b"\x01" * 32)
    engine = ComplianceEngine(book=book, signer=signer, master_seed=42)
    snap = _make_snapshot(0)

    prof = _make_profile()
    acct = AccountState.from_profile(prof)

    # Cap 1500 bps of 1Cr = 15L; headroom binary search finds exact feasible max qty.
    hdr = max_buy_quantity(
        engine=engine,
        account=acct,
        instrument_id="INS002",
        book=book,
        snapshot=snap,
        ruleset=rs,
        session=0,
        session_date=date(2025, 4, 1),
    )
    assert hdr > 0
    ok_basket = TradeBasket(
        basket_id="BSK-0000-C001-001",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.REBALANCE,
        legs=(
            TradeLeg(
                instrument_id="INS002",
                side=Side.BUY,
                quantity=hdr,
                limit_price=q6("100.500000"),
            ),
        ),
        based_on_account_version=acct.version,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="BSK-0000-C001-001",
        trigger_codes=("REBALANCE",),
    )
    v_ok, app_ok = engine.evaluate_basket(
        account=acct,
        basket=ok_basket,
        snapshot=snap,
        ruleset=rs,
        session=0,
        session_date=date(2025, 4, 1),
    )
    assert v_ok.decision == "APPROVE"
    assert app_ok is not None

    # One extra unit breaches R12|ISS01
    over_basket = TradeBasket(
        basket_id="BSK-0000-C001-002",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.REBALANCE,
        legs=(
            TradeLeg(
                instrument_id="INS002",
                side=Side.BUY,
                quantity=hdr + 1,
                limit_price=q6("100.500000"),
            ),
        ),
        based_on_account_version=acct.version,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="BSK-0000-C001-002",
        trigger_codes=("REBALANCE",),
    )
    v_over, app_over = engine.evaluate_basket(
        account=acct,
        basket=over_basket,
        snapshot=snap,
        ruleset=rs,
        session=0,
        session_date=date(2025, 4, 1),
    )
    assert v_over.decision == "REJECT"
    assert app_over is None
    assert "R12|ISS01" in v_over.failed
    assert "REJECT" in explain_verdict(v_over)

    # Buying prohibited EQUITY is caught by prefilter R06 and R10
    eq_basket = TradeBasket(
        basket_id="BSK-0000-C001-003",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.REBALANCE,
        legs=(
            TradeLeg(
                instrument_id="INS003",
                side=Side.BUY,
                quantity=1,
                limit_price=q6("50000.000000"),
            ),
        ),
        based_on_account_version=acct.version,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="BSK-0000-C001-003",
        trigger_codes=("REBALANCE",),
    )
    pf_ok, pf_fail = engine.prefilter(
        account=acct,
        basket=eq_basket,
        snapshot=snap,
        ruleset=rs,
        session=0,
        session_date=date(2025, 4, 1),
    )
    assert not pf_ok
    assert "R06|INS003" in pf_fail
    assert "R10|INS003" in pf_fail


def test_cure_criterion_blocks_netting_and_full_sell_bypasses_lot_and_ticket() -> None:
    """In cure mode, improving R12 cannot worsen R16; full liquidation exempt from min_ticket."""
    book = _make_book()
    rs = load_ruleset(ROOT / "policies" / "ruleset_v1.yaml")
    signer = RunSigner.from_test_seed(b"\x02" * 32)
    engine = ComplianceEngine(book=book, signer=signer, master_seed=42)
    snap = _make_snapshot(0)

    # Holds 60L of INS002 (60% > 15%) and 40L cash; tier-2 liquid = 40L + 98%*60L = 98.8L.
    # Use min_liquid_bps=9850: before liquid=98.8L (PASS), R12|ISS01 BREACH.
    prof2 = _make_profile(
        initial_cash_paise=40_000_000,
        initial_holdings=(("INS002", 600),),
        min_liquid_bps=9850,
    )
    acct = AccountState.from_profile(prof2)
    ev, trans = engine.evaluate_state(
        account=acct, snapshot=snap, ruleset=rs, session=0, session_date=date(2025, 4, 1)
    )
    assert ev.state == ComplianceState.BREACH_DETECTED
    acct.compliance_state = trans.new_state
    acct.breach_origin = trans.origin
    acct.breach_since_session = trans.breach_since_session

    # Selling 100 units moves tier2 into RECEIVABLE, dropping liquid < 98.5% -> R16 worsens.
    sell_100 = TradeBasket(
        basket_id="BSK-0000-C001-010",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.CURE,
        legs=(
            TradeLeg(
                instrument_id="INS002",
                side=Side.SELL,
                quantity=100,
                limit_price=q6("99.500000"),
            ),
        ),
        based_on_account_version=acct.version,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="BSK-0000-C001-010",
        trigger_codes=("CURE",),
    )
    v_net, _ = engine.evaluate_basket(
        account=acct,
        basket=sell_100,
        snapshot=snap,
        ruleset=rs,
        session=0,
        session_date=date(2025, 4, 1),
    )
    assert v_net.decision == "REJECT"
    assert "R24|" in v_net.failed

    # Tiny leftover full sell (5 units = 500k < 2M min_ticket) is exempt by R03.
    prof3 = _make_profile(
        initial_cash_paise=99_900_000,
        initial_holdings=(("INS003", 1),),
    )
    acct3 = AccountState(
        account_id="C001",
        version=1,
        profile=prof3,
        cash_paise=99_500_000,
        positions={
            "INS002": Position(
                instrument_id="INS002", quantity=5, carrying_value_paise=500_000, acquired_session=0
            )
        },
        receivables=[],
        journal={},
        compliance_state=ComplianceState.BREACH_DETECTED,
        breach_origin=None,
        breach_since_session=0,
        grandfather_baseline={},
        last_cure_attempt_session=None,
        infeasible_streak=0,
        cum_cost_paise=0,
    )
    # Force R07 breach by excluding ISS01
    prof4 = prof3.model_copy(update={"excluded_issuers": ("ISS01",)})
    acct3.profile = prof4
    assert max_sell_quantity(account=acct3, instrument_id="INS002", book=book, snapshot=snap) == 5

    # Full sell of 5 units (< 20L min_ticket) succeeds because whole-position SELL is exempt.
    full_exit = TradeBasket(
        basket_id="BSK-0000-C001-011",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.EXIT,
        legs=(
            TradeLeg(
                instrument_id="INS002",
                side=Side.SELL,
                quantity=5,
                limit_price=q6("99.500000"),
            ),
        ),
        based_on_account_version=acct3.version,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="BSK-0000-C001-011",
        trigger_codes=("EXIT",),
    )
    v_full, app_full = engine.evaluate_basket(
        account=acct3,
        basket=full_exit,
        snapshot=snap,
        ruleset=rs,
        session=0,
        session_date=date(2025, 4, 1),
    )
    assert v_full.decision == "APPROVE"
    assert app_full is not None
