"""Ledger chain integrity, torn-tail WAL recovery, checkpoints, and replay tests."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from atlas.contracts.clients import ClientProfile
from atlas.contracts.enums import AssetClass
from atlas.contracts.events import Event, EventType
from atlas.contracts.instruments import Instrument, InstrumentBook
from atlas.contracts.ledger_records import LedgerRecordType
from atlas.core.errors import LedgerCorrupt
from atlas.core.hashing import genesis_hash
from atlas.crypto.keys import RunSigner
from atlas.domain.account import AccountState
from atlas.execution.commit import commit_account_records
from atlas.ledger.checkpoints import verify_checkpoint_entry
from atlas.ledger.reader import read_checkpoints, read_ledger
from atlas.ledger.records import build_ledger_record
from atlas.ledger.recovery import truncate_to_last_session_close
from atlas.ledger.replay import replay_ledger
from atlas.ledger.writer import LedgerWriter


def test_ledger_recovery_torn_tail_and_replay_parity(tmp_path: Path) -> None:
    """Truncated tail writes WAL_RECOVERY, internal corruption raises, replay matches live."""
    lpath = tmp_path / "ledger.jsonl"
    spath = tmp_path / "signatures.jsonl"
    cpath = tmp_path / "checkpoints.jsonl"
    gen = genesis_hash({"test": 1})
    signer = RunSigner.from_test_seed(b"\x33" * 32)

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
    init_acct = AccountState.from_profile(prof)
    live = {"C001": init_acct.clone()}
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

    writer = LedgerWriter(
        ledger_path=lpath,
        signatures_path=spath,
        checkpoints_path=cpath,
        genesis=gen,
        fsync_policy="every_record",
    )
    writer.append_record(
        session=0,
        record_type=LedgerRecordType.SESSION_OPEN,
        payload={"date": "2025-04-01", "snapshot_id": "M-0000", "snapshot_hash": "a" * 64},
    )

    ev = Event(
        event_id="E-0000-CLIENT_DEPOSIT-001",
        type=EventType.CLIENT_DEPOSIT,
        event_session=0,
        available_session=0,
        account_id="C001",
        instrument_id=None,
        payload={"amount_paise": 500_000},
    )
    # Build deposit record
    temp_rec = build_ledger_record(
        seq=writer.next_seq,
        session=0,
        record_type=LedgerRecordType.EVENT_APPLIED,
        payload={
            "event": ev.model_dump(mode="json"),
            "account_id": "C001",
            "version_after": 2,
            "state_hash_after": "0" * 64,
            "applied_paise": 500_000,
        },
        prev_hash=writer.last_hash,
    )
    from atlas.ledger.projection import apply_record

    overlay = apply_record(live["C001"], temp_rec, profiles_by_version={1: prof})
    final_rec = build_ledger_record(
        seq=writer.next_seq,
        session=0,
        record_type=LedgerRecordType.EVENT_APPLIED,
        payload={
            "event": ev.model_dump(mode="json"),
            "account_id": "C001",
            "version_after": overlay.version,
            "state_hash_after": overlay.state_hash(),
            "applied_paise": 500_000,
        },
        prev_hash=writer.last_hash,
    )
    commit_account_records(
        writer=writer,
        live_accounts=live,
        entries=[(0, final_rec)],
        profiles_by_account={"C001": {1: prof}},
    )
    writer.append_record(
        session=0,
        record_type=LedgerRecordType.SESSION_CLOSE,
        payload={
            "account_hashes": {"C001": live["C001"].state_hash()},
            "trial_balance": {
                "debits": str(live["C001"].cash_paise),
                "credits": str(live["C001"].cash_paise),
            },
            "records_in_session": 3,
        },
    )
    writer.write_checkpoint(signer=signer, session=0)
    ckpts = read_checkpoints(cpath)
    assert len(ckpts) == 1 and verify_checkpoint_entry(signer.verifier, ckpts[0])

    # Simulate partial crash tail after session 0 close
    with lpath.open("ab") as fh:
        fh.write(b'{"seq":999,"broken":true')

    writer2 = LedgerWriter(
        ledger_path=lpath,
        signatures_path=spath,
        checkpoints_path=cpath,
        genesis=gen,
        fsync_policy="per_batch",
    )
    recs = read_ledger(lpath, expected_genesis_hash=gen)
    assert recs[-1].type == LedgerRecordType.WAL_RECOVERY
    assert recs[-1].typed_payload().model_dump()["truncated_records"] == 1

    # Resume truncation removes trailing WAL_RECOVERY after checkpoint/close
    retained, sessions_done = truncate_to_last_session_close(lpath, expected_genesis_hash=gen)
    assert sessions_done == 1
    assert retained[-1].type == LedgerRecordType.CHECKPOINT

    replay = replay_ledger(
        initial_accounts={"C001": init_acct},
        profiles_by_account={"C001": {1: prof}},
        book=book,
        settlement_lags={"GSEC": 1},
        ledger_path=lpath,
        expected_genesis_hash=gen,
    )
    assert replay.accounts["C001"].state_hash() == live["C001"].state_hash()
    assert writer2.next_seq >= 4

    # Corrupting a non-terminal line raises LedgerCorrupt
    raw_lines = lpath.read_text(encoding="utf-8").splitlines()
    raw_lines[0] = raw_lines[0].replace("2025-04-01", "2099-01-01")
    lpath.write_text("\n".join(raw_lines) + "\n", encoding="utf-8")
    with pytest.raises(LedgerCorrupt):
        read_ledger(lpath, expected_genesis_hash=gen)
