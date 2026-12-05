"""Hash-chained LedgerRecord construction and payload hashing (Sections 3.5, 5.11, 8.2)."""

from atlas.contracts.base import Frozen
from atlas.contracts.ledger_records import LedgerRecord, LedgerRecordType
from atlas.core.errors import LedgerCorrupt
from atlas.core.hashing import chain_hash


def compute_record_hash(
    *,
    seq: int,
    session: int,
    record_type: LedgerRecordType,
    payload: dict[str, object],
    prev_hash: str,
) -> str:
    """Compute SHA-256(PREFIX_LEDGER || raw_prev_hash || canonical(record without 'hash'))."""
    try:
        prev_bytes = bytes.fromhex(prev_hash)
    except ValueError as exc:
        raise LedgerCorrupt(f"Invalid prev_hash hex: {prev_hash!r}") from exc
    if len(prev_bytes) != 32:
        raise LedgerCorrupt(f"prev_hash must decode to 32 bytes, got {len(prev_bytes)}")

    envelope_without_hash = {
        "seq": seq,
        "session": session,
        "type": str(record_type),
        "payload": payload,
        "prev_hash": prev_hash,
    }
    return chain_hash(prev_hash, envelope_without_hash)


def build_ledger_record(
    *,
    seq: int,
    session: int,
    record_type: LedgerRecordType,
    payload: dict[str, object] | Frozen,
    prev_hash: str,
) -> LedgerRecord:
    """Validate payload contract, compute chain hash, and return sealed LedgerRecord."""
    payload_dict: dict[str, object]
    if isinstance(payload, Frozen):
        payload_dict = payload.model_dump(mode="json", by_alias=True)
    else:
        payload_dict = dict(payload)

    # Validate & normalize typed payload first through LedgerRecord validation semantics
    prelim = LedgerRecord(
        seq=seq,
        session=session,
        type=record_type,
        payload=payload_dict,
        prev_hash=prev_hash,
        hash="0" * 64,
    )
    rec_hash = compute_record_hash(
        seq=prelim.seq,
        session=prelim.session,
        record_type=prelim.type,
        payload=prelim.payload,
        prev_hash=prelim.prev_hash,
    )
    return prelim.model_copy(update={"hash": rec_hash})
