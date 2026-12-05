"""Signed ledger checkpoints and sidecar checkpoints.jsonl helpers (Sections 8.2, 8.3)."""

from pydantic import Field

from atlas.contracts.base import AtlasInt, Frozen, NonEmptyStr
from atlas.contracts.ledger_records import CheckpointPayload
from atlas.crypto.keys import RunSigner, RunVerifier
from atlas.crypto.signing import sign_checkpoint, verify_checkpoint


class CheckpointEntry(Frozen):
    """Signed sidecar entry written to checkpoints.jsonl (Section 8.3)."""

    through_seq: AtlasInt = Field(ge=1)
    through_hash: NonEmptyStr
    key_id: NonEmptyStr
    signature_b64: NonEmptyStr


def create_checkpoint(
    *,
    signer: RunSigner,
    through_seq: int,
    through_hash: str,
) -> tuple[CheckpointPayload, CheckpointEntry]:
    """Create both the ledger CheckpointPayload and signed sidecar CheckpointEntry."""
    sig_b64 = sign_checkpoint(signer, through_seq, through_hash)
    payload = CheckpointPayload(
        through_seq=through_seq,
        through_hash=through_hash,
        key_id=signer.key_id,
    )
    sidecar = CheckpointEntry(
        through_seq=through_seq,
        through_hash=through_hash,
        key_id=signer.key_id,
        signature_b64=sig_b64,
    )
    return payload, sidecar


def verify_checkpoint_entry(verifier: RunVerifier, entry: CheckpointEntry) -> bool:
    """Verify CheckpointEntry signature against verifier public key."""
    if entry.key_id != verifier.key_id:
        return False
    return verify_checkpoint(verifier, entry.through_seq, entry.through_hash, entry.signature_b64)
