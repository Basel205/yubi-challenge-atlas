"""Ed25519 approval and checkpoint signing and verification (Sections 3.5, 5.9, 8.3)."""

import base64
import binascii

from atlas.contracts.approvals import ApprovalPayload, SignatureEnvelope
from atlas.core.canonical import canonical_bytes
from atlas.core.hashing import PREFIX_APPROVAL, PREFIX_CHECKPOINT, sha256_hex
from atlas.crypto.keys import RunSigner, RunVerifier


def approval_message_bytes(payload: ApprovalPayload) -> bytes:
    """Construct domain-separated Ed25519 preimage PREFIX_APPROVAL || canonical_bytes(payload)."""
    return PREFIX_APPROVAL + canonical_bytes(payload)


def approval_payload_hash(payload: ApprovalPayload) -> str:
    """Compute SHA-256 hex digest of PREFIX_APPROVAL || canonical_bytes(payload)."""
    return sha256_hex(approval_message_bytes(payload))


def checkpoint_message_bytes(through_seq: int, through_hash: str) -> bytes:
    """Construct domain-separated Ed25519 preimage for checkpoints (Section 8.3)."""
    return PREFIX_CHECKPOINT + canonical_bytes(
        {"through_seq": through_seq, "through_hash": through_hash}
    )


def sign_approval(signer: RunSigner, payload: ApprovalPayload) -> SignatureEnvelope:
    """Sign an ApprovalPayload and emit a detached SignatureEnvelope."""
    msg = approval_message_bytes(payload)
    sig = signer.sign(msg)
    return SignatureEnvelope(
        approval_id=payload.approval_id,
        payload_hash=sha256_hex(msg),
        signature_b64=base64.b64encode(sig).decode("ascii"),
        key_id=signer.key_id,
    )


def verify_approval(
    verifier: RunVerifier,
    payload: ApprovalPayload,
    envelope: SignatureEnvelope,
) -> bool:
    """Verify ApprovalPayload against its detached SignatureEnvelope and public verifier."""
    if envelope.approval_id != payload.approval_id:
        return False
    if envelope.key_id != verifier.key_id:
        return False
    msg = approval_message_bytes(payload)
    if envelope.payload_hash != sha256_hex(msg):
        return False
    try:
        sig = base64.b64decode(envelope.signature_b64, validate=True)
    except (binascii.Error, ValueError):
        return False
    return verifier.verify(msg, sig)


def sign_checkpoint(signer: RunSigner, through_seq: int, through_hash: str) -> str:
    """Return base64-encoded Ed25519 signature over PREFIX_CHECKPOINT || payload."""
    sig = signer.sign(checkpoint_message_bytes(through_seq, through_hash))
    return base64.b64encode(sig).decode("ascii")


def verify_checkpoint(
    verifier: RunVerifier,
    through_seq: int,
    through_hash: str,
    signature_b64: str,
) -> bool:
    """Verify base64 Ed25519 signature for a checkpoint."""
    try:
        sig = base64.b64decode(signature_b64, validate=True)
    except (binascii.Error, ValueError):
        return False
    return verifier.verify(checkpoint_message_bytes(through_seq, through_hash), sig)
