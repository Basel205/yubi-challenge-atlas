"""Unit tests for domain.valuation and domain.apply (Sections 6.2, 6.9, 8.2, 8.8)."""

from datetime import date
from decimal import Decimal

import pytest

from atlas.contracts import (
    ClientProfile,
    ComplianceState,
    Event,
    EventType,
    Instrument,
    InstrumentBook,
    InstrumentStatus,
    LedgerRecord,
    LedgerRecordType,
    Posting,
    PostingEntry,
    PriceState,
)
from atlas.core import canonical_hash, genesis_hash
from atlas.domain import (
    AccountState,
    InstrumentQuote,
    MarketSnapshot,
    Position,
    Receivable,
    apply_ledger_record,
    compute_snapshot_hash,
    value_account,
)


def _make_state(profile: ClientProfile) -> AccountState:
    return AccountState(
        account_id="C001",
        version=0,
        profile=profile,
        cash_paise=1_000_000,
        positions={
            "GSEC_2030": Position("GSEC_2030", 10, 100_000, 0),
            "CORP_AAA_2028": Position("CORP_AAA_2028", 1, 100_000, 0),
        },
        receivables=[Receivable("RCV-0000-C001-001", "SALE_PROCEEDS", 25_000, 2, "GSEC_2030")],
        journal={
            "CASH": 1_000_000,
            "HOLDINGS_MV": 200_000,
            "RECEIVABLES": 25_000,
            "CLIENT_CAPITAL": 1_225_000,
        },
        compliance_state=ComplianceState.COMPLIANT,
        breach_origin=None,
        breach_since_session=None,
        grandfather_baseline={},
        last_cure_attempt_session=None,
        infeasible_streak=0,
        cum_cost_paise=0,
        nav_sum_paise=0,
    )


@pytest.mark.unit
def test_value_account_fresh_stale_and_missing_policies(
    sample_client_profile: ClientProfile,
    sample_instrument_book: InstrumentBook,
) -> None:
    state = _make_state(sample_client_profile)
    q_corp = InstrumentQuote(
        instrument_id="CORP_AAA_2028",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.MISSING,
        price_as_of_session=0,
        dirty_price=None,
        clean_price=None,
        accrued_per_100=None,
        yield_=None,
        mod_duration_milli=2000,
        rating_ord=1,
        rating_available_session=0,
        half_spread_bps=10,
        capacity_buy_units=100,
        capacity_sell_units=100,
    )
    q_gsec = InstrumentQuote(
        instrument_id="GSEC_2030",
        status=InstrumentStatus.ACTIVE,
        price_state=PriceState.STALE,
        price_as_of_session=1,
        dirty_price=Decimal("100.000000"),
        clean_price=Decimal("100.000000"),
        accrued_per_100=Decimal("0.000000"),
        yield_=Decimal("0.07000000"),
        mod_duration_milli=4000,
        rating_ord=0,
        rating_available_session=0,
        half_spread_bps=2,
        capacity_buy_units=100,
        capacity_sell_units=100,
    )
    quotes = (q_corp, q_gsec)
    snap = MarketSnapshot(
        snapshot_id="M-0005",
        session=5,
        date=date(2025, 4, 8),
        quotes=quotes,
        snapshot_hash=compute_snapshot_hash("M-0005", 5, date(2025, 4, 8), quotes),
    )

    val = value_account(state, sample_instrument_book, snap, session=5)
    assert val.valuation_uncertain is True
    assert val.missing_price_instruments == ("CORP_AAA_2028",)
    assert val.stale_instruments == ("GSEC_2030",)
    pos_map = val.position_map()
    # CORP missing -> carrying 100_000 minus 300 bps cap = 97_000
    assert pos_map["CORP_AAA_2028"].value_paise == 97_000
    assert pos_map["CORP_AAA_2028"].markdown_paise == 3_000
    # GSEC stale age 4 - stale_after 1 = 3 sessions -> 30 bps markdown on 100_000 = 99_700
    assert pos_map["GSEC_2030"].value_paise == 99_700
    assert pos_map["GSEC_2030"].markdown_paise == 300
    assert val.markdown_total_paise == 3_300
    assert val.nav_upper_paise == val.nav_paise + 3_300

    # Fresh quote case
    fresh_gsec = q_gsec.model_copy(
        update={"price_state": PriceState.FRESH, "price_as_of_session": 5}
    )
    fresh_corp = q_corp.model_copy(
        update={
            "price_state": PriceState.FRESH,
            "price_as_of_session": 5,
            "dirty_price": Decimal("101.000000"),
            "clean_price": Decimal("100.000000"),
            "accrued_per_100": Decimal("1.000000"),
            "yield_": Decimal("0.07500000"),
        }
    )
    fresh_snap = MarketSnapshot(
        snapshot_id="M-0005",
        session=5,
        date=date(2025, 4, 8),
        quotes=(fresh_corp, fresh_gsec),
        snapshot_hash=compute_snapshot_hash(
            "M-0005", 5, date(2025, 4, 8), (fresh_corp, fresh_gsec)
        ),
    )
    fresh_val = value_account(state, sample_instrument_book, fresh_snap, session=5)
    assert fresh_val.valuation_uncertain is False
    assert fresh_val.markdown_total_paise == 0
    assert fresh_val.holdings_value_paise == 201_000


