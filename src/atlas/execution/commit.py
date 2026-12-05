"""Durable copy-on-write commit protocol for state-mutating lifecycle steps (Section 8.2)."""

from collections.abc import Mapping

from atlas.contracts.clients import ClientProfile
from atlas.contracts.ledger_records import LedgerRecord
from atlas.core.errors import InvariantViolation
from atlas.domain.account import AccountState
from atlas.ledger.projection import apply_record
from atlas.ledger.writer import LedgerWriter


def commit_account_records(
    *,
    writer: LedgerWriter,
    live_accounts: dict[str, AccountState],
    entries: list[tuple[int, LedgerRecord]],
    profiles_by_account: Mapping[str, Mapping[int, ClientProfile]] | None = None,
    settlement_lags: Mapping[str, int] | None = None,
    instrument_classes: Mapping[str, str] | None = None,
) -> list[LedgerRecord]:
    """Durably append records and then project them onto live_accounts (Section 8.2).

    Asserts live state_hash matches recorded state_hash_after for every mutating record.
    """
    if not entries:
        return []

    batch_specs = [(sess, rec.type, rec.payload) for sess, rec in entries]
    sealed = writer.append_batch(batch_specs)

    for rec in sealed:
        typed = rec.typed_payload()
        target_cid = getattr(typed, "account_id", None)
        expected_h = getattr(typed, "state_hash_after", None)
        if isinstance(target_cid, str) and target_cid in live_accounts:
            p_map = profiles_by_account.get(target_cid) if profiles_by_account is not None else None
            new_st = apply_record(
                live_accounts[target_cid],
                rec,
                profiles_by_version=p_map,
                settlement_lags=settlement_lags,
                instrument_classes=instrument_classes,
            )
            if isinstance(expected_h, str):
                actual_h = new_st.state_hash()
                if actual_h != expected_h:
                    raise InvariantViolation(
                        f"Commit state_hash mismatch for {target_cid} on {rec.type.value}: "
                        f"actual={actual_h} != recorded={expected_h}"
                    )
            live_accounts[target_cid] = new_st

    return sealed
