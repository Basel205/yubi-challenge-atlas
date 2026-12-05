"""Unit tests for Section 5 frozen contracts, domain models, and JSON Schemas."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError
from scripts.gen_schemas import SCHEMA_TARGETS, SCHEMAS_DIR, render_schema

from atlas.contracts import (
    ALLOWED_SENDERS,
    AgentMessage,
    ApprovalPayload,
    ApprovedLeg,
    AssetClass,
    BasketVerdict,
    BreachOrigin,
    ClientProfile,
    ComplianceState,
    Event,
    EventType,
    FundModel,
    Instrument,
    InstrumentBook,
    LedgerRecord,
    LedgerRecordType,
    MessageType,
    PriceBasis,
    Purpose,
    Role,
    RuleResult,
    RuleStatus,
    Side,
    SignatureEnvelope,
    TradeBasket,
    TradeLeg,
    price_basis_for,
    validate_sender_permission,
)
from atlas.contracts.enums import InstrumentStatus, PriceState
from atlas.core import UnauthorizedMessage
from atlas.domain import (
    AccountState,
    InstrumentQuote,
    MarketSnapshot,
    Position,
    Receivable,
    compute_snapshot_hash,
)


@pytest.mark.unit
def test_price_basis_derivation() -> None:
    for ac in (
        AssetClass.GSEC,
        AssetClass.TBILL,
        AssetClass.CORP_BOND,
        AssetClass.NCD,
        AssetClass.FD,
    ):
        assert price_basis_for(ac) == PriceBasis.PER_100_FACE
    for ac in (
        AssetClass.DEBT_FUND,
        AssetClass.LIQUID_FUND,
        AssetClass.EQUITY,
        AssetClass.GOLD,
    ):
        assert price_basis_for(ac) == PriceBasis.PER_UNIT_PAISE


@pytest.mark.unit
def test_instrument_and_book_validation_and_immutability(
    sample_instruments: tuple[Instrument, ...],
    sample_instrument_book: InstrumentBook,
) -> None:
    assert sample_instrument_book.ids() == (
        "CORP_AAA_2028",
        "EQ_INDEX_1",
        "FD_BANK_2026",
        "GSEC_2030",
        "LIQUID_FUND_1",
    )
    assert list(sample_instrument_book) == list(sample_instrument_book.ids())
    assert len(sample_instrument_book) == 5
    assert sample_instrument_book.get("MISSING") is None
    assert "GSEC_2030" in sample_instrument_book
    assert sample_instrument_book["GSEC_2030"].price_basis == PriceBasis.PER_100_FACE

    gsec = sample_instruments[0]
    with pytest.raises(ValidationError):
        InstrumentBook(instruments={"WRONG_KEY": gsec})
    with pytest.raises(ValidationError):
        Instrument.model_validate({**gsec.model_dump(), "coupon_frequency": 3})
    with pytest.raises(ValidationError):
        Instrument.model_validate({**gsec.model_dump(), "risk_level": 7})
    with pytest.raises(ValidationError):
        Instrument.model_validate({**gsec.model_dump(), "face_value_paise": 0})
    with pytest.raises(ValidationError):
        Instrument.model_validate({**sample_instruments[4].model_dump(), "face_value_paise": 100})
    with pytest.raises(ValidationError):
        Instrument.model_validate({**gsec.model_dump(), "coupon_rate": 0.07})
    with pytest.raises(ValidationError):
        Instrument.model_validate({**gsec.model_dump(), "extra_field": 1})

    # Inconsistent dates must still parse so data_quality can quarantine them (Section 6.9)
    inconsistent = Instrument.model_validate(
        {
            **gsec.model_dump(),
            "issue_date": date(2030, 1, 1),
            "maturity_date": date(2025, 1, 1),
        }
    )
    assert inconsistent.maturity_date is not None

    # Frozen immutability
    with pytest.raises(ValidationError):
        gsec.risk_level = 2  # type: ignore[misc]

    # Duplicate instrument IDs rejected in InstrumentBook
    with pytest.raises(ValueError, match="Duplicate"):
        InstrumentBook.from_instruments((gsec, gsec))


@pytest.mark.unit
def test_client_profile_json_roundtrip_and_constraints(
    sample_client_profile: ClientProfile,
) -> None:
    raw = sample_client_profile.model_dump_json()
    reloaded = ClientProfile.model_validate_json(raw)
    assert reloaded == sample_client_profile

    with pytest.raises(ValidationError):
        ClientProfile.model_validate(
            {
                **sample_client_profile.model_dump(),
                "effective_from_session": 10,
                "valid_until_session": 5,
            }
        )
    with pytest.raises(ValidationError):
        ClientProfile.model_validate(
            {
                **sample_client_profile.model_dump(),
                "initial_holdings": (("GSEC_2030", 10), ("GSEC_2030", 20)),
            }
        )
    with pytest.raises(ValidationError):
        ClientProfile.model_validate(
            {
                **sample_client_profile.model_dump(),
                "initial_holdings": (("GSEC_2030", 0),),
            }
        )
    with pytest.raises(ValidationError):
        ClientProfile.model_validate(
            {
                **sample_client_profile.model_dump(),
                "excluded_issuers": ("BAD", "BAD"),
            }
        )


@pytest.mark.unit
def test_trade_basket_structural_rules_and_decimal_json() -> None:
    basket = TradeBasket(
        basket_id="B-0001-C001-REBAL-001",
        account_id="C001",
        agent_id="REBAL",
        purpose=Purpose.REBALANCE,
        legs=(
            TradeLeg(
                instrument_id="GSEC_2030",
                side=Side.BUY,
                quantity=10,
                limit_price=Decimal("101.25"),
            ),
        ),
        based_on_account_version=0,
        based_on_snapshot_id="M-0001",
        idempotency_key="B-0001-C001-REBAL-001",
        trigger_codes=("DRIFT",),
    )
    dumped = json.loads(basket.model_dump_json())
    assert dumped["legs"][0]["limit_price"] == "101.250000"
    assert TradeBasket.model_validate_json(basket.model_dump_json()) == basket

    # Reject float limit_price
    with pytest.raises(ValidationError):
        TradeLeg(
            instrument_id="GSEC_2030",
            side=Side.BUY,
            quantity=10,
            limit_price=101.25,  # type: ignore[arg-type]
        )

    # Reject idempotency mismatch
    with pytest.raises(ValidationError):
        TradeBasket.model_validate({**basket.model_dump(), "idempotency_key": "OTHER"})

    # Reject same instrument on both sides
    with pytest.raises(ValidationError):
        TradeBasket.model_validate(
            {
                **basket.model_dump(),
                "legs": (
                    TradeLeg(
                        instrument_id="GSEC_2030",
                        side=Side.BUY,
                        quantity=10,
                        limit_price=Decimal("101"),
                    ),
                    TradeLeg(
                        instrument_id="GSEC_2030",
                        side=Side.SELL,
                        quantity=5,
                        limit_price=Decimal("101"),
                    ),
                ),
            }
        )


@pytest.mark.unit
def test_rule_result_verdict_and_approval_contracts() -> None:
    r1 = RuleResult(
        rule_id="R12",
        rule_version=1,
        key="ISSUER_ALPHA",
        status=RuleStatus.PASS,
        applicable=True,
        measure=100_000,
        limit=200_000,
        violation=0,
        unit="paise_bps",
        reason_code="R12.PASS",
    )
    r2 = RuleResult(
        rule_id="R14",
        rule_version=1,
        key="CORP_AAA_2028",
        status=RuleStatus.BREACH,
        applicable=True,
        measure=300_000,
        limit=200_000,
        violation=100_000,
        unit="paise_bps",
        reason_code="R14.INSTRUMENT_EXCEEDED",
    )
    verdict = BasketVerdict(
        basket_id="B-0001-C001-REBAL-001",
        decision="REJECT",
        cure_mode=False,
        before=(r1,),
        after=(r1, r2),
        failed=("R14|CORP_AAA_2028",),
        evidence_hash="a" * 64,
    )
    assert verdict.decision == "REJECT"

    # Unsorted results rejected
    with pytest.raises(ValidationError):
        BasketVerdict.model_validate({**verdict.model_dump(), "before": (r2, r1)})
    with pytest.raises(ValidationError):
        BasketVerdict.model_validate({**verdict.model_dump(), "after": (r2, r1)})

    # Inapplicable rule cannot be BREACH, PASS/UNKNOWN cannot have positive violation
    with pytest.raises(ValidationError):
        RuleResult.model_validate({**r1.model_dump(), "applicable": False, "status": "BREACH"})
    with pytest.raises(ValidationError):
        RuleResult.model_validate({**r1.model_dump(), "status": "UNKNOWN", "violation": 1})

    approval = ApprovalPayload(
        approval_id="A-0001-C001-001",
        basket_id="B-0001-C001-REBAL-001",
        account_id="C001",
        account_version=0,
        ruleset_id="ruleset_v1",
        ruleset_version=1,
        ruleset_hash="b" * 64,
        market_snapshot_id="M-0001",
        legs=(
            ApprovedLeg(
                instrument_id="GSEC_2030",
                side=Side.BUY,
                quantity=10,
                limit_price=Decimal("101.25"),
            ),
        ),
        reservation_ids=("R-0001-GSEC_2030-BUY-C001",),
        nonce="c" * 32,
        issued_session=1,
        expires_session=1,
        evidence_hash="a" * 64,
    )
    env = SignatureEnvelope(
        approval_id=approval.approval_id,
        payload_hash="d" * 64,
        signature_b64="ZmFrZQ==",
        key_id="k1",
    )
    assert env.approval_id == approval.approval_id

    with pytest.raises(ValidationError):
        ApprovalPayload.model_validate({**approval.model_dump(), "expires_session": 0})


@pytest.mark.unit
def test_event_message_and_ledger_record_contracts() -> None:
    ev = Event(
        event_id="E-0001-CLIENT_DEPOSIT-001",
        type=EventType.CLIENT_DEPOSIT,
        event_session=1,
        available_session=1,
        account_id="C001",
        instrument_id=None,
        payload={"amount_paise": 1_000_000},
    )
    assert ev.type == EventType.CLIENT_DEPOSIT

    with pytest.raises(ValidationError):
        Event.model_validate({**ev.model_dump(), "payload": {"amount_paise": True}})

    for msg_type, roles in ALLOWED_SENDERS.items():
        for role in Role:
            msg = AgentMessage(
                message_id="MSG-1",
                causation_id=None,
                account_id="C001",
                account_version=0,
                session=1,
                sender_role=role,
                type=msg_type,
                schema_version=1,
                payload={"ok": 1},
                trace=("T1",),
            )
            if role in roles:
                validate_sender_permission(msg)
            else:
                with pytest.raises(UnauthorizedMessage):
                    validate_sender_permission(msg)

    with pytest.raises(ValidationError):
        AgentMessage(
            message_id="MSG-2",
            causation_id=None,
            account_id="C001",
            account_version=0,
            session=1,
            sender_role=Role.GATE,
            type=MessageType.APPROVAL_DECISION_MADE,
            schema_version=1,
            payload={"nested": [1.25]},
            trace=(),
        )

    rec = LedgerRecord(
        seq=1,
        session=0,
        type=LedgerRecordType.SESSION_OPEN,
        payload={"snapshot_id": "M-0000"},
        prev_hash="0" * 64,
        hash="1" * 64,
    )
    assert rec.seq == 1


@pytest.mark.unit
def test_domain_account_and_market_snapshot(sample_client_profile: ClientProfile) -> None:
    state = AccountState(
        account_id="C001",
        version=0,
        profile=sample_client_profile,
        cash_paise=5_000_000_00,
        positions={"GSEC_2030": Position("GSEC_2030", 100, 10_100_000, 0)},
        receivables=[Receivable("RCV-1", "COUPON", 50_000, 10, "GSEC_2030")],
        journal={"CASH": 5_000_000_00},
        compliance_state=ComplianceState.COMPLIANT,
        breach_origin=None,
        breach_since_session=None,
        grandfather_baseline={},
        last_cure_attempt_session=None,
        infeasible_streak=0,
        cum_cost_paise=0,
    )
    assert state.breach_origin is None or isinstance(state.breach_origin, BreachOrigin)

    q_a = InstrumentQuote(
        instrument_id="CORP_AAA_2028",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.FRESH,
        price_as_of_session=0,
        dirty_price=Decimal("100.5"),
        clean_price=Decimal("99.8"),
        accrued_per_100=Decimal("0.7"),
        yield_=Decimal("0.081"),
        mod_duration_milli=2500,
        rating_ord=1,
        rating_available_session=0,
        half_spread_bps=15,
        capacity_buy_units=1000,
        capacity_sell_units=1000,
    )
    q_b = q_a.model_copy(update={"instrument_id": "GSEC_2030"})
    quotes = (q_a, q_b)
    snap_hash = compute_snapshot_hash("M-0000", 0, date(2025, 4, 1), quotes)
    snap = MarketSnapshot(
        snapshot_id="M-0000",
        session=0,
        date=date(2025, 4, 1),
        quotes=quotes,
        snapshot_hash=snap_hash,
    )
    assert snap.snapshot_hash == snap_hash

    with pytest.raises(ValidationError):
        MarketSnapshot(
            snapshot_id="M-0000",
            session=0,
            date=date(2025, 4, 1),
            quotes=(q_b, q_a),
            snapshot_hash=snap_hash,
        )
    with pytest.raises(ValidationError):
        MarketSnapshot(
            snapshot_id="M-0000",
            session=0,
            date=date(2025, 4, 1),
            quotes=(q_a, q_a),
            snapshot_hash=snap_hash,
        )


@pytest.mark.unit
def test_committed_json_schemas_are_in_sync() -> None:
    for filename, model in SCHEMA_TARGETS:
        path = Path(SCHEMAS_DIR) / filename
        assert path.exists(), f"Missing schema file {path}"
        assert path.read_text(encoding="utf-8") == render_schema(model)
        # Ensure strict frozen schemas emit additionalProperties: false
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed.get("additionalProperties") is False

    fund_model = FundModel(
        modeled_duration_milli=1,
        modeled_spread_duration_milli=1,
        credit_quality_ord=None,
    )
    assert fund_model.credit_quality_ord is None


@pytest.mark.unit
def test_base_validators_fail_closed_on_forbidden_types(
    sample_instruments: tuple[Instrument, ...],
) -> None:
    gsec = sample_instruments[0]
    with pytest.raises(ValidationError):
        Instrument.model_validate({**gsec.model_dump(), "name": "   "})
    with pytest.raises(ValidationError):
        Instrument.model_validate({**gsec.model_dump(), "issue_date": "not-a-date"})
    with pytest.raises(ValidationError):
        Instrument.model_validate({**gsec.model_dump(), "coupon_rate": "-0.01"})

    with pytest.raises(ValidationError):
        TradeLeg(
            instrument_id="GSEC_2030",
            side=Side.BUY,
            quantity=1,
            limit_price=Decimal("0"),
        )
    with pytest.raises(ValidationError):
        AgentMessage(
            message_id="MSG-3",
            causation_id=None,
            account_id="C001",
            account_version=0,
            session=1,
            sender_role=Role.GATE,
            type=MessageType.APPROVAL_DECISION_MADE,
            schema_version=1,
            payload={"too_big": 2**53},
            trace=(),
        )
    with pytest.raises(ValidationError):
        AgentMessage(
            message_id="MSG-4",
            causation_id=None,
            account_id="C001",
            account_version=0,
            session=1,
            sender_role=Role.GATE,
            type=MessageType.APPROVAL_DECISION_MADE,
            schema_version=1,
            payload={"bad_set": {1, 2}},
            trace=(),
        )