@pytest.mark.unit
def test_apply_ledger_record_withdrawal_profile_rules_sweep_and_corporate_actions(
    sample_client_profile: ClientProfile,
) -> None:
    from atlas.contracts import BreachOrigin
    from atlas.core import ContractViolation, LedgerCorrupt

    state = _make_state(sample_client_profile)
    h0 = genesis_hash({"seed": 42})

    # Withdrawal + SettlementDelayed + ProfileUpdated
    w_ev = Event(
        event_id="E-0001-CLIENT_WITHDRAWAL-001",
        type=EventType.CLIENT_WITHDRAWAL,
        event_session=1,
        available_session=1,
        account_id="C001",
        instrument_id=None,
        payload={"amount_paise": 200_000},
    )
    r_w = LedgerRecord(
        seq=1,
        session=1,
        type=LedgerRecordType.EVENT_APPLIED,
        payload={
            "event": w_ev.model_dump(mode="json"),
            "account_id": "C001",
            "version_after": 1,
            "state_hash_after": "a" * 64,
            "applied_paise": 200_000,
        },
        prev_hash=h0,
        hash=canonical_hash({"seq": 1}),
    )
    state = apply_ledger_record(state, r_w)
    assert state.cash_paise == 800_000

    d_ev = Event(
        event_id="E-0001-SETTLEMENT_DELAYED-001",
        type=EventType.SETTLEMENT_DELAYED,
        event_session=1,
        available_session=1,
        account_id="C001",
        instrument_id=None,
        payload={"receivable_filter": "ALL", "extra_sessions": 2},
    )
    r_d = LedgerRecord(
        seq=2,
        session=1,
        type=LedgerRecordType.EVENT_APPLIED,
        payload={
            "event": d_ev.model_dump(mode="json"),
            "account_id": "C001",
            "version_after": 1,
            "state_hash_after": "b" * 64,
        },
        prev_hash=r_w.hash,
        hash=canonical_hash({"seq": 2}),
    )
    state = apply_ledger_record(state, r_d)
    assert state.receivables[0].due_session == 4

    p2 = sample_client_profile.model_copy(update={"profile_version": 2, "risk_tier": 2})
    p_ev = Event(
        event_id="E-0002-PROFILE_UPDATED-001",
        type=EventType.PROFILE_UPDATED,
        event_session=2,
        available_session=2,
        account_id="C001",
        instrument_id=None,
        payload={"profile_version": 2},
    )
    r_p = LedgerRecord(
        seq=3,
        session=2,
        type=LedgerRecordType.EVENT_APPLIED,
        payload={
            "event": p_ev.model_dump(mode="json"),
            "account_id": "C001",
            "version_after": 2,
            "state_hash_after": "c" * 64,
        },
        prev_hash=r_d.hash,
        hash=canonical_hash({"seq": 3}),
    )
    with pytest.raises(LedgerCorrupt):
        apply_ledger_record(state, r_p)
    state = apply_ledger_record(state, r_p, profiles_by_version={2: p2})
    assert state.profile.profile_version == 2

    # RULESET_ACTIVATED + VALUATION + SWEEP + STATE_TRANSITION
    r_rs = LedgerRecord(
        seq=4,
        session=2,
        type=LedgerRecordType.RULESET_ACTIVATED,
        payload={
            "ruleset_id": "RS",
            "version": 2,
            "ruleset_hash": "d" * 64,
            "baseline_changes": [{"account_id": "C001", "key": "R12|ISSUER", "baseline": "5000"}],
            "state_hash_after": {"C001": "e" * 64},
        },
        prev_hash=r_p.hash,
        hash=canonical_hash({"seq": 4}),
    )
    state = apply_ledger_record(state, r_rs)
    assert state.grandfather_baseline == {"R12|ISSUER": 5000}

    mark = Posting(
        account_id="C001",
        entries=(
            PostingEntry(name="HOLDINGS_MV", side="DR", amount_paise=1_000),
            PostingEntry(name="PNL", side="CR", amount_paise=1_000),
        ),
    )
    r_val = LedgerRecord(
        seq=5,
        session=2,
        type=LedgerRecordType.VALUATION,
        payload={
            "account_id": "C001",
            "nav_paise": 1_026_000,
            "cash_paise": 800_000,
            "holdings_value_paise": 201_000,
            "receivables_paise": 25_000,
            "valuation_uncertain": False,
            "markdown_total_paise": 0,
            "positions": [
                {
                    "instrument_id": "GSEC_2030",
                    "value_paise": 101_000,
                    "carrying_value_paise_after": 101_000,
                }
            ],
            "mark_posting": mark.model_dump(mode="json"),
            "state_hash_after": "f" * 64,
        },
        prev_hash=r_rs.hash,
        hash=canonical_hash({"seq": 5}),
    )
    state = apply_ledger_record(state, r_val)
    assert state.positions["GSEC_2030"].carrying_value_paise == 101_000
    assert state.nav_sum_paise == 1_026_000

    r_sweep = LedgerRecord(
        seq=6,
        session=2,
        type=LedgerRecordType.SWEEP,
        payload={
            "account_id": "C001",
            "state": ComplianceState.BREACH_DETECTED.value,
            "origin": BreachOrigin.MARKET_INDUCED.value,
            "failing": ["R12|ISSUER"],
            "unknown": [],
            "results": [],
            "state_hash_after": "1" * 64,
        },
        prev_hash=r_val.hash,
        hash=canonical_hash({"seq": 6}),
    )
    state = apply_ledger_record(state, r_sweep)
    assert state.compliance_state == ComplianceState.BREACH_DETECTED
    assert state.breach_since_session == 2

    r_trans = LedgerRecord(
        seq=7,
        session=3,
        type=LedgerRecordType.STATE_TRANSITION,
        payload={
            "account_id": "C001",
            "from": ComplianceState.BREACH_DETECTED.value,
            "to": ComplianceState.COMPLIANT.value,
            "origin": None,
            "reason": "CURED",
        },
        prev_hash=r_sweep.hash,
        hash=canonical_hash({"seq": 7}),
    )
    state = apply_ledger_record(state, r_trans)
    assert state.compliance_state == ComplianceState.COMPLIANT
    assert state.breach_since_session is None

    # COUPON + MATURITY + SELL TXN (partial & full)
    cpn_posting = Posting(
        account_id="C001",
        entries=(
            PostingEntry(name="CASH", side="DR", amount_paise=3_000),
            PostingEntry(name="HOLDINGS_MV", side="CR", amount_paise=3_000),
        ),
    )
    r_cpn = LedgerRecord(
        seq=8,
        session=3,
        type=LedgerRecordType.COUPON,
        payload={
            "account_id": "C001",
            "instrument_id": "GSEC_2030",
            "quantity": 10,
            "amount_paise": 3_000,
            "postings": [cpn_posting.model_dump(mode="json")],
            "version_after": state.version + 1,
            "state_hash_after": "2" * 64,
        },
        prev_hash=r_trans.hash,
        hash=canonical_hash({"seq": 8}),
    )
    state = apply_ledger_record(state, r_cpn)
    assert state.positions["GSEC_2030"].carrying_value_paise == 98_000

    sell_posting = Posting(
        account_id="C001",
        entries=(
            PostingEntry(name="RECEIVABLES", side="DR", amount_paise=49_000),
            PostingEntry(name="FEES_EXPENSE", side="DR", amount_paise=100),
            PostingEntry(name="HOLDINGS_MV", side="CR", amount_paise=49_000),
            PostingEntry(name="PNL", side="CR", amount_paise=100),
        ),
    )
    r_sell = LedgerRecord(
        seq=9,
        session=3,
        type=LedgerRecordType.TXN,
        payload={
            "approval_id": "A-0003-C001-001",
            "basket_id": "B-0003-C001-REBAL-001",
            "account_id": "C001",
            "legs": [
                {
                    "instrument_id": "GSEC_2030",
                    "side": "SELL",
                    "quantity": 5,
                    "exec_price": "98.000000",
                    "gross_paise": 49_000,
                    "penalty_paise": 0,
                    "fee_paise": 100,
                    "net_paise": 48_900,
                }
            ],
            "postings": [sell_posting.model_dump(mode="json")],
            "version_after": state.version + 1,
            "state_hash_after": "3" * 64,
        },
        prev_hash=r_cpn.hash,
        hash=canonical_hash({"seq": 9}),
    )
    state = apply_ledger_record(
        state,
        r_sell,
        settlement_lags={"GSEC": 1},
        instrument_classes={"GSEC_2030": "GSEC"},
    )
    assert state.positions["GSEC_2030"].quantity == 5
    assert state.receivables[-1].due_session == 4

    mat_posting = Posting(
        account_id="C001",
        entries=(
            PostingEntry(name="CASH", side="DR", amount_paise=100_000),
            PostingEntry(name="HOLDINGS_MV", side="CR", amount_paise=100_000),
        ),
    )
    r_mat = LedgerRecord(
        seq=10,
        session=4,
        type=LedgerRecordType.MATURITY,
        payload={
            "account_id": "C001",
            "instrument_id": "CORP_AAA_2028",
            "quantity": 1,
            "amount_paise": 100_000,
            "postings": [mat_posting.model_dump(mode="json")],
            "version_after": state.version + 1,
            "state_hash_after": "4" * 64,
        },
        prev_hash=r_sell.hash,
        hash=canonical_hash({"seq": 10}),
    )
    state = apply_ledger_record(state, r_mat)
    assert "CORP_AAA_2028" not in state.positions

    # Different account id returns state unchanged; unknown journal account fails closed
    other_state = apply_ledger_record(
        state, r_cpn.model_copy(update={"payload": {**r_cpn.payload, "account_id": "C999"}})
    )
    assert other_state is state
    with pytest.raises(ContractViolation):
        from atlas.domain import apply_posting

        apply_posting(
            {},
            Posting(
                account_id="C001",
                entries=(
                    PostingEntry(name="UNKNOWN_ACCT", side="DR", amount_paise=10),
                    PostingEntry(name="CASH", side="CR", amount_paise=10),
                ),
            ),
        )


