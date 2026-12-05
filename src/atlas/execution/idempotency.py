"""Approval nonce and basket idempotency registries rebuilt from ledger (Section 8.3)."""

from collections.abc import Iterable

from atlas.contracts.ledger_records import (
    ApprovalRecordPayload,
    LedgerRecord,
    LedgerRecordType,
    TxnPayload,
)


class IdempotencyRegistry:
    """Tracks consumed approval nonces and executed basket idempotency keys (8.3)."""

    def __init__(self) -> None:
        self._used_nonces: set[str] = set()
        self._executed_baskets: set[str] = set()

    def is_nonce_used(self, nonce: str) -> bool:
        """Return True iff approval nonce has already executed."""
        return nonce in self._used_nonces

    def is_idempotency_used(self, key: str) -> bool:
        """Return True iff basket idempotency_key has already executed."""
        return key in self._executed_baskets

    def mark_executed(self, *, nonce: str, idempotency_key: str) -> None:
        """Record executed approval nonce and idempotency_key."""
        self._used_nonces.add(nonce)
        self._executed_baskets.add(idempotency_key)

    @classmethod
    def rebuild_from_ledger(cls, records: Iterable[LedgerRecord]) -> "IdempotencyRegistry":
        """Reconstruct executed nonces and idempotency keys solely from ledger history."""
        reg = cls()
        nonce_by_approval: dict[str, str] = {}
        for rec in records:
            if rec.type == LedgerRecordType.APPROVAL:
                ap = rec.typed_payload()
                assert isinstance(ap, ApprovalRecordPayload)
                nonce_by_approval[ap.payload.approval_id] = ap.payload.nonce
            elif rec.type == LedgerRecordType.TXN:
                tx = rec.typed_payload()
                assert isinstance(tx, TxnPayload)
                reg._executed_baskets.add(tx.basket_id)
                nonce = nonce_by_approval.get(tx.approval_id)
                if nonce is not None:
                    reg._used_nonces.add(nonce)
        return reg
