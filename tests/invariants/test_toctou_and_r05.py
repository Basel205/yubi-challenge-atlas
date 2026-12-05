"""TOCTOU and all 10 R05 approval validation security tests (Sections 8.3, 9.6)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from atlas.compliance.approvals import mint
from atlas.contracts.approvals import ApprovedLeg
from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import AssetClass, InstrumentStatus, PriceState, Purpose, Side
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.contracts.trades import TradeBasket, TradeLeg
from atlas.core.decimal_ctx import q6
from atlas.crypto.keys import RunSigner
from atlas.domain.account import AccountState
from atlas.domain.market import InstrumentQuote
from atlas.execution.executor import Executor
from atlas.execution.idempotency import IdempotencyRegistry
from atlas.execution.validation import validate_approval_r05
from atlas.ledger.writer import LedgerWriter
from atlas.liquidity.reservations import ReservationStore
from atlas.simulation.snapshot_builder import build_market_snapshot


def _setup_fixture() -> tuple[InstrumentBook, AccountState, object, RunSigner, TradeBasket, object]:
    inst = Instrument(
        instrument_id="INS001",
        name="7% GSec",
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
    book = InstrumentBook(instruments={"INS001": inst})
    prof = ClientProfile(
        client_id="C001",
        profile_version=1,
        archetype="INCOME_GENERATION",
        effective_from_session=0,
        valid_until_session=None,
        risk_tier=3,
        horizon_months=60,
        initial_cash_paise=10_000_000,
        initial_holdings=(),
        permitted_asset_classes=(AssetClass.GSEC,),
        excluded_issuers=(),
        excluded_sectors=(),
        min_rating_ord=6,
        max_tenor_months=120,
        max_issuer_bps=2500,
        max_sector_bps=4000,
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
    acct = AccountState.from_profile(prof)
    q1 = InstrumentQuote(
        instrument_id="INS001",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.FRESH,
        price_as_of_session=0,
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
    snap = build_market_snapshot(0, date(2025, 4, 1), [q1])
    signer = RunSigner.from_test_seed(b"\x11" * 32)
    basket = TradeBasket(
        basket_id="B-0000-C001-REB-001",
        account_id="C001",
        agent_id="REB",
        purpose=Purpose.REBALANCE,
        legs=(
            TradeLeg(
                instrument_id="INS001",
                side=Side.BUY,
                quantity=200,
                limit_price=q6("100.010000"),
            ),
        ),
        based_on_account_version=1,
        based_on_snapshot_id=snap.snapshot_id,
        idempotency_key="B-0000-C001-REB-001",
        trigger_codes=("TEST",),
    )
    approved = mint(
        signer=signer,
        master_seed=42,
        session=0,
        sequence_num=1,
        basket=basket,
        account_version=acct.version,
        ruleset_id="RS",
        ruleset_version=1,
        ruleset_hash="h_rs1",
        market_snapshot_id=snap.snapshot_id,
        approved_legs=(
            ApprovedLeg(
                instrument_id="INS001",
                side=Side.BUY,
                quantity=200,
                limit_price=q6("100.010000"),
            ),
        ),
        reservation_ids=("R-0000-INS001-BUY-C001",),
        evidence_hash="evh",
    )
    return book, acct, snap, signer, basket, approved


def test_all_10_r05_toctou_checks_and_duplicate_idempotency(tmp_path: Path) -> None:
    """Test every single R05 failure check 1..10 plus duplicate idempotency drop."""
    from atlas.compliance.approvals import ApprovedBasket
    from atlas.domain.market import MarketSnapshot

    book, acct, snap_obj, signer, basket, app_obj = _setup_fixture()
    assert isinstance(snap_obj, MarketSnapshot)
    assert isinstance(app_obj, ApprovedBasket)

    res_store = ReservationStore()
    res_store.reserve(
        session=0,
        instrument_id="INS001",
        side=Side.BUY,
        account_id="C001",
        quantity=200,
        session_capacity_units=1000,
    )
    idem = IdempotencyRegistry()
    exec_prices = {"INS001": q6("100.010000")}

    # Baseline clean pass
    assert (
        validate_approval_r05(
            approved=app_obj,
            allocated_basket=basket,
            account=acct,
            active_ruleset_hash="h_rs1",
            snapshot=snap_obj,
            session=0,
            verifier=signer.verifier,
            idempotency=idem,
            reservations=res_store,
            exec_prices_by_instrument=exec_prices,
        )
        is None
    )

    # (2) Payload hash mismatch / (1) signature invalid
    bad_sig_app = mint(
        signer=RunSigner.from_test_seed(b"\x22" * 32),
        master_seed=42,
        session=0,
        sequence_num=1,
        basket=basket,
        account_version=acct.version,
        ruleset_id="RS",
        ruleset_version=1,
        ruleset_hash="h_rs1",
        market_snapshot_id=snap_obj.snapshot_id,
        approved_legs=app_obj.payload.legs,
        reservation_ids=app_obj.payload.reservation_ids,
        evidence_hash="evh",
    )
    assert (
        validate_approval_r05(
            approved=bad_sig_app,
            allocated_basket=basket,
            account=acct,
            active_ruleset_hash="h_rs1",
            snapshot=snap_obj,
            session=0,
            verifier=signer.verifier,
            idempotency=idem,
            reservations=res_store,
            exec_prices_by_instrument=exec_prices,
        )
        == "R05.SIGNATURE_INVALID"
    )

    # (3) Legs mismatch (mutated allocated basket qty)
    alt_basket = basket.model_copy(
        update={
            "legs": (
                TradeLeg(
                    instrument_id="INS001",
                    side=Side.BUY,
                    quantity=210,
                    limit_price=q6("100.010000"),
                ),
            )
        }
    )
    assert (
        validate_approval_r05(
            approved=app_obj,
            allocated_basket=alt_basket,
            account=acct,
            active_ruleset_hash="h_rs1",
            snapshot=snap_obj,
            session=0,
            verifier=signer.verifier,
            idempotency=idem,
            reservations=res_store,
            exec_prices_by_instrument=exec_prices,
        )
        == "R05.LEGS_MISMATCH"
    )

    # (4) Nonce reused
    idem_used = IdempotencyRegistry()
    idem_used.mark_executed(nonce=app_obj.payload.nonce, idempotency_key="OTHER")
    assert (
        validate_approval_r05(
            approved=app_obj,
            allocated_basket=basket,
            account=acct,
            active_ruleset_hash="h_rs1",
            snapshot=snap_obj,
            session=0,
            verifier=signer.verifier,
            idempotency=idem_used,
            reservations=res_store,
            exec_prices_by_instrument=exec_prices,
        )
        == "R05.NONCE_REUSED"
    )

    # (5) Account version changed after approval
    acct_v2 = acct.clone()
    acct_v2.version = 2
    assert (
        validate_approval_r05(
            approved=app_obj,
            allocated_basket=basket,
            account=acct_v2,
            active_ruleset_hash="h_rs1",
            snapshot=snap_obj,
            session=0,
            verifier=signer.verifier,
            idempotency=idem,
            reservations=res_store,
            exec_prices_by_instrument=exec_prices,
        )
        == "R05.ACCOUNT_VERSION_MISMATCH"
    )

    # (6) Ruleset changed
    assert (
        validate_approval_r05(
            approved=app_obj,
            allocated_basket=basket,
            account=acct,
            active_ruleset_hash="h_rs2",
            snapshot=snap_obj,
            session=0,
            verifier=signer.verifier,
            idempotency=idem,
            reservations=res_store,
            exec_prices_by_instrument=exec_prices,
        )
        == "R05.RULESET_HASH_MISMATCH"
    )

    # (7) Snapshot changed
    snap2 = build_market_snapshot(1, date(2025, 4, 2), snap_obj.quotes)
    assert (
        validate_approval_r05(
            approved=app_obj,
            allocated_basket=basket,
            account=acct,
            active_ruleset_hash="h_rs1",
            snapshot=snap2,
            session=0,
            verifier=signer.verifier,
            idempotency=idem,
            reservations=res_store,
            exec_prices_by_instrument=exec_prices,
        )
        == "R05.SNAPSHOT_MISMATCH"
    )

    # (8) Approval expired
    assert (
        validate_approval_r05(
            approved=app_obj,
            allocated_basket=basket,
            account=acct,
            active_ruleset_hash="h_rs1",
            snapshot=snap_obj,
            session=1,
            verifier=signer.verifier,
            idempotency=idem,
            reservations=res_store,
            exec_prices_by_instrument=exec_prices,
        )
        == "R05.EXPIRED_OR_NOT_YET_VALID"
    )

    # (10) Execution price breached limit_price
    assert (
        validate_approval_r05(
            approved=app_obj,
            allocated_basket=basket,
            account=acct,
            active_ruleset_hash="h_rs1",
            snapshot=snap_obj,
            session=0,
            verifier=signer.verifier,
            idempotency=idem,
            reservations=res_store,
            exec_prices_by_instrument={"INS001": q6("100.020000")},
        )
        == "R05.LIMIT_PRICE_BREACHED"
    )

    # Full atomic execution + duplicate idempotency rejection
    writer = LedgerWriter(
        ledger_path=tmp_path / "ledger.jsonl",
        signatures_path=tmp_path / "signatures.jsonl",
        checkpoints_path=tmp_path / "checkpoints.jsonl",
    )
    executor = Executor(book=book, verifier=signer.verifier)
    live = {"C001": acct}
    out = executor.execute_batch(
        approved_items=[(app_obj, basket), (app_obj, basket)],
        live_accounts=live,
        profiles_by_account={"C001": {1: acct.profile}},
        active_ruleset_hash="h_rs1",
        snapshot=snap_obj,
        session=0,
        session_date=date(2025, 4, 1),
        writer=writer,
        idempotency=idem,
        reservations=res_store,
    )
    assert out[0].status == "EXECUTED"
    assert out[1].status == "DROPPED_IDEMPOTENT"
    assert live["C001"].positions["INS001"].quantity == 200


def test_r05_payload_hash_and_reservation_checks() -> None:
    """R05 checks (2) and (9), not asserted in the test above: edited payload, no reservation."""
    import copy

    from atlas.compliance.approvals import ApprovedBasket
    from atlas.domain.market import MarketSnapshot

    _book, acct, snap_obj, signer, basket, app_obj = _setup_fixture()
    assert isinstance(snap_obj, MarketSnapshot)
    assert isinstance(app_obj, ApprovedBasket)
    exec_prices = {"INS001": q6("100.010000")}

    def check(approved: ApprovedBasket, reservations: ReservationStore) -> str | None:
        return validate_approval_r05(
            approved=approved,
            allocated_basket=basket,
            account=acct,
            active_ruleset_hash="h_rs1",
            snapshot=snap_obj,
            session=0,
            verifier=signer.verifier,
            idempotency=IdempotencyRegistry(),
            reservations=reservations,
            exec_prices_by_instrument=exec_prices,
        )

    # (2) A signed approval whose payload is edited afterwards (envelope unchanged).
    tampered = copy.copy(app_obj)
    object.__setattr__(
        tampered, "_payload", app_obj.payload.model_copy(update={"expires_session": 99})
    )
    assert check(tampered, ReservationStore()) == "R05.PAYLOAD_HASH_MISMATCH"

    # (9) A valid approval whose liquidity reservation does not exist.
    assert check(app_obj, ReservationStore()) == "R05.RESERVATION_INVALID"
