"""Unit tests for Section 5/19 frozen contracts, domain models, policies, and JSON Schemas."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError
from scripts.gen_schemas import SCHEMA_TARGETS, render_schema

from atlas.contracts import (
    AgentMessage,
    ApprovalPayload,
    ApprovedLeg,
    AssetClass,
    BasketVerdict,
    BreachOrigin,
    Case,
    CaseEvidence,
    CaseStatus,
    CaseType,
    ClientProfile,
    ComplianceState,
    Event,
    EventType,
    FundModel,
    Instrument,
    InstrumentBook,
    InstrumentStatus,
    LedgerRecord,
    LedgerRecordType,
    MessageType,
    PriceBasis,
    PriceState,
    Purpose,
    Role,
    RuleResult,
    RuleSetDef,
    RuleStatus,
    Side,
    SignatureEnvelope,
    StateEvaluation,
    TradeBasket,
    TradeLeg,
    price_basis_for,
    validate_sender_permission,
)
from atlas.core import UnauthorizedMessage, canonical_bytes
from atlas.domain import (
    AccountState,
    AgentView,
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
def test_instrument_and_book_quarantine_and_immutability(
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
    assert not sample_instrument_book.is_quarantined("GSEC_2030")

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

    # Inconsistent dates parse cleanly and are quarantined by InstrumentBook (Section 6.9)
    inconsistent = Instrument.model_validate(
        {
            **gsec.model_dump(),
            "instrument_id": "BAD_DATES",
            "issue_date": date(2030, 1, 1),
            "maturity_date": date(2025, 1, 1),
        }
    )
    q_book = InstrumentBook.from_instruments((*sample_instruments, inconsistent))
    assert q_book.is_quarantined("BAD_DATES")
    assert q_book.quarantined["BAD_DATES"] == "MATURITY_BEFORE_ISSUE"

    with pytest.raises(ValidationError):
        gsec.risk_level = 2  # type: ignore[misc]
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
                "scheduled_withdrawals": (
                    {"session": 5, "amount_paise": 1000, "available_session": 6},
                ),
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

    with pytest.raises(ValidationError):
        TradeLeg(
            instrument_id="GSEC_2030",
            side=Side.BUY,
            quantity=10,
            limit_price=101.25,  # type: ignore[arg-type]
        )
    with pytest.raises(ValidationError):
        TradeBasket.model_validate({**basket.model_dump(), "idempotency_key": "OTHER"})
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
def test_bigint_rule_result_verdict_state_eval_and_approval() -> None:
    big_measure = 10**18 + 7  # > 2^53
    r1 = RuleResult(
        rule_id="R12",
        rule_version=1,
        key="ISSUER_ALPHA",
        status=RuleStatus.PASS,
        applicable=True,
        measure=big_measure,
        limit=2 * 10**18,
        violation=0,
        unit="paise_bps",
        reason_code="R12.PASS",
    )
    r2 = RuleResult(
        rule_id="R21",
        rule_version=1,
        key="",
        status=RuleStatus.BREACH,
        applicable=True,
        measure=500,
        limit=400,
        violation=100,
        unit="bps",
        reason_code="R21.CVAR_EXCEEDED",
    )
    serialized = json.loads(r1.model_dump_json())
    assert serialized["measure"] == str(big_measure)
    assert serialized["limit"] == str(2 * 10**18)
    assert serialized["violation"] == "0"
    assert RuleResult.model_validate_json(r1.model_dump_json()) == r1
    assert canonical_bytes(r1) == canonical_bytes(serialized)

    verdict = BasketVerdict(
        basket_id="B-0001-C001-REBAL-001",
        decision="REJECT",
        cure_mode=False,
        before=(r1,),
        after=(r1, r2),
        failed=("R21|",),
        evidence_hash="a" * 64,
    )
    assert canonical_bytes(verdict) == canonical_bytes(json.loads(verdict.model_dump_json()))

    state_eval = StateEvaluation(
        account_id="C001",
        session=1,
        state=ComplianceState.COMPLIANT,
        origin=None,
        results=(r1,),
        failing=(),
        unknown=(),
        valuation_uncertain=False,
    )
    assert state_eval.results[0].measure == big_measure

    with pytest.raises(ValidationError):
        BasketVerdict.model_validate({**verdict.model_dump(), "before": (r2, r1)})
    with pytest.raises(ValidationError):
        BasketVerdict.model_validate({**verdict.model_dump(), "after": (r2, r1)})
    with pytest.raises(ValidationError):
        RuleResult.model_validate({**r1.model_dump(), "applicable": False, "status": "BREACH"})
    with pytest.raises(ValidationError):
        RuleResult.model_validate({**r1.model_dump(), "status": "UNKNOWN", "violation": 1})
    with pytest.raises(ValidationError):
        RuleResult.model_validate({**r1.model_dump(), "measure": True})

    approval = ApprovalPayload(
        approval_id="A-0001-C001-001",
        basket_id="B-0001-C001-REBAL-001",
        account_id="C001",
        account_version=0,
        ruleset_id="RS",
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
def test_event_message_permissions_and_ledger_record_contracts() -> None:
    ev = Event(
        event_id="E-0001-CLIENT_DEPOSIT-001",
        type=EventType.CLIENT_DEPOSIT,
        event_session=1,
        available_session=1,
        account_id="C001",
        instrument_id=None,
        payload={"amount_paise": 1_000_000},
    )
    assert ev.typed_payload().model_dump() == {"amount_paise": 1_000_000}

    with pytest.raises(ValidationError):
        Event.model_validate({**ev.model_dump(), "payload": {"amount_paise": True}})
    with pytest.raises(ValidationError):
        Event.model_validate({**ev.model_dump(), "payload": {"wrong_key": 100}})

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
    cure_basket = basket.model_copy(update={"purpose": Purpose.CURE})

    msg_rebal = AgentMessage(
        message_id="MSG-0001-REBALANCING-00001",
        causation_id=None,
        account_id="C001",
        account_version=0,
        session=1,
        sender_role=Role.REBALANCING,
        type=MessageType.TRADE_BASKET_PROPOSED,
        schema_version=1,
        payload={"basket": basket.model_dump(mode="json")},
        trace=("T1",),
    )
    validate_sender_permission(msg_rebal)

    msg_wrong_purpose = msg_rebal.model_copy(
        update={"payload": {"basket": cure_basket.model_dump(mode="json")}}
    )
    with pytest.raises(UnauthorizedMessage):
        validate_sender_permission(msg_wrong_purpose)

    msg_orchestrator = AgentMessage(
        message_id="MSG-0001-ORCHESTRATOR-00001",
        causation_id=None,
        account_id="C001",
        account_version=0,
        session=1,
        sender_role=Role.ORCHESTRATOR,
        type=MessageType.HEADROOM_RESPONSE,
        schema_version=1,
        payload={
            "instrument_id": "GSEC_2030",
            "side": "BUY",
            "max_quantity": 10,
            "account_version": 0,
            "snapshot_id": "M-0001",
        },
        trace=(),
    )
    with pytest.raises(UnauthorizedMessage):
        validate_sender_permission(msg_orchestrator)

    case_obj = Case(
        case_id="CASE-0001-C001-01",
        account_id="C001",
        type=CaseType.INFEASIBLE_CURE,
        opened_session=1,
        status=CaseStatus.OPEN,
        components=("R12|ISSUER_ALPHA",),
        evidence=CaseEvidence(
            state_hash="e" * 64,
            nav_paise=100_000,
            attempted_basket_ids=(),
            notes=("infeasible",),
        ),
        updates=(1,),
    )
    assert case_obj.type == CaseType.INFEASIBLE_CURE

    rec = LedgerRecord(
        seq=1,
        session=0,
        type=LedgerRecordType.SOFT_ALERT,
        payload={
            "account_id": "C001",
            "rule_id": "R21",
            "measure": str(10**16),
            "limit": "400",
            "unit": "bps",
        },
        prev_hash="0" * 64,
        hash="1" * 64,
    )
    assert canonical_bytes(rec) == canonical_bytes(json.loads(rec.model_dump_json()))


@pytest.mark.unit
def test_domain_account_state_hash_and_market_agent_view(
    sample_client_profile: ClientProfile,
    sample_instruments: tuple[Instrument, ...],
) -> None:
    state = AccountState(
        account_id="C001",
        version=0,
        profile=sample_client_profile,
        cash_paise=5_000_000_00,
        positions={"GSEC_2030": Position("GSEC_2030", 100, 10_100_000, 0)},
        receivables=[Receivable("RCV-0000-C001-001", "COUPON", 50_000, 10, "GSEC_2030")],
        journal={"CASH": 5_000_000_00},
        compliance_state=ComplianceState.COMPLIANT,
        breach_origin=None,
        breach_since_session=None,
        grandfather_baseline={"R12|ISSUER_ALPHA": 10**17},
        last_cure_attempt_session=None,
        infeasible_streak=0,
        cum_cost_paise=0,
        nav_sum_paise=500_000_000,
    )
    assert state.breach_origin is None or isinstance(state.breach_origin, BreachOrigin)
    h1 = state.state_hash()
    assert len(h1) == 64
    assert state.clone().state_hash() == h1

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
        rating_available_session=5,
        half_spread_bps=15,
        capacity_buy_units=1000,
        capacity_sell_units=1000,
    )
    q_b = q_a.model_copy(update={"instrument_id": "GSEC_2030", "rating_available_session": 0})
    dumped_quote = json.loads(q_a.model_dump_json())
    assert "yield" in dumped_quote and "yield_" not in dumped_quote
    assert InstrumentQuote.model_validate_json(q_a.model_dump_json()) == q_a

    quotes = (q_a, q_b)
    snap_hash = compute_snapshot_hash("M-0000", 0, date(2025, 4, 1), quotes)
    snap = MarketSnapshot(
        snapshot_id="M-0000",
        session=0,
        date=date(2025, 4, 1),
        quotes=quotes,
        snapshot_hash=snap_hash,
    )
    assert snap.quote_for("GSEC_2030") == q_b

    future_ev = Event(
        event_id="E-0005-CLIENT_DEPOSIT-001",
        type=EventType.CLIENT_DEPOSIT,
        event_session=5,
        available_session=5,
        account_id="C001",
        instrument_id=None,
        payload={"amount_paise": 1000},
    )
    view = AgentView.build(snap, session=0, events=(future_ev,))
    assert len(view.events) == 0
    assert view.quote_for("CORP_AAA_2028") is not None
    assert view.quote_for("CORP_AAA_2028").rating_ord is None  # type: ignore[union-attr]
    assert view.quote_for("GSEC_2030").rating_ord == 1  # type: ignore[union-attr]


@pytest.mark.unit
def test_committed_policies_configs_and_json_schemas_are_valid() -> None:
    for path in (Path("policies/ruleset_v1.yaml"), Path("policies/ruleset_v2_example.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        rs = RuleSetDef.model_validate(raw)
        assert len(rs.rules) == 25
        assert len(rs.ruleset_hash()) == 64

    for target, model in SCHEMA_TARGETS:
        assert target.exists(), f"Missing schema file {target}"
        assert target.read_text(encoding="utf-8") == render_schema(model)
        parsed = json.loads(target.read_text(encoding="utf-8"))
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