@pytest.mark.unit
def test_apply_ledger_record_pure_deposit_txn_settlement_and_replay_parity(
    sample_client_profile: ClientProfile,
    sample_instruments: tuple[Instrument, ...],
) -> None:
    state0 = _make_state(sample_client_profile)
    h0 = genesis_hash({"seed": 42})

    # 1. Deposit event
    dep_event = Event(
        event_id="E-0001-CLIENT_DEPOSIT-001",
        type=EventType.CLIENT_DEPOSIT,
        event_session=1,
        available_session=1,
        account_id="C001",
        instrument_id=None,
        payload={"amount_paise": 50_000},
    )
    rec_dep = LedgerRecord(
        seq=1,
        session=1,
        type=LedgerRecordType.EVENT_APPLIED,
        payload={
            "event": dep_event.model_dump(mode="json"),
            "account_id": "C001",
            "version_after": 1,
            "state_hash_after": "a" * 64,
            "applied_paise": 50_000,
        },
        prev_hash=h0,
        hash=canonical_hash({"seq": 1}),
    )
    state1 = apply_ledger_record(state0, rec_dep)
    assert state0.cash_paise == 1_000_000  # pure: original untouched
    assert state1.cash_paise == 1_050_000
    assert state1.version == 1

    # 2. TXN BUY + SELL
    posting = Posting(
        account_id="C001",
        entries=(
            PostingEntry(name="HOLDINGS_MV", side="DR", amount_paise=10_000),
            PostingEntry(name="FEES_EXPENSE", side="DR", amount_paise=3),
            PostingEntry(name="CASH", side="CR", amount_paise=10_003),
        ),
    )
    rec_txn = LedgerRecord(
        seq=2,
        session=1,
        type=LedgerRecordType.TXN,
        payload={
            "approval_id": "A-0001-C001-001",
            "basket_id": "B-0001-C001-REBAL-001",
            "account_id": "C001",
            "legs": [
                {
                    "instrument_id": "GSEC_2030",
                    "side": "BUY",
                    "quantity": 1,
                    "exec_price": "100.000000",
                    "gross_paise": 10_000,
                    "penalty_paise": 0,
                    "fee_paise": 3,
                    "net_paise": 10_003,
                }
            ],
            "postings": [posting.model_dump(mode="json")],
            "version_after": 2,
            "state_hash_after": "b" * 64,
        },
        prev_hash=rec_dep.hash,
        hash=canonical_hash({"seq": 2}),
    )
    state2 = apply_ledger_record(state1, rec_txn)
    assert state2.positions["GSEC_2030"].quantity == 11
    assert state2.cash_paise == 1_050_000 - 10_003
    assert state2.cum_cost_paise == 3
    assert state2.version == 2

    # 3. Settlement
    settle_posting = Posting(
        account_id="C001",
        entries=(
            PostingEntry(name="CASH", side="DR", amount_paise=25_000),
            PostingEntry(name="RECEIVABLES", side="CR", amount_paise=25_000),
        ),
    )
    rec_settle = LedgerRecord(
        seq=3,
        session=2,
        type=LedgerRecordType.SETTLEMENT,
        payload={
            "account_id": "C001",
            "receivable_id": "RCV-0000-C001-001",
            "amount_paise": 25_000,
            "postings": [settle_posting.model_dump(mode="json")],
            "version_after": 3,
            "state_hash_after": "c" * 64,
        },
        prev_hash=rec_txn.hash,
        hash=canonical_hash({"seq": 3}),
    )
    state3 = apply_ledger_record(state2, rec_settle)
    assert state3.receivables == []
    assert state3.cash_paise == state2.cash_paise + 25_000
    assert state3.journal["RECEIVABLES"] == 0
    assert state3.version == 3
