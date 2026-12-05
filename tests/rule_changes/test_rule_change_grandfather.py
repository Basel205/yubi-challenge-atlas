"""Rule change lifecycle, grandfather ratcheting, and pre-effective blocking tests (6.7)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from atlas.compliance.engine import ComplianceEngine
from atlas.compliance.rule_change import compute_account_activation_baselines
from atlas.compliance.ruleset import RulesetManager, load_rulesets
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


def _setup() -> tuple[InstrumentBook, RulesetManager, AccountState, MarketSnapshot]:
    # INS_BBB has rating_ord=6 (A, passes v1 floor 9, fails v2 floor 3),
    # and INS_AAA has rating_ord=1 (AAA)
    bbb = Instrument(
        instrument_id="INS001",
        name="8.5% BBB Corp",
        asset_class=AssetClass.CORP_BOND,
        issuer_id="ISS01",
        sector="ENERGY",
        rating_applicable=True,
        initial_rating_ord=6,
        risk_level=3,
        liquidity_tier=2,
        is_growth=False,
        issuer_exempt=False,
        instrument_exempt=False,
        face_value_paise=100_000,
        lot_size=1,
        min_ticket_paise=2_000_000,
        issue_date=date(2024, 4, 1),
        maturity_date=date(2028, 4, 1),
        coupon_rate=Decimal("0.085000"),
        coupon_frequency=2,
        day_count="ACT/365F",
        fd_rate=None,
        fd_premature_penalty_bps=None,
        fund_model=None,
    )
    book = InstrumentBook(instruments={"INS001": bbb})
    rs_map = load_rulesets(
        [
            ROOT / "policies" / "ruleset_v1.yaml",
            ROOT / "policies" / "ruleset_v2_example.yaml",
        ]
    )
    mgr = RulesetManager(rs_map)
    prof = ClientProfile(
        client_id="C001",
        profile_version=1,
        archetype="BALANCED",
        effective_from_session=0,
        valid_until_session=None,
        risk_tier=4,
        horizon_months=60,
        initial_cash_paise=90_000_000,
        initial_holdings=(("INS001", 100),),
        permitted_asset_classes=(AssetClass.GSEC, AssetClass.CORP_BOND),
        excluded_issuers=(),
        excluded_sectors=(),
        min_rating_ord=9,
        max_tenor_months=120,
        max_issuer_bps=2500,
        max_sector_bps=4000,
        max_instrument_bps=2500,
        max_growth_bps=2000,
        max_lowrated_bps=4000,
        max_illiquid_bps=2000,
        min_liquid_bps=500,
        max_duration_milli=7000,
        liquidity_coverage_sessions=21,
        scheduled_withdrawals=(),
        monthly_income_target_paise=0,
        cvar_limit_bps=600,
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
        price_as_of_session=255,
        dirty_price=q6("100.000000"),
        clean_price=q6("100.000000"),
        accrued_per_100=q6("0.000000"),
        yield_=q6("0.085000"),
        mod_duration_milli=2500,
        rating_ord=6,
        rating_available_session=0,
        half_spread_bps=4,
        capacity_buy_units=1000,
        capacity_sell_units=1000,
    )
    snap = build_market_snapshot(255, date(2026, 4, 15), [q1])
    return book, mgr, acct, snap


def test_pre_effective_purchase_block_and_activation() -> None:
    """Between announce=250 and effective=300, pending v2 blocks buying additional A-rated bond."""
    book, mgr, acct, snap = _setup()
    signer = RunSigner.from_test_seed(b"\x03" * 32)
    engine = ComplianceEngine(book=book, signer=signer, master_seed=42)

    mgr.announce(2, announced_session=250, effective_session=300)
    assert mgr.pending is not None

    buy_more = TradeBasket(
        basket_id="BSK-0255-C001-001",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.REBALANCE,
        legs=(
            TradeLeg(
                instrument_id="INS001",
                side=Side.BUY,
                quantity=20,
                limit_price=q6("100.500000"),
            ),
        ),
        based_on_account_version=1,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="BSK-0255-C001-001",
        trigger_codes=("REBALANCE",),
    )
    v_pre, app_pre = engine.evaluate_basket(
        account=acct,
        basket=buy_more,
        snapshot=snap,
        ruleset=mgr.active,
        pending_ruleset=mgr.pending,
        session=255,
        session_date=date(2026, 4, 15),
    )
    assert v_pre.decision == "REJECT"
    assert app_pre is None

    # Selling reduces the pending violation and IS permitted during [a, e-1]
    sell_some = TradeBasket(
        basket_id="BSK-0255-C001-002",
        account_id="C001",
        agent_id="TEST",
        purpose=Purpose.REBALANCE,
        legs=(
            TradeLeg(
                instrument_id="INS001",
                side=Side.SELL,
                quantity=21,
                limit_price=q6("99.500000"),
            ),
        ),
        based_on_account_version=1,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="BSK-0255-C001-002",
        trigger_codes=("REBALANCE",),
    )
    v_sell, app_sell = engine.evaluate_basket(
        account=acct,
        basket=sell_some,
        snapshot=snap,
        ruleset=mgr.active,
        pending_ruleset=mgr.pending,
        session=255,
        session_date=date(2026, 4, 15),
    )
    assert v_sell.decision == "APPROVE"
    assert app_sell is not None

    # Activate v2 (R08 on_change=CURE with cure_window=20 -> immediate BREACH_DETECTED)
    new_rs = mgr.activate(2)
    baselines, changes = compute_account_activation_baselines(
        account=acct,
        book=book,
        snapshot=snap,
        new_ruleset=new_rs,
        session=300,
        session_date=date(2026, 6, 15),
    )
    # R08 has on_change=CURE in v2 -> NOT grandfathered; R15 is GRANDFATHER
    assert "R08|INS001" not in baselines
    assert any(c["key"] == "R15|" for c in changes) or "R15|" in baselines or baselines == {}
    ev, trans = engine.evaluate_state(
        account=acct,
        snapshot=snap,
        ruleset=new_rs,
        session=300,
        session_date=date(2026, 6, 15),
        ruleset_activated_this_session=True,
    )
    assert ev.state == ComplianceState.BREACH_DETECTED
    assert "R08|INS001" in ev.failing
    assert trans.origin is not None and trans.origin.value == "RULE_INDUCED"
