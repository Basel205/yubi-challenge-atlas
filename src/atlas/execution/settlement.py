"""Receivable cash settlement generator for Step 1 opening lifecycle (Sections 8.1, 8.8)."""

from collections.abc import Mapping

from atlas.accounting.postings import post_settlement
from atlas.accounting.reconciliation import verify_account_identities
from atlas.contracts.clients import ClientProfile
from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType, SettlementPayload
from atlas.domain.account import AccountState
from atlas.ledger.projection import apply_record
from atlas.ledger.records import build_ledger_record


def build_due_settlements(
    *,
    accounts: Mapping[str, AccountState],
    session: int,
    profiles_by_account: Mapping[str, Mapping[int, ClientProfile]] | None = None,
    starting_seq: int,
    starting_prev_hash: str,
) -> tuple[list[LedgerRecord], dict[str, AccountState]]:
    """Build copy-on-write validated SETTLEMENT records for due receivables."""
    seq = starting_seq
    prev_h = starting_prev_hash
    out_records: list[LedgerRecord] = []
    updated: dict[str, AccountState] = {cid: accounts[cid].clone() for cid in sorted(accounts)}

    for cid in sorted(updated):
        st = updated[cid]
        due = sorted(
            [r for r in st.receivables if r.due_session <= session],
            key=lambda r: (r.due_session, r.receivable_id),
        )
        p_map = profiles_by_account.get(cid) if profiles_by_account is not None else None
        for rcv in due:
            posting = post_settlement(cid, rcv.amount_paise)
            overlay_payload = SettlementPayload(
                account_id=cid,
                receivable_id=rcv.receivable_id,
                amount_paise=rcv.amount_paise,
                postings=(posting,),
                version_after=st.version + 1,
                state_hash_after="0" * 64,
            )
            temp_rec = build_ledger_record(
                seq=seq,
                session=session,
                record_type=LedgerRecordType.SETTLEMENT,
                payload=overlay_payload,
                prev_hash=prev_h,
            )
            next_st = apply_record(st, temp_rec, profiles_by_version=p_map)
            verify_account_identities(next_st)
            shash = next_st.state_hash()

            final_payload = SettlementPayload(
                account_id=cid,
                receivable_id=rcv.receivable_id,
                amount_paise=rcv.amount_paise,
                postings=(posting,),
                version_after=next_st.version,
                state_hash_after=shash,
            )
            sealed = build_ledger_record(
                seq=seq,
                session=session,
                record_type=LedgerRecordType.SETTLEMENT,
                payload=final_payload,
                prev_hash=prev_h,
            )
            out_records.append(sealed)
            st = next_st
            updated[cid] = st
            seq += 1
            prev_h = sealed.hash

    return out_records, updated
