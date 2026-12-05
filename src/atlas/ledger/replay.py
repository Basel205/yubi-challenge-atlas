"""Deterministic standalone ledger replay without agents or optimizer (Sections 8.2, 9.8)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from atlas.contracts.clients import ClientProfile
from atlas.contracts.instruments import InstrumentBook
from atlas.contracts.ledger_records import (
    CorporateActionCashPayload,
    EventAppliedPayload,
    LedgerRecord,
    LedgerRecordType,
    RulesetActivatedPayload,
    SessionClosePayload,
    SettlementPayload,
    SweepPayload,
    TxnPayload,
    ValuationPayload,
)
from atlas.core.errors import InvariantViolation
from atlas.domain.account import AccountState
from atlas.ledger.projection import apply_record, build_instrument_metadata
from atlas.ledger.reader import read_ledger


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """Outputs produced by replaying ledger.jsonl from initial accounts."""

    accounts: dict[str, AccountState]
    records: tuple[LedgerRecord, ...]
    logical_ledger_hash: str


def _verify_hash(state: AccountState, recorded_hash: str | None, seq: int) -> None:
    if recorded_hash is None:
        return
    actual = state.state_hash()
    if actual != recorded_hash:
        raise InvariantViolation(
            f"Replay state_hash mismatch for {state.account_id} at seq={seq}: "
            f"actual={actual} != recorded={recorded_hash}"
        )


def replay_ledger(
    *,
    initial_accounts: Mapping[str, AccountState],
    profiles_by_account: Mapping[str, Mapping[int, ClientProfile]],
    book: InstrumentBook,
    settlement_lags: Mapping[str, int],
    ledger_path: Path,
    expected_genesis_hash: str | None = None,
    records: Sequence[LedgerRecord] | None = None,
) -> ReplayResult:
    """Replay every ledger record onto initial_accounts, verifying every recorded hash (9.8).

    ``records`` may carry records already read (and chain-verified) by ``read_ledger`` from
    the same ``ledger_path``, to avoid parsing the file twice.
    """
    if records is None:
        records = read_ledger(ledger_path, expected_genesis_hash=expected_genesis_hash)
    inst_classes, _ = build_instrument_metadata(book)
    accounts: dict[str, AccountState] = {
        cid: st.clone() for cid, st in sorted(initial_accounts.items())
    }

    for rec in records:
        typed = rec.typed_payload()
        rtype = rec.type

        if rtype == LedgerRecordType.RULESET_ACTIVATED:
            assert isinstance(typed, RulesetActivatedPayload)
            for cid in sorted(accounts):
                accounts[cid] = apply_record(
                    accounts[cid],
                    rec,
                    profiles_by_version=profiles_by_account.get(cid),
                    settlement_lags=settlement_lags,
                    instrument_classes=inst_classes,
                )
                if cid in typed.state_hash_after:
                    _verify_hash(accounts[cid], typed.state_hash_after[cid], rec.seq)
            continue

        if rtype == LedgerRecordType.SESSION_CLOSE:
            assert isinstance(typed, SessionClosePayload)
            for cid, expected_h in sorted(typed.account_hashes.items()):
                _verify_hash(accounts[cid], expected_h, rec.seq)
            continue

        target_cid: str | None = None
        expected_hash: str | None = None
        if isinstance(
            typed,
            (
                EventAppliedPayload,
                SettlementPayload,
                CorporateActionCashPayload,
                TxnPayload,
                ValuationPayload,
                SweepPayload,
            ),
        ):
            target_cid = typed.account_id
            expected_hash = typed.state_hash_after

        if target_cid is not None and target_cid in accounts:
            accounts[target_cid] = apply_record(
                accounts[target_cid],
                rec,
                profiles_by_version=profiles_by_account.get(target_cid),
                settlement_lags=settlement_lags,
                instrument_classes=inst_classes,
            )
            _verify_hash(accounts[target_cid], expected_hash, rec.seq)

    final_hash = records[-1].hash if records else (expected_genesis_hash or "")
    return ReplayResult(
        accounts=accounts,
        records=tuple(records),
        logical_ledger_hash=final_hash,
    )
