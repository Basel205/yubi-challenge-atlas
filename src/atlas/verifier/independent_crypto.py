"""Verifier-owned Ed25519 and domain-separated hashing (Sections 3.5, 8.3, 9.3).

Deliberately does not import ``atlas.crypto`` or ``atlas.core``: the prefixes are restated
here so that a change to the production constants is caught as a verification failure.
"""

import base64
import binascii
import hashlib
from pathlib import Path
from typing import Final

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from atlas.verifier.independent_canonical import canonical_bytes

PREFIX_APPROVAL: Final[bytes] = b"ATLAS-APPROVAL-v1\x00"
PREFIX_CHECKPOINT: Final[bytes] = b"ATLAS-CHECKPOINT-v1\x00"


class PublicKey:
    """Run public key loaded from ``public_key.pem`` with its derived ``key_id``."""

    __slots__ = ("_key", "key_id")

    def __init__(self, key: Ed25519PublicKey) -> None:
        self._key = key
        raw = key.public_bytes(
            encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
        )
        self.key_id: str = hashlib.sha256(raw).hexdigest()[:16]

    @classmethod
    def from_pem_file(cls, path: Path) -> "PublicKey":
        """Load an Ed25519 public key; raise ``ValueError`` if it is not one."""
        loaded = serialization.load_pem_public_key(path.read_bytes())
        if not isinstance(loaded, Ed25519PublicKey):
            raise ValueError("public_key.pem is not an Ed25519 public key")
        return cls(loaded)

    def verify_b64(self, message: bytes, signature_b64: str) -> bool:
        """Return True only for a well-formed base64 signature valid over ``message``."""
        try:
            sig = base64.b64decode(signature_b64, validate=True)
            self._key.verify(sig, message)
        except (binascii.Error, ValueError, InvalidSignature):
            return False
        return True


def approval_message(payload: object) -> bytes:
    """Preimage signed for an approval: ``PREFIX_APPROVAL || canonical(payload)``."""
    return PREFIX_APPROVAL + canonical_bytes(payload)


def checkpoint_message(through_seq: int, through_hash: str) -> bytes:
    """Preimage signed for a checkpoint (8.3)."""
    return PREFIX_CHECKPOINT + canonical_bytes(
        {"through_seq": through_seq, "through_hash": through_hash}
    )


def sha256_hex(data: bytes) -> str:
    """Lowercase SHA-256 hex digest."""
    return hashlib.sha256(data).hexdigest()
