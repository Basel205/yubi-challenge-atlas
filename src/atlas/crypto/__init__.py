"""Ed25519 run keypair management and cryptographic signing (Section 8.3)."""

from atlas.crypto.keys import RunSigner, RunVerifier
from atlas.crypto.signing import (
    approval_payload_hash,
    checkpoint_message_bytes,
    sign_approval,
    sign_checkpoint,
    verify_approval,
    verify_checkpoint,
)

__all__ = [
    "RunSigner",
    "RunVerifier",
    "approval_payload_hash",
    "checkpoint_message_bytes",
    "sign_approval",
    "sign_checkpoint",
    "verify_approval",
    "verify_checkpoint",
]
